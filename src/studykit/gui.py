import sys
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from datetime import date, datetime
from tkinter import filedialog, messagebox, ttk

from tkcalendar import Calendar

from studykit import (
    autostart,
    backup,
    deadlines,
    exams,
    ics,
    moodle,
    notifier,
    reminders,
    school_panel,
    subjects,
    sync,
    theme,
    timeleft,
    widgets,
)
from studykit import ai_study, pictures
from studykit.ai_panel import AiPanel
from studykit.lecture_picker import LecturePicker
from studykit.pdf_panel import PdfPanel

ALL_SUBJECTS = "All subjects"

TYPE_SYMBOLS = {
    "Assignment": "✎",
    "Quiz": "✓",
    "Video": "▶",
    "Team selection": "◎",
    "Survey": "☰",
    "Live class": "●",
    "Event": "◇",
}


def type_text(kind: str) -> str:
    """'▶ Video' for the Type column. Deadlines you added yourself show 'Mine'."""
    label = moodle.display_kind(kind) or "Mine"
    symbol = TYPE_SYMBOLS.get(label, "•")
    return f"{symbol} {label}"


class DatePicker(ttk.Frame):
    """A read-only date field with a button that opens a calendar popup."""

    def __init__(self, parent, initial=None):
        super().__init__(parent)
        self.date = initial or date.today()
        self.text = tk.StringVar(value=self.date.isoformat())
        ttk.Entry(self, textvariable=self.text, width=22, state="readonly").pack(side="left")
        widgets.Button(self, text="Pick...", width=7, command=self.open_popup).pack(
            side="left", padx=(5, 0)
        )

    def open_popup(self):
        top = tk.Toplevel(self)
        top.title("Pick a date")
        top.resizable(False, False)
        top.transient(self.winfo_toplevel())
        top.geometry(f"+{self.winfo_rootx()}+{self.winfo_rooty() + self.winfo_height()}")

        p = theme.palette()
        cal = Calendar(
            top,
            selectmode="day",
            date_pattern="yyyy-mm-dd",
            firstweekday="monday",
            showweeknumbers=False,
            showothermonthdays=False,
            year=self.date.year,
            month=self.date.month,
            day=self.date.day,
            background=p["button"],
            foreground=p["fg"],
            headersbackground=p["button"],
            headersforeground=p["fg"],
            normalbackground=p["field"],
            normalforeground=p["fg"],
            weekendbackground=p["field"],
            weekendforeground=p["fg"],
            selectbackground=p["select"],
            selectforeground=p["select_fg"],
            bordercolor=p["border"],
        )
        cal.pack(padx=10, pady=10)

        def choose():
            chosen = cal.selection_get()
            if chosen is not None:
                self.date = chosen
                self.text.set(chosen.isoformat())
            top.destroy()

        widgets.Button(top, text="OK", command=choose).pack(pady=(0, 10))
        theme.style_titlebar(top)


class AddDialog(tk.Toplevel):
    """Form for adding a deadline, or for editing one when `item` is given."""

    def __init__(self, parent, on_saved, item=None):
        super().__init__(parent)
        self.on_saved = on_saved
        self.item = item
        self.title("Edit deadline" if item else "Add deadline")
        self.resizable(False, False)
        self.transient(parent)
        # open near the top-left corner of the main window
        self.geometry(f"+{parent.winfo_x() + 20}+{parent.winfo_y() + 20}")

        pad = {"padx": 10, "pady": 5}

        ttk.Label(self, text="Title").grid(row=0, column=0, sticky="w", **pad)
        self.title_var = tk.StringVar(value=item["title"] if item else "")
        title_entry = ttk.Entry(self, textvariable=self.title_var, width=30)
        title_entry.grid(row=0, column=1, **pad)

        ttk.Label(self, text="Subject").grid(row=1, column=0, sticky="w", **pad)
        self.subject_var = tk.StringVar(value=item["subject"] if item else "")
        ttk.Combobox(
            self, textvariable=self.subject_var, values=subjects.list_subjects(), width=27
        ).grid(row=1, column=1, **pad)

        ttk.Label(self, text="Due date").grid(row=2, column=0, sticky="w", **pad)
        moment = timeleft.parse_due(item["due"]) if item else None
        self.due_picker = DatePicker(self, moment.date() if moment else None)
        self.due_picker.grid(row=2, column=1, sticky="w", **pad)

        ttk.Label(self, text="Time").grid(row=3, column=0, sticky="w", **pad)
        if moment is None or not timeleft.has_time(item["due"]):
            start_time = "23:59"
        else:
            start_time = moment.strftime("%H:%M:%S" if moment.second else "%H:%M")
        self.time_var = tk.StringVar(value=start_time)
        time_row = ttk.Frame(self)
        time_row.grid(row=3, column=1, sticky="w", **pad)
        ttk.Entry(time_row, textvariable=self.time_var, width=10).pack(side="left")
        ttk.Label(time_row, text="  e.g. 14:30 or 14:30:15").pack(side="left")

        buttons = ttk.Frame(self)
        buttons.grid(row=4, column=0, columnspan=2, pady=10)
        widgets.Button(buttons, text="Save", style="Accent.TButton", command=self.save).pack(
            side="left", padx=5
        )
        widgets.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=5)

        title_entry.focus()
        self.bind("<Escape>", lambda event: self.destroy())
        theme.style_titlebar(self)

    def save(self):
        title = self.title_var.get().strip()
        if not title:
            messagebox.showerror("Missing title", "Please enter a title.", parent=self)
            return
        subject = self.subject_var.get().strip()
        time_text = self.time_var.get().strip()
        try:
            if time_text in ("", "23:59"):
                due = self.due_picker.date  # a plain day: due at 23:59
            else:
                due = timeleft.parse_input(f"{self.due_picker.date.isoformat()} {time_text}")
        except ValueError:
            messagebox.showerror(
                "Wrong time", "Write the time like 14:30 or 14:30:15.", parent=self
            )
            return
        if self.item:
            deadlines.update_deadline(self.item["id"], title, subject, due)
        else:
            deadlines.add_deadline(title, subject, due)
        subjects.add_subject(subject)
        self.on_saved()
        self.destroy()


