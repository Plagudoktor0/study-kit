import json
import time

import pytest

from studykit import moodle, moodle_web, storage, sync

BASE = "https://lms.example.kz"
PDF = b"%PDF-1.4 fake"

COURSE = """
<ul>
<li id="section-0" class="section" data-sectionname="General"><a href="%(b)s/mod/forum/view.php?id=50">
<span class="instancename">Announcements <span class="accesshide"> Forum</span></span></a></li>
<li id="section-1" class="section" data-sectionname="Week 1">
<a href="%(b)s/mod/resource/view.php?id=61"><span class="instancename">Lecture 1 <span class="accesshide"> File</span></span></a>
<a href="%(b)s/mod/resource/view.php?id=62"><span class="instancename">Course website</span></a>
<a href="%(b)s/mod/folder/view.php?id=63"><span class="instancename">Slides folder</span></a>
</li></ul>
""" % {"b": BASE}

FORUM = """<a href="%(b)s/mod/forum/discuss.php?d=9">Exam moved</a>
<a href="%(b)s/mod/forum/discuss.php?d=8">Welcome</a>""" % {"b": BASE}

DISCUSS = """<time datetime="2026-11-18T10:00:00+06:00">x</time>
<div class="post-content-container"><p>Exam is on <b>Friday</b>.</p>
<img src="%(b)s/pluginfile.php/1/mod_forum/post/9/map.png"></div>""" % {"b": BASE}


class FakeWeb:
    def __init__(self):
        self.calls = []
        self.logged_in = False
        self.hide = set()  # event ids the school stops listing (handed in)
        self.extra = []  # more events

    def request(self, url, data=None, headers=None, max_bytes=0):
        self.calls.append(url)
        ok = lambda body, kind="text/html", final=None, disp="": (final or url, body, kind, disp)  # noqa: E731
        if url.endswith("/login/index.php"):
            if data:
                if b"password=good" in data and b"logintoken=T0K" in data:
                    self.logged_in = True
                    return ok(b'M.cfg={"sesskey":"S","userId":7}', final=BASE + "/my/")
                return ok(b'<input name="username"><input name="password"><div id="loginerrormessage">Invalid login</div>')
            return ok(b'<form><input type="hidden" name="logintoken" value="T0K"><input name="username"><input name="password"></form>')
        if not self.logged_in:
            return ok(b"login", final=BASE + "/login/index.php")
        if url.endswith("/my/"):
            return ok(b'<span class="usertext mr-1">Alibek K</span>M.cfg={"sesskey":"S","userId":7}')
        if "service.php" in url:
            method = json.loads(data)[0]["methodname"]
            now = int(time.time())
            if "timeline" in method:
                cls = json.loads(data)[0]["args"]["classification"]
                courses = [{"id": 1, "fullname": "Networks", "startdate": now - 99, "enddate": now + 99}]
                return ok(json.dumps([{"error": False, "data": {"courses": courses if cls else []}}]).encode())
            events = [
                {"id": 5, "name": "Lab due", "activityname": "Lab 1", "modulename": "assign", "instance": 3,
                 "course": {"id": 1}, "timesort": now + 86400, "url": BASE + "/mod/assign/view.php?id=70"},
                {"id": 6, "name": "Other course", "modulename": "assign", "instance": 4,
                 "course": {"id": 2}, "timesort": now + 86400},
            ]
            events = [e for e in events + self.extra if e["id"] not in self.hide]
            return ok(json.dumps([{"error": False, "data": {"events": events, "lastid": 6}}]).encode())
        if "course/view.php?id=1" in url:
            return ok(COURSE.encode())
        if "forum/view.php?id=50" in url:
            return ok(FORUM.encode())
        if "discuss.php?d=9" in url:
            return ok(DISCUSS.encode())
        if "discuss.php?d=8" in url:
            return ok(b'<div class="posting"><p>Hello</p></div>')
        if "resource/view.php?id=61" in url:
            return ok(b'<a href="%s/pluginfile.php/1/mod_resource/content/1/Lecture%%201.pdf">file</a>' % BASE.encode())
        if "resource/view.php?id=62" in url:
            return ok(b"<p>a link page</p>")
        if "folder/view.php?id=63" in url:
            return ok(b'<a href="%s/pluginfile.php/2/mod_folder/content/0/w2.pptx">w2</a><a href="%s/pluginfile.php/2/x/readme.txt">r</a>' % (BASE.encode(), BASE.encode()))
        if "pluginfile.php" in url:
            return ok(PDF, kind="application/pdf")
        return ok(b"", final=url)

    def get_bytes(self, url):
        final, body, kind, _ = self.request(url)
        return final, body, kind

    def save(self):
        pass


