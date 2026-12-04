"""The window parts for the school site: the login window and the automatic sync.

Network work runs in a background thread, so the window never freezes. The thread never
touches the window; the window checks on it every 200 ms (`after`), like the OCR does.
"""

import threading
import tkinter as tk
import webbrowser
from datetime import datetime
from tkinter import messagebox, ttk

from studykit import ical, moodle, moodle_web, notifier, probe, reminders, sync, theme, widgets

BROWSER_LOGIN = moodle.browser_login_supported()  # Windows .exe and macOS .app
WAIT_SECONDS = 300


def run_in_background(widget, work, done, state=None):
    """Run work() in a thread, then call done(result, error) in the window's thread."""
    state = state if state is not None else {}

    def target():
        try:
            state["result"] = work()
        except Exception as error:  # noqa: BLE001 - shown to the user in done()
            state["error"] = error
        state["finished"] = True

    threading.Thread(target=target, daemon=True).start()

    def poll():
        if not widget.winfo_exists():
            return
        if not state.get("finished"):
            widget.after(200, poll)
            return
        done(state.get("result"), state.get("error"))

    widget.after(200, poll)


def saved_login():
    try:
        return moodle.load_login()
    except moodle.MoodleError:
        return None


class SchoolDialog(tk.Toplevel):
    """Paste the school address, log in on the school's own page, done."""

    def __init__(self, parent, on_login):
        super().__init__(parent)
        self.on_login = on_login
        self.site_info = None
        self.waiting = False
        self.title("School account")
        self.resizable(False, False)
        self.transient(parent)
        self.geometry(f"+{parent.winfo_x() + 40}+{parent.winfo_y() + 40}")
        pad = {"padx": 12, "pady": 6}
        saved = saved_login()

        ttk.Label(self, text="Connect your school", style="Heading.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(12, 2)
        )
        ttk.Label(
            self,
            text="Paste the address of your school's e-learning site (the page with your\n"
            "courses), then log in there as usual. Deadlines and lecture files come in by\n"
            "themselves after that.",
            justify="left",
        ).grid(row=1, column=0, columnspan=2, sticky="w", **pad)

        ttk.Label(self, text="Address").grid(row=2, column=0, sticky="w", **pad)
        self.site_var = tk.StringVar(value=saved["site"] if saved else "")
        site_entry = ttk.Entry(self, textvariable=self.site_var, width=46)
        site_entry.grid(row=2, column=1, sticky="w", **pad)
        site_entry.bind("<Return>", lambda event: self.log_in())
        ttk.Label(self, text="Example: https://ecampus.kookmin.ac.kr").grid(
            row=3, column=1, sticky="w", padx=12
        )

        # ID and password: only where the browser can't hand the login back (Mac, from source)
        self.form = ttk.Frame(self)
        self.form.grid(row=4, column=0, columnspan=2, sticky="w", **pad)
        ttk.Label(self.form, text="ID").grid(row=0, column=0, sticky="w", pady=3)
        self.user_var = tk.StringVar(value=saved["username"] if saved else "")
        ttk.Entry(self.form, textvariable=self.user_var, width=30).grid(
            row=0, column=1, padx=(40, 0), pady=3
        )
        ttk.Label(self.form, text="Password").grid(row=1, column=0, sticky="w", pady=3)
        self.password_var = tk.StringVar()
        password = ttk.Entry(self.form, textvariable=self.password_var, show="•", width=30)
        password.grid(row=1, column=1, padx=(40, 0), pady=3)
        password.bind("<Return>", lambda event: self.log_in())
        ttk.Label(self.form, text="Sent only to your school. Not saved.").grid(
            row=2, column=1, sticky="w", padx=(40, 0)
        )
        self.form.grid_remove()

        buttons = ttk.Frame(self)
        buttons.grid(row=5, column=0, columnspan=2, pady=10)
        self.login_button = widgets.Button(
            buttons, text="Log in", style="Accent.TButton", command=self.log_in
        )
        self.login_button.pack(side="left", padx=5)
        if saved:
            widgets.Button(buttons, text="Log out", command=self.log_out).pack(side="left", padx=5)
        widgets.Button(buttons, text="Close", command=self.close).pack(side="left", padx=5)

        text = f"Connected to {saved['site']}" if saved else "Not connected"
        self.status = ttk.Label(self, text=text)
        self.status.grid(row=6, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 12))
        self.bind("<Escape>", lambda event: self.close())
        site_entry.focus()
        theme.style_titlebar(self)

    def set_busy(self, text: str):
        self.status.configure(text=text)
        self.login_button.configure(state="disabled")

    def set_idle(self, text: str):
        self.status.configure(text=text)
        self.login_button.configure(state="normal")

    def log_in(self):
        if self.site_info is None:  # first ask the site whether it is Moodle
            try:
                site = moodle.normalize_site(self.site_var.get())
            except moodle.MoodleError as error:
                messagebox.showerror("School account", str(error), parent=self)
                return
            self.set_busy("Checking the address...")
            run_in_background(self, lambda: moodle.detect(site), self.got_site)
        elif BROWSER_LOGIN and self.site_info["login"] != "web":
            self.browser_login()
        else:
            self.password_login()

    def got_site(self, info, error):
        if error:
            self.set_idle("")
            messagebox.showerror("School account", str(error), parent=self)
            return
        self.site_info = info
        self.site_var.set(info["site"])
        if BROWSER_LOGIN and info["login"] != "web":
            self.browser_login()
        else:
            self.form.grid()
            self.set_idle(f"{info['name']}: enter your ID and password.")

    def browser_login(self):
        try:
            moodle.delete_login()
            url = sync.start_browser_login(self.site_info["site"])
        except moodle.MoodleError as error:
            self.set_idle("")
            messagebox.showerror("School account", str(error), parent=self)
            return
        webbrowser.open(url)
        self.set_busy(
            f"{self.site_info['name']}: log in in the browser.\n"
            "When the browser asks to open study-kit (or Python), click Open."
        )
        self.waiting = True
        self.started = datetime.now()
        self.after(1500, self.wait_for_browser)

    def wait_for_browser(self):
        """The browser hands the login to a second study-kit, which saves it. We look for it."""
        if not self.waiting or not self.winfo_exists():
            return
        saved = saved_login()
        if saved and saved["site"] == self.site_info["site"]:
            self.finished(None, None)
            return
        if (datetime.now() - self.started).total_seconds() > WAIT_SECONDS:
            self.waiting = False
            self.set_idle("No login arrived within 5 minutes. Click Log in to try again.")
            return
        self.after(1500, self.wait_for_browser)

    def password_login(self):
        username, password = self.user_var.get().strip(), self.password_var.get()
        if not username or not password:
            messagebox.showerror("School account", "Enter your ID and password.", parent=self)
            return
        site = self.site_info["site"]
        self.set_busy("Logging in...")

        web = self.site_info["login"] == "web"

        def work():
            if web:  # the school has no app login: its normal login form, password not saved
                moodle.delete_login()
                moodle_web.log_in(site, username, password)
                moodle.save_login(site, username, moodle.WEB_TOKEN)
                return
            moodle.save_login(site, username, *moodle.get_tokens(username, password, site))

        run_in_background(self, work, self.finished)
        self.password_var.set("")

    def finished(self, result, error):
        self.waiting = False
        if error:
            self.set_idle("")
            messagebox.showerror("School account", str(error), parent=self)
            return
        self.destroy()
        self.on_login()

    def log_out(self):
        if not messagebox.askyesno(
            "Log out",
            "Disconnect from the school?\nYour deadlines and downloaded files stay.",
            parent=self,
        ):
            return
        try:
            moodle.delete_login()
        except moodle.MoodleError as error:
            messagebox.showerror("School account", str(error), parent=self)
            return
        self.destroy()

    def close(self):
        self.waiting = False
        self.destroy()


