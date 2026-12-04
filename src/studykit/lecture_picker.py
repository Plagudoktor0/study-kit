"""A list of lectures with check boxes, grouped by section (week), with a search box.

Used by the AI Study tab and by the exam form, so lectures are chosen the same way everywhere.
"""

import re
import tkinter as tk
from tkinter import ttk

from studykit import widgets

CHECKED, UNCHECKED = "[x]", "[ ]"
NO_SECTION = "Other"


def natural(text: str) -> list:
    """Sort key that puts 'Week 2' before 'Week 10'."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", text)]


class LecturePicker(ttk.Frame):
    def __init__(self, parent, height=8, on_change=None):
        super().__init__(parent)
        self.on_change = on_change
        self.records: list[dict] = []
        self.checked: set[str] = set()
        self.filter = tk.StringVar()
        self.collapsed: set[str] = set()  # names of sections the user closed
        self.section_of: dict[str, str] = {}  # tree id -> section name

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="Search").pack(side="left")
        entry = ttk.Entry(top, textvariable=self.filter, width=18)
        entry.pack(side="left", padx=6)
        self.filter.trace_add("write", lambda *_: self.redraw())
        widgets.Button(top, text="Select all", command=self.select_all).pack(side="left")
        widgets.Button(top, text="Clear", command=self.clear).pack(side="left", padx=4)
        self.count = ttk.Label(top, text="")
        self.count.pack(side="right")

        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, show="tree", selectmode="browse", height=height)
        scroll = ttk.Scrollbar(body, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Button-1>", self.clicked)
        self.tree.bind("<space>", self.space_pressed)
        self.tree.bind("<<TreeviewOpen>>", lambda _e: self.remember_open(True))
        self.tree.bind("<<TreeviewClose>>", lambda _e: self.remember_open(False))

    def remember_open(self, opened: bool):
        for item in self.tree.selection() or [self.tree.focus()]:
            name = self.section_of.get(item)
            if name:
                (self.collapsed.discard if opened else self.collapsed.add)(name)

    # ----- what is shown -----

    def set_lectures(self, records: list[dict], checked=()):
        """Show these lecture records ({'name', 'section', 'path', ...}); `checked` are paths."""
        self.records = sorted(
            records, key=lambda r: (natural(r.get("section") or "~"), natural(r["name"]))
        )
        known = {r["path"] for r in self.records}
        self.checked = {p for p in checked if p in known}
        self.filter.set("")
        self.redraw()

    def checked_paths(self) -> list[str]:
        """The checked lectures, in the order they are listed."""
        return [r["path"] for r in self.records if r["path"] in self.checked]

    def _sections(self, records) -> dict:
        groups: dict[str, list] = {}
        for record in records:
            groups.setdefault(record.get("section") or NO_SECTION, []).append(record)
        return groups

    def redraw(self):
        wanted = self.filter.get().strip().lower()
        shown = [
            r
            for r in self.records
            if not wanted or wanted in r["name"].lower() or wanted in (r.get("section") or "").lower()
        ]
        self.tree.delete(*self.tree.get_children())
        self.section_of = {}
        for number, (section, items) in enumerate(self._sections(shown).items()):
            done = sum(1 for r in items if r["path"] in self.checked)
            mark = CHECKED if done == len(items) else UNCHECKED
            node = self.tree.insert(
                "",
                "end",
                iid=f"s{number}",
                text=f"{mark} {section}  ({done}/{len(items)})",
                open=section not in self.collapsed,
            )
            self.section_of[node] = section
            for record in items:
                box = CHECKED if record["path"] in self.checked else UNCHECKED
                self.tree.insert(node, "end", iid=record["path"], text=f"{box} {record['name']}")
        total = len(self.records)
        self.count.configure(
            text=f"{len(self.checked)} of {total} selected" if self.checked else f"None selected = all {total}"
        )

    # ----- changing the choice -----

    def toggle(self, item: str):
        if not self.tree.parent(item):
            children = list(self.tree.get_children(item))  # a section: all or none of its lectures
            if all(c in self.checked for c in children):
                self.checked -= set(children)
            else:
                self.checked |= set(children)
        elif item in self.checked:
            self.checked.discard(item)
        else:
            self.checked.add(item)
        self.changed()

    def changed(self):
        selected = self.tree.selection()
        self.redraw()
        if selected and self.tree.exists(selected[0]):
            self.tree.selection_set(selected[0])
        if self.on_change:
            self.on_change()

    def clicked(self, event):
        item = self.tree.identify_row(event.y)
        if item and self.tree.identify_region(event.x, event.y) in ("tree", "cell"):
            if self.tree.identify_element(event.x, event.y) == "Treeitem.indicator":
                return  # the little arrow only opens or closes a section
            self.tree.selection_set(item)
            self.toggle(item)
            return "break"

    def space_pressed(self, _event):
        selected = self.tree.selection()
        if selected:
            self.toggle(selected[0])
        return "break"

    def select_all(self):
        shown = {i for s in self.tree.get_children() for i in self.tree.get_children(s)}
        self.checked |= shown
        self.changed()

    def clear(self):
        self.checked.clear()
        self.changed()