@pytest.fixture(autouse=True)
def data_file(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))


@pytest.fixture
def client():
    web = FakeWeb()
    web.logged_in = True
    return moodle_web.WebClient(BASE, web=web)


def test_login_sends_the_form_token():
    web = FakeWeb()
    session = moodle_web.log_in(BASE, "me", "good", session=web)
    assert session is web and web.logged_in


def test_wrong_password_gives_the_schools_message():
    with pytest.raises(moodle.MoodleError, match="Invalid login"):
        moodle_web.log_in(BASE, "me", "bad", session=FakeWeb())


def test_login_without_form_points_to_calendar_links():
    class Sso(FakeWeb):
        def request(self, url, data=None, headers=None, max_bytes=0):
            return (url, b"<a>Microsoft</a>", "text/html", "")

    with pytest.raises(moodle.MoodleError, match="Calendar links"):
        moodle_web.log_in(BASE, "me", "x", session=Sso())


def test_expired_session_is_login_expired():
    web = FakeWeb()
    with pytest.raises(moodle.LoginExpired):
        moodle_web.WebClient(BASE, web=web).site_info()


def test_courses_and_deadlines(client):
    info = client.site_info()
    assert info["userid"] == 7 and info["name"] == "Alibek K"
    courses = client.courses(7)
    assert courses[0]["name"] == "Networks" and courses[0]["current"] is True
    found = client.assignments(courses)
    assert [f["title"] for f in found] == ["Lab 1"]  # the other course is not followed
    assert found[0]["source"].endswith(":assign:3")


def test_files_lists_resources_and_folder_contents(client):
    client.site_info()
    files = client.files({"id": 1, "name": "Networks"})
    names = [(f["name"], f["section"]) for f in files]
    assert ("Lecture 1", "Week 1") in names
    assert ("w2.pptx", "Week 1") in names
    assert not any(n.endswith("readme.txt") for n, _ in names)


def test_download_follows_the_page_to_the_file_and_skips_links(client, tmp_path):
    files = client.files({"id": 1, "name": "Networks"})
    lecture = next(f for f in files if f["name"] == "Lecture 1")
    path = client.download(lecture, tmp_path)
    assert path.name == "Lecture 1.pdf" and path.read_bytes() == PDF
    link = next(f for f in files if f["name"] == "Course website")
    with pytest.raises(moodle.NotLecture):
        client.download(link, tmp_path)


def test_announcements_text_time_and_pictures(client):
    items = client.announcements([{"id": 1, "name": "Networks"}])
    assert [i["title"] for i in items] == ["Exam moved", "Welcome"]
    first = items[0]
    assert "Exam is on" in first["text"] and first["images"][0].endswith("map.png")
    assert first["time"].year == 2026
    assert first["source"].endswith(":news:9")


def test_known_announcement_is_not_read_again(client):
    source = client.source("news", 9)
    items = client.announcements([{"id": 1, "name": "Networks"}], known={source: "saved"})
    assert not any("discuss.php?d=9" in c for c in client.web.calls)
    assert next(i for i in items if i["source"] == source)["text"] == "saved"


def test_full_sync_with_a_web_client(client, tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "lectures_folder", lambda: tmp_path / "lectures")
    monkeypatch.setattr(sync, "download_images", lambda c: 0)
    result = sync.run(client)
    assert result["deadlines"]["added"] == 1
    assert result["announcements"] == 2
    assert result["files"]["downloaded"] == 2  # the lecture and the pptx in the folder
    data = storage.load()
    assert any(p["path"].endswith("Lecture 1.pdf") for p in data["lecture_files"])
    again = sync.run(client)
    assert again["files"]["downloaded"] == 0  # nothing downloaded twice


