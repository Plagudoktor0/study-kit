import json
from datetime import datetime

import pytest
from typer.testing import CliRunner

from studykit import moodle
from studykit.cli import app

DUE = int(datetime(2026, 12, 1, 23, 59, 30).timestamp())


class FakeEcampus:
    """Answers like Moodle does, and remembers every request."""

    def __init__(self, answers=None, token_answer=None):
        self.answers = answers or {}
        self.token_answer = token_answer or {"token": "abc123"}
        self.requests = []

    def __call__(self, url, pairs):
        self.requests.append((url, dict(pairs)))
        if url.endswith("/login/token.php"):
            return json.dumps(self.token_answer).encode()
        answer = self.answers.get(dict(pairs)["wsfunction"], {})
        if callable(answer):
            answer = answer(dict(pairs))
        return json.dumps(answer).encode()


SITE = "https://ecampus.kookmin.ac.kr"

COURSES = [{"id": 5, "name": "Networks"}, {"id": 7, "name": "OS"}]

ANSWERS = {
    "core_webservice_get_site_info": {"userid": 42, "fullname": "Kim", "sitename": "eCampus"},
    "core_enrol_get_users_courses": [
        {"id": 5, "fullname": "Networks"},
        {"id": 7, "fullname": "OS"},
    ],
    "mod_assign_get_assignments": {
        "courses": [
            {
                "id": 5,
                "assignments": [
                    {"id": 1, "cmid": 11, "name": "Lab 3", "duedate": DUE},
                    {"id": 2, "cmid": 12, "name": "No due date", "duedate": 0},
                ],
            }
        ]
    },
    "mod_quiz_get_quizzes_by_courses": {
        "quizzes": [{"id": 9, "course": 7, "coursemodule": 99, "name": "Quiz 1", "timeclose": DUE}]
    },
    "core_course_get_contents": [
        {
            "name": "Week 1",
            "modules": [
                {
                    "contents": [
                        {
                            "type": "file",
                            "filename": "lecture1.pdf",
                            "fileurl": "https://x/webservice/pluginfile.php/1/lecture1.pdf"
                            "?forcedownload=1",
                            "filesize": 1000,
                            "timemodified": DUE,
                        },
                        {"type": "file", "filename": "video.mp4", "fileurl": "u", "filesize": 9},
                        {"type": "url", "filename": "link.pdf", "fileurl": "u"},
                    ]
                },
                {"modname": "forum"},
            ],
        }
    ],
}


def test_flatten_lists_and_dicts():
    pairs = moodle.flatten({"courseids": [5, 7], "options": {"a": True}, "x": 1})
    assert pairs == [
        ("courseids[0]", "5"),
        ("courseids[1]", "7"),
        ("options[a]", "1"),
        ("x", "1"),
    ]


def test_get_token_sends_service_and_returns_token():
    fake = FakeEcampus()
    assert moodle.get_token("me", "pw", SITE, post=fake) == "abc123"
    url, sent = fake.requests[0]
    assert url.endswith("/login/token.php")
    assert sent == {"username": "me", "password": "pw", "service": "moodle_mobile_app"}


@pytest.mark.parametrize(
    "code, text",
    [("invalidlogin", "Wrong ID"), ("servicenotavailable", "does not allow")],
)
def test_get_token_errors(code, text):
    fake = FakeEcampus(token_answer={"error": "x", "errorcode": code})
    with pytest.raises(moodle.MoodleError, match=text):
        moodle.get_token("me", "pw", SITE, post=fake)


def test_bad_json_is_a_clear_error():
    with pytest.raises(moodle.MoodleError, match="could not read"):
        moodle.get_token("me", "pw", SITE, post=lambda url, pairs: b"<html>")


def test_call_sends_token_and_function():
    fake = FakeEcampus(ANSWERS)
    moodle.Client("tok", SITE, post=fake).site_info()
    url, sent = fake.requests[0]
    assert url.endswith("/webservice/rest/server.php")
    assert sent["wstoken"] == "tok"
    assert sent["wsfunction"] == "core_webservice_get_site_info"
    assert sent["moodlewsrestformat"] == "json"


def test_expired_token():
    fake = FakeEcampus(
        {"core_webservice_get_site_info": {"exception": "x", "errorcode": "invalidtoken"}}
    )
    with pytest.raises(moodle.LoginExpired):
        moodle.Client("tok", SITE, post=fake).site_info()


