from datetime import date

import pytest

from studykit import exams


@pytest.fixture(autouse=True)
def temp_data(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))


def test_plan_matches_worked_example():
    topics = ["limits", "derivatives", "integrals", "series"]
    plan = exams.make_plan(topics, date(2026, 12, 4), today=date(2026, 11, 24))
    assert plan == [
        (date(2026, 11, 24), ["limits"]),
        (date(2026, 11, 26), ["derivatives"]),
        (date(2026, 11, 29), ["integrals"]),
        (date(2026, 12, 1), ["series"]),
    ]


def test_plan_with_more_topics_than_days_groups_them():
    topics = [f"t{i}" for i in range(10)]
    plan = exams.make_plan(topics, date(2026, 11, 28), today=date(2026, 11, 24))
    assert [len(day_topics) for _, day_topics in plan] == [3, 2, 3, 2]


def test_plan_is_empty_when_exam_is_today_or_past():
    assert exams.make_plan(["a"], date(2026, 11, 24), today=date(2026, 11, 24)) == []
    assert exams.make_plan(["a"], date(2026, 11, 20), today=date(2026, 11, 24)) == []


def test_plan_is_empty_without_topics():
    assert exams.make_plan([], date(2026, 12, 4), today=date(2026, 11, 24)) == []


def test_parse_topics_handles_commas_and_new_lines():
    assert exams.parse_topics("limits, derivatives\nintegrals,, ") == [
        "limits",
        "derivatives",
        "integrals",
    ]


def test_add_list_and_delete_exam():
    exams.add_exam("OS", date(2026, 12, 10), ["threads"])
    exams.add_exam("Calculus", date(2026, 12, 2), ["series"])
    assert [e["subject"] for e in exams.list_exams()] == ["Calculus", "OS"]
    assert exams.delete_exam(1) is True
    assert exams.delete_exam(99) is False
    assert [e["subject"] for e in exams.list_exams()] == ["Calculus"]


def test_exam_with_lectures_is_planned_over_the_days(tmp_path):
    lectures = [str(tmp_path / f"lecture{n}.pdf") for n in range(1, 11)]
    item = exams.add_exam("Networks", date(2026, 12, 4), [], lectures)
    items = exams.plan_items(item)
    assert items[0] == "lecture1.pdf" and len(items) == 10
    plan = exams.make_plan(items, date(2026, 12, 4), today=date(2026, 11, 29))  # 5 days
    assert [len(day) for _, day in plan] == [2, 2, 2, 2, 2]  # lectures stack 2 per day


def test_typed_topics_come_before_lectures_and_old_exams_still_work(tmp_path):
    item = exams.add_exam("Networks", date(2026, 12, 4), ["TCP"], [str(tmp_path / "w1.pdf")])
    assert exams.plan_items(item) == ["TCP", "w1.pdf"]
    assert exams.plan_items({"topics": ["a"]}) == ["a"]  # an exam saved before lectures existed


def test_plan_entries_know_their_files(tmp_path):
    path = str(tmp_path / "w1.pdf")
    item = exams.add_exam("Networks", date(2026, 12, 4), ["TCP"], [path])
    assert exams.plan_entries(item) == [
        {"label": "TCP", "path": None},
        {"label": "w1.pdf", "path": path},
    ]
    plan = exams.make_plan(exams.plan_entries(item), date(2026, 12, 4), today=date(2026, 12, 2))
    assert [[e["label"] for e in day] for _, day in plan] == [["TCP"], ["w1.pdf"]]
