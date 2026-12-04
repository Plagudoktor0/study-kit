"""Bring deadlines and lecture files from the school site into study-kit.

Rules, so a sync never surprises you:
- A deadline from the school is matched by its `source` key, so it is added only once.
- When the teacher changes the title or the due time, the deadline is updated.
- When you handed something in on the school site, it is marked done here too.
  A sync never un-marks a deadline you ticked as done yourself.
- Deadlines you added yourself are never touched.
- Lecture files are downloaded once; a file is downloaded again only if the school changed it.
"""

import hashlib
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from studykit import ical, moodle, storage, subjects, timeleft

DEFAULT_INTERVAL_MINUTES = 30


def lectures_folder() -> Path:
    """Where lecture files are saved. Can be changed in the settings."""
    custom = storage.load()["settings"].get("lectures_folder")
    if custom:
        return Path(custom)
    documents = Path.home() / "Documents"
    return (documents if documents.is_dir() else Path.home()) / "study-kit lectures"


def sync_deadlines(found: list[dict]) -> dict:
    """Add new school deadlines and update changed ones. Returns counts."""
    data = storage.load()
    by_source = {d["source"]: d for d in data["deadlines"] if d.get("source")}
    added = updated = completed = 0
    next_id = max((d["id"] for d in data["deadlines"]), default=0) + 1
    for item in found:
        due = timeleft.to_storage(item["due"])
        current = by_source.get(item["source"])
        if current is None:
            new = {
                "id": next_id,
                "title": item["title"],
                "subject": item["subject"],
                "due": due,
                "done": item.get("finished") is True,
                "source": item["source"],
                "url": item.get("url", ""),
                "kind": item.get("kind", ""),
            }
            next_id += 1
            data["deadlines"].append(new)
            by_source[item["source"]] = new
            added += 1
            continue
        changes = {
            "title": item["title"],
            "due": due,
            "url": item.get("url", ""),
            "kind": item.get("kind", ""),
        }
        if any(current.get(key) != value for key, value in changes.items()):
            current.update(changes)
            updated += 1
        if item.get("finished") is True and not current["done"]:
            current["done"] = True
            completed += 1
    storage.save(data)
    for name in {item["subject"] for item in found if item["subject"]}:
        subjects.add_subject(name)
    return {
        "added": added,
        "updated": updated,
        "completed": completed,
        "unchanged": len(found) - added - updated,
    }


def check_finished(client: moodle.Client, found: list[dict], progress=None) -> None:
    """Ask the school which deadlines you already handed in (sets item['finished']).

    Deadlines already done here are skipped: they stay done, so there is no need to ask.
    """
    done_here = {d["source"] for d in storage.load()["deadlines"] if d.get("source") and d["done"]}
    todo = [item for item in found if item["source"] not in done_here]
    for number, item in enumerate(todo, 1):
        if progress:
            progress("Checking what you handed in", number, len(todo))
        item["finished"] = client.is_finished(item)


def school_of(source: str) -> str:
    """'moodle:ecampus.kookmin.ac.kr:vod:12' -> 'ecampus.kookmin.ac.kr'."""
    parts = (source or "").split(":")
    return parts[1] if len(parts) > 2 and parts[0] in ("moodle", "ics") else ""


def hidden_kinds() -> set[str]:
    return set(storage.load()["settings"].get("hidden_kinds", []))


def hide_kind(source: str, kind: str) -> int:
    """Stop showing this type of item from this school (the user says it is not a deadline).

    Every school enters its data in its own way, so the app cannot know in advance which
    types are real hand-in dates; the user teaches it once. Returns how many were removed.
    """
    school = school_of(source)
    if not school or not kind:
        return 0
    data = storage.load()
    rules = set(data["settings"].get("hidden_kinds", []))
    rules.add(f"{school}|{kind}")
    data["settings"]["hidden_kinds"] = sorted(rules)
    before = len(data["deadlines"])
    data["deadlines"] = [
        d for d in data["deadlines"] if not (school_of(d.get("source", "")) == school and d.get("kind") == kind)
    ]
    storage.save(data)
    return before - len(data["deadlines"])


def show_hidden_kinds() -> None:
    data = storage.load()
    data["settings"]["hidden_kinds"] = []
    storage.save(data)


def drop_hidden(found: list[dict]) -> list[dict]:
    rules = hidden_kinds()
    if not rules:
        return found
    return [i for i in found if f"{school_of(i.get('source', ''))}|{i.get('kind', '')}" not in rules]


