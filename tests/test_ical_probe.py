import json
from datetime import date, datetime

import pytest

from studykit import deadlines, ical, moodle, probe, sync

CAL = """BEGIN:VCALENDAR\r
BEGIN:VEVENT\r
UID:111@lms.example.edu\r
SUMMARY:Lab 3 is due\r
DESCRIPTION:Hand in\\, please\\nthanks\r
CATEGORIES:Networks\r
DTSTART:20261210T145900Z\r
URL:https://lms.example.edu/mod/assign/view.php?id=5\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:222@lms.example.edu\r
SUMMARY:Quiz with a very long title that is folded onto\r
  the next line\r
DTSTART;VALUE=DATE:20261215\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:old\r
SUMMARY:Ancient\r
DTSTART:20200101T100000Z\r
END:VEVENT\r
END:VCALENDAR\r
"""


@pytest.fixture(autouse=True)
def data_file(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))


def test_parse_events():
    events = ical.parse(CAL)
    assert [e["uid"] for e in events] == ["111@lms.example.edu", "222@lms.example.edu", "old"]
    assert events[0]["description"] == "Hand in, please\nthanks"
    assert events[1]["title"].endswith("onto the next line")
    assert events[1]["start"] == date(2026, 12, 15)


def test_old_events_are_skipped_and_subject_is_the_course():
    found = ical.deadlines_from(CAL, now=datetime(2026, 12, 4))
    assert [f["source"] for f in found] == ["ics:111@lms.example.edu", "ics:222@lms.example.edu"]
    assert found[0]["subject"] == "Networks"
    assert found[1]["due"] == date(2026, 12, 15)


def test_run_feeds_adds_once():
    first = sync.run_feeds(fetch=lambda link: CAL, feeds=["https://x/cal.ics"])
    assert first["deadlines"]["added"] >= 1
    again = sync.run_feeds(fetch=lambda link: CAL, feeds=["https://x/cal.ics"])
    assert again["deadlines"]["added"] == 0
    assert len(deadlines.list_deadlines()) == first["deadlines"]["added"]


def test_broken_feed_is_reported_not_raised():
    def bad(link):
        raise ical.FeedError("nope")

    result = sync.run_feeds(fetch=bad, feeds=["https://secret.example/cal.ics?authtoken=SECRET"])
    assert "SECRET" not in result["problems"][0]
    assert "nope" in result["problems"][0]


def test_clean_link():
    assert ical.clean_link("webcal://a.edu/x.ics") == "https://a.edu/x.ics"
    with pytest.raises(ical.FeedError):
        ical.clean_link("hello")


def page(extra=""):
    return f'<html><title>APU LMS</title><script>M.cfg={{}}</script>{extra}</html>'.encode()


def getter(config, login_page):
    def get(url):
        if "service-nologin" in url:
            if config is None:
                raise moodle.MoodleError("blocked")
            return json.dumps([{"data": config}]).encode()
        return login_page

    return get


def test_probe_full_support():
    report = probe.probe(
        "lms.example.edu/login/index.php",
        getter({"enablemobilewebservice": 1, "typeoflogin": 2, "sitename": "Uni"}, page()),
    )
    assert report["app_service"] is True and report["login_type"] == "browser"
    assert "app service" in report["ways"]


def test_probe_moodle_without_app_service_and_sso():
    login = page('<a class="login-identityprovider-btn btn" href="x">Microsoft</a>')
    report = probe.probe("lms.example.edu", getter(None, login))
    assert report["moodle"] and report["app_service"] is False
    assert report["single_sign_on"] == ["Microsoft"]
    assert "calendar" in " ".join(report["advice"]).lower()
    assert "Microsoft" in probe.explain(report)


def test_probe_unreachable():
    def get(url):
        raise moodle.MoodleError("down")

    report = probe.probe("nowhere.example", get)
    assert report["reachable"] is False
    assert "could not be reached" in report["advice"][0]


def test_calendar_dialog_opens_and_lists(monkeypatch):
    import gc
    import tkinter as tk

    from studykit import school_panel

    monkeypatch.setattr(ical, "load_feeds", lambda: ["https://a.edu/x.ics?authtoken=SECRET"])
    root = tk.Tk()
    try:
        dialog = school_panel.CalendarDialog(root, on_changed=lambda: None)
        shown = dialog.list.get(0)
        assert "SECRET" not in shown and "a.edu" in shown
        dialog.destroy()
    finally:
        root.destroy()
        gc.collect()


def test_probe_suggests_web_login_when_there_is_a_form():
    form = page('<input name="username"><input name="password">')
    report = probe.probe("lms.example.kz", getter(None, form))
    assert "web login" in report["ways"]
    assert "File > School account" in report["advice"][0]


def test_opening_events_in_a_calendar_are_not_deadlines():
    text = CAL.replace("Lab 3 is due", "Lecture video opens")
    found = ical.deadlines_from(text, now=datetime(2026, 12, 4))
    assert [f["source"] for f in found] == ["ics:222@lms.example.edu"]