def merged(result: dict, extra: dict) -> dict:
    """Add the counts from calendar links to the result of a school sync."""
    for key in ("added", "updated", "completed"):
        result["deadlines"][key] += extra["deadlines"].get(key, 0)
    result["problems"] = list(result["problems"]) + extra["problems"]
    return result


class CalendarDialog(tk.Toplevel):
    """Calendar links (iCal) and a check of what a school site supports. Works with any school."""

    def __init__(self, parent, on_changed):
        super().__init__(parent)
        self.on_changed = on_changed
        self.title("Calendar links")
        self.transient(parent)
        self.geometry(f"+{parent.winfo_x() + 40}+{parent.winfo_y() + 40}")
        pad = {"padx": 12, "pady": 4}
        ttk.Label(self, text="Calendar links", style="Heading.TLabel").pack(anchor="w", padx=12, pady=(12, 2))
        ttk.Label(
            self,
            text="Works with any school system that has a calendar link (Moodle: Calendar >\n"
            "Import or export calendars > Export > Get calendar URL). No password needed.",
            justify="left",
        ).pack(anchor="w", **pad)
        self.list = tk.Listbox(self, height=4, width=60, exportselection=False)
        self.list.pack(fill="x", **pad)
        row = ttk.Frame(self)
        row.pack(fill="x", **pad)
        self.link = tk.StringVar()
        ttk.Entry(row, textvariable=self.link, width=44).pack(side="left")
        widgets.Button(row, text="Add", command=self.add).pack(side="left", padx=6)
        widgets.Button(row, text="Remove selected", command=self.remove).pack(side="left")
        ttk.Separator(self).pack(fill="x", padx=12, pady=6)
        ttk.Label(self, text="Not sure what your school supports? Paste its address:").pack(anchor="w", **pad)
        row2 = ttk.Frame(self)
        row2.pack(fill="x", **pad)
        self.site = tk.StringVar()
        ttk.Entry(row2, textvariable=self.site, width=44).pack(side="left")
        self.check_button = widgets.Button(row2, text="Check this school", command=self.check)
        self.check_button.pack(side="left", padx=6)
        self.report = ttk.Label(self, text="", justify="left", wraplength=520)
        self.report.pack(anchor="w", **pad)
        self.status = ttk.Label(self, text="")
        self.status.pack(anchor="w", padx=12, pady=(0, 10))
        self.feeds = []
        self.reload()

    def reload(self):
        self.feeds = ical.load_feeds()
        self.list.delete(0, "end")
        for feed in self.feeds:
            self.list.insert("end", ical.describe(feed))  # never show the secret key

    def add(self):
        try:
            ical.add_feed(self.link.get())
        except ical.FeedError as error:
            self.status.configure(text=str(error))
            return
        self.link.set("")
        self.reload()
        self.status.configure(text="Added. Reading the calendar...")
        self.on_changed()

    def remove(self):
        picked = self.list.curselection()
        if picked:
            try:
                ical.remove_feed(self.feeds[picked[0]])
            except ical.FeedError as error:
                self.status.configure(text=str(error))
            self.reload()

    def check(self):
        self.check_button.configure(state="disabled")
        self.report.configure(text="Checking...")
        run_in_background(self, lambda: probe.probe(self.site.get()), self.checked)

    def checked(self, report, error):
        self.check_button.configure(state="normal")
        if error:
            self.report.configure(text=str(error))
            return
        self.report.configure(text="\n".join(report["advice"]))


