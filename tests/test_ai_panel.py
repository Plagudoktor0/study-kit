import gc
import json
import tkinter as tk

import pytest

from studykit import ai_panel, ai_study, widgets
from test_ai_study import GOOD_ANSWER, add_announcement, add_lecture, make_text_pdf


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    widgets._photos.clear()
    yield window
    widgets._photos.clear()
    window.destroy()
    gc.collect()  # old Tk variables must not be freed later inside a worker thread


def wait(root, panel):
    for _ in range(100):
        root.update()
        if not panel.busy:
            return
        root.after(50)
        root.update()
    raise AssertionError("never finished")


def test_click_a_subject_and_prepare(root, tmp_path, monkeypatch):
    add_lecture(make_text_pdf(tmp_path / "w1.pdf", ["Handshake explained here"]))
    add_announcement()
    ai_study.give_consent()
    panel = ai_panel.AiPanel(root)
    panel.complete = lambda system, user, model=None: json.dumps(GOOD_ANSWER)
    panel.refresh()
    assert panel.current_subject() == "Networks"
    panel.prepare()
    wait(root, panel)
    assert "Used 1 lecture" in panel.status.cget("text")
    assert "TCP is reliable." in panel.text.get("1.0", "end")
    quiz = panel.quiz
    assert quiz.header.cget("text") == "Question 1 of 1"
    quiz.choice.set(quiz.questions[0]["answer"])
    quiz.picked()
    quiz.step()
    assert quiz.score == 1
    quiz.step()
    assert quiz.header.cget("text") == "Result: 1 of 1"


def test_errors_are_shown_in_the_status_line(root, tmp_path):
    add_announcement()
    ai_study.give_consent()
    panel = ai_panel.AiPanel(root)

    def broken(system, user, model=None):
        raise ai_panel.ai_client.AiError("Anthropic is busy right now.")

    panel.complete = broken
    panel.refresh()
    panel.prepare()
    wait(root, panel)
    assert panel.status.cget("text") == "Anthropic is busy right now."


def test_empty_state(root):
    panel = ai_panel.AiPanel(root)
    panel.refresh()
    assert "Sync" in panel.status.cget("text")


def test_settings_dialog_saves_provider_model_and_language(root, monkeypatch):
    from studykit import ai_client

    monkeypatch.setattr(ai_client, "_keyring", lambda: type("K", (), {"get_password": lambda *a: None, "set_password": lambda *a: None, "delete_password": lambda *a: None})())
    panel = ai_panel.AiPanel(root)
    dialog = ai_panel.SettingsDialog(panel)
    dialog.provider.set("Ollama (on this computer, free)")
    dialog.provider_changed()
    dialog.model.set("llama3")
    dialog.save()
    assert ai_client.current().provider.key == "ollama"
    assert ai_client.current().model == "llama3"


def test_load_models_fills_the_list_and_replaces_a_retired_name(root, monkeypatch):
    from studykit import ai_client

    monkeypatch.setattr(ai_client, "list_models", lambda *a, **k: ["new-a", "new-b"])
    panel = ai_panel.AiPanel(root)
    dialog = ai_panel.SettingsDialog(panel)
    dialog.provider.set("Ollama (on this computer, free)")
    dialog.provider_changed()
    dialog.model.set("retired-model")
    dialog.load_models()
    for _ in range(40):
        root.update()
        root.after(50)
        if "found" in dialog.model_state.cget("text"):
            break
    assert dialog.model.get() == "new-a"
    assert tuple(dialog.model_box.cget("values")) == ("new-a", "new-b")


def test_stop_drops_the_answer_and_frees_the_buttons(root, tmp_path):
    import threading

    add_lecture(make_text_pdf(tmp_path / "w1.pdf", ["Some lecture text here"]))
    ai_study.give_consent()
    panel = ai_panel.AiPanel(root)
    release = threading.Event()

    def slow(system, user, model=None):
        release.wait(5)
        return json.dumps(GOOD_ANSWER)

    panel.complete = slow
    panel.refresh()
    panel.prepare()
    assert panel.busy and panel.stop_button.winfo_manager() == "pack"
    assert panel.prepare_button.winfo_manager() == ""
    root.after(300)
    root.update()
    panel.stop()
    assert not panel.busy and panel.prepare_button.winfo_manager() == "pack"
    release.set()
    for _ in range(15):
        root.update()
        root.after(50)
    assert panel.quiz.questions == []  # the late answer was not shown
    assert panel.status.cget("text").startswith("Stopped")