class ExamDialog(tk.Toplevel):
    """Form for adding an exam with its lectures and topics."""

    def __init__(self, parent, on_saved):
        super().__init__(parent)
        self.on_saved = on_saved
        self.title("Add exam")
        self.resizable(False, False)
        self.transient(parent)
        self.geometry(f"+{parent.winfo_x() + 20}+{parent.winfo_y() + 20}")

        pad = {"padx": 10, "pady": 5}

        ttk.Label(self, text="Subject").grid(row=0, column=0, sticky="w", **pad)
        self.subject_var = tk.StringVar()
        subject_box = ttk.Combobox(
            self, textvariable=self.subject_var, values=subjects.list_subjects(), width=27
        )
        subject_box.grid(row=0, column=1, **pad)

        ttk.Label(self, text="Exam date").grid(row=1, column=0, sticky="w", **pad)
        self.date_picker = DatePicker(self)
        self.date_picker.grid(row=1, column=1, sticky="w", **pad)

        ttk.Label(self, text="Lectures").grid(row=2, column=0, sticky="nw", **pad)
        lecture_frame = ttk.Frame(self)
        lecture_frame.grid(row=2, column=1, sticky="ew", **pad)
        self.lecture_records: list[dict] = []
        self.picker = LecturePicker(lecture_frame, height=6)
        self.picker.pack(fill="both", expand=True)
        subject_box.bind("<<ComboboxSelected>>", lambda e: self.fill_lectures())
        subject_box.bind("<FocusOut>", lambda e: self.fill_lectures())

        ttk.Label(self, text="Other topics").grid(row=4, column=0, sticky="nw", **pad)
        self.topics_text = tk.Text(self, width=30, height=3, wrap="word")
        self.topics_text.grid(row=4, column=1, sticky="w", **pad)
        ttk.Label(self, text="Optional. One per line, or separated by commas").grid(
            row=5, column=1, sticky="w", padx=10
        )

        buttons = ttk.Frame(self)
        buttons.grid(row=6, column=0, columnspan=2, pady=10)
        widgets.Button(buttons, text="Save", style="Accent.TButton", command=self.save).pack(
            side="left", padx=5
        )
        widgets.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=5)

        subject_box.focus()
        self.bind("<Escape>", lambda event: self.destroy())
        theme.style_titlebar(self)
        self.apply_colors()

    def apply_colors(self):
        p = theme.palette()
        self.topics_text.configure(bg=p["field"], fg=p["fg"], insertbackground=p["fg"])

    def fill_lectures(self):
        """Show the downloaded lectures of the typed subject."""
        material = ai_study.collect(self.subject_var.get())
        records = material.lectures + material.unsupported
        if [r["path"] for r in records] == [r["path"] for r in self.lecture_records]:
            return
        self.lecture_records = records
        self.picker.set_lectures(records)

    def save(self):
        title = self.title_var.get().strip()
        if not title:
            messagebox.showerror("Missing title", "Please enter a title.", parent=self)
            return
        subject = self.subject_var.get().strip()
        time_text = self.time_var.get().strip()
        try:
            if time_text in ("", "23:59"):
                due = self.due_picker.date  # a plain day: due at 23:59
            else:
                due = timeleft.parse_input(f"{self.due_picker.date.isoformat()} {time_text}")
        except ValueError:
            messagebox.showerror(
                "Wrong time", "Write the time like 14:30 or 14:30:15.", parent=self
            )
            return
        if self.item:
            deadlines.update_deadline(self.item["id"], title, subject, due)
        else:
            deadlines.add_deadline(title, subject, due)
        subjects.add_subject(subject)
        self.on_saved()
        self.destroy()


class ExamDialog(tk.Toplevel):
    """Form for adding an exam with its lectures and topics."""

    def __init__(self, parent, on_saved):
        super().__init__(parent)
        self.on_saved = on_saved
        self.title("Add exam")
        self.resizable(False, False)
        self.transient(parent)
        self.geometry(f"+{parent.winfo_x() + 20}+{parent.winfo_y() + 20}")

        pad = {"padx": 10, "pady": 5}

        ttk.Label(self, text="Subject").grid(row=0, column=0, sticky="w", **pad)
        self.subject_var = tk.StringVar()
        subject_box = ttk.Combobox(
            self, textvariable=self.subject_var, values=subjects.list_subjects(), width=27
        )
        subject_box.grid(row=0, column=1, **pad)

        ttk.Label(self, text="Exam date").grid(row=1, column=0, sticky="w", **pad)
        self.date_picker = DatePicker(self)
        self.date_picker.grid(row=1, column=1, sticky="w", **pad)

        ttk.Label(self, text="Lectures").grid(row=2, column=0, sticky="nw", **pad)
        lecture_frame = ttk.Frame(self)
        lecture_frame.grid(row=2, column=1, sticky="ew", **pad)
        self.lecture_records: list[dict] = []
        self.picker = LecturePicker(lecture_frame, height=6)
        self.picker.pack(fill="both", expand=True)
        subject_box.bind("<<ComboboxSelected>>", lambda e: self.fill_lectures())
        subject_box.bind("<FocusOut>", lambda e: self.fill_lectures())

        ttk.Label(self, text="Other topics").grid(row=4, column=0, sticky="nw", **pad)
        self.topics_text = tk.Text(self, width=30, height=3, wrap="word")
        self.topics_text.grid(row=4, column=1, sticky="w", **pad)
        ttk.Label(self, text="Optional. One per line, or separated by commas").grid(
            row=5, column=1, sticky="w", padx=10
        )

        buttons = ttk.Frame(self)
        buttons.grid(row=6, column=0, columnspan=2, pady=10)
        widgets.Button(buttons, text="Save", style="Accent.TButton", command=self.save).pack(
            side="left", padx=5
        )
        widgets.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=5)

        subject_box.focus()
        self.bind("<Escape>", lambda event: self.destroy())
        theme.style_titlebar(self)
        self.apply_colors()

    def apply_colors(self):
        p = theme.palette()
        self.topics_text.configure(bg=p["field"], fg=p["fg"], insertbackground=p["fg"])

    def fill_lectures(self):
        """Show the downloaded lectures of the typed subject."""
        material = ai_study.collect(self.subject_var.get())
        records = material.lectures + material.unsupported
        if [r["path"] for r in records] == [r["path"] for r in self.lecture_records]:
            return
        self.lecture_records = records
        self.lecture_list.delete(0, "end")
        for record in records:
            label = f"{record['section']} - {record['name']}" if record["section"] else record["name"]
            self.lecture_list.insert("end", label)
        self.lecture_hint.configure(
            text="Click the lectures to study for this exam."
            if records
            else "No downloaded lectures for this subject yet."
        )

    def save(self):
        subject = self.subject_var.get().strip()
        if not subject:
            messagebox.showerror("Missing subject", "Please enter a subject.", parent=self)
            return
        topics = exams.parse_topics(self.topics_text.get("1.0", "end"))
        chosen = self.picker.checked_paths()
        if not topics and not chosen:
            messagebox.showerror(
                "Nothing to study", "Choose lectures or add at least one topic.", parent=self
            )
            return
        exams.add_exam(subject, self.date_picker.date, topics, chosen)
        subjects.add_subject(subject)
        self.on_saved()
        self.destroy()