def test_detect_falls_back_to_web_login():
    def get(url):
        if "service-nologin" in url:
            return json.dumps([{"data": {"enablemobilewebservice": 0}}]).encode()
        return b'<input name="username"><input name="password">'

    assert moodle.detect(BASE, get)["login"] == "web"


def test_make_client_picks_web_for_saved_web_login():
    saved = {"token": moodle.WEB_TOKEN, "site": BASE, "private": ""}
    assert isinstance(moodle.make_client(saved), moodle_web.WebClient)


def test_a_handed_in_assignment_is_marked_done(client, tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "lectures_folder", lambda: tmp_path / "lectures")
    monkeypatch.setattr(sync, "download_images", lambda c: 0)
    sync.run(client, with_files=False)
    assert storage.load()["deadlines"][0]["done"] is False
    client.web.hide.add(5)  # the school stops listing it once it is handed in
    client._events = None
    result = sync.run(client, with_files=False)
    assert storage.load()["deadlines"][0]["done"] is True
    assert result["deadlines"]["completed"] == 1


def test_opening_dates_are_not_deadlines(client):
    now = int(time.time())
    client.web.extra = [
        {"id": 7, "name": "Video opens", "modulename": "resource", "instance": 9, "eventtype": "open",
         "course": {"id": 1}, "timesort": now + 3600},
        {"id": 8, "name": "Lecture video", "modulename": "url", "instance": 10, "eventtype": "expectcompletionon",
         "course": {"id": 1}, "timesort": now + 3600},
        {"id": 9, "name": "Quiz closes", "modulename": "quiz", "instance": 11, "eventtype": "close",
         "course": {"id": 1}, "timesort": now + 3600},
    ]
    client.site_info()
    titles = [e["title"] for e in client.action_events(client.courses(7))]
    assert "Quiz closes" in titles and "Lab 1" in titles
    assert not any("Video" in t for t in titles)


def test_submission_state_from_the_status_class():
    assert moodle_web.submission_state('<td class="submissionstatussubmitted cell c1">Submitted</td>') is True
    assert moodle_web.submission_state('<td class="submissionstatusnew cell">No attempt</td>') is False
    assert moodle_web.submission_state("<p>nothing</p>") is None


def test_hiding_a_kind_removes_it_and_keeps_it_out(client, tmp_path, monkeypatch):
    monkeypatch.setattr(sync, "lectures_folder", lambda: tmp_path / "lectures")
    monkeypatch.setattr(sync, "download_images", lambda c: 0)
    now = int(time.time())
    client.web.extra = [
        {"id": 9, "name": "Watch video", "modulename": "url", "instance": 10, "eventtype": "due",
         "course": {"id": 1}, "timesort": now + 3600},
    ]
    sync.run(client, with_files=False)
    kinds = {d["kind"] for d in storage.load()["deadlines"]}
    assert "url" in kinds
    source = next(d["source"] for d in storage.load()["deadlines"] if d["kind"] == "url")
    assert sync.hide_kind(source, "url") == 1
    client._events = None
    sync.run(client, with_files=False)
    assert "url" not in {d["kind"] for d in storage.load()["deadlines"]}
    assert any(d["kind"] == "assignment" for d in storage.load()["deadlines"])
    sync.show_hidden_kinds()
    client._events = None
    sync.run(client, with_files=False)
    assert "url" in {d["kind"] for d in storage.load()["deadlines"]}


def test_period_end_and_later_date():
    from datetime import datetime

    from studykit import moodle

    text = "<p>Progress check period : 2026-12-04 00:00:00 ~ 2026-12-18 23:59:00</p>"
    assert moodle.period_end(text) == datetime(2026, 12, 18, 23, 59)
    assert moodle.period_end("no dates here") is None
    start = datetime(2026, 12, 4)
    assert moodle.later_date({"description": text}, start) == datetime(2026, 12, 18, 23, 59)
    assert moodle.later_date({"description": ""}, start) == start
