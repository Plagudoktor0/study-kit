"""The 'AI Study' tab: click a subject, get a summary and a quiz made from its lectures.

Everything the AI needs (downloaded lectures, announcements, deadlines, the exam) is
collected by `ai_study` from what the app already has, so nothing has to be typed.
"""

import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, ttk

from studykit.lecture_picker import LecturePicker
from studykit import ai_client, ai_study, ocr, richtext, school_panel, theme, widgets

LANGUAGE_NAMES = {
    (name if NATIVE == name else f"{name} - {NATIVE}"): code
    for code, name in ai_study.LANGUAGES.items()
    for NATIVE in [ai_study.NATIVE_NAMES[code]]
}
CONSENT_TEXT = (
    "To prepare you, study-kit sends the text of the lectures, announcements and deadlines "
    "of the chosen subject to {name}.\n\n"
    "Nothing is sent until you press Prepare. Continue?"
)


def bold_font(delta: int = 0) -> tkfont.Font:
    """The normal UI font, bold (and a bit bigger when delta > 0)."""
    font = tkfont.nametofont("TkDefaultFont").copy()
    font.configure(weight="bold", size=abs(font.cget("size")) + delta)
    return font


class SettingsDialog(tk.Toplevel):
    """Which AI service and model to use, and its API key."""

    def __init__(self, parent, on_save=None):
        super().__init__(parent)
        self.title("AI settings")
        self.transient(parent.winfo_toplevel())
        self.resizable(False, False)
        self.on_save = on_save
        theme.style_titlebar(self)
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        config = ai_client.current()

        ttk.Label(body, text="AI service").grid(row=0, column=0, sticky="w")
        self.labels = {p.label: p.key for p in ai_client.PROVIDERS.values()}
        self.provider = tk.StringVar(value=config.provider.label)
        box = ttk.Combobox(
            body, textvariable=self.provider, values=list(self.labels), state="readonly", width=40
        )
        box.grid(row=1, column=0, sticky="ew")
        box.bind("<<ComboboxSelected>>", lambda _e: self.provider_changed())
        self.hint = ttk.Label(body, wraplength=360, justify="left")
        self.hint.grid(row=2, column=0, sticky="w", pady=(2, 0))

        self.url_label = ttk.Label(body, text="Service address")
        self.url = tk.StringVar(value=config.base_url if config.provider.key == "custom" else "")
        self.url_entry = ttk.Entry(body, textvariable=self.url)

        self.key_label = ttk.Label(body, text="API key")
        self.key = tk.StringVar()
        self.key_entry = ttk.Entry(body, textvariable=self.key, show="*")
        self.key_state = ttk.Label(body)

        self.model_label = ttk.Label(body, text="Model")
        self.model = tk.StringVar(value=config.model)
        self.model_row = ttk.Frame(body)
        self.model_row.columnconfigure(0, weight=1)
        self.model_box = ttk.Combobox(self.model_row, textvariable=self.model)
        self.model_box.grid(row=0, column=0, sticky="ew")
        self.load_button = widgets.Button(
            self.model_row, text="Load models", command=self.load_models
        )
        self.load_button.grid(row=0, column=1, padx=(6, 0))
        self.model_state = ttk.Label(body, wraplength=360, justify="left")

        self.buttons = ttk.Frame(body)
        widgets.Button(self.buttons, text="Save", style="Accent.TButton", command=self.save).pack(
            side="right"
        )
        widgets.Button(self.buttons, text="Cancel", command=self.destroy).pack(side="right", padx=6)
        self.remove_button = widgets.Button(
            self.buttons, text="Remove key", style="Danger.TButton", command=self.remove
        )
        self.layout_rows()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.grab_set()

    def chosen(self) -> ai_client.Provider:
        return ai_client.PROVIDERS[self.labels[self.provider.get()]]

    def provider_changed(self):
        self.model.set(self.chosen().default_model)
        self.layout_rows()

    def layout_rows(self):
        """Show only the fields this service needs."""
        provider = self.chosen()
        self.hint.configure(text=provider.hint)
        for widget in (
            self.url_label, self.url_entry, self.key_label, self.key_entry, self.key_state,
            self.model_label, self.model_row, self.model_state,
            self.buttons,
        ):  # fmt: skip
            widget.grid_forget()
        row = 3
        if provider.key == "custom":
            self.url_label.grid(row=row, column=0, sticky="w", pady=(10, 0))
            self.url_entry.grid(row=row + 1, column=0, sticky="ew")
            row += 2
        if provider.needs_key:
            saved = ai_client.has_key(provider.key)
            self.key_label.grid(row=row, column=0, sticky="w", pady=(10, 0))
            self.key_entry.grid(row=row + 1, column=0, sticky="ew")
            self.key_state.configure(
                text="A key is saved. Leave empty to keep it." if saved else "No key saved yet."
            )
            self.key_state.grid(row=row + 2, column=0, sticky="w")
            row += 3
        self.model_box.configure(values=list(provider.models))
        self.model_label.grid(row=row, column=0, sticky="w", pady=(10, 0))
        self.model_row.grid(row=row + 1, column=0, sticky="ew")
        self.model_state.configure(text="")
        self.model_state.grid(row=row + 2, column=0, sticky="w")
        self.buttons.grid(row=row + 3, column=0, sticky="ew", pady=(16, 0))
        if provider.needs_key and ai_client.has_key(provider.key):
            self.remove_button.pack(side="left")
        else:
            self.remove_button.pack_forget()

    def load_models(self):
        """Ask the service which models this key can use and offer them in the list."""
        provider = self.chosen()
        key, url = self.key.get(), self.url.get()
        self.model_state.configure(text="Loading...")
        self.load_button.configure(state="disabled")
        school_panel.run_in_background(
            self,
            lambda: ai_client.list_models(provider.key, key, url),
            lambda names, error: self.models_loaded(provider, names, error),
        )

    def models_loaded(self, provider, names, error):
        self.load_button.configure(state="normal")
        if error is not None:
            message = str(error) if isinstance(error, ai_client.AiError) else f"Something went wrong: {error}"
            self.model_state.configure(text=message)
            return
        self.model_box.configure(values=names)
        if self.model.get() not in names:  # the old name is not offered any more
            self.model.set(names[0])
        self.model_state.configure(text=f"{len(names)} models found. Pick one from the list.")

    def save(self):
        provider = self.chosen()
        try:
            if provider.needs_key and self.key.get().strip():
                ai_client.save_key(self.key.get(), provider.key)
            ai_client.save_choice(provider.key, self.model.get(), self.url.get())
        except ai_client.AiError as error:
            messagebox.showerror("AI settings", str(error), parent=self)
            return
        if self.on_save:
            self.on_save()
        self.destroy()

    def remove(self):
        if messagebox.askyesno("Remove key", "Remove the saved API key?", parent=self):
            ai_client.delete_key(self.chosen().key)
            self.key.set("")
            self.layout_rows()
            if self.on_save:
                self.on_save()