class AutoSync:
    """Sync at start, then every `interval` minutes, without freezing the window.

    `on_status(text)` gets a short status line; `on_changed()` is called when data changed.
    """

    def __init__(self, window, on_status, on_changed, interval=sync.DEFAULT_INTERVAL_MINUTES):
        self.window = window
        self.on_status = on_status
        self.on_changed = on_changed
        self.interval = interval
        self.running = False
        if saved_login() is None and not ical.load_feeds():
            on_status("School: not connected (File > School account)")
        window.after(3000, self.tick)

    def tick(self):
        if not self.running and sync.is_due(self.interval):
            self.start(quiet=True)
        self.window.after(60_000, self.tick)  # look again in one minute

    def start(self, quiet=False):
        if self.running:
            return
        saved = saved_login()
        feeds = ical.load_feeds()
        if saved is None and not feeds:
            if not quiet:
                self.on_status("School: not connected (File > School account)")
            return
        self.running = True
        self.progress = {"text": "Syncing", "done": 0, "total": 0}
        client = (
            moodle.make_client(saved)
            if saved
            else None
        )

        def progress(text, done, total):  # runs in the background thread: only store it
            self.progress = {"text": text, "done": done, "total": total}

        def work():
            result = sync.run(client, progress=progress) if client else None
            if feeds:
                progress("Reading calendar links", 0, 0)
                extra = sync.run_feeds(feeds=feeds)
                result = extra if result is None else merged(result, extra)
            return result

        run_in_background(self.window, work, self.finished)
        self.show_progress()

    def show_progress(self):
        if not self.running:
            return
        p = self.progress
        count = f" {p['done']}/{p['total']}" if p["total"] else ""
        self.on_status(f"School: {p['text']}...{count}")
        self.window.after(300, self.show_progress)

    def finished(self, result, error):
        self.running = False
        if isinstance(error, moodle.LoginExpired):
            self.on_status("School: login expired (File > School account)")
            return
        if error:
            self.on_status(f"School: sync failed: {error}")
            return
        d = result["deadlines"]
        files = result.get("files", {})
        parts = [f"{d['added']} new", f"{d['updated']} updated", f"{d['completed']} handed in"]
        if files.get("downloaded"):
            parts.append(f"{files['downloaded']} files")
        if result.get("announcements"):
            parts.append(f"{result['announcements']} announcements")
        text = f"School: synced {datetime.now():%H:%M} ({', '.join(parts)})"
        if result["problems"] or files.get("failed"):
            text += ", some parts could not be read"
        self.on_status(text)
        if result.get("announcements") and reminders.is_enabled():
            latest = sync.list_announcements()[0]
            notifier.send(
                f"{result['announcements']} new announcement(s)",
                f"{latest['course']}: {latest['title']}",
            )
        changed = d["added"] or d["updated"] or d["completed"]
        if changed or files.get("downloaded") or result.get("announcements"):
            self.on_changed()