def test_assignments_keep_exact_time_and_skip_no_due_date():
    items = moodle.Client("tok", SITE, post=FakeEcampus(ANSWERS)).assignments(COURSES)
    assert len(items) == 1
    item = items[0]
    assert item["due"] == datetime(2026, 12, 1, 23, 59, 30)
    assert item["subject"] == "Networks"
    assert item["source"] == "moodle:ecampus.kookmin.ac.kr:assign:1"
    assert item["url"].endswith("/mod/assign/view.php?id=11")


def test_quizzes_use_closing_time():
    items = moodle.Client("tok", SITE, post=FakeEcampus(ANSWERS)).quizzes(COURSES)
    assert [(i["title"], i["subject"], i["due"].second) for i in items] == [("Quiz 1", "OS", 30)]


def test_no_courses_means_no_request():
    fake = FakeEcampus(ANSWERS)
    assert moodle.Client("tok", SITE, post=fake).assignments([]) == []
    assert fake.requests == []


def test_files_only_documents():
    files = moodle.Client("tok", SITE, post=FakeEcampus(ANSWERS)).files(COURSES[0])
    assert [(f["name"], f["section"], f["size"]) for f in files] == [
        ("lecture1.pdf", "Week 1", 1000)
    ]


def test_download_url_adds_token_once():
    client = moodle.Client("tok", SITE)
    url = client.download_url("https://x/f.pdf?forcedownload=1&token=old")
    assert url == "https://x/f.pdf?forcedownload=1&token=tok"


def test_safe_name():
    assert moodle.safe_name("a/b:c?.pdf") == "a_b_c_.pdf"
    assert moodle.safe_name(" . ") == "untitled"


def test_check_collects_everything():
    report = moodle.check(moodle.Client("tok", SITE, post=FakeEcampus(ANSWERS)))
    assert report["user"] == "Kim"
    assert len(report["courses"]) == 2
    assert {d["kind"] for d in report["deadlines"]} == {"assignment", "quiz"}
    assert len(report["files"]) == 2  # lecture1.pdf in each of the two courses
    assert report["problems"] == []


def test_check_reports_a_disabled_function():
    answers = dict(ANSWERS)
    answers["mod_quiz_get_quizzes_by_courses"] = {"exception": "x", "errorcode": "nopermission"}
    report = moodle.check(moodle.Client("tok", SITE, post=FakeEcampus(answers)))
    assert len(report["problems"]) == 1
    assert report["problems"][0].startswith("quizzes")


class FakeKeyring:
    def __init__(self):
        self.store = {}

    def set_password(self, service, name, value):
        self.store[(service, name)] = value

    def get_password(self, service, name):
        return self.store.get((service, name))

    def delete_password(self, service, name):
        del self.store[(service, name)]


def test_token_save_load_delete(monkeypatch):
    fake = FakeKeyring()
    monkeypatch.setattr(moodle, "_keyring", lambda: fake)
    assert moodle.load_login() is None
    moodle.save_login("https://x", "me", "tok")
    assert moodle.load_login() == {
        "site": "https://x",
        "username": "me",
        "token": "tok",
        "private": "",
    }
    moodle.delete_login()
    assert moodle.load_login() is None
    moodle.delete_login()  # twice is fine


