"""Connect to a Moodle site that has switched off app logins, using its normal web login.

It works for any standard Moodle: it logs in with the school's own login form (the password
is sent only to the school and is never saved; only the web session cookie is kept, in the
system keychain), then reads the same pages you see in a browser. Nothing is tied to one
school. When the web session runs out, the school panel asks for the password again.

Used through `moodle.make_client`, so the rest of study-kit does not know the difference.
"""

import json
import re
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

from studykit import moodle
from studykit.moodle import (
    FILE_TYPES,
    LoginExpired,
    MoodleError,
    NotLecture,
    WebSession,
    div_inner,
    from_timestamp,
    message_images,
    plain_text,
    safe_name,
)

MAX_FILE_BYTES = 150_000_000
# Moodle event types that are not a date to hand something in: the day an activity opens
# (for example when a video is added), the date a teacher is expected to finish grading, and
# the "expected completion" date of a lecture video or page.
NOT_DEADLINES = {"open", "gradingdue", "expectcompletionon"}
NEWS_NAME = re.compile(
    r"announce|news|notice|объявл|новост|хабарландыр|жаңалық|хабар|공지|jarnama", re.IGNORECASE
)
FILE_KINDS = {  # content type -> extension, when the address has no file name
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/msword": ".doc",
}


def login_form(page: str) -> dict:
    """The hidden fields of Moodle's login form (logintoken...)."""
    fields = {}
    for tag in re.findall(r"<input[^>]+>", page, re.IGNORECASE):
        name = moodle._attribute(tag, "name")
        if name and moodle._attribute(tag, "type").lower() == "hidden":
            fields[name] = moodle._attribute(tag, "value")
    return fields


def page_info(page: str) -> dict:
    """sesskey and user id that every logged-in Moodle page carries in its settings."""
    sesskey = re.search(r'"sesskey"\s*:\s*"([^"]+)"', page)
    userid = re.search(r'"user[iI]d"\s*:\s*"?(\d+)', page) or re.search(r'data-userid="(\d+)"', page)
    name = re.search(r'<span class="usertext[^"]*"[^>]*>(.*?)</span>', page, re.S)
    return {
        "sesskey": sesskey.group(1) if sesskey else "",
        "userid": int(userid.group(1)) if userid else 0,
        "name": moodle.strip_tags(name.group(1)) if name else "",
    }


