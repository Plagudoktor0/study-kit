import gc
import tkinter as tk

import pytest

from studykit import lecture_picker, widgets


@pytest.fixture
def root():
    try:
        window = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    widgets._photos.clear()
    yield window
    widgets._photos.clear()
    window.destroy()
    gc.collect()


def rec(name, section="Week 1"):
    return {"name": name, "section": section, "path": f"/x/{section}/{name}"}


RECORDS = [rec("b.pdf", "Week 10"), rec("a.pdf", "Week 2"), rec("c.pdf", "Week 2"), rec("z.pdf", "")]


def test_natural_order_puts_week_2_before_week_10():
    assert sorted(["Week 10", "Week 2", "week 1"], key=lecture_picker.natural) == [
        "week 1",
        "Week 2",
        "Week 10",
    ]


def test_lectures_are_grouped_by_section_in_natural_order(root):
    picker = lecture_picker.LecturePicker(root)
    picker.set_lectures(RECORDS)
    sections = [picker.tree.item(s, "text") for s in picker.tree.get_children()]
    assert [t.split("  (")[0][4:] for t in sections] == ["Week 2", "Week 10", "Other"]
    assert [r["name"] for r in picker.records] == ["a.pdf", "c.pdf", "b.pdf", "z.pdf"]
    assert picker.count.cget("text") == "None selected = all 4"


def test_toggling_a_lecture_and_a_whole_section(root):
    changes = []
    picker = lecture_picker.LecturePicker(root, on_change=lambda: changes.append(1))
    picker.set_lectures(RECORDS)
    picker.toggle("/x/Week 2/a.pdf")
    assert picker.checked_paths() == ["/x/Week 2/a.pdf"]
    assert picker.count.cget("text") == "1 of 4 selected"
    picker.toggle("s0")  # the Week 2 header selects the rest of it
    assert picker.checked_paths() == ["/x/Week 2/a.pdf", "/x/Week 2/c.pdf"]
    picker.toggle("s0")  # and now clears it
    assert picker.checked_paths() == []
    assert len(changes) == 3


def test_select_all_clear_and_search(root):
    picker = lecture_picker.LecturePicker(root)
    picker.set_lectures(RECORDS)
    picker.filter.set("week 2")
    root.update()
    assert len([i for s in picker.tree.get_children() for i in picker.tree.get_children(s)]) == 2
    picker.select_all()  # only what the search shows
    assert picker.checked_paths() == ["/x/Week 2/a.pdf", "/x/Week 2/c.pdf"]
    picker.filter.set("")
    picker.clear()
    assert picker.checked_paths() == []


def test_checks_for_lectures_that_are_gone_are_dropped(root):
    picker = lecture_picker.LecturePicker(root)
    picker.set_lectures(RECORDS, checked=["/x/Week 2/a.pdf", "/old/file.pdf"])
    assert picker.checked_paths() == ["/x/Week 2/a.pdf"]


def test_clicking_a_row_toggles_it(root):
    picker = lecture_picker.LecturePicker(root)
    picker.pack()
    picker.set_lectures(RECORDS)
    root.update()
    child = picker.tree.get_children("s0")[0]
    x, y, w, h = picker.tree.bbox(child)
    picker.tree.event_generate("<Button-1>", x=x + 60, y=y + h // 2)
    root.update()
    assert picker.checked_paths() == [child]