def test_stop_while_reading_stops_before_asking_the_ai(tmp_path):
    from studykit import ai_study as study

    add_lecture(make_text_pdf(tmp_path / "w1.pdf", ["Some lecture text here"]))
    asked = []

    def progress(stage, done=0, total=0):
        raise study.Cancelled()

    with pytest.raises(study.Cancelled):
        study.prepare("Networks", complete=lambda *a, **k: asked.append(1), progress=progress)
    assert asked == []


def test_ocr_dialog_lists_languages_and_remembers_the_choice(root, monkeypatch):
    from studykit import ocr

    monkeypatch.setattr(ocr, "download", lambda lang: ocr._mark_ready(lang))
    panel = ai_panel.AiPanel(root)
    dialog = ai_panel.OcrDialog(panel)
    assert set(dialog.tree.get_children()) == set(ocr.LANGUAGES)
    dialog.tree.selection_set("ru")
    dialog.use()
    assert ocr.get_language() == "ru"
    assert "(in use)" in dialog.tree.set("ru", "status")
    dialog.tree.selection_set("ar")
    dialog.download()
    for _ in range(40):
        root.update()
        root.after(50)
        if dialog.tree.set("ar", "status") == "Downloaded":
            break
    assert dialog.tree.set("ar", "status") == "Downloaded"


def test_answer_language_is_chosen_on_the_main_panel(root):
    panel = ai_panel.AiPanel(root)
    assert len(panel.language_box.cget("values")) >= 20
    panel.language.set("Kazakh - Қазақша")
    panel.language_box.event_generate("<<ComboboxSelected>>")
    root.update()
    assert ai_study.get_language() == "kk"


def test_choose_subject_selects_it_without_asking_the_ai(root, tmp_path):
    add_lecture(make_text_pdf(tmp_path / "w1.pdf", ["Some lecture text here"]), course="Computer Networks")
    panel = ai_panel.AiPanel(root)
    panel.complete = lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not call the AI"))
    panel.choose_subject("  computer networks ")
    assert panel.current_subject() == "Computer Networks" and not panel.busy
    panel.choose_subject("Unknown")
    assert panel.current_subject() is None
    assert "No lectures" in panel.status.cget("text")


def test_a_few_lectures_can_be_clicked_and_none_means_all(root, tmp_path):
    for name in ("one", "two", "three"):
        add_lecture(make_text_pdf(tmp_path / f"{name}.pdf", [f"Text of lecture {name} with enough words to be real text"]))
    ai_study.give_consent()
    panel = ai_panel.AiPanel(root)
    seen = []
    panel.complete = lambda system, user, model=None: seen.append(user) or json.dumps(GOOD_ANSWER)
    panel.refresh()
    root.update()  # let the subject selection finish filling the lecture list
    assert panel.chosen_lectures() is None
    panel.picker.toggle(panel.picker.records[0]["path"])
    panel.picker.toggle(panel.picker.records[2]["path"])
    assert len(panel.chosen_lectures()) == 2
    panel.prepare()
    wait(root, panel)
    assert seen[0].count("<lecture name=") == 2


def test_choose_subject_can_pick_the_exams_lectures(root, tmp_path):
    paths = []
    for name in ("one", "two", "three"):
        path = make_text_pdf(tmp_path / f"{name}.pdf", [f"Text {name}"])
        add_lecture(path)
        paths.append(str(path))
    panel = ai_panel.AiPanel(root)
    panel.choose_subject("Networks", [paths[1]])
    assert panel.chosen_lectures() == [paths[1]]


def test_picks_from_the_exam_survive_the_late_selection_event(root, tmp_path):
    paths = []
    for name in ("one", "two"):
        path = make_text_pdf(tmp_path / f"{name}.pdf", [f"Text {name}"])
        add_lecture(path)
        paths.append(str(path))
    panel = ai_panel.AiPanel(root)
    panel.choose_subject("Networks", [paths[1]])
    root.update()  # the tree's selection event arrives after choose_subject returned
    root.update()
    assert panel.chosen_lectures() == [paths[1]]


def test_ticks_stay_when_the_subject_list_is_reloaded(root, tmp_path):
    for name in ("one", "two"):
        add_lecture(make_text_pdf(tmp_path / f"{name}.pdf", [f"Text {name}"]))
    panel = ai_panel.AiPanel(root)
    panel.refresh()
    root.update()
    panel.picker.toggle(panel.picker.records[1]["path"])
    panel.refresh()
    root.update()
    assert panel.chosen_lectures() == [panel.picker.records[1]["path"]]
