import gc
import tkinter as tk
from types import SimpleNamespace

import pytest

from studykit import ai_study, gui, storage, widgets


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    widgets._photos.clear()
    window = tk.Tk()
    yield window
    window.destroy()
    gc.collect()


def test_exam_dialog_lists_downloaded_lectures_and_saves_the_chosen(root, monkeypatch):
    records = [
        {"name": "Lecture 1", "section": "Week 1", "path": "/x/l1.pdf"},
        {"name": "Lecture 2", "section": "Week 2", "path": "/x/l2.pdf"},
    ]
    monkeypatch.setattr(
        ai_study, "collect", lambda subject: SimpleNamespace(lectures=records, unsupported=[])
    )
    saved = []
    dialog = gui.ExamDialog(root, on_saved=lambda: saved.append(1))
    dialog.subject_var.set("Networks")
    dialog.fill_lectures()  # what picking the subject in the box does
    assert [r["path"] for r in dialog.picker.records] == ["/x/l1.pdf", "/x/l2.pdf"]
    dialog.picker.toggle("/x/l2.pdf")
    dialog.save()
    assert saved
    exam = storage.load()["exams"][0]
    assert exam["lectures"] == ["/x/l2.pdf"]


def test_exam_dialog_needs_lectures_or_topics(root, monkeypatch):
    monkeypatch.setattr(ai_study, "collect", lambda s: SimpleNamespace(lectures=[], unsupported=[]))
    monkeypatch.setattr(gui.messagebox, "showerror", lambda *a, **k: None)
    dialog = gui.ExamDialog(root, on_saved=lambda: None)
    dialog.subject_var.set("Networks")
    dialog.save()
    assert storage.load()["exams"] == []
