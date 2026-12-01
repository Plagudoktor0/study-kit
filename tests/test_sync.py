from datetime import datetime

import pytest

from studykit import deadlines, moodle, storage, sync


@pytest.fixture(autouse=True)
def data_file(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))


def found(source="moodle:x:assign:1", title="Lab 3", due=datetime(2026, 12, 1, 23, 59, 30)):
    return {"source": source, "title": title, "subject": "Networks", "due": due, "url": "u"}


def test_new_deadline_keeps_seconds():
    assert sync.sync_deadlines([found()]) == {
        "added": 1,
        "updated": 0,
        "completed": 0,
        "unchanged": 0,
    }
    item = deadlines.list_deadlines()[0]
    assert item["due"] == "2026-12-01T23:59:30"
    assert item["source"] == "moodle:x:assign:1"
    assert "Networks" in storage.load()["subjects"]


def test_same_deadline_twice_is_added_once():
    sync.sync_deadlines([found()])
    assert sync.sync_deadlines([found()])["unchanged"] == 1
    assert len(deadlines.list_deadlines()) == 1


def test_teacher_moves_the_due_time():
    sync.sync_deadlines([found()])
    later = datetime(2026, 12, 3, 9, 0, 0)
    assert sync.sync_deadlines([found(due=later, title="Lab 3 (new)")])["updated"] == 1
    item = deadlines.list_deadlines()[0]
    assert item["due"] == "2026-12-03T09:00:00"
    assert item["title"] == "Lab 3 (new)"


def test_sync_keeps_done_and_own_deadlines():
    own = deadlines.add_deadline("My essay", "", datetime(2026, 12, 2, 10, 0))
    sync.sync_deadlines([found()])
    school_id = [d for d in deadlines.list_deadlines() if d.get("source")][0]["id"]
    deadlines.mark_done(school_id)
    sync.sync_deadlines([found(due=datetime(2026, 12, 5))])
    items = {d["id"]: d for d in deadlines.list_deadlines(include_done=True)}
    assert items[school_id]["done"] is True
    assert items[own["id"]]["title"] == "My essay"