def log_in(site: str, username: str, password: str, session: WebSession | None = None) -> WebSession:
    """Log in with the school's own form. Returns the web session (cookies); saves nothing secret."""
    session = session or WebSession(site)
    final, raw, _, _ = session.request(f"{site}/login/index.php")
    page = raw.decode("utf-8", errors="replace")
    if 'name="username"' not in page or 'name="password"' not in page:
        raise MoodleError(
            "This school has no ID and password login (it may use Microsoft or Google). "
            "Use a calendar link instead: File > Calendar links."
        )
    fields = login_form(page)
    fields.update({"username": username, "password": password})
    body = urllib.parse.urlencode(fields).encode()
    final, raw, _, _ = session.request(
        f"{site}/login/index.php", data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    after = raw.decode("utf-8", errors="replace")
    if "/login/" in final or 'name="password"' in after:
        error = re.search(r'id="loginerrormessage"[^>]*>(.*?)</', after, re.S) or re.search(
            r'class="[^"]*alert-danger[^"]*"[^>]*>(.*?)</div>', after, re.S
        )
        message = moodle.strip_tags(error.group(1)) if error else ""
        raise MoodleError(message or "The school did not accept this ID and password.")
    session.save()
    return session


def submission_state(page: str) -> bool | None:
    """True when the assignment page says it was submitted, False when it says it was not."""
    if re.search(r'class="[^"]*\bsubmissionstatussubmitted\b', page):
        return True
    if re.search(r'class="[^"]*\bsubmissionstatus(?:new|draft|reopened)\b', page):
        return False
    return None


def file_name(final: str, disposition: str, content_type: str) -> str:
    found = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", disposition, re.IGNORECASE)
    if found:
        name = urllib.parse.unquote(found.group(1).strip().strip('"'))
    else:
        found = re.search(r'filename="?([^";]+)"?', disposition, re.IGNORECASE)
        name = found.group(1).strip() if found else ""
    if not name:
        name = urllib.parse.unquote(urllib.parse.urlsplit(final).path.rsplit("/", 1)[-1])
    if not name.lower().endswith(FILE_TYPES) and content_type in FILE_KINDS:
        name = Path(name).stem + FILE_KINDS[content_type] if name else "file" + FILE_KINDS[content_type]
    return name


class WebClient(moodle.Client):
    """Same questions as `moodle.Client`, answered from web pages."""

    def __init__(self, base_url: str, web: WebSession | None = None):
        super().__init__("", base_url)
        self.web = web or WebSession.restore(base_url)
        self.sesskey = ""
        self._events = None
        self.event_window = None  # (from, to) time stamps the school's list covered, when all of it was read
        self._course_pages = {}

    # ----- pages -----

    def page(self, url: str) -> str:
        final, raw, _, _ = self.web.request(url)
        page = raw.decode("utf-8", errors="replace")
        if "/login/" in final or 'name="password"' in page:
            raise LoginExpired("Your school login expired. Please log in again.")
        return page

    def ajax(self, method: str, **args):
        if not self.sesskey:
            self.site_info()
        url = f"{self.base_url}/lib/ajax/service.php?sesskey={self.sesskey}&info={method}"
        body = json.dumps([{"index": 0, "methodname": method, "args": args}]).encode()
        final, raw, _, _ = self.web.request(
            url, data=body, headers={"Content-Type": "application/json"}
        )
        try:
            answer = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            if "/login/" in final:
                raise LoginExpired("Your school login expired. Please log in again.") from None
            raise MoodleError(f"{method}: the school sent an answer that could not be read.") from None
        if isinstance(answer, list) and answer and answer[0].get("error"):
            message = answer[0].get("exception", {}).get("message", "") or method
            if "sesskey" in message.lower() or "login" in message.lower():
                raise LoginExpired("Your school login expired. Please log in again.")
            raise MoodleError(f"{method}: {message}")
        return answer[0].get("data") if isinstance(answer, list) and answer else None

    def site_info(self) -> dict:
        info = page_info(self.page(f"{self.base_url}/my/"))
        self.sesskey, self.userid = info["sesskey"], info["userid"]
        return {
            "userid": info["userid"],
            "name": info["name"],
            "site": urllib.parse.urlsplit(self.base_url).netloc,
            "functions": set(),
        }

    # ----- courses -----

    def courses(self, userid: int) -> list[dict]:
        found = {}
        try:
            for classification in ("all", "inprogress"):
                answer = self.ajax(
                    "core_course_get_enrolled_courses_by_timeline_classification",
                    offset=0,
                    limit=0,
                    classification=classification,
                    sort="fullname",
                    customfieldname="",
                    customfieldvalue="",
                )
                for c in (answer or {}).get("courses", []):
                    course = found.setdefault(
                        c["id"],
                        {
                            "id": c["id"],
                            "name": c.get("fullname") or c.get("shortname", ""),
                            "start": from_timestamp(c.get("startdate")),
                            "end": from_timestamp(c.get("enddate")),
                            "category": (c.get("coursecategory") or "").strip(),
                            "current": False,
                        },
                    )
                    if classification == "inprogress":
                        course["current"] = True
        except LoginExpired:
            raise
        except (MoodleError, KeyError, TypeError):
            found = self.courses_from_pages()
        courses = list(found.values())
        for course in courses:
            course["semester"] = moodle.semester_label(course)
            course["semester_key"] = moodle.semester_key(course)
        return courses

    def courses_from_pages(self) -> dict:
        """Older sites: the course links on the 'my courses' page."""
        found = {}
        for path in ("/my/courses.php", "/my/"):
            page = self.page(self.base_url + path)
            for number, inner in re.findall(
                r'href="[^"]*/course/view\.php\?id=(\d+)[^"]*"[^>]*>(.*?)</a>', page, re.S
            ):
                name = moodle.strip_tags(inner)
                if name and int(number) not in found:
                    found[int(number)] = {
                        "id": int(number),
                        "name": name,
                        "start": None,
                        "end": None,
                        "category": "",
                        "current": None,
                    }
            if found:
                break
        return found

    # ----- deadlines -----

    def action_events(self, courses: list[dict]) -> list[dict]:
        if self._events is None:
            now = int(time.time())
            events, after = [], 0
            for _ in range(8):
                args = {
                    "limitnum": 50,
                    "timesortfrom": now - 14 * 86400,
                    "timesortto": now + 240 * 86400,
                    "limittononsuspendedevents": True,
                }
                if after:
                    args["aftereventid"] = after
                answer = self.ajax("core_calendar_get_action_events_by_timesort", **args) or {}
                batch = answer.get("events", [])
                events += batch
                if len(batch) < 50 or not answer.get("lastid"):
                    break
                after = answer["lastid"]
            self._events = events
            if len(events) < 8 * 50:  # the whole list was read, so a missing item is really gone
                self.event_window = (now - 14 * 86400, now + 240 * 86400)
        names = {c["id"]: c["name"] for c in courses}
        result = []
        for event in self._events:
            course = event.get("course") or {}
            if course.get("id") not in names:
                continue
            due = from_timestamp(event.get("timesort"))
            if due is None:
                continue
            if (event.get("eventtype") or "") in NOT_DEADLINES:
                continue  # when something opens, or is expected to be done: not a hand-in date
            module = event.get("modulename") or "event"
            result.append(
                {
                    "source": self.source(module, event.get("instance") or event.get("id")),
                    "kind": "assignment" if module == "assign" else module,
                    "instance": event.get("instance"),
                    "title": (event.get("activityname") or event.get("name") or "").strip(),
                    "course_id": course["id"],
                    "subject": names[course["id"]],
                    "due": due,
                    "url": event.get("url", ""),
                }
            )
        return result

    def assignments(self, courses):
        return [e for e in self.action_events(courses) if e["kind"] == "assignment"]

    def quizzes(self, courses):
        return [e for e in self.action_events(courses) if e["kind"] == "quiz"]

    def activities(self, courses, now=None):
        return [e for e in self.action_events(courses) if e["kind"] not in ("assignment", "quiz")]

    def page_deadlines(self, courses, known=None):
        return []

    def is_finished(self, item):
        """Read the assignment's own page: Moodle marks the submission status with a CSS class
        (the same on every site and language). When the page does not say, sync falls back on
        the school's list, which stops showing work that was handed in."""
        if item.get("kind") != "assignment" or not item.get("url"):
            return None
        try:
            return submission_state(self.page(item["url"]))
        except LoginExpired:
            raise
        except MoodleError:
            return None

    def notice_boards(self, course):
        return []

    # ----- course pages -----

    def course_page(self, course_id) -> str:
        if course_id not in self._course_pages:
            self._course_pages[course_id] = self.page(f"{self.base_url}/course/view.php?id={course_id}")
        return self._course_pages[course_id]

    @staticmethod
    def sections_of(page: str) -> list[tuple[int, str]]:
        marks = []
        for found in re.finditer(
            r'<li[^>]+id="section-\d+"[^>]*?(?:data-sectionname|aria-label)="([^"]*)"', page
        ):
            marks.append((found.start(), moodle.html.unescape(found.group(1)).strip()))
        if not marks:
            for found in re.finditer(r'class="[^"]*sectionname[^"]*"[^>]*>(.*?)</', page, re.S):
                marks.append((found.start(), moodle.strip_tags(found.group(1))))
        return marks

    def modules_of(self, course_id, kinds: str) -> list[dict]:
        """Items of the course page of these kinds ('resource|folder'), with their section."""
        page = self.course_page(course_id)
        sections = self.sections_of(page)
        result, seen = [], set()
        pattern = rf'<a[^>]+href="([^"]*/mod/({kinds})/view\.php\?id=(\d+)[^"]*)"[^>]*>(.*?)</a>'
        for found in re.finditer(pattern, page, re.S):
            url, kind, cmid, inner = found.groups()
            inner = re.sub(r'<span class="accesshide[^"]*"[^>]*>.*?</span>', "", inner, flags=re.S)
            name = moodle.strip_tags(inner)
            if not name or cmid in seen:
                continue
            seen.add(cmid)
            section = ""
            for position, label in sections:
                if position < found.start():
                    section = label
            result.append(
                {
                    "kind": kind,
                    "id": cmid,
                    "name": name,
                    "section": section,
                    "url": moodle.html.unescape(url),
                }
            )
        return result

    def files(self, course: dict) -> list[dict]:
        result = []
        for module in self.modules_of(course["id"], "resource|folder"):
            if module["kind"] == "resource":
                result.append(
                    {
                        "course": course["name"],
                        "section": module["section"],
                        "name": module["name"],
                        "url": module["url"],
                        "size": 0,
                        "modified": None,
                    }
                )
                continue
            try:  # a folder: every lecture file inside it
                listing = self.page(module["url"])
            except LoginExpired:
                raise
            except MoodleError:
                continue
            for link, label in re.findall(
                r'href="([^"]*pluginfile\.php[^"]*)"[^>]*>(.*?)</a>', listing, re.S
            ):
                link = moodle.html.unescape(link)
                name = urllib.parse.unquote(urllib.parse.urlsplit(link).path.rsplit("/", 1)[-1])
                if name.lower().endswith(FILE_TYPES):
                    result.append(
                        {
                            "course": course["name"],
                            "section": module["section"] or module["name"],
                            "name": name,
                            "url": link,
                            "size": 0,
                            "modified": None,
                        }
                    )
        return result

    def download(self, file: dict, folder: Path) -> Path:
        final, data, kind, disposition = self.web.request(file["url"], max_bytes=MAX_FILE_BYTES)
        if "/login/" in final:
            raise LoginExpired("Your school login expired. Please log in again.")
        if kind == "text/html":  # a page about the file: the file link is inside it
            page = data.decode("utf-8", errors="replace")
            link = re.search(r'(?:href|data|src)="([^"]*pluginfile\.php[^"]*)"', page)
            if not link:
                raise NotLecture(file["name"])
            final, data, kind, disposition = self.web.request(
                urllib.parse.urljoin(final, moodle.html.unescape(link.group(1))),
                max_bytes=MAX_FILE_BYTES,
            )
        name = file_name(final, disposition, kind)
        if not name.lower().endswith(FILE_TYPES) or kind == "text/html":
            raise NotLecture(file["name"])
        if len(data) > MAX_FILE_BYTES:
            raise MoodleError(f"{name} is too large to download.")
        target = Path(folder) / safe_name(file["course"]) / safe_name(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def fetch_image(self, url: str) -> bytes:
        final, data, kind = self.web.get_bytes(url)
        if "/login/" in final or kind.startswith("text/"):
            raise LoginExpired("Your school login expired. Please log in again.")
        if len(data) > moodle.MAX_IMAGE_BYTES or not moodle.looks_like_image(data):
            raise MoodleError("The school sent something that is not a picture.")
        return data

    # ----- announcements -----

    def announcements(self, courses, per_course: int = 10, known: dict | None = None) -> list[dict]:
        known = known or {}
        result, errors = [], []
        for course in courses:
            try:
                result += self.course_announcements(course, per_course, known)
            except LoginExpired:
                raise
            except MoodleError as error:
                errors.append(str(error))
        if errors and not result and len(errors) == len(courses):
            raise MoodleError(errors[0])
        result.sort(key=lambda a: a["time"] or datetime.min, reverse=True)
        return result

    def course_announcements(self, course, per_course, known) -> list[dict]:
        forums = self.modules_of(course["id"], "forum")
        if not forums:
            return []
        forum = next((f for f in forums if NEWS_NAME.search(f["name"])), forums[0])
        page = self.page(forum["url"])
        posts, seen = [], set()
        for number, inner in re.findall(
            r'href="[^"]*/mod/forum/discuss\.php\?d=(\d+)[^"]*"[^>]*>(.*?)</a>', page, re.S
        ):
            title = moodle.strip_tags(inner)
            if title and number not in seen:
                seen.add(number)
                posts.append((number, title))
        result = []
        for number, title in posts[:per_course]:
            url = f"{self.base_url}/mod/forum/discuss.php?d={number}"
            source = self.source("news", number)
            text, images, when = known.get(source), None, None
            if text is None:
                try:
                    discussion = self.page(url)
                except LoginExpired:
                    raise
                except MoodleError:
                    discussion = ""
                body = (
                    div_inner(discussion, "post-content-container")
                    or div_inner(discussion, "posting")
                    or ""
                )
                text = plain_text(body)
                images = message_images(body, self.base_url)
                stamp = re.search(r'<time[^>]*datetime="([^"]+)"', discussion)
                if stamp:
                    try:
                        when = datetime.fromisoformat(stamp.group(1)).astimezone().replace(tzinfo=None)
                    except ValueError:
                        when = None
            item = {
                "source": source,
                "course": course["name"],
                "title": title,
                "author": "",
                "time": when,
                "text": text,
                "url": url,
            }
            if images is not None:
                item["images"] = images
            result.append(item)
        return result
