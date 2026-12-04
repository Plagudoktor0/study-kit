import gc
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_ai_panel import add_lecture, make_text_pdf

from studykit import ai_study, exams, gui, school_panel, widgets


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    monkeypatch.setattr(school_panel, "saved_login", lambda: None)
    widgets._photos.clear()
    window = gui.App()
    yield window
    window.destroy()
    gc.collect()


def settle(app):
    for _ in range(10):
        app.update()
        time.sleep(0.02)


def make_exam(tmp_path):
    for i in range(4):
        add_lecture(make_text_pdf(tmp_path / f"l{i}.pdf", [f"Lecture {i} has enough text to count"]), course="Networks")
    paths = [r["path"] for r in ai_study.collect("Networks").lectures]
    exams.add_exam("Networks", date.today() + timedelta(days=2), [], paths)
    return paths


def test_study_with_ai_ticks_the_lectures_of_the_selected_day(app, tmp_path):
    make_exam(tmp_path)
    app.refresh_exams()
    app.exam_tree.selection_set(app.exam_tree.get_children()[0])
    settle(app)
    day = "day1"
    app.plan_tree.selection_set(day)
    settle(app)
    app.study_selected_exam()
    settle(app)
    assert app.ai_tab.current_subject() == "Networks"
    assert app.ai_tab.picker.checked_paths() == app.plan_days[day]


def test_a_redraw_of_the_exam_list_does_not_lose_the_chosen_day(app, tmp_path):
    make_exam(tmp_path)
    app.refresh_exams()
    app.exam_tree.selection_set(app.exam_tree.get_children()[0])
    settle(app)
    app.plan_tree.selection_set("day1")
    settle(app)
    app.refresh_exams()  # what a sync does
    settle(app)
    assert app.exam_tree.selection()  # the exam is still selected
    app.plan_tree.selection_remove(app.plan_tree.selection())  # even if the day selection is lost
    app.study_selected_exam()
    settle(app)
    assert app.ai_tab.picker.checked_paths() == app.plan_days["day1"]