class FakeClient:
    def __init__(self):
        self.downloads = []

    def download(self, file, folder):
        self.downloads.append(file["name"])
        if file["name"] == "broken.pdf":
            raise moodle.MoodleError("Could not download broken.pdf.")
        path = folder / file["name"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF")
        return path


def lecture(name, modified=datetime(2026, 11, 1)):
    return {
        "course": "OS",
        "section": "Week 1",
        "name": name,
        "url": f"https://x/{name}",
        "size": 4,
        "modified": modified,
    }


def test_files_download_once_and_again_when_changed(tmp_path):
    client = FakeClient()
    files = [lecture("a.pdf"), lecture("broken.pdf")]
    first = sync.sync_files(client, files, tmp_path)
    assert first["downloaded"] == 1 and first["failed"] == 1
    sync.sync_files(client, [lecture("a.pdf")], tmp_path)
    assert client.downloads.count("a.pdf") == 1  # unchanged: skipped
    sync.sync_files(client, [lecture("a.pdf", datetime(2026, 11, 9))], tmp_path)
    assert client.downloads.count("a.pdf") == 2  # the teacher replaced it
    saved = storage.load()["lecture_files"]
    assert [f["name"] for f in saved] == ["a.pdf"]


def test_is_due():
    assert sync.is_due(now=datetime(2026, 12, 1, 12, 0))
    data = storage.load()
    data["settings"]["last_sync"] = "2026-12-01T12:00:00"
    storage.save(data)
    assert not sync.is_due(30, now=datetime(2026, 12, 1, 12, 29))
    assert sync.is_due(30, now=datetime(2026, 12, 1, 12, 30))


def test_lectures_folder_setting(tmp_path):
    data = storage.load()
    data["settings"]["lectures_folder"] = str(tmp_path / "mine")
    storage.save(data)
    assert sync.lectures_folder() == tmp_path / "mine"


def test_handed_in_on_school_site_becomes_done():
    sync.sync_deadlines([found()])
    item = found()
    item["finished"] = True
    assert sync.sync_deadlines([item])["completed"] == 1
    assert deadlines.list_deadlines() == []
    assert deadlines.list_finished()[0]["title"] == "Lab 3"


def test_new_deadline_already_handed_in_arrives_done():
    item = found()
    item["finished"] = True
    sync.sync_deadlines([item])
    assert deadlines.list_finished()[0]["done"] is True


def test_not_handed_in_never_undoes_your_tick():
    sync.sync_deadlines([found()])
    deadlines.mark_done(deadlines.list_deadlines()[0]["id"])
    item = found()
    item["finished"] = False
    sync.sync_deadlines([item])
    assert deadlines.list_finished()[0]["done"] is True


class StatusClient:
    def __init__(self, answers):
        self.answers = answers
        self.asked = []

    def is_finished(self, item):
        self.asked.append(item["source"])
        return self.answers.get(item["source"])


def test_check_finished_skips_deadlines_already_done():
    sync.sync_deadlines([found("a"), found("b")])
    deadlines.mark_done([d for d in deadlines.list_deadlines() if d["source"] == "a"][0]["id"])
    client = StatusClient({"b": True})
    items = [found("a"), found("b")]
    sync.check_finished(client, items)
    assert client.asked == ["b"]
    assert items[1]["finished"] is True


def test_course_folder(tmp_path):
    data = storage.load()
    data["settings"]["lectures_folder"] = str(tmp_path)
    storage.save(data)
    (tmp_path / "Networks").mkdir()
    assert sync.course_folder("Networks") == tmp_path / "Networks"
    assert sync.course_folder("Unknown") == tmp_path
    assert sync.course_folder("") == tmp_path


def test_course_folder_found_by_downloaded_file(tmp_path):
    data = storage.load()
    data["settings"]["lectures_folder"] = str(tmp_path)
    data["lecture_files"] = [{"course": "OS: Fall", "path": str(tmp_path / "OS_ Fall" / "a.pdf")}]
    storage.save(data)
    assert sync.course_folder("os: fall") == tmp_path / "OS_ Fall"


def test_full_run_marks_handed_in_work_done():
    from test_moodle import ANSWERS, SITE, FakeEcampus

    answers = dict(ANSWERS)
    answers["mod_assign_get_submission_status"] = {
        "lastattempt": {"submission": {"status": "submitted"}, "submissionsenabled": True}
    }
    answers["mod_quiz_get_user_attempts"] = {"attempts": []}
    steps = []
    client = moodle.Client("tok", SITE, post=FakeEcampus(answers))
    result = sync.run(client, with_files=False, progress=lambda *args: steps.append(args[0]))
    assert result["deadlines"]["added"] == 2
    assert [d["title"] for d in deadlines.list_finished()] == ["Lab 3"]
    assert [d["title"] for d in deadlines.list_deadlines()] == ["Quiz 1"]
    assert "Checking what you handed in" in steps
    assert sync.last_sync() is not None


# ---------- Semesters ----------


def course(cid, semester, current, start):
    return {
        "id": cid,
        "name": f"C{cid}",
        "semester": semester,
        "current": current,
        "start": start,
        "end": None,
        "category": semester,
    }


COURSES = [
    course(1, "2025-1", False, datetime(2025, 3, 1)),
    course(2, "2026-2", True, datetime(2026, 9, 1)),
    course(3, "2026-2", True, datetime(2026, 9, 1)),
]


def test_default_is_this_semester():
    assert [c["id"] for c in sync.followed(COURSES)] == [2, 3]


def test_default_without_current_is_newest_semester():
    courses = [dict(c, current=None) for c in COURSES]
    assert sync.default_choice(courses) == [2, 3]


def test_semesters_newest_first():
    assert [name for name, _ in sync.semesters(COURSES)] == ["2026-2", "2025-1"]


def test_your_choice_is_kept_and_new_running_courses_join():
    sync.save_course_choice([1, 2], [1, 2, 3])
    assert [c["id"] for c in sync.followed(COURSES)] == [1, 2]
    new = course(4, "2027-1", True, datetime(2027, 3, 1))
    assert [c["id"] for c in sync.followed(COURSES + [new])] == [1, 2, 4]


# ---------- Announcements ----------


def news(source, title="Midterm room"):
    return {
        "source": source,
        "course": "Networks",
        "title": title,
        "author": "Lee",
        "time": datetime(2026, 11, 2, 9, 0),
        "text": "Room 301",
        "url": "u",
    }


def test_announcements_new_and_read():
    assert sync.sync_announcements([news("a"), news("b")]) == 2
    assert sync.unread_count() == 2
    sync.mark_read(["a"])
    assert sync.sync_announcements([news("a"), news("b"), news("c")]) == 1
    assert sync.unread_count() == 2  # b and c
    assert sync.list_announcements()[0]["time"] == "2026-11-02T09:00:00"
    sync.mark_read()
    assert sync.unread_count() == 0


def test_kind_is_saved_with_the_deadline():
    item = found()
    item["kind"] = "Video"
    sync.sync_deadlines([item])
    assert deadlines.list_deadlines()[0]["kind"] == "Video"


def test_unfollowed_course_deadlines_are_removed_but_yours_stay():
    deadlines.add_deadline("My essay", "Old course", datetime(2026, 12, 2, 10, 0))
    old = found("x")
    old["subject"] = "Old course"
    sync.sync_deadlines([old, found("y")])
    assert sync.remove_unfollowed({"Networks"}) == 1
    titles = sorted(d["title"] for d in deadlines.list_deadlines())
    assert titles == ["Lab 3", "My essay"]