def mark_submitted(client, found: list[dict]) -> int:
    """Hand-ins that the school no longer lists as waiting are done.

    A school that cannot say what you handed in (web login) lists only the work still
    waiting for you. A saved assignment or quiz inside the period that list covers, but
    missing from it, has been handed in (or removed by the teacher).
    """
    window = getattr(client, "event_window", None)
    if not window:
        return 0
    present = {item["source"] for item in found}
    data = storage.load()
    marked = 0
    for deadline in data["deadlines"]:
        source = deadline.get("source") or ""
        if (
            source.startswith("moodle:")
            and deadline.get("kind") in ("assignment", "quiz")
            and not deadline["done"]
            and source not in present
            and window[0] <= datetime.fromisoformat(deadline["due"]).timestamp() <= window[1]
        ):
            deadline["done"] = True
            marked += 1
    if marked:
        storage.save(data)
    return marked


def sync_files(client: moodle.Client, files: list[dict], folder: Path, progress=None) -> dict:
    """`progress(text, done, total)` is called before each file."""
    """Download new or changed lecture files and remember where they are."""
    data = storage.load()
    known = {f["url"]: f for f in data.get("lecture_files", [])}
    skipped = set(data["settings"].get("not_lectures", []))  # links and pages: asked once only
    downloaded = failed = 0
    errors = []
    for number, file in enumerate(files, 1):
        if progress:
            progress("Lecture files", number, len(files))
        modified = file["modified"].isoformat() if file["modified"] else ""
        old = known.get(file["url"])
        if file["url"] in skipped:
            continue
        if old and old.get("modified") == modified and Path(old["path"]).exists():
            continue
        try:
            path = client.download(file, folder)
        except moodle.NotLecture:
            skipped.add(file["url"])
            continue
        except moodle.MoodleError as error:
            failed += 1
            errors.append(str(error))
            continue
        known[file["url"]] = {
            "course": file["course"],
            "section": file["section"],
            "name": file["name"],
            "url": file["url"],
            "path": str(path),
            "modified": modified,
        }
        downloaded += 1
    data = storage.load()  # read again: the deadlines part may have changed meanwhile
    data["lecture_files"] = list(known.values())
    data["settings"]["not_lectures"] = sorted(skipped)
    storage.save(data)
    return {"downloaded": downloaded, "failed": failed, "errors": errors[:5]}


# ---------- Which courses (semesters) to follow ----------


def saved_course_choice() -> list[int] | None:
    """Course IDs you chose to follow, or None when you have not chosen yet."""
    return storage.load()["settings"].get("school_courses")


def save_course_choice(course_ids: list[int], known_ids: list[int]) -> None:
    data = storage.load()
    data["settings"]["school_courses"] = sorted(set(course_ids))
    data["settings"]["school_courses_known"] = sorted(set(known_ids))
    storage.save(data)


def default_choice(courses: list[dict]) -> list[int]:
    """What to follow before you choose: the courses running now, else the newest semester."""
    current = [c["id"] for c in courses if c["current"]]
    if current:
        return current
    groups = semesters(courses)
    return [c["id"] for c in groups[0][1]] if groups else []


def semesters(courses: list[dict]) -> list[tuple[str, list[dict]]]:
    """Courses grouped by semester, newest semester first."""
    groups: dict[str, list[dict]] = {}
    for course in courses:
        groups.setdefault(course["semester"], []).append(course)

    def newest(item):
        keys = [c.get("semester_key") or moodle.semester_key(c) for c in item[1]]
        starts = [c["start"] for c in item[1] if c["start"]]
        return (max(keys), max(starts) if starts else datetime.min, item[0])

    return sorted(groups.items(), key=newest, reverse=True)


def followed(courses: list[dict]) -> list[dict]:
    """The courses to sync. A course that is new since you chose is followed if it runs now."""
    settings = storage.load()["settings"]
    chosen = settings.get("school_courses")
    if chosen is None:
        ids = set(default_choice(courses))
    else:
        known = set(settings.get("school_courses_known", []))
        ids = set(chosen) | {c["id"] for c in courses if c["id"] not in known and c["current"]}
    return [c for c in courses if c["id"] in ids]