class App(tk.Tk):
    """Main window with three tabs: Deadlines, Exams and PDF tools."""

    def __init__(self):
        super().__init__()
        self.title("study-kit")

        self._refresh_job = None
        self.theme_mode = theme.get_mode()
        self.theme_name = theme.apply(self, self.theme_mode)

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True)
        self.deadlines_tab = ttk.Frame(self.notebook)
        self.exams_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.deadlines_tab, text="Deadlines")
        self.notebook.add(self.exams_tab, text="Exams")
        self.pdf_tab = PdfPanel(self.notebook)
        self.notebook.add(self.pdf_tab, text="PDF tools")
        self.news_tab = ttk.Frame(self.notebook)
        self.notebook.add(self.news_tab, text="Announcements")
        self.ai_tab = AiPanel(self.notebook)
        self.notebook.add(self.ai_tab, text="AI Study")

        if sys.platform == "darwin":  # macOS hands moodlemobile://... to the running app
            self.createcommand("::tk::mac::LaunchURL", self.got_school_url)

        self.build_menu()
        self.build_deadlines_tab()
        self.build_exams_tab()
        self.build_news_tab()
        self.build_footer()
        self.apply_theme_colors()
        for tree in (self.tree, self.exam_tree, self.news_tree):
            widgets.RowHover(tree)  # highlight the row under the mouse

        self.refresh()
        self.refresh_exams()
        self.refresh_announcements()
        self.fit_window()
        self.after(2000, self.check_reminders)  # first reminder check shortly after start
        self.after(5000, self.poll_theme)  # follow the Windows theme
        self.row_due = {}  # table row -> due text, for the live countdown
        self.after(1000, self.tick_countdown)
        self.autosync = school_panel.AutoSync(self, self.set_sync_status, self.after_sync)

    def fit_window(self):
        """Open big enough to show every button, centered, and never larger than the screen."""
        self.update_idletasks()
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        width = min(max(theme.px(1000), self.winfo_reqwidth()), int(screen_width * 0.92))
        height = min(max(theme.px(700), self.winfo_reqheight()), int(screen_height * 0.88))
        left = max(0, (screen_width - width) // 2)
        top = max(0, (screen_height - height) // 3)
        self.geometry(f"{width}x{height}+{left}+{top}")
        self.minsize(min(theme.px(860), width), min(theme.px(560), height))

    def build_menu(self):
        """The File menu. On Windows it is a bar we draw ourselves, so it can follow the theme
        (the built-in Windows menu bar is always light). On macOS the system menu bar is used."""
        self.menu_bar = None
        if sys.platform == "darwin":
            menubar = tk.Menu(self)
            file_menu = tk.Menu(menubar, tearoff=False)
            menubar.add_cascade(label="File", menu=file_menu)
            self.configure(menu=menubar)
        else:
            self.menu_bar = tk.Frame(self, borderwidth=0, highlightthickness=0)
            self.menu_bar.pack(side="top", fill="x", before=self.notebook)
            self.file_button = tk.Menubutton(
                self.menu_bar,
                text="File",
                borderwidth=0,
                highlightthickness=0,
                relief="flat",
                padx=theme.px(14),
                pady=theme.px(5),
            )
            self.file_button.pack(side="left")
            file_menu = tk.Menu(
                self.file_button, tearoff=False, borderwidth=0, activeborderwidth=0, relief="flat"
            )
            self.file_button.configure(menu=file_menu)
        self.file_menu = file_menu
        file_menu.add_command(label="Export backup...", command=self.export_backup)
        file_menu.add_command(label="Import backup...", command=self.import_backup)
        file_menu.add_separator()
        file_menu.add_command(label="Export calendar (.ics)...", command=self.export_calendar)
        file_menu.add_separator()
        file_menu.add_command(label="School account...", command=self.open_school)
        file_menu.add_command(label="Calendar links (any school)...", command=self.open_calendar_links)
        file_menu.add_command(label="Choose courses...", command=self.choose_courses)
        file_menu.add_command(label="Sync with school now", command=self.sync_now)
        file_menu.add_command(label="Open lectures folder", command=lambda: self.open_lectures(""))

    # ---------- School site ----------

    def got_school_url(self, *addresses):
        """macOS: the browser finished the school login and opened moodlemobile://token=...

        The login window is waiting for the saved login, exactly like on Windows."""
        for address in addresses:
            if not str(address).startswith(f"{moodle.URL_SCHEME}://"):
                continue
            try:
                sync.finish_browser_login(str(address))
            except moodle.MoodleError as error:
                messagebox.showerror("School account", str(error), parent=self)
                return
            self.lift()
            self.focus_force()

    def open_school(self):
        school_panel.SchoolDialog(self, on_login=self.choose_courses)

    def open_calendar_links(self):
        school_panel.CalendarDialog(self, on_changed=self.sync_now)

    def choose_courses(self):
        school_panel.CoursesDialog(self, on_saved=self.sync_now)

    def open_lectures(self, subject: str):
        """Open the folder with this subject's lecture files (or all of them)."""
        try:
            sync.open_folder(sync.course_folder(subject))
        except OSError as error:
            messagebox.showerror("Lectures", f"Could not open the folder: {error}", parent=self)

    def row_menu(self, event, tree, kind):
        """Right-click menu for a deadline or exam row."""
        row = tree.identify_row(event.y)
        if not row:
            return
        tree.selection_set(row)
        values = tree.item(row, "values")
        subject = values[3]
        menu = tk.Menu(self, tearoff=False)
        label = f"Open lectures: {subject}" if subject else "Open lectures folder"
        menu.add_command(label=label, command=lambda: self.open_lectures(subject))
        if kind == "deadline":
            item = self.find_deadline(int(values[0]))
            if item and item.get("url"):
                kind = moodle.display_kind(item.get("kind", ""))
                label = "Watch video" if kind == "Video" else f"Open {kind.lower() or 'item'}"
                menu.add_command(
                    label=f"{label} on school site", command=lambda: webbrowser.open(item["url"])
                )
            menu.add_separator()
            menu.add_command(label="Edit...", command=lambda: self.edit_deadline(item))
            if item and item["done"]:
                menu.add_command(label="Restore", command=self.restore_selected)
            else:
                menu.add_command(label="Mark done", command=self.mark_selected_done)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def find_deadline(self, deadline_id: int):
        for item in deadlines.list_deadlines(include_done=True):
            if item["id"] == deadline_id:
                return item
        return None

    def edit_deadline(self, item):
        if item:
            AddDialog(self, on_saved=self.refresh, item=item)

    def lectures_for_selection(self):
        selection = self.tree.selection()
        subject = self.tree.item(selection[0], "values")[3] if selection else ""
        self.open_lectures(subject)

    def sync_now(self):
        self.autosync.start()

    def set_sync_status(self, text):
        if text.endswith("some parts could not be read"):
            text += " (click for details)"
        self.sync_status.configure(text=text)

    def show_sync_problems(self, event=None):
        problems = sync.last_problems()
        if not problems:
            return
        messagebox.showinfo(
            "What the last sync could not read",
            "\n\n".join(f"• {p}" for p in problems[:10]),
            parent=self,
        )

    def after_sync(self):
        self.refresh()
        self.refresh_announcements()

    def tick_countdown(self):
        """Update the 'Left' column every second. Only text changes, nothing is rebuilt."""
        if not self.show_archive.get():
            now = datetime.now()
            for row, due in self.row_due.items():
                if not self.tree.exists(row):
                    continue
                left, tag = timeleft.short_countdown(due, now)
                self.tree.set(row, "left", left)
                old_tags = tuple(self.tree.item(row, "tags"))
                kept = tuple(t for t in old_tags if t not in ("overdue", "soon"))
                new_tags = kept + ((tag,) if tag else ())
                if set(new_tags) != set(old_tags):  # e.g. it just became overdue
                    self.tree.item(row, tags=new_tags)
        self.after(1000, self.tick_countdown)

    def export_backup(self):
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export backup",
            defaultextension=".json",
            initialfile=f"study-kit-backup-{date.today().isoformat()}.json",
            filetypes=[("Backup files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            counts = backup.export_data(path)
        except backup.BackupError as error:
            messagebox.showerror("Export backup", str(error), parent=self)
            return
        messagebox.showinfo(
            "Export backup",
            f"Saved {counts['deadlines']} deadlines and {counts['exams']} exams.",
            parent=self,
        )

    def import_backup(self):
        path = filedialog.askopenfilename(
            parent=self,
            title="Import backup",
            filetypes=[("Backup files", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        choice = messagebox.askyesnocancel(
            "Import backup",
            "Merge the backup with your current data?\n\n"
            "Yes: add what is new and keep everything you have\n"
            "No: replace all your data with the backup\n"
            "Cancel: do nothing",
            parent=self,
        )
        if choice is None:
            return
        replace = not choice
        if replace and not messagebox.askyesno(
            "Replace all data",
            "This replaces all your deadlines and exams.\n"
            "A copy of your current data file is kept next to it.\n\nContinue?",
            parent=self,
        ):
            return
        try:
            result = backup.import_data(path, replace=replace)
        except backup.BackupError as error:
            messagebox.showerror("Import backup", str(error), parent=self)
            return
        self.refresh()
        self.refresh_exams()
        self.refresh_announcements()
        messagebox.showinfo(
            "Import backup",
            f"Imported {result['deadlines']} deadlines and {result['exams']} exams "
            f"({result['skipped']} were already there).",
            parent=self,
        )

    def export_calendar(self):
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export calendar",
            defaultextension=".ics",
            initialfile="study-kit.ics",
            filetypes=[("Calendar files", "*.ics"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            count = ics.export_ics(path)
        except OSError as error:
            messagebox.showerror(
                "Export calendar", f"Could not save the file:\n{error}", parent=self
            )
            return
        messagebox.showinfo(
            "Export calendar",
            f"Saved {count} events.\nOpen the file, or import it in Google Calendar, Outlook or "
            "Apple Calendar. Finished deadlines are left out.",
            parent=self,
        )

    def build_footer(self):
        footer = ttk.Frame(self)
        footer.pack(fill="x", padx=10, pady=(0, 8))
        self.theme_var = tk.StringVar(value=self.theme_mode.capitalize())
        box = ttk.Combobox(
            footer,
            textvariable=self.theme_var,
            values=["System", "Light", "Dark"],
            state="readonly",
            width=8,
        )
        box.pack(side="right")
        ttk.Label(footer, text="Theme:").pack(side="right", padx=(0, 5))
        box.bind("<<ComboboxSelected>>", self.change_theme)
        self.sync_status = ttk.Label(footer, text="", cursor="hand2")
        self.sync_status.pack(side="left")
        self.sync_status.bind("<Button-1>", self.show_sync_problems)

    def change_theme(self, event=None):
        self.theme_mode = self.theme_var.get().lower()
        theme.set_mode(self.theme_mode)
        self.reapply_theme()

    def reapply_theme(self):
        self.theme_name = theme.apply(self, self.theme_mode)
        widgets.restyle_all_buttons()
        self.apply_theme_colors()

    def apply_theme_colors(self):
        """Colors that ttk styles can't set: row tags, cards, and the plan text box."""
        p = theme.palette()
        self.ai_tab.apply_colors()
        for tree in (self.tree, self.exam_tree):
            tree.tag_configure("overdue", foreground=p["overdue"])
            tree.tag_configure("soon", foreground=p["soon"])
            tree.tag_configure("finished", foreground=p["finished"])
            tree.tag_configure(widgets.HOVER_TAG, background=p["hover"])
        if self.menu_bar is not None:
            self.menu_bar.configure(bg=p["bar"])
            self.file_button.configure(
                bg=p["bar"], fg=p["fg"], activebackground=p["hover"], activeforeground=p["fg"]
            )
            self.file_menu.configure(
                bg=p["field"], fg=p["fg"], activebackground=p["accent"], activeforeground="#ffffff"
            )
        for card in self.cards:
            card.configure(
                bg=p["field"], highlightbackground=p["border"], highlightcolor=p["border"]
            )
        self.news_text.configure(
            bg=p["field"],
            fg=p["fg"],
            insertbackground=p["fg"],
            selectbackground=p["select"],
            selectforeground=p["select_fg"],
        )

    def poll_theme(self):
        """In System mode, check the Windows setting again every few seconds."""
        if self.theme_mode == "system":
            if theme.resolve_name("system", theme.system_is_dark()) != self.theme_name:
                self.reapply_theme()
        self.after(5000, self.poll_theme)

    def setup_columns(self, tree, columns):
        """columns: (name, heading, width at 96 DPI, stretches with the window)."""
        for name, text, width, stretch in columns:
            tree.heading(name, text=text)
            tree.column(
                name, width=theme.px(width), minwidth=theme.px(40), anchor="w", stretch=stretch
            )

    # ---------- Deadlines tab ----------

    def build_deadlines_tab(self):
        # summary cards
        summary = ttk.Frame(self.deadlines_tab)
        summary.pack(fill="x", padx=10, pady=(10, 0))
        self.cards = []
        self.card_values = {}
        card_specs = [
            ("overdue", "Overdue", "Danger.CardValue.TLabel"),
            ("week", "Due in the next 7 days", "Warn.CardValue.TLabel"),
            ("finished", "Finished", "Quiet.CardValue.TLabel"),
        ]
        for column, (key, caption, value_style) in enumerate(card_specs):
            summary.columnconfigure(column, weight=1, uniform="cards")
            card = tk.Frame(summary, highlightthickness=1)
            right_gap = theme.px(10) if column < len(card_specs) - 1 else 0
            card.grid(row=0, column=column, sticky="ew", padx=(0, right_gap))
            value = ttk.Label(card, text="0", style=value_style)
            value.pack(anchor="w", padx=theme.px(14), pady=(theme.px(8), 0))
            ttk.Label(card, text=caption, style="CardCaption.TLabel").pack(
                anchor="w", padx=theme.px(14), pady=(0, theme.px(8))
            )
            self.cards.append(card)
            self.card_values[key] = value

        # search box and subject filter
        filters = ttk.Frame(self.deadlines_tab)
        filters.pack(fill="x", padx=10, pady=(theme.px(10), 0))
        ttk.Label(filters, text="Search").pack(side="left")
        self.search_var = tk.StringVar()
        ttk.Entry(filters, textvariable=self.search_var, width=24).pack(side="left", padx=(5, 15))
        ttk.Label(filters, text="Subject").pack(side="left")
        self.subject_filter = tk.StringVar(value=ALL_SUBJECTS)
        self.subject_box = ttk.Combobox(
            filters,
            textvariable=self.subject_filter,
            values=[ALL_SUBJECTS],
            state="readonly",
            width=18,
        )
        self.subject_box.pack(side="left", padx=(5, 15))
        widgets.Button(filters, text="Clear", command=self.clear_filters).pack(side="left")
        self.search_var.trace_add("write", lambda *args: self.refresh_soon())
        self.subject_box.bind("<<ComboboxSelected>>", lambda event: self.refresh())

        # deadlines table
        columns = ("id", "due", "left", "subject", "title", "kind")
        self.tree = ttk.Treeview(
            self.deadlines_tab, columns=columns, show="headings", selectmode="browse"
        )
        self.setup_columns(
            self.tree,
            [
                ("id", "ID", 44, False),
                ("due", "Due", 140, False),
                ("left", "Left", 110, False),
                ("subject", "Subject", 190, True),
                ("title", "Title", 330, True),
                ("kind", "Type", 130, False),
            ],
        )
        self.tree.column("id", anchor="center")
        self.tree.pack(fill="both", expand=True, padx=10, pady=(theme.px(10), 0))
        self.tree.bind("<Double-1>", self.open_edit)
        right_click = "<Button-2>" if sys.platform == "darwin" else "<Button-3>"
        self.tree.bind(right_click, lambda event: self.row_menu(event, self.tree, "deadline"))
        self.empty_label = ttk.Label(self.tree, style="Empty.TLabel", justify="center")

        self.show_archive = tk.BooleanVar(value=False)

        bar = ttk.Frame(self.deadlines_tab)
        bar.pack(fill="x", padx=10, pady=10)
        gap, group_gap = theme.px(6), theme.px(18)
        # what you do with a deadline | where its material is | removing it
        groups = [
            [
                ("Add deadline", "Accent.TButton", self.open_add),
                ("Done", "Success.TButton", self.mark_selected_done),
                ("Restore", None, self.restore_selected),
            ],
            [
                ("Open on eCampus", None, self.open_selected_online),
                ("Lectures", None, self.lectures_for_selection),
            ],
            [("Delete", "Danger.TButton", self.delete_selected)],
        ]
        for number, group in enumerate(groups):
            for index, (text, style, command) in enumerate(group):
                left = group_gap if number and index == 0 else (gap if index else 0)
                options = {"style": style} if style else {}
                widgets.Button(bar, text=text, command=command, **options).pack(
                    side="left", padx=(left, 0)
                )
        ttk.Checkbutton(
            bar, text="Show archive", variable=self.show_archive, command=self.refresh
        ).pack(side="right")
        if autostart.supported():
            self.autostart_var = tk.BooleanVar(value=autostart.is_enabled())
            ttk.Checkbutton(
                bar,
                text="Start with Windows",
                variable=self.autostart_var,
                command=self.toggle_autostart,
            ).pack(side="right", padx=10)
        self.notify_var = tk.BooleanVar(value=reminders.is_enabled())
        ttk.Checkbutton(
            bar, text="Notify", variable=self.notify_var, command=self.toggle_notify
        ).pack(side="right")

    def open_selected_online(self):
        """Open the selected assignment, quiz or video itself on the school site."""
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Open", "Select a deadline first.", parent=self)
            return
        item = self.find_deadline(int(self.tree.item(selection[0], "values")[0]))
        if item and item.get("url"):
            webbrowser.open(item["url"])
        else:
            messagebox.showinfo(
                "Open", "This deadline was added by you, so it has no school page.", parent=self
            )

    def open_add(self):
        AddDialog(self, on_saved=self.refresh)

    def open_edit(self, event):
        row = self.tree.identify_row(event.y)
        if not row:
            return  # double-click on the header or on empty space
        if self.tree.identify_column(event.x) == "#4":  # the Subject column
            self.open_lectures(self.tree.item(row, "values")[3])
            return
        deadline_id = int(self.tree.item(row, "values")[0])
        if self.tree.identify_column(event.x) in ("#5", "#6"):  # Title or Type: open the item
            item = self.find_deadline(deadline_id)
            if item and item.get("url"):
                webbrowser.open(item["url"])
                return
        for item in deadlines.list_deadlines(include_done=True):
            if item["id"] == deadline_id:
                AddDialog(self, on_saved=self.refresh, item=item)
                return

    def toggle_notify(self):
        reminders.set_enabled(self.notify_var.get())

    def check_reminders(self):
        reminders.check_and_notify(notifier.send)
        self.after(3_600_000, self.check_reminders)  # check again in one hour

    def toggle_autostart(self):
        wanted = self.autostart_var.get()
        try:
            if wanted:
                autostart.enable()
            else:
                autostart.disable()
        except OSError as error:
            self.autostart_var.set(not wanted)  # put the checkbox back
            messagebox.showerror("Auto-start", f"Could not change the setting:\n{error}")

    def selected_id(self):
        """ID of the highlighted row, or None (with a hint) if nothing is selected."""
        selection = self.tree.selection()
        if not selection:
            messagebox.showinfo("Nothing selected", "Click a row first.")
            return None
        return int(self.tree.item(selection[0], "values")[0])

    def mark_selected_done(self):
        deadline_id = self.selected_id()
        if deadline_id is None:
            return
        deadlines.mark_done(deadline_id)
        self.refresh()

    def restore_selected(self):
        deadline_id = self.selected_id()
        if deadline_id is None:
            return
        deadlines.restore_deadline(deadline_id)
        self.refresh()

    def delete_selected(self):
        deadline_id = self.selected_id()
        if deadline_id is None:
            return
        if messagebox.askyesno("Delete", "Delete this deadline permanently?"):
            deadlines.delete_deadline(deadline_id)
            self.refresh()

    def refresh_soon(self):
        """Refresh the table shortly after the last key press, not after every single key."""
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
        self._refresh_job = self.after(150, self._refresh_now)

    def _refresh_now(self):
        self._refresh_job = None
        self.refresh()

    def clear_filters(self):
        self.search_var.set("")
        self.subject_filter.set(ALL_SUBJECTS)
        self.refresh()

    def update_subject_choices(self):
        """Fill the subject dropdown from the deadlines; reset it if the chosen one is gone."""
        choices = [ALL_SUBJECTS] + deadlines.used_subjects()
        self.subject_box.configure(values=choices)
        if self.subject_filter.get() not in choices:
            self.subject_filter.set(ALL_SUBJECTS)

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        self.row_due = {}

        self.update_subject_choices()
        query = self.search_var.get()
        chosen = self.subject_filter.get()
        subject = "" if chosen == ALL_SUBJECTS else chosen
        filtering = bool(query.strip() or subject)

        if self.show_archive.get():
            self.title("study-kit - archive")
            for item in deadlines.filter_items(deadlines.list_finished(), query, subject):
                self.tree.insert(
                    "",
                    "end",
                    values=(
                        item["id"],
                        timeleft.due_text(item["due"]),
                        "finished",
                        item["subject"],
                        item["title"],
                        type_text(item.get("kind", "")),
                    ),
                    tags=("finished",),
                )
            empty_text = "The archive is empty.\nFinished deadlines appear here."
        else:
            self.title("study-kit")
            for item in deadlines.filter_items(deadlines.list_deadlines(), query, subject):
                left, tag = timeleft.short_countdown(item["due"])
                tags = (tag,) if tag else ()
                row = self.tree.insert(
                    "",
                    "end",
                    values=(
                        item["id"],
                        timeleft.due_text(item["due"]),
                        left,
                        item["subject"],
                        item["title"],
                        type_text(item.get("kind", "")),
                    ),
                    tags=tags,
                )
                self.row_due[row] = item["due"]
            empty_text = "No deadlines yet.\nClick Add deadline to create your first one."

        if filtering:
            empty_text = "No deadlines match this filter.\nClick Clear to see them all."

        if self.tree.get_children():
            self.empty_label.place_forget()
        else:
            self.empty_label.configure(text=empty_text)
            self.empty_label.place(relx=0.5, rely=0.5, anchor="center")

        counts = deadlines.summary()
        for key, label in self.card_values.items():
            label.configure(text=str(counts[key]))

    # ---------- Exams tab ----------

    def build_exams_tab(self):
        top = ttk.Frame(self.exams_tab)
        top.pack(fill="both", expand=True, padx=10, pady=(10, 0))

        columns = ("id", "date", "left", "subject", "topics")
        self.exam_tree = ttk.Treeview(
            top, columns=columns, show="headings", selectmode="browse", height=6
        )
        self.setup_columns(
            self.exam_tree,
            [
                ("id", "ID", 40, False),
                ("date", "Exam date", 110, False),
                ("left", "Left", 100, False),
                ("subject", "Subject", 260, True),
                ("topics", "Items", 80, False),
            ],
        )
        self.exam_tree.pack(fill="x")
        self.exam_tree.bind("<<TreeviewSelect>>", self.show_plan)
        right_click = "<Button-2>" if sys.platform == "darwin" else "<Button-3>"
        self.exam_tree.bind(right_click, lambda event: self.row_menu(event, self.exam_tree, "exam"))
        self.exam_tree.bind("<Double-1>", self.open_exam_lectures)
        self.exam_empty_label = ttk.Label(
            self.exam_tree,
            text="No exams yet.\nClick Add exam to plan your first one.",
            style="Empty.TLabel",
            justify="center",
        )

        ttk.Label(top, text="Study plan", style="Heading.TLabel").pack(anchor="w", pady=(10, 0))
        ttk.Label(top, text="Select a day and press Study with AI to prepare just that day.").pack(
            anchor="w", pady=(0, 2)
        )
        plan_frame = ttk.Frame(top)
        plan_frame.pack(fill="both", expand=True)
        self.plan_tree = ttk.Treeview(
            plan_frame, columns=("day", "study"), show="headings", selectmode="browse", height=8
        )
        self.plan_tree.heading("day", text="Day")
        self.plan_tree.heading("study", text="Study")
        self.plan_tree.column("day", width=theme.px(110), stretch=False)
        self.plan_tree.column("study", width=theme.px(500))
        plan_scroll = ttk.Scrollbar(plan_frame, command=self.plan_tree.yview)
        self.plan_tree.configure(yscrollcommand=plan_scroll.set)
        plan_scroll.pack(side="right", fill="y")
        self.plan_tree.pack(side="left", fill="both", expand=True)
        self.plan_tree.bind("<Double-1>", lambda event: self.study_selected_exam())
        self.plan_days: dict[str, list] = {}  # plan row -> lecture files of that day

        bar = ttk.Frame(self.exams_tab)
        bar.pack(fill="x", padx=10, pady=10)
        widgets.Button(
            bar, text="Add exam", style="Accent.TButton", command=self.open_add_exam
        ).pack(side="left")
        widgets.Button(
            bar, text="Delete exam", style="Danger.TButton", command=self.delete_selected_exam
        ).pack(side="left", padx=5)
        widgets.Button(bar, text="Study with AI", command=self.study_selected_exam).pack(
            side="right"
        )

    # ---------- Announcements tab ----------

    def build_news_tab(self):
        pane = ttk.Panedwindow(self.news_tab, orient="vertical")
        pane.pack(fill="both", expand=True, padx=10, pady=10)
        top = ttk.Frame(pane)
        filters = ttk.Frame(top)
        filters.pack(fill="x", pady=(0, 6))
        ttk.Label(filters, text="Subject:").pack(side="left")
        self.news_course = tk.StringVar(value=ALL_SUBJECTS)
        self.news_course_box = ttk.Combobox(
            filters,
            textvariable=self.news_course,
            values=[ALL_SUBJECTS],
            state="readonly",
            width=28,
        )
        self.news_course_box.pack(side="left", padx=5)
        self.news_course_box.bind("<<ComboboxSelected>>", lambda e: self.refresh_announcements())
        columns = ("time", "course", "board", "title")
        self.news_tree = ttk.Treeview(
            top, columns=columns, show="headings", selectmode="browse", height=6
        )
        self.setup_columns(
            self.news_tree,
            [
                ("time", "Date", 130, False),
                ("course", "Course", 190, True),
                ("board", "Board", 110, False),
                ("title", "Title", 360, True),
            ],
        )
        self.news_tree.pack(fill="both", expand=True)
        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")
        self.news_tree.tag_configure("unread", font=bold)
        self.news_tree.bind("<<TreeviewSelect>>", self.show_announcement)
        self.news_tree.bind("<Double-1>", self.open_announcement)
        self.news_empty = ttk.Label(
            self.news_tree,
            style="Empty.TLabel",
            justify="center",
            text="No announcements yet.\nConnect your school in File > School account.",
        )
        pane.add(top, weight=2)

        bottom = ttk.Frame(pane)
        text_frame = ttk.Frame(bottom)
        text_frame.pack(fill="both", expand=True, pady=(8, 0))
        self.news_text = tk.Text(text_frame, height=12, wrap="word", borderwidth=0, padx=8, pady=6)
        news_scroll = ttk.Scrollbar(text_frame, command=self.news_text.yview)
        self.news_text.configure(yscrollcommand=news_scroll.set)
        news_scroll.pack(side="right", fill="y")
        self.news_text.pack(side="left", fill="both", expand=True)
        self.news_text.configure(state="disabled")
        bar = ttk.Frame(bottom)
        bar.pack(fill="x", pady=(8, 0))
        widgets.Button(bar, text="Open on school site", command=self.open_announcement).pack(
            side="left"
        )
        widgets.Button(bar, text="Mark all read", command=self.mark_all_read).pack(
            side="left", padx=5
        )
        pane.add(bottom, weight=3)
        self.news_pane = pane
        self.news_pane_set = False
        pane.bind("<Configure>", self.place_news_divider)
        self.news_by_row = {}
        self.news_photos = []

    def place_news_divider(self, event=None):
        """Once, give the post (and its pictures) the larger part of the tab."""
        height = self.news_pane.winfo_height()
        if not self.news_pane_set and height > 300:
            self.news_pane_set = True
            self.news_pane.sashpos(0, int(height * 0.38))

    def refresh_announcements(self):
        for row in self.news_tree.get_children():
            self.news_tree.delete(row)
        self.news_by_row = {}
        every = sync.list_announcements()
        courses = sorted({item["course"] for item in every})
        self.news_course_box.configure(values=[ALL_SUBJECTS] + courses)
        if self.news_course.get() not in courses:
            self.news_course.set(ALL_SUBJECTS)
        chosen = self.news_course.get()
        items = [i for i in every if chosen == ALL_SUBJECTS or i["course"] == chosen]
        for item in items:
            when = item["time"].replace("T", " ")[:16]
            row = self.news_tree.insert(
                "",
                "end",
                values=(
                    when,
                    item["course"],
                    item.get("board", ""),
                    ("● " if not item.get("read") else "") + item["title"],
                ),
                tags=() if item.get("read") else ("unread",),
            )
            self.news_by_row[row] = item
        if items:
            self.news_empty.place_forget()
        else:
            problem = sync.announcement_problem()
            if problem:
                text = f"Announcements could not be read:\n{problem}"
            elif every:
                text = "No announcements for this subject."
            else:
                text = "No announcements yet.\nConnect your school in File > School account."
            self.news_empty.configure(text=text, wraplength=theme.px(520))
            self.news_empty.place(relx=0.5, rely=0.4, anchor="center")
        unread = sum(1 for item in every if not item.get("read"))
        title = f"Announcements ({unread})" if unread else "Announcements"
        self.notebook.tab(self.news_tab, text=title)

    def selected_announcement(self):
        selection = self.news_tree.selection()
        return self.news_by_row.get(selection[0]) if selection else None

    def show_announcement(self, event=None):
        item = self.selected_announcement()
        if item is None:
            return
        header = f"{item['title']}\n{item['course']}  ·  {item.get('author', '')}\n\n"
        self.news_text.configure(state="normal")
        self.news_text.delete("1.0", "end")
        self.news_text.insert(
            "1.0", header + (item.get("text") or ("" if item.get("images") else "(no text)"))
        )
        self.show_announcement_images(item)
        self.news_text.configure(state="disabled")
        if not item.get("read"):
            sync.mark_read([item["source"]])
            item["read"] = True
            row = self.news_tree.selection()[0]
            self.news_tree.item(row, tags=())
            self.news_tree.set(row, "title", item["title"])
            unread = sync.unread_count()
            self.notebook.tab(
                self.news_tab, text=f"Announcements ({unread})" if unread else "Announcements"
            )

    def show_announcement_images(self, item):
        """Put the pictures of the post under its text. A picture that cannot be shown is a link."""
        text = self.news_text
        self.news_photos = []  # Tk shows a picture only while something here keeps it
        files = {f["url"]: f["path"] for f in item.get("image_files", [])}
        width = max(200, text.winfo_width() - 40)
        for number, url in enumerate(item.get("images", []), 1):
            text.insert("end", "\n\n")
            path = files.get(url)
            photo = pictures.load_photo(path, width, master=self) if path else None
            if photo is not None:
                self.news_photos.append(photo)
                text.image_create("end", image=photo)
                tag = f"img{number}"
                text.tag_add(tag, "end-2c", "end-1c")
                text.tag_bind(tag, "<Button-1>", lambda e, p=path: pictures.open_file(p))
                text.tag_bind(tag, "<Enter>", lambda e: text.configure(cursor="hand2"))
                text.tag_bind(tag, "<Leave>", lambda e: text.configure(cursor=""))
            else:
                label = f"Picture {number} (click to open)"
                start = text.index("end-1c")
                text.insert("end", label)
                tag = f"link{number}"
                text.tag_add(tag, start, "end-1c")
                text.tag_configure(tag, foreground=theme.palette()["accent"], underline=True)
                text.tag_bind(tag, "<Button-1>", lambda e, u=url: webbrowser.open(u))
                text.tag_bind(tag, "<Enter>", lambda e: text.configure(cursor="hand2"))
                text.tag_bind(tag, "<Leave>", lambda e: text.configure(cursor=""))

    def open_announcement(self, event=None):
        item = self.selected_announcement()
        if item and item.get("url"):
            webbrowser.open(item["url"])

    def mark_all_read(self):
        sync.mark_read()
        self.refresh_announcements()

    def open_exam_lectures(self, event):
        """Double-click an exam to open the lecture files of its subject."""
        row = self.exam_tree.identify_row(event.y)
        if row:
            self.open_lectures(self.exam_tree.item(row, "values")[3])

    def open_add_exam(self):
        ExamDialog(self, on_saved=self.refresh_exams)

    def selected_exam_id(self):
        selection = self.exam_tree.selection()
        if not selection:
            return None
        return int(self.exam_tree.item(selection[0], "values")[0])

    def study_selected_exam(self):
        """Open AI Study with the exam's subject, and the lectures of the selected day (or of the
        whole exam when no day is selected) already picked."""
        selection = self.exam_tree.selection()
        if not selection:
            messagebox.showinfo("No exam selected", "Select an exam first.")
            return
        exam_id = int(self.exam_tree.item(selection[0], "values")[0])
        exam = next(e for e in exams.list_exams() if e["id"] == exam_id)
        lectures = exam.get("lectures")
        day = self.plan_tree.selection()
        if day and day[0] in self.plan_days:  # a day of the plan is selected: just its lectures
            lectures = self.plan_days[day[0]]
        self.notebook.select(self.ai_tab)
        self.ai_tab.choose_subject(exam["subject"], lectures)

    def delete_selected_exam(self):
        exam_id = self.selected_exam_id()
        if exam_id is None:
            messagebox.showinfo("Nothing selected", "Click an exam first.")
            return
        if messagebox.askyesno("Delete", "Delete this exam permanently?"):
            exams.delete_exam(exam_id)
            self.refresh_exams()
        self.refresh_announcements()

    def refresh_exams(self):
        for row in self.exam_tree.get_children():
            self.exam_tree.delete(row)
        today = date.today()
        for exam in exams.list_exams():
            left, tag = timeleft.exam_label(timeleft.days_until(exam["date"], today))
            tags = (tag,) if tag else ()
            self.exam_tree.insert(
                "",
                "end",
                values=(exam["id"], exam["date"], left, exam["subject"], len(exams.plan_items(exam))),
                tags=tags,
            )
        if self.exam_tree.get_children():
            self.exam_empty_label.place_forget()
        else:
            self.exam_empty_label.place(relx=0.5, rely=0.5, anchor="center")
        self.show_plan()

    def set_plan_text(self, text):
        """Show a message instead of a plan."""
        self.plan_tree.delete(*self.plan_tree.get_children())
        self.plan_days = {}
        self.plan_tree.insert("", "end", iid="message", values=("", text))

    def show_plan(self, event=None):
        exam_id = self.selected_exam_id()
        if exam_id is None:
            self.set_plan_text("Select an exam to see its study plan.")
            return
        for exam in exams.list_exams():
            if exam["id"] == exam_id:
                exam_date = date.fromisoformat(exam["date"])
                plan = exams.make_plan(exams.plan_entries(exam), exam_date)
                if not plan:
                    self.set_plan_text("No plan: the exam is today or has passed.")
                    return
                self.plan_tree.delete(*self.plan_tree.get_children())
                self.plan_days = {}
                for number, (day, entries) in enumerate(plan):
                    row = f"day{number}"
                    self.plan_days[row] = [e["path"] for e in entries if e["path"]]
                    self.plan_tree.insert(
                        "",
                        "end",
                        iid=row,
                        values=(day.strftime("%a %d %b"), ", ".join(e["label"] for e in entries)),
                    )
                self.plan_tree.insert(
                    "", "end", iid="exam", values=(exam_date.strftime("%a %d %b"), "EXAM")
                )
                return


def finish_school_login(address: str) -> None:
    """Windows started a second study-kit with the browser's moodlemobile://... answer:
    save it and quit. (On a Mac the running app gets it instead: App.got_school_url.)"""
    from studykit import moodle, sync

    root = tk.Tk()
    root.withdraw()
    try:
        sync.finish_browser_login(address)
        messagebox.showinfo("study-kit", "Logged in. You can go back to study-kit.")
    except moodle.MoodleError as error:
        messagebox.showerror("study-kit", str(error))
    root.destroy()


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--school-callback":
        finish_school_login(sys.argv[2])
        return
    theme.enable_high_dpi()  # must come before the window is created
    App().mainloop()


if __name__ == "__main__":
    main()