class OcrDialog(tk.Toplevel):
    """Download the text-reading models for scanned lectures and pick the one to use."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("OCR languages")
        self.transient(parent.winfo_toplevel())
        self.geometry(f"{theme.px(560)}x{theme.px(500)}")
        theme.style_titlebar(self)
        self.busy = False
        body = ttk.Frame(self, padding=14)
        body.pack(fill="both", expand=True)
        ttk.Label(
            body,
            text="Used only for lectures that are scans or pictures. Each model is a small "
            "download (about 8 to 30 MB) and then works offline.",
            wraplength=theme.px(520),
            justify="left",
        ).pack(anchor="w")
        if not ocr.is_available():
            ttk.Label(
                body,
                text='OCR is not installed. Run: pip install "study-kit[ocr]"',
                wraplength=theme.px(520),
            ).pack(anchor="w", pady=(6, 0))
        row = ttk.Frame(body)
        row.pack(side="bottom", fill="x", pady=(8, 0))
        self.auto_var = tk.BooleanVar(value=ocr.is_auto())
        ttk.Checkbutton(
            body,
            text="Choose languages automatically (recommended): if a page is read badly, "
            "the other downloaded languages are tried too",
            variable=self.auto_var,
            command=lambda: ocr.set_auto(self.auto_var.get()),
        ).pack(side="bottom", anchor="w", pady=(6, 0))
        self.state = ttk.Label(
            body,
            text="Select a language in the list, then press Download.",
            wraplength=theme.px(520),
            justify="left",
        )
        self.state.pack(side="bottom", anchor="w")
        self.tree = ttk.Treeview(
            body, columns=("status",), selectmode="browse", show="tree headings", height=11
        )
        self.tree.heading("#0", text="Language")
        self.tree.heading("status", text="Status")
        self.tree.column("#0", width=theme.px(330))
        self.tree.column("status", width=theme.px(130), anchor="center")
        self.tree.pack(fill="both", expand=True, pady=8)
        top = ttk.Frame(row)
        top.pack(fill="x")
        self.download_button = widgets.Button(
            top, text="Download", style="Accent.TButton", command=self.download
        )
        self.download_button.pack(side="left")
        self.use_button = widgets.Button(top, text="Use for lectures", command=self.use)
        self.use_button.pack(side="left", padx=6)
        self.second_button = widgets.Button(top, text="Add as 2nd language", command=self.add_second)
        self.second_button.pack(side="left")
        widgets.Button(row, text="Close", command=self.destroy).pack(side="right", pady=(6, 0))
        self.tree.bind("<Double-1>", lambda _e: self.download())
        self.fill()
        self.bind("<Escape>", lambda _e: self.destroy())

    def fill(self, keep: str | None = None):
        keep = keep or self.chosen()
        using = ocr.get_languages()
        self.tree.delete(*self.tree.get_children())
        for code, name in ocr.LANGUAGES.items():
            status = "Downloaded" if ocr.is_ready(code) else "Not downloaded"
            if code in using:
                status += " (in use)"
            self.tree.insert("", "end", iid=code, text=name, values=(status,))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)

    def chosen(self) -> str | None:
        selected = self.tree.selection()
        return selected[0] if selected else None

    def use(self):
        code = self.chosen()
        if not code:
            return
        using = [code]  # this language alone
        ocr.set_languages(using)
        names = " + ".join(ocr.LANGUAGES[c] for c in using)
        missing = [ocr.LANGUAGES[c] for c in using if not ocr.is_ready(c)]
        note = f" {', '.join(missing)} will be downloaded the first time it is needed." if missing else ""
        self.state.configure(text=f"Lectures will be read as: {names}.{note}")
        self.fill(code)

    def add_second(self):
        """Read lectures in two languages at once: the main one stays, this one is added."""
        code = self.chosen()
        if not code:
            return
        main = ocr.get_languages()[0]
        if code == main:
            self.state.configure(text="This is the main language already. Choose another one to add.")
            return
        ocr.set_languages([main, code])
        names = " + ".join(ocr.LANGUAGES[c] for c in (main, code))
        note = "" if ocr.is_ready(code) else f" {ocr.LANGUAGES[code]} will be downloaded the first time it is needed."
        self.state.configure(text=f"Lectures will be read as: {names}.{note}")
        self.fill(code)

    def download(self):
        code = self.chosen()
        if not code or self.busy:
            return
        if ocr.is_ready(code):
            self.state.configure(text="Already downloaded.")
            return
        self.busy = True
        self.download_button.configure(state="disabled")
        self.state.configure(text=f"Downloading {ocr.LANGUAGES[code]}... please wait.")
        school_panel.run_in_background(
            self, lambda: ocr.download(code), lambda _r, error: self.downloaded(code, error)
        )

    def downloaded(self, code, error):
        self.busy = False
        self.download_button.configure(state="normal")
        if error is not None:
            self.state.configure(text=str(error))
            return
        self.state.configure(text=f"{ocr.LANGUAGES[code]} is ready.")
        self.fill(code)


class QuizView(ttk.Frame):
    """One question at a time: choose, check, read the explanation, go on."""

    def __init__(self, parent):
        super().__init__(parent)
        self.questions: list = []
        self.index = 0
        self.score = 0
        self.checked = False
        self.choice = tk.IntVar(value=-1)

        self.bold = bold_font()
        self.header = ttk.Label(self, font=self.bold)
        self.header.pack(anchor="w", padx=12, pady=(12, 4))
        self.question = ttk.Label(self, wraplength=560, justify="left")
        self.question.pack(anchor="w", fill="x", padx=12, pady=(0, 8))
        self.options = ttk.Frame(self)
        self.options.pack(anchor="w", fill="x", padx=12)
        self.radios: list[tk.Radiobutton] = []
        for number in range(4):
            radio = tk.Radiobutton(
                self.options,
                variable=self.choice,
                value=number,
                anchor="w",
                justify="left",
                wraplength=540,
                highlightthickness=0,
                bd=0,
                command=self.picked,
            )
            radio.pack(fill="x", pady=2)
            self.radios.append(radio)
        self.feedback = ttk.Label(self, wraplength=560, justify="left")
        self.feedback.pack(anchor="w", fill="x", padx=12, pady=(10, 4))
        row = ttk.Frame(self)
        row.pack(anchor="w", padx=12, pady=4)
        self.action = widgets.Button(row, text="Check", style="Accent.TButton", command=self.step)
        self.action.pack(side="left")
        self.again = widgets.Button(row, text="Start again", command=self.restart)
        self.again.pack(side="left", padx=8)
        self.recolor()
        self.show_nothing()

    # ----- state -----

    def recolor(self):
        p = theme.palette()
        for radio in self.radios:
            radio.configure(
                bg=p["bg"],
                fg=p["fg"],
                activebackground=p["bg"],
                activeforeground=p["fg"],
                selectcolor=p["field"],
                disabledforeground=p["fg"],
            )
        self.paint_after_check()

    def show_nothing(self):
        self.header.configure(text="No quiz yet. Choose a subject and press Prepare.")
        self.question.configure(text="")
        self.feedback.configure(text="")
        for radio in self.radios:
            radio.pack_forget()
        self.action.pack_forget()
        self.again.pack_forget()

    def load(self, questions: list):
        self.questions = questions
        if not questions:
            self.show_nothing()
            self.header.configure(text="No quiz this time (Questions was set to 0).")
            return
        self.restart()

    def restart(self):
        self.index = 0
        self.score = 0
        self.show_question()

    def show_question(self):
        self.checked = False
        self.choice.set(-1)
        item = self.questions[self.index]
        self.header.configure(text=f"Question {self.index + 1} of {len(self.questions)}")
        self.question.configure(text=item["question"])
        for radio, text in zip(self.radios, item["options"]):
            radio.configure(text=text, state="normal")
            radio.pack(fill="x", pady=2)
        self.feedback.configure(text="")
        self.action.configure(text="Check", state="disabled")
        self.action.pack(side="left")
        self.again.pack_forget()
        self.recolor()

    def picked(self):
        if not self.checked:
            self.action.configure(state="normal")

    def step(self):
        if self.checked:
            if self.index + 1 < len(self.questions):
                self.index += 1
                self.show_question()
            else:
                self.finish()
            return
        if self.choice.get() < 0:
            return
        item = self.questions[self.index]
        self.checked = True
        right = self.choice.get() == item["answer"]
        self.score += right
        text = "Correct." if right else f"Not quite. Right answer: {item['options'][item['answer']]}"
        if item.get("explanation"):
            text += "\n" + item["explanation"]
        if item.get("source"):
            text += f"\nSource: {item['source']}"
        self.feedback.configure(text=text)
        for radio in self.radios:
            radio.configure(state="disabled")
        last = self.index + 1 == len(self.questions)
        self.action.configure(text="Finish" if last else "Next", state="normal")
        self.paint_after_check()

    def paint_after_check(self):
        """Color the right answer green and a wrong choice red once a question is checked."""
        if not self.checked or not self.questions:
            return
        p = theme.palette()
        answer = self.questions[self.index]["answer"]
        for number, radio in enumerate(self.radios):
            if number == answer:
                radio.configure(fg=p["success"], disabledforeground=p["success"])
            elif number == self.choice.get():
                radio.configure(fg=p["danger"], disabledforeground=p["danger"])

    def finish(self):
        total = len(self.questions)
        self.header.configure(text=f"Result: {self.score} of {total}")
        self.question.configure(
            text="Well done!" if self.score == total else "Press Start again to go through it once more."
        )
        self.feedback.configure(text="")
        for radio in self.radios:
            radio.pack_forget()
        self.action.pack_forget()
        self.again.pack(side="left", padx=8)


class AiPanel(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.complete = None  # tests can put a fake here instead of the real AI
        self.subjects: list[dict] = []
        self.lectures: list[dict] = []
        self.busy = False
        self.job = None
        self.filled_subject = None

        top = ttk.Frame(self)
        top.pack(fill="x", padx=10, pady=(10, 4))
        ttk.Label(top, text="Choose a subject and press Prepare.").pack(side="left")
        widgets.Button(top, text="AI settings", command=self.open_settings).pack(side="right")
        widgets.Button(top, text="OCR languages", command=self.open_ocr_languages).pack(
            side="right", padx=(0, 6)
        )

        main = ttk.Panedwindow(self, orient="horizontal")
        main.pack(fill="both", expand=True, padx=10, pady=4)

        left = ttk.Frame(main)
        self.tree = ttk.Treeview(
            left, columns=("lectures", "news", "exam"), selectmode="browse", show="tree headings"
        )
        self.tree.heading("#0", text="Subject")
        self.tree.heading("lectures", text="Lectures")
        self.tree.heading("news", text="News")
        self.tree.heading("exam", text="Exam")
        self.tree.column("#0", width=theme.px(170))
        for name in ("lectures", "news"):
            self.tree.column(name, width=theme.px(75), anchor="center")
        self.tree.column("exam", width=theme.px(90), anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self.subject_chosen())
        main.add(left, weight=1)

        right = ttk.Frame(main)
        options = ttk.Frame(right)
        options.pack(fill="x", pady=(0, 6))
        ttk.Label(options, text="Questions (0 = summary only, faster)").pack(side="left")
        self.count = tk.IntVar(value=ai_study.DEFAULT_QUESTIONS)
        ttk.Spinbox(
            options,
            from_=0,
            to=ai_study.MAX_QUESTIONS,
            textvariable=self.count,
            width=4,
        ).pack(side="left", padx=6)
        self.prepare_button = widgets.Button(
            options, text="Prepare", style="Accent.TButton", command=self.prepare
        )
        self.prepare_button.pack(side="right")
        self.stop_button = widgets.Button(
            options, text="Stop", style="Danger.TButton", command=self.stop
        )

        ttk.Label(right, text="Lectures").pack(anchor="w")
        self.picker = LecturePicker(right, height=6, on_change=self.remember)
        self.picker.pack(fill="x", pady=(0, 6))

        language_row = ttk.Frame(right)
        language_row.pack(fill="x", pady=(0, 6))
        ttk.Label(language_row, text="Answer language").pack(side="left")
        self.language = tk.StringVar()
        self.language.set(next(n for n, c in LANGUAGE_NAMES.items() if c == ai_study.get_language()))
        self.language_box = ttk.Combobox(
            language_row, textvariable=self.language, values=list(LANGUAGE_NAMES), state="readonly", width=30
        )
        self.language_box.pack(side="left", padx=6)
        self.language_box.bind(
            "<<ComboboxSelected>>",
            lambda _e: ai_study.save_language(LANGUAGE_NAMES.get(self.language.get())),
        )

        self.status = ttk.Label(right, text="", wraplength=560, justify="left")
        self.status.pack(fill="x", pady=(0, 4))

        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="both", expand=True)
        summary_frame = ttk.Frame(self.tabs)
        self.build_ask_row(summary_frame)  # packed at the bottom: questions of your own, under the summary
        self.text = tk.Text(summary_frame, wrap="word", relief="flat", padx=10, pady=8, height=10)
        scroll = ttk.Scrollbar(summary_frame, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set, state="disabled")
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.quiz = QuizView(self.tabs)
        self.tabs.add(summary_frame, text="Summary")
        self.tabs.add(self.quiz, text="Quiz")
        main.add(right, weight=3)

        self.bind("<Map>", lambda _e: self.refresh())
        self.apply_colors()

    # ----- colors -----

    def apply_colors(self):
        p = theme.palette()
        self.text.configure(
            bg=p["field"],
            fg=p["fg"],
            insertbackground=p["fg"],
            selectbackground=p["select"],
            selectforeground=p["select_fg"],
        )
        self.text.configure(font="TkDefaultFont")
        self.heading_font = bold_font(1)
        self.text.tag_configure("h", font=self.heading_font, spacing1=10, spacing3=2)
        self.text.tag_configure("muted", foreground=p["muted"])
        self.text.tag_configure("q", font=self.heading_font, spacing1=8)
        base = tkfont.nametofont("TkDefaultFont")
        size = abs(base.cget("size"))
        mono = tkfont.Font(family="Consolas" if "Consolas" in tkfont.families() else "Courier", size=size)
        italic = base.copy()
        italic.configure(slant="italic")
        self.rich_fonts = (bold_font(), bold_font(2), mono, italic)  # keep them alive
        richtext.configure(self.text, p, base, self.rich_fonts[0], self.rich_fonts[1], mono, italic)
        self.text.configure(spacing2=2, wrap="word")
        self.quiz.recolor()

    # ----- subjects -----

    def refresh(self):
        """Reload the subject list (new lectures may have been downloaded)."""
        chosen = self.current_subject()
        keep = self.picker.checked_paths()
        self.subjects = ai_study.subject_list()
        self.tree.delete(*self.tree.get_children())
        for item in self.subjects:
            self.tree.insert(
                "",
                "end",
                iid=item["name"],
                text=item["name"],
                values=(item["lectures"], item["announcements"], item["exam"] or ""),
            )
        last, last_ticks = ai_study.load_last()
        if chosen and self.tree.exists(chosen):
            self.tree.selection_set(chosen)
            self.fill_materials(chosen, pick=keep)  # new downloads show up; ticks stay
        elif last and self.tree.exists(last):  # first visit since the app started: where you left off
            self.tree.selection_set(last)
            self.tree.see(last)
            self.fill_materials(last, pick=last_ticks)
        elif self.subjects:
            self.tree.selection_set(self.subjects[0]["name"])
        else:
            self.status.configure(
                text="Nothing to prepare from yet. Use File > Sync with school now to download lectures."
            )
            self.fill_materials(None)

    def choose_subject(self, name: str, lecture_paths=None):
        """Select a subject by name (used by the Exams tab), with some of its lectures picked.

        Nothing is sent to the AI."""
        self.refresh()
        wanted = ai_study.norm(name)
        for item in self.subjects:
            if ai_study.norm(item["name"]) == wanted:
                self.tree.selection_set(item["name"])
                self.tree.see(item["name"])
                self.fill_materials(item["name"], pick=lecture_paths)
                self.status.configure(text=f"{item['name']} selected. Press Prepare.")
                return
        self.tree.selection_remove(self.tree.selection())
        self.fill_materials(None)
        self.status.configure(
            text=f"No lectures or announcements for {name} yet. Sync with school first."
        )

    def remember(self):
        """Keep the chosen subject and lectures for the next time."""
        subject = self.current_subject()
        if subject:
            ai_study.save_last(subject, self.picker.checked_paths())

    def current_subject(self) -> str | None:
        selected = self.tree.selection()
        return selected[0] if selected else None

    def subject_chosen(self):
        subject = self.current_subject()
        if subject == self.filled_subject:  # already shown (for example chosen from Exams)
            return
        self.fill_materials(subject)
        if subject and not self.busy:
            self.status.configure(text="")

    def fill_materials(self, subject: str | None, pick=None):
        """List the lectures of the subject; `pick` (file paths) are selected."""
        self.filled_subject = subject
        self.lectures = ai_study.collect(subject).lectures if subject else []
        self.picker.set_lectures(self.lectures, pick or ())
        self.remember()

    # ----- asking your own questions (under the summary) -----

    def build_ask_row(self, frame):
        self.chat_history: list[tuple[str, str]] = []
        self.chat_subject = None
        self.chat_job = None
        row = ttk.Frame(frame)
        row.pack(side="bottom", fill="x", padx=6, pady=6)
        self.chat_text = tk.StringVar()
        ttk.Label(row, text="Ask more:").pack(side="left", padx=(0, 6))
        self.chat_entry = ttk.Entry(row, textvariable=self.chat_text)
        self.chat_entry.pack(side="left", fill="x", expand=True)
        self.chat_entry.bind("<Return>", lambda _e: self.send_question())
        self.chat_send = widgets.Button(row, text="Ask", style="Accent.TButton", command=self.send_question)
        self.chat_send.pack(side="left", padx=(6, 0))
        self.chat_stop = widgets.Button(row, text="Stop", style="Danger.TButton", command=self.stop_question)
        self.chat_clear = widgets.Button(row, text="Clear answers", command=self.clear_chat)
        self.chat_clear.pack(side="left", padx=(6, 0))

    def text_edit(self, action, follow: bool = False):
        """Change the summary box (it is read-only the rest of the time).

        The view stays where the reader put it, so scrolling while text is still arriving is
        smooth. With `follow`, a reader who is at the very bottom keeps following the new text.
        """
        text = self.text
        at_bottom = text.yview()[1] >= 0.999
        top = text.index("@0,0")
        text.configure(state="normal")
        try:
            action(text)
        finally:
            text.configure(state="disabled")
        if follow and at_bottom:
            text.see("end")
        else:
            text.yview(top)

    def chat_write(self, text: str, tag: str = ""):
        self.text_edit(lambda t: t.insert("end", text, tag), follow=True)

    def clear_chat(self):
        """Take the questions and answers away again; the summary stays."""
        self.stop_question(quiet=True)
        self.chat_history = []
        if "chat_start" in self.text.mark_names():
            self.text_edit(lambda t: t.delete("chat_start", "end-1c"))
            self.text.mark_unset("chat_start")

    def send_question(self):
        if self.chat_job is not None:
            return
        subject = self.current_subject()
        question = self.chat_text.get().strip()
        if not subject:
            messagebox.showinfo("AI Study", "Choose a subject first.", parent=self)
            return
        if not question or not self.ready_to_send():
            return
        if subject != self.chat_subject:  # another subject: a fresh conversation
            self.clear_chat()
            self.chat_subject = subject
        lectures = self.chosen_lectures()
        job = {"stopped": False, "answer": ""}
        self.chat_job = job
        self.chat_text.set("")
        if "chat_start" not in self.text.mark_names():
            self.text.mark_set("chat_start", "end-1c")
            self.text.mark_gravity("chat_start", "left")
        self.chat_write(f"\nYou: {question}\n", "q")
        self.text.mark_set("answer", "end-1c")
        self.text.mark_gravity("answer", "left")
        self.chat_write("...", "muted")
        self.chat_send.pack_forget()
        self.chat_stop.pack(side="left", padx=(6, 0), after=self.chat_entry)
        self.tabs.select(0)

        def report(stage, done=0, total=0):
            if job["stopped"]:
                raise ai_study.Cancelled()

        def work():
            return ai_study.ask_question(
                subject,
                question,
                history=list(self.chat_history),
                lectures=lectures,
                complete=self.complete,
                progress=report,
                cancel=lambda: job["stopped"],
                on_text=lambda text: job.update(answer=text),
            )

        self.watch_answer(job)
        school_panel.run_in_background(
            self, work, lambda answer, error: self.answered(job, question, answer, error)
        )

    def show_answer(self, text: str, tag: str = ""):
        """Replace what stands after the question (the dots, or the answer so far)."""
        def put(t):
            t.delete("answer", "end-1c")
            if tag:
                t.insert("end-1c", text, tag)
            else:
                richtext.write(t, text)

        self.text_edit(put, follow=True)

    def watch_answer(self, job):
        """The answer appears while it is being written: show it every moment."""
        if job is not self.chat_job or not self.winfo_exists():
            return
        if job["answer"]:
            self.show_answer(job["answer"])
        self.after(150, lambda: self.watch_answer(job))

    def answered(self, job, question, answer, error):
        if job is not self.chat_job:  # stopped or replaced: drop the answer
            return
        self.chat_job = None
        self.end_chat_wait()
        if isinstance(error, ai_study.Cancelled):
            return
        if error is not None:
            message = str(error) if isinstance(error, ai_client.AiError) else f"Something went wrong: {error}"
            self.show_answer(message, "muted")
            self.chat_write("\n")
            return
        self.chat_history.append((question, answer))
        self.show_answer(answer)
        self.chat_write("\n")

    def stop_question(self, quiet: bool = False):
        if self.chat_job is None:
            return
        job = self.chat_job
        job["stopped"] = True
        self.chat_job = None
        self.end_chat_wait()
        if not quiet:
            self.show_answer((job["answer"] + "\n" if job["answer"] else "") + "(stopped)", "muted")
            self.chat_write("\n")

    def end_chat_wait(self):
        self.chat_stop.pack_forget()
        self.chat_send.pack(side="left", padx=(6, 0), after=self.chat_entry)

    # ----- settings -----

    def open_ocr_languages(self):
        OcrDialog(self)

    def open_settings(self):
        SettingsDialog(self, on_save=lambda: self.status.configure(text="Settings saved."))

    # ----- preparing -----

    def chosen_lectures(self) -> list | None:
        """Paths of the clicked lectures, or None when nothing is clicked (= all)."""
        return self.picker.checked_paths() or None

    def ready_to_send(self) -> bool:
        """A key is saved and the user agreed to send lectures to the AI service."""
        if self.complete is None and not ai_client.ready():
            messagebox.showinfo("AI Study", "Add your API key first (AI settings).", parent=self)
            self.open_settings()
            return False
        if not ai_study.consent_given():
            name = ai_client.current().provider.label
            if not messagebox.askokcancel(
                "Send to the AI service?", CONSENT_TEXT.format(name=name), parent=self
            ):
                return False
            ai_study.give_consent()
        return True

    def prepare(self):
        if self.busy:
            return
        subject = self.current_subject()
        if not subject:
            messagebox.showinfo("AI Study", "Choose a subject first.", parent=self)
            return
        if not self.ready_to_send():
            return
        try:
            count = int(self.count.get())
        except (tk.TclError, ValueError):
            count = ai_study.DEFAULT_QUESTIONS
        lectures = self.chosen_lectures()
        job = {"text": "Reading the lectures...", "stopped": False, "subject": subject}
        self.job = job

        def report(stage, done=0, total=0):
            if job["stopped"]:
                raise ai_study.Cancelled()
            job["text"] = f"{stage} {done}/{total}" if total else f"{stage}..."

        def work():
            return ai_study.prepare(
                subject,
                lectures=lectures,
                count=count,
                complete=self.complete,
                progress=report,
                cancel=lambda: job["stopped"],
                on_partial=lambda partial: job.update(partial=partial),
            )

        self.set_busy(True)
        self.status.configure(text=job["text"])
        self.watch_progress(job)
        school_panel.run_in_background(self, work, lambda r, e: self.finished(job, subject, r, e))

    def watch_progress(self, job):
        if job is self.job and self.busy and self.winfo_exists():
            self.status.configure(text=job["text"])
            partial = job.get("partial")
            if partial is not None and partial is not job.get("shown"):
                job["shown"] = partial  # the summary appears while the rest is still being written
                self.render_summary(job["subject"], partial)
                self.tabs.select(0)
            self.after(150, lambda: self.watch_progress(job))

    def stop(self):
        """Give up on the current request, for example after choosing the wrong subject.

        Reading the lectures stops at once. A question that is already on its way to the AI
        cannot be called back, but its answer is thrown away.
        """
        if self.job is not None:
            self.job["stopped"] = True
        self.job = None
        self.set_busy(False)
        self.status.configure(text="Stopped. Choose a subject and press Prepare.")

    def set_busy(self, busy: bool):
        self.busy = busy
        if busy:
            self.prepare_button.pack_forget()
            self.stop_button.pack(side="right")
        else:
            self.stop_button.pack_forget()
            self.prepare_button.pack(side="right")

    def finished(self, job, subject, result, error):
        if job is not self.job:  # stopped (or replaced) in the meantime: drop the answer
            return
        self.job = None
        self.set_busy(False)
        if isinstance(error, ai_study.Cancelled):
            return
        if error is not None:
            message = str(error) if isinstance(error, ai_client.AiError) else f"Something went wrong: {error}"
            self.status.configure(text=message)
            return
        self.show_result(subject, result)

    # ----- showing the result -----

    def render_summary(self, subject, result):
        """Write the summary (all of it, or what has arrived so far) into the box."""
        def write(text):
            text.delete("1.0", "end")
            text.insert("end", f"{subject}\n", "h1")
            for section in result.summary:
                richtext.write(text, "### " + section["heading"])
                for point in section["points"]:
                    richtext.write(text, "- " + point)
            if result.key_terms:
                richtext.write(text, "### Key terms")
                for term in result.key_terms:
                    richtext.write(text, f"- **{term['term']}**: {term['meaning']}")
            if result.from_announcements:
                richtext.write(text, "### From announcements")
                for line in result.from_announcements:
                    richtext.write(text, "- " + line)

        self.text_edit(write)
        if "chat_start" in self.text.mark_names():
            self.text.mark_unset("chat_start")

    def show_result(self, subject, result):
        bundle = result.bundle
        notes = []
        if bundle:
            notes.append(
                f"Used {bundle.files_used} lecture(s) and {bundle.announcements_used} announcement(s)."
            )
            if bundle.truncated:
                notes.append("The material was long, so parts were left out. Pick fewer lectures for more detail.")
            if bundle.skipped:
                notes.append("Skipped: " + "; ".join(bundle.skipped))
        notes.append(f"Reading {result.seconds_reading:.0f} s, AI {result.seconds_ai:.0f} s.")
        self.status.configure(text=" ".join(notes))
        self.chat_history = []  # a new summary starts a new conversation
        self.render_summary(subject, result)
        self.quiz.load(result.questions)
        self.tabs.select(0)