def remove_unfollowed(course_names: set[str]) -> int:
    """Drop school deadlines of courses you no longer follow. Your own deadlines stay."""
    data = storage.load()
    keep = [d for d in data["deadlines"] if not d.get("source") or d["subject"] in course_names]
    removed = len(data["deadlines"]) - len(keep)
    if removed:
        data["deadlines"] = keep
        storage.save(data)
    return removed


# ---------- Announcements ----------


def sync_announcements(found: list[dict]) -> int:
    """Keep the newest announcements. Returns how many are new since the last sync."""
    data = storage.load()
    old = {a["source"]: a for a in data.get("announcements", [])}
    new_count = 0
    merged = []
    for item in found:
        before = old.get(item["source"], {})
        record = {
            **{k: v for k, v in item.items() if k != "time"},
            "time": item["time"].isoformat(timespec="seconds") if item["time"] else "",
            "read": before.get("read", False),
        }
        if "images" not in item and "images" in before:  # not read again: keep what was found
            record["images"] = before["images"]
            record["image_files"] = before.get("image_files", [])
        if item["source"] not in old:
            new_count += 1
        merged.append(record)
    data["announcements"] = merged[:200]
    storage.save(data)
    return new_count


MAX_IMAGES_PER_ANNOUNCEMENT = 6
IMAGE_KINDS = ((b"\x89PNG", ".png"), (b"\xff\xd8", ".jpg"), (b"GIF8", ".gif"), (b"BM", ".bmp"))


def images_folder() -> Path:
    """Where announcement pictures are saved (next to the data file)."""
    return storage.data_path().parent / "announcement_images"


def image_extension(data: bytes) -> str:
    for start, extension in IMAGE_KINDS:
        if data.startswith(start):
            return extension
    return ".webp" if data[8:12] == b"WEBP" else ".img"


def download_images(client, limit: int = 40) -> dict:
    """Save the pictures of the newest announcements. Returns {'saved': n, 'failed': n}.

    A picture that cannot be saved stays as a link, so nothing is lost.
    """
    data = storage.load()
    saved = failed = 0
    folder = images_folder()
    for item in data.get("announcements", [])[:limit]:
        have = {f["url"]: f for f in item.get("image_files", []) if Path(f["path"]).exists()}
        files = []
        for url in item.get("images", [])[:MAX_IMAGES_PER_ANNOUNCEMENT]:
            if url in have:
                files.append(have[url])
                continue
            try:
                content = client.fetch_image(url)
            except moodle.LoginExpired:
                raise
            except moodle.MoodleError:
                failed += 1
                continue
            name = hashlib.sha1(url.encode()).hexdigest()[:16] + image_extension(content)
            try:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(content)
            except OSError:
                failed += 1
                continue
            files.append({"url": url, "path": str(folder / name)})
            saved += 1
        item["image_files"] = files
    storage.save(data)
    return {"saved": saved, "failed": failed}


def set_announcement_problem(text: str) -> None:
    """Remember why announcements could not be read, to show it in the empty tab."""
    data = storage.load()
    data["settings"]["announcements_problem"] = text
    storage.save(data)


def announcement_problem() -> str:
    return storage.load()["settings"].get("announcements_problem", "")


def last_problems() -> list[str]:
    """What the last sync could not read, in words."""
    return storage.load()["settings"].get("school_problems", [])


def list_announcements() -> list[dict]:
    return storage.load().get("announcements", [])


def mark_read(sources: list[str] | None = None) -> None:
    """Mark these announcements (or all, with None) as read."""
    data = storage.load()
    for item in data.get("announcements", []):
        if sources is None or item["source"] in sources:
            item["read"] = True
    storage.save(data)


def unread_count() -> int:
    return sum(1 for a in list_announcements() if not a.get("read"))


# ---------- One full sync ----------