class CoursesDialog(tk.Toplevel):
    """Choose which courses to follow, grouped by semester. Only these are synced."""

    def __init__(self, parent, on_saved):
        super().__init__(parent)
        self.on_saved = on_saved
        self.courses = []
        self.vars = {}
        self.title("Choose courses")
        self.transient(parent)
        self.geometry(f"+{parent.winfo_x() + 40}+{parent.winfo_y() + 40}")
        self.minsize(theme.px(460), theme.px(360))

        ttk.Label(self, text="Which courses should study-kit follow?", style="Heading.TLabel").pack(
            anchor="w", padx=12, pady=(12, 2)
        )
        ttk.Label(
            self,
            text="Only these courses bring deadlines, announcements and lecture files.\n"
            "New courses that start later are added by themselves.",
            justify="left",
        ).pack(anchor="w", padx=12)

        quick = ttk.Frame(self)
        quick.pack(fill="x", padx=12, pady=(8, 4))
        widgets.Button(quick, text="This semester", command=self.pick_current).pack(side="left")
        widgets.Button(quick, text="All", command=lambda: self.pick_all(True)).pack(
            side="left", padx=5
        )
        widgets.Button(quick, text="None", command=lambda: self.pick_all(False)).pack(side="left")

        # a scrollable list of check boxes
        box = ttk.Frame(self)
        box.pack(fill="both", expand=True, padx=12, pady=4)
        self.canvas = tk.Canvas(box, highlightthickness=0, borderwidth=0)
        bar = ttk.Scrollbar(box, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=bar.set, background=theme.palette()["bg"])
        bar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.canvas)
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind(
            "<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        )
        self.canvas.bind_all("<MouseWheel>", self.scroll)
        self.loading = ttk.Label(self.inner, text="Reading your courses...")
        self.loading.pack(anchor="w", pady=10)

        buttons = ttk.Frame(self)
        buttons.pack(pady=10)
        self.save_button = widgets.Button(
            buttons, text="Save and sync", style="Accent.TButton", command=self.save
        )
        self.save_button.pack(side="left", padx=5)
        self.save_button.configure(state="disabled")
        widgets.Button(buttons, text="Cancel", command=self.close).pack(side="left", padx=5)
        self.bind("<Escape>", lambda event: self.close())
        theme.style_titlebar(self)
        self.load()

    def scroll(self, event):
        if self.winfo_exists():
            self.canvas.yview_scroll(int(-event.delta / 120), "units")

    def load(self):
        saved = saved_login()
        if saved is None:
            self.loading.configure(text="Not connected. Use File > School account first.")
            return
        client = moodle.make_client(saved)

        def work():
            return client.courses(client.site_info()["userid"])

        run_in_background(self, work, self.loaded)

    def loaded(self, courses, error):
        if error:
            self.loading.configure(text=f"Could not read your courses: {error}")
            return
        self.loading.destroy()
        self.courses = courses
        chosen = sync.saved_course_choice()
        chosen = set(chosen if chosen is not None else sync.default_choice(courses))
        for semester, group in sync.semesters(courses):
            running = " (now)" if any(c["current"] for c in group) else ""
            ttk.Label(self.inner, text=f"{semester}{running}", style="Heading.TLabel").pack(
                anchor="w", pady=(10, 2)
            )
            for course in sorted(group, key=lambda c: c["name"].lower()):
                var = tk.BooleanVar(value=course["id"] in chosen)
                self.vars[course["id"]] = var
                ttk.Checkbutton(self.inner, text=course["name"], variable=var).pack(
                    anchor="w", padx=(12, 0)
                )
        if not courses:
            ttk.Label(self.inner, text="No courses found.").pack(anchor="w")
        self.save_button.configure(state="normal")

    def pick_current(self):
        current = set(sync.default_choice(self.courses))
        for course_id, var in self.vars.items():
            var.set(course_id in current)

    def pick_all(self, value: bool):
        for var in self.vars.values():
            var.set(value)

    def save(self):
        chosen = [course_id for course_id, var in self.vars.items() if var.get()]
        sync.save_course_choice(chosen, [c["id"] for c in self.courses])
        self.close()
        self.on_saved()

    def close(self):
        self.unbind_all("<MouseWheel>")
        self.destroy()