def test_cli_check_without_login(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    monkeypatch.setattr(moodle, "_keyring", lambda: FakeKeyring())
    result = CliRunner().invoke(app, ["school", "check"])
    assert result.exit_code == 1
    assert "Not logged in" in result.output


def test_cli_login_never_saves_password(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    fake_keyring = FakeKeyring()
    monkeypatch.setattr(moodle, "_keyring", lambda: fake_keyring)
    monkeypatch.setattr(moodle, "http_get", lambda url: public_config(1))
    monkeypatch.setattr(moodle, "http_post", FakeEcampus())
    result = CliRunner().invoke(
        app, ["school", "login", "ecampus.kookmin.ac.kr", "--password"], input="me\nsecret\n"
    )
    assert result.exit_code == 0, result.output
    assert "secret" not in fake_keyring.store.values()
    assert fake_keyring.store[("study-kit-school", "token")] == "abc123"
    assert fake_keyring.store[("study-kit-school", "site")] == "https://ecampus.kookmin.ac.kr"


# ---------- Which school ----------


def public_config(login_type, enabled=1, root="https://ecampus.kookmin.ac.kr"):
    data = {
        "wwwroot": root,
        "httpswwwroot": root,
        "sitename": "eCampus",
        "enablemobilewebservice": enabled,
        "typeoflogin": login_type,
    }
    return json.dumps([{"error": False, "data": data}]).encode()


@pytest.mark.parametrize(
    "typed, expected",
    [
        ("ecampus.kookmin.ac.kr", "https://ecampus.kookmin.ac.kr"),
        ("https://LMS2.apiit.edu.my/my/", "https://lms2.apiit.edu.my"),
        ("https://ecampus.kookmin.ac.kr/login/index.php", "https://ecampus.kookmin.ac.kr"),
        ("https://school.edu/moodle/course/view.php?id=3", "https://school.edu/moodle"),
    ],
)
def test_normalize_site(typed, expected):
    assert moodle.normalize_site(typed) == expected


@pytest.mark.parametrize("login_type, expected", [(1, "password"), (2, "browser"), (3, "browser")])
def test_site_config_login_type(login_type, expected):
    config = moodle.site_config("https://x", get=lambda url: public_config(login_type))
    assert config["login"] == expected
    assert config["site"] == "https://ecampus.kookmin.ac.kr"


def test_site_config_app_logins_off():
    with pytest.raises(moodle.MoodleError, match="switched off"):
        moodle.site_config("https://x", get=lambda url: public_config(1, enabled=0))


def test_site_config_not_moodle():
    with pytest.raises(moodle.MoodleError):
        moodle.site_config("https://x", get=lambda url: b"<html>hello</html>")


# ---------- Browser login ----------


def callback_for(site, passport, token="tok123", private="p"):
    import base64
    import hashlib

    signature = hashlib.md5((site + passport).encode()).hexdigest()
    raw = f"{signature}:::{token}:::{private}".encode()
    return "moodlemobile://token=" + base64.b64encode(raw).decode()


def test_browser_login_url():
    url = moodle.browser_login_url("https://lms2.apiit.edu.my", "12345")
    assert url.startswith("https://lms2.apiit.edu.my/admin/tool/mobile/launch.php?")
    assert "passport=12345" in url and "urlscheme=moodlemobile" in url
    assert "service=moodle_mobile_app" in url


def test_token_from_callback():
    site = "https://lms2.apiit.edu.my"
    assert moodle.token_from_callback(callback_for(site, "777"), site, "777") == "tok123"


def test_token_from_callback_rejects_other_passport():
    site = "https://lms2.apiit.edu.my"
    with pytest.raises(moodle.MoodleError, match="not for this"):
        moodle.token_from_callback(callback_for(site, "777"), site, "888")


def test_token_from_callback_garbage():
    with pytest.raises(moodle.MoodleError):
        moodle.token_from_callback("moodlemobile://nothing", "https://x", "1")


def test_cli_callback_saves_token(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    fake_keyring = FakeKeyring()
    monkeypatch.setattr(moodle, "_keyring", lambda: fake_keyring)
    from studykit import storage

    site = "https://lms2.apiit.edu.my"
    data = storage.load()
    data["settings"]["school_pending"] = {"site": site, "passport": "42"}
    storage.save(data)
    result = CliRunner().invoke(app, ["school", "callback", callback_for(site, "42")])
    assert result.exit_code == 0, result.output
    assert moodle.load_login() == {"site": site, "username": "", "token": "tok123", "private": "p"}
    assert "school_pending" not in storage.load()["settings"]


def test_source_key_includes_the_school():
    assert moodle.Client("t", "https://lms2.apiit.edu.my").source("quiz", 3) == (
        "moodle:lms2.apiit.edu.my:quiz:3"
    )


def test_normalize_site_empty():
    with pytest.raises(moodle.MoodleError, match="Paste"):
        moodle.normalize_site("  ")


# ---------- Handed in or not ----------


def status_answer(status="submitted", team=None, enabled=True, grade=None):
    attempt = {"submission": {"status": status}, "submissionsenabled": enabled}
    if team:
        attempt["teamsubmission"] = {"status": team}
    answer = {"lastattempt": attempt}
    if grade is not None:
        answer["feedback"] = {"grade": {"grade": grade}}
    return answer


@pytest.mark.parametrize(
    "answer, expected",
    [
        (status_answer("submitted"), True),
        (status_answer("new"), False),
        (status_answer("draft"), False),
        (status_answer("new", team="submitted"), True),
        (status_answer("new", enabled=False, grade="85.00000"), True),
        (status_answer("new", enabled=False), False),
    ],
)
def test_assignment_submitted(answer, expected):
    fake = FakeEcampus({"mod_assign_get_submission_status": answer})
    assert moodle.Client("tok", SITE, post=fake).assignment_submitted(1) is expected
    assert fake.requests[0][1]["assignid"] == "1"


def test_quiz_finished():
    done = FakeEcampus({"mod_quiz_get_user_attempts": {"attempts": [{"id": 1}]}})
    assert moodle.Client("tok", SITE, post=done).quiz_finished(9) is True
    assert done.requests[0][1]["status"] == "finished"
    empty = FakeEcampus({"mod_quiz_get_user_attempts": {"attempts": []}})
    assert moodle.Client("tok", SITE, post=empty).quiz_finished(9) is False


def test_is_finished_unknown_when_school_refuses():
    fake = FakeEcampus(
        {"mod_assign_get_submission_status": {"exception": "x", "errorcode": "nopermission"}}
    )
    item = {"kind": "assignment", "instance": 1}
    assert moodle.Client("tok", SITE, post=fake).is_finished(item) is None


def test_is_finished_login_expired_is_raised():
    fake = FakeEcampus(
        {"mod_quiz_get_user_attempts": {"exception": "x", "errorcode": "invalidtoken"}}
    )
    with pytest.raises(moodle.LoginExpired):
        moodle.Client("tok", SITE, post=fake).is_finished({"kind": "quiz", "instance": 1})


def test_assignments_carry_instance_for_status():
    items = moodle.Client("tok", SITE, post=FakeEcampus(ANSWERS)).assignments(COURSES)
    assert items[0]["instance"] == 1


def test_windows_handler_uses_the_window_app(monkeypatch):
    monkeypatch.setattr(moodle.sys, "frozen", True, raising=False)
    monkeypatch.setattr(moodle.sys, "executable", r"C:\apps\study-kit.exe")
    assert moodle.handler_command() == '"C:\\apps\\study-kit.exe" --school-callback "%1"'


# ---------- Courses and semesters ----------

SPRING = int(datetime(2025, 3, 1).timestamp())
FALL = int(datetime(2026, 9, 1).timestamp())


def timeline(pairs):
    if pairs["classification"] == "inprogress":
        return {"courses": [{"id": 7}]}
    return {
        "courses": [
            {"id": 5, "coursecategory": "2025-1학기"},
            {"id": 7, "coursecategory": "2026-2학기"},
        ]
    }


COURSE_ANSWERS = {
    "core_enrol_get_users_courses": [
        {"id": 5, "fullname": "Old course", "startdate": SPRING},
        {"id": 7, "fullname": "Networks", "startdate": FALL},
    ],
    "core_course_get_enrolled_courses_by_timeline_classification": timeline,
}


def test_courses_with_semester_and_current():
    courses = moodle.Client("tok", SITE, post=FakeEcampus(COURSE_ANSWERS)).courses(42)
    by_id = {c["id"]: c for c in courses}
    assert by_id[7]["semester"] == "2026-2학기" and by_id[7]["current"] is True
    assert by_id[5]["semester"] == "2025-1학기" and by_id[5]["current"] is False
    assert by_id[5]["start"] == datetime(2025, 3, 1)


def test_courses_old_moodle_uses_start_date():
    answers = dict(COURSE_ANSWERS)
    answers["core_course_get_enrolled_courses_by_timeline_classification"] = {
        "exception": "x",
        "errorcode": "invalidrecord",
    }
    courses = moodle.Client("tok", SITE, post=FakeEcampus(answers)).courses(42)
    assert [c["semester"] for c in courses] == ["Started Mar 2025", "Started Sep 2026"]
    assert all(c["current"] is None for c in courses)


# ---------- Videos, team selections, events ----------

NOW = datetime(2026, 11, 1, 12, 0)
VIDEO_DUE = int(datetime(2026, 11, 5, 23, 59).timestamp())

CALENDAR = {
    "core_calendar_get_calendar_events": {
        "events": [
            {
                "id": 1,
                "name": "Week 9 lecture",
                "modulename": "vod",
                "instance": 31,
                "courseid": 5,
                "eventtype": "close",
                "timestart": VIDEO_DUE,
            },
            {
                "id": 2,
                "name": "Week 9 lecture",
                "modulename": "vod",
                "instance": 31,
                "courseid": 5,
                "eventtype": "open",
                "timestart": VIDEO_DUE - 86400,
            },
            {
                "id": 3,
                "name": "Lab 3 is due",
                "modulename": "assign",
                "instance": 1,
                "courseid": 5,
                "eventtype": "due",
                "timestart": VIDEO_DUE,
            },
            {
                "id": 4,
                "name": "Pick your team",
                "modulename": "groupselect",
                "instance": 8,
                "courseid": 7,
                "eventtype": "due",
                "timestart": VIDEO_DUE,
            },
            {
                "id": 5,
                "name": "Midterm",
                "modulename": "",
                "instance": 0,
                "courseid": 7,
                "eventtype": "course",
                "timestart": VIDEO_DUE,
            },
            {
                "id": 6,
                "name": "Other course",
                "modulename": "vod",
                "instance": 99,
                "courseid": 123,
                "eventtype": "close",
                "timestart": VIDEO_DUE,
            },
        ]
    },
    "core_completion_get_activities_completion_status": lambda p: {
        "statuses": [{"modname": "vod", "instance": 31, "state": 1}] if p["courseid"] == "5" else []
    },
    "core_webservice_get_site_info": {"userid": 42},
}


def test_activities_from_calendar():
    items = moodle.Client("tok", SITE, post=FakeEcampus(CALENDAR)).activities(COURSES, NOW)
    by_title = {i["title"]: i for i in items}
    assert set(by_title) == {"Week 9 lecture", "Pick your team", "Midterm"}
    video = by_title["Week 9 lecture"]
    assert video["kind"] == "Video" and video["finished"] is True
    assert video["due"] == datetime(2026, 11, 5, 23, 59)
    assert by_title["Pick your team"]["kind"] == "Team selection"
    assert by_title["Pick your team"]["finished"] is None
    assert by_title["Midterm"]["kind"] == "Event"


def test_activities_ask_completion_once_per_course():
    fake = FakeEcampus(CALENDAR)
    moodle.Client("tok", SITE, post=fake).activities(COURSES, NOW)
    asked = [r for u, r in fake.requests if r["wsfunction"].startswith("core_completion")]
    assert sorted(r["courseid"] for r in asked) == ["5", "7"]  # once per course


def test_is_finished_keeps_completion_for_videos():
    client = moodle.Client("tok", SITE, post=FakeEcampus({}))
    assert client.is_finished({"kind": "Video", "finished": True}) is True
    assert client.is_finished({"kind": "Event"}) is None


@pytest.mark.parametrize(
    "module, expected",
    [
        ("vod", "Video"),
        ("xnvideo", "Video"),
        ("groupselect", "Team selection"),
        ("", "Event"),
        ("wiki", "Wiki"),
    ],
)
def test_kind_label(module, expected):
    assert moodle.kind_label(module) == expected


# ---------- Announcements ----------

NEWS = {
    "mod_forum_get_forums_by_courses": [
        {"id": 50, "course": 5, "type": "news", "name": "공지사항"},
        {"id": 51, "course": 5, "type": "general", "name": "Q&A"},
    ],
    "mod_forum_get_forum_discussions": {
        "discussions": [
            {
                "discussion": 900,
                "name": "Midterm room",
                "userfullname": "Prof. Lee",
                "timemodified": VIDEO_DUE,
                "message": "<p>Room 301</p><p>Bring &amp; pen</p>",
            }
        ]
    },
}


def test_announcements_only_news_forums():
    fake = FakeEcampus(NEWS)
    items = moodle.Client("tok", SITE, post=fake).announcements(COURSES)
    assert len(items) == 1
    item = items[0]
    assert item["title"] == "Midterm room" and item["course"] == "Networks"
    assert item["text"] == "Room 301\nBring & pen"
    assert item["url"].endswith("/mod/forum/discuss.php?d=900")
    forums_asked = [r["forumid"] for u, r in fake.requests if "forumid" in r]
    assert forums_asked == ["50"]


def test_announcements_older_moodle():
    answers = dict(NEWS)
    answers["mod_forum_get_forum_discussions"] = {"exception": "x", "errorcode": "invalidfunction"}
    answers["mod_forum_get_forum_discussions_paginated"] = NEWS["mod_forum_get_forum_discussions"]
    items = moodle.Client("tok", SITE, post=FakeEcampus(answers)).announcements(COURSES)
    assert items[0]["title"] == "Midterm room"
