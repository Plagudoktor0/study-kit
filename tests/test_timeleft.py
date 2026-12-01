from datetime import date

import pytest

from studykit import timeleft

TODAY = date(2026, 12, 1)


def test_days_until_accepts_date_and_text():
    assert timeleft.days_until(date(2026, 12, 4), TODAY) == 3
    assert timeleft.days_until("2026-12-04", TODAY) == 3
    assert timeleft.days_until("2026-12-01", TODAY) == 0
    assert timeleft.days_until("2026-11-29", TODAY) == -2


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (-2, ("overdue 2 d", "overdue")),
        (-1, ("overdue 1 d", "overdue")),
        (0, ("today", "soon")),
        (1, ("in 1 d", "soon")),
        (3, ("in 3 d", "soon")),
        (4, ("in 4 d", "")),
        (30, ("in 30 d", "")),
    ],
)
def test_deadline_label(days, expected):
    assert timeleft.deadline_label(days) == expected


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (-1, ("passed", "finished")),
        (0, ("today", "soon")),
        (3, ("in 3 d", "soon")),
        (4, ("in 4 d", "")),
    ],
)
def test_exam_label(days, expected):
    assert timeleft.exam_label(days) == expected


# ---------- Exact times ----------

from datetime import datetime  # noqa: E402

NOW = datetime(2026, 12, 1, 12, 0, 0)


def test_a_day_without_time_means_2359():
    assert timeleft.parse_due("2026-12-01") == datetime(2026, 12, 1, 23, 59)
    assert timeleft.parse_due("2026-12-01T14:30:15") == datetime(2026, 12, 1, 14, 30, 15)


@pytest.mark.parametrize(
    "typed, stored",
    [
        ("2026-12-01", "2026-12-01"),
        ("2026-12-01 14:30", "2026-12-01T14:30:00"),
        ("2026-12-01 14:30:15", "2026-12-01T14:30:15"),
        ("2026-12-01T14:30", "2026-12-01T14:30:00"),
    ],
)
def test_parse_input(typed, stored):
    assert timeleft.to_storage(timeleft.parse_input(typed)) == stored


def test_parse_input_bad():
    with pytest.raises(ValueError, match="not a date"):
        timeleft.parse_input("tomorrow")


@pytest.mark.parametrize(
    "due, expected",
    [
        ("2026-12-01T12:00:05", ("00:00:05", "soon")),
        ("2026-12-03T15:14:27", ("2 d 03:14:27", "soon")),
        ("2026-12-10T12:00:00", ("9 d 00:00:00", "")),
        ("2026-12-01T11:59:59", ("overdue 00:00:01", "overdue")),
        ("2026-11-30T10:00:00", ("overdue 1 d 02:00:00", "overdue")),
        ("2026-12-01", ("11:59:00", "soon")),
    ],
)
def test_countdown(due, expected):
    assert timeleft.countdown(due, NOW) == expected


def test_due_text():
    assert timeleft.due_text("2026-12-01") == "2026-12-01 23:59"
    assert timeleft.due_text("2026-12-01T14:30:15") == "2026-12-01 14:30:15"


def test_days_until_works_with_times():
    assert timeleft.days_until("2026-12-04T08:00:00", date(2026, 12, 1)) == 3