def run(client: moodle.Client, with_files: bool = True, progress=None) -> dict:
    """One full sync. Safe to run in a background thread (it does not touch the window).

    `progress(text, done, total)` reports what is happening, for a status line.
    """
    if progress:
        progress("Reading courses", 0, 0)
    info = client.site_info()
    courses = followed(client.courses(info["userid"]))
    problems = []
    if progress:
        progress("Reading deadlines", 0, 0)
    found = drop_hidden(moodle.all_deadlines(client, courses, problems))
    check_finished(client, found, progress)
    removed = remove_unfollowed({c["name"] for c in courses})
    result = {"deadlines": sync_deadlines(found), "courses": len(courses), "problems": problems}
    result["deadlines"]["removed"] = removed
    result["deadlines"]["completed"] += mark_submitted(client, found)

    if progress:
        progress("Reading announcements", 0, 0)
    try:
        # posts saved before pictures were supported are read once more to find their pictures
        known = {
            a["source"]: a.get("text", "")
            for a in list_announcements()
            if a.get("text") and "images" in a
        }
        result["announcements"] = sync_announcements(client.announcements(courses, known=known))
        set_announcement_problem("")
        if progress:
            progress("Saving pictures", 0, 0)
        result["images"] = download_images(client)
    except moodle.LoginExpired:
        raise
    except moodle.MoodleError as error:
        result["announcements"] = 0
        problems.append(f"announcements: {error}")
        set_announcement_problem(str(error))

    if with_files:
        files = []
        for course in courses:
            try:
                files += client.files(course)
            except moodle.LoginExpired:
                raise
            except moodle.MoodleError as error:
                problems.append(f"files in {course['name']}: {error}")
        result["files"] = sync_files(client, files, lectures_folder(), progress)

    data = storage.load()
    data["settings"]["last_sync"] = datetime.now().isoformat(timespec="seconds")
    storage.save(data)
    data = storage.load()
    data["settings"]["school_problems"] = list(problems) + list(
        (result.get("files") or {}).get("errors", [])
    )
    storage.save(data)
    return result


def run_feeds(fetch=None, feeds=None) -> dict:
    """Read the saved calendar links and add their events as deadlines.

    Works without a school login. A broken link is reported, the others still run.
    """
    fetch = fetch or ical.fetch
    feeds = ical.load_feeds() if feeds is None else feeds
    found, problems = [], []
    for link in feeds:
        try:
            found += ical.deadlines_from(fetch(link))
        except ical.FeedError as error:
            problems.append(f"calendar {ical.describe(link)}: {error}")
    result = {"deadlines": sync_deadlines(drop_hidden(found)), "problems": problems, "feeds": len(feeds)}
    data = storage.load()
    data["settings"]["last_sync"] = datetime.now().isoformat(timespec="seconds")
    storage.save(data)
    return result


def last_sync() -> datetime | None:
    value = storage.load()["settings"].get("last_sync")
    return datetime.fromisoformat(value) if value else None


def is_due(interval_minutes: int = DEFAULT_INTERVAL_MINUTES, now: datetime | None = None) -> bool:
    """True when the last sync is older than the interval (or there was none)."""
    last = last_sync()
    if last is None:
        return True
    return ((now or datetime.now()) - last).total_seconds() >= interval_minutes * 60


# ---------- Browser login (used by the window and the command line) ----------


def start_browser_login(site: str) -> str:
    """Prepare a browser login and return the address to open in the browser."""
    moodle.register_url_handler()
    passport = moodle.new_passport()
    data = storage.load()
    data["settings"]["school_pending"] = {"site": site, "passport": passport}
    storage.save(data)
    return moodle.browser_login_url(site, passport)


def finish_browser_login(address: str) -> str:
    """Called with the moodlemobile://token=... address. Saves the token; returns the site."""
    pending = storage.load()["settings"].get("school_pending")
    if not pending:
        raise moodle.MoodleError("No login was started from study-kit.")
    token, private = moodle.tokens_from_callback(address, pending["site"], pending["passport"])
    moodle.save_login(pending["site"], "", token, private)
    data = storage.load()
    data["settings"].pop("school_pending", None)
    storage.save(data)
    return pending["site"]


# ---------- Lecture folders ----------


def course_folder(subject: str) -> Path:
    """The folder with this subject's lecture files, or the main lectures folder."""
    root = lectures_folder()
    if subject.strip():
        folder = root / moodle.safe_name(subject)
        if folder.is_dir():
            return folder
        for record in storage.load().get("lecture_files", []):  # same course, other spelling
            if record["course"].strip().lower() == subject.strip().lower():
                return Path(record["path"]).parent
    return root


def open_folder(folder: Path) -> None:
    """Show a folder in Explorer (Windows) or Finder (macOS)."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(folder)  # noqa: S606 - opens our own folder
    elif sys.platform == "darwin":
        subprocess.run(["open", str(folder)], check=False)  # noqa: S603, S607
    else:
        subprocess.run(["xdg-open", str(folder)], check=False)  # noqa: S603, S607
