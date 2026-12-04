# study-kit

A desktop app for student life. Connect your school's e-learning site once, and study-kit brings in every deadline (to the second), lecture video, quiz, team selection, announcement and lecture file by itself. It also plans exams, merges and splits PDFs, and prepares you for each subject with an AI summary and quiz made from your own lectures. Everything works with a few clicks, no terminal needed. There is also a command-line tool for the same features.

Works on **Windows 10/11** and **macOS** (Apple Silicon and Intel).

![Deadlines with summary cards, dark theme](docs/screenshot-1.jpg)

![Archive view, light theme](docs/screenshot-4.jpg)

![Archive view, dark theme](docs/screenshot-2.jpg)

![Exam study plan, light theme](docs/screenshot-3.jpg)

![PDF tools tab](docs/screenshot-5.jpg)

## Features

**AI Study (summary and quiz for a subject)**

- Open the **AI Study** tab, click a subject, press **Prepare**. study-kit reads the lectures it downloaded (PDF, PPTX, DOCX; scanned PDFs through OCR), the subject's announcements, deadlines and the next exam, and asks an AI model for a summary, key terms and a multiple-choice quiz with explanations. Click the lectures you want in **Lectures** (none clicked means all). In **Exams** you choose the lectures to study for an exam, and the study plan spreads them over the days left, several per day if needed
- Works with the model you choose in **AI settings**: Claude (Anthropic), OpenAI, Google Gemini, OpenRouter, a free local Ollama model, or any OpenAI-compatible address. You need your own API key for the online services. Keys are kept in the system keychain, never in `data.json`
- **Privacy**: when you press Prepare, the text of the chosen subject's lectures and announcements is sent to the AI service you chose (nothing leaves your computer with Ollama). A confirmation is shown the first time for each service. Nothing is sent before that
- Old `.ppt`, `.doc` and `.hwp` files are not read yet

**School sync (Moodle sites, for example Kookmin eCampus or APU)**

- **File > School account**: paste your school's address (for example `ecampus.kookmin.ac.kr`) and click **Log in**. Your browser opens the school's normal login page, and the login comes back to study-kit by itself
- **File > Choose courses...**: pick the courses to follow, grouped by semester (newest first), with **This semester**, **All** and **None** buttons. New courses that start later are added by themselves
- Assignments, quizzes, lecture videos, team selections, surveys and live classes become deadlines with the exact due time, down to the second
- **Done status comes from the school**: handed-in assignments, finished quizzes, watched videos and joined teams are marked done and move to the archive. A sync never un-marks a deadline you ticked yourself
- If a professor changes a due date, the next sync updates it
- **Announcements tab**: posts from every course board (공지사항), with the full text, an unread count, a subject filter and a pop-up for new posts
- Pictures in announcements are saved and shown under the text (click one to open it); a picture that cannot be shown stays as a link. AI Study also reads the text written inside them when OCR is installed
- Lecture files (PDF, slides, documents) are downloaded into one folder per course
- Syncs every 30 minutes while the app is open, or now with **File > Sync with school now**
- Your password is never saved. Only the school's login key is kept, in Windows Credential Manager or the macOS Keychain

**Deadlines**

- Add deadlines with a title, a subject, a date and an optional exact time
- A live countdown in the **Left** column, with seconds near the deadline
- A **Type** column: ✎ Assignment, ✓ Quiz, ▶ Video, ◎ Team selection, ☰ Survey, • Mine
- **Double-click the title or type** (or click **Open on eCampus**) to open the item itself on the school site. Videos open straight in the player
- **Double-click the subject** (or click **Lectures**) to open that course's lecture folder
- Right-click a deadline for all actions
- Search by text and filter by subject
- Summary cards show how many deadlines are overdue, due in the next 7 days, and finished
- Colors show urgency: red when overdue, orange when due within 3 days
- Mark deadlines as done, then view them in the archive or restore them

**Exam planner**

- Add an exam with its date and a list of topics
- Get a day-by-day study plan that spreads the topics evenly over the days left
- Double-click an exam to open its subject's lecture folder

**PDF tools**

- **Merge** several PDFs into one, and change their order before saving
- **Split**: keep only the pages you choose, for example `1-3, 5`
- Rotating pages and extracting text (also from scans, with OCR) are available in the command-line tool; **AI Study** reads scans by itself. See [OCR](#ocr-for-scanned-pdfs)
- Clear error messages for missing files, bad page ranges, and password-protected PDFs

**Backup and calendar**

- **File > Export backup / Import backup**: save all deadlines and exams to a file and load them back. You can merge with your current data or replace it (a copy of the old data is kept)
- **File > Export calendar (.ics)**: open your deadlines and exams in Google Calendar, Outlook, or Apple Calendar

**App**

- Light, dark, or follow-the-system theme
- Rounded buttons, and a window that opens large enough to show every button
- Sharp on high-DPI screens, and the window resizes to fit
- Pop-up reminders for deadlines that are overdue, due today, or due tomorrow (can be turned off with **Notify**)
- "Start with Windows" checkbox to open the app at login (Windows only for now)

## Download

Go to the [Releases page](https://github.com/Plagudoktor0/study-kit/releases) and download the file for your system.

### Windows

1. Download `study-kit-windows.zip` and unzip it.
2. Double-click `study-kit.exe`.
3. Windows may show **"Windows protected your PC"**. Click **More info**, then **Run anyway**. This happens because the app isn't code-signed. The full source code is in this repository.
4. When you log in to your school, the browser asks whether to open study-kit. Click **Open**.

Your data is stored only on your computer, in `C:\Users\<your name>\.studykit\data.json`. Lecture files go to `Documents\study-kit lectures`.

**To uninstall:** in the app, use **File > School account > Log out** and untick **Start with Windows**. Then delete `study-kit.exe`, the `.studykit` folder and, if you like, the `study-kit lectures` folder.

### macOS (experimental)

The macOS app is built automatically by GitHub Actions and has not been tested on many Macs yet. If something doesn't work, please [open an issue](https://github.com/Plagudoktor0/study-kit/issues).

1. Download the zip for your Mac and unzip it.
2. Drag `study-kit.app` into your **Applications** folder.
3. The first time, **right-click** the app, choose **Open**, then click **Open** again. This is needed because the app isn't signed by Apple.
4. If macOS says the app is "damaged", open Terminal and run:
   ```
   xattr -dr com.apple.quarantine /Applications/study-kit.app
   ```
5. School login works like on Windows: the browser opens your school's login page, then asks to open study-kit. Click **Allow**. Open the app from **Applications** at least once first, so macOS knows it handles the login.

The workflow builds two zips: `study-kit-macos-apple-silicon.zip` (M1 or newer) and `study-kit-macos-intel.zip` (older Intel Macs). On a Mac, "Start with Mac" (a login item) and "Notify" are both off until you turn them on. Your data is stored in `~/.studykit/data.json`, and lecture files in `~/Documents/study-kit lectures`. Reminders appear as macOS notifications (you may need to allow notifications for "Script Editor" in System Settings).

**If the official Moodle app is installed** on your computer, the browser may hand the login to it instead of study-kit. Close it during the login, or log in with ID and password from the command line (see below).

PDF files and lecture files are never uploaded anywhere. Everything runs locally; study-kit only talks to your own school's site.

### OCR for scanned PDFs

OCR is included in the downloads. **AI Study** uses OCR automatically for lectures saved as scans or images, and `studykit pdf text --ocr` uses it from the command line. It runs on your computer. The first time you use each language (English, Korean, or Russian), the app downloads a small model (about 8 to 30 MB), so that first use needs an internet connection. After that it works offline.

## Run from source

Requires Python 3.10 or newer.

Windows:

```
git clone https://github.com/Plagudoktor0/study-kit.git
cd study-kit
python -m venv .venv
.venv\Scripts\activate
pip install -e .
python -m studykit.gui
```

macOS / Linux (tkinter must be installed; with Homebrew Python run `brew install python-tk` first):

```
git clone https://github.com/Plagudoktor0/study-kit.git
cd study-kit
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
python -m studykit.gui
```

When running from source on a Mac there is no `.app` to receive the browser login, so the login window asks for your ID and password instead (they go only to your school).

To use OCR when running from source, install the OCR extra instead of `pip install -e .`:

```
pip install -e ".[ocr]"
```

## Command-line tool

Deadlines (the time is optional; without it, a deadline is due at 23:59):

```
studykit add "OS assignment" --due "2026-12-01 23:59:30" --subject OS
studykit list
studykit list --all
studykit next
studykit done 1
studykit restore 1
studykit delete 1
```

School:

```
studykit school login ecampus.kookmin.ac.kr
studykit school login ecampus.kookmin.ac.kr --password
studykit school check
studykit school sync
studykit school sync --no-files
studykit school page "https://ecampus.kookmin.ac.kr/mod/ubboard/view.php?id=..."
studykit school logout
```

- `login` opens the browser login. `--password` asks for ID and password in the terminal instead.
- `check` shows what study-kit can read (courses by semester, deadlines with done status, boards, announcements, item types) and changes nothing.
- `page` reads one board or team-selection page and shows what study-kit understood. It saves a copy without login keys, useful for bug reports.

Backup and calendar:

```
studykit export backup.json
studykit import backup.json
studykit import backup.json --replace
studykit ics study.ics
studykit ics study.ics --all --no-exams
```

`import` merges with your current data by default. `--replace` replaces everything and keeps a copy of the old data file.

Exams:

```
studykit exam add "Networks" --date 2026-12-10 --topics "TCP, UDP, DNS, HTTP"
studykit exam list
studykit exam plan 1
studykit exam delete 1
```

PDF tools:

```
studykit pdf merge a.pdf b.pdf -o merged.pdf
studykit pdf split merged.pdf --pages "1-3, 5" -o part.pdf
studykit pdf rotate part.pdf --angle 90 --pages "1"
studykit pdf text part.pdf -o part.txt
```

Run `studykit --help`, `studykit school --help` or `studykit pdf --help` to see every option.

## Project structure

```
src/studykit/
  gui.py           window, tabs, File menu, and dialogs
  school_panel.py  school login window, course chooser, background sync
  moodle.py        talking to Moodle sites: login, courses, deadlines, boards, files
  sync.py          bringing school data into study-kit without duplicates
  widgets.py       rounded buttons and the table row highlight
  pdf_panel.py     the PDF tools tab (merge, split)
  ai_panel.py      the AI Study tab: subjects, summary, quiz, AI settings
  ai_study.py      collecting lectures and announcements, building the request, reading the answer
  ai_client.py     choice of AI service, API keys in the keychain, the call to the model
  pdf_tools.py     PDF logic: merge, split, rotate, extract text (used by the app and the command line)
  ocr.py           OCR for scanned PDFs
  deadlines.py     deadline logic: add, edit, done, archive, summary
  timeleft.py      how "time left" is calculated and shown
  exams.py         exam logic and the study-plan algorithm
  subjects.py      saved subjects
  backup.py        export and import of all data
  ics.py           calendar (.ics) export
  reminders.py     which deadlines need a reminder
  notifier.py      desktop notifications (Windows and macOS)
  autostart.py     "Start with Windows" setting
  theme.py         light/dark themes and high-DPI scaling
  storage.py       JSON data file
  cli.py           command-line tool
tests/             pytest tests for the logic and the command line
launcher.py        entry point for the packaged app
.github/workflows/
  ci.yml           runs the tests on Windows and macOS for every push
  build-macos.yml  builds the macOS app and attaches it to a draft release
```

## Tests

```
pip install pytest
pytest
```

The tests also run automatically on Windows and macOS for every push.

## Build the app

**Windows** (`.exe`). Use a clean virtual environment, so the app does not bundle packages it does not need:

```
python -m venv .venv-build
.venv-build\Scripts\activate
pip install -e ".[ocr]" pyinstaller
pyinstaller --onefile --windowed --name study-kit --paths src --hidden-import babel.numbers --hidden-import winotify --hidden-import keyring.backends.Windows --collect-submodules keyring --collect-all rapidocr launcher.py
```

The exe appears in the `dist` folder. Zip it as `study-kit-windows.zip` and upload it to the release. The `--hidden-import` and `--collect` options are needed because the calendar, notification and keyring libraries load some modules in a way PyInstaller can't detect, and `--collect-all rapidocr` bundles the OCR engine.

**macOS** (`.app`): PyInstaller must run on a Mac, so GitHub Actions builds it (`build-macos.yml`) for every version tag and attaches the zip to a draft release:

```
git tag v0.5.1
git push origin v0.5.1
```

Besides PyInstaller, the workflow adds `moodlemobile` to the app's `Info.plist` (so the browser can hand the school login back) and signs the app again. To build on a Mac by hand, run the same steps as in the workflow.

## Roadmap

- [x] Edit a deadline by double-clicking it
- [x] Notifications for deadlines that are due soon
- [x] Exam planner
- [x] Dark mode
- [x] PDF toolkit (merge, split, rotate, extract text)
- [x] Search and subject filter
- [x] Backup export and import
- [x] Calendar (.ics) export
- [x] OCR for scanned PDFs
- [x] macOS support (experimental)
- [x] GitHub Actions: tests on every push, macOS build for every version tag
- [x] School sync for Moodle sites: deadlines to the second, done status, videos, team selections, announcements, lecture files
- [x] AI study helper: summary and quiz per subject or lecture
- [ ] AI exam study plans
- [ ] "Start at login" on macOS
- [ ] Intel Mac build

## License

MIT

## Other schools (any Moodle, or any system with a calendar link)

- **File > Calendar links (any school)...** — paste the calendar link of your school system
  (Moodle: Calendar > Import or export calendars > Export > Get calendar URL; Google Classroom,
  Canvas and others have the same). Deadlines are read from it with no password, which also
  works when the school login is Microsoft or Google. The link is a secret, so it is kept in the
  system keychain.
- **Check this school** (same window) or `studykit school probe <address>` tells you which way
  to connect works for a site: app service (full sync) or calendar link.
- `studykit school calendar <link>` adds a link from the command line.
- **Moodle sites that switched off app logins** (for example some Kazakhstan universities): choose
  File > School account, paste the address and enter your ID and password. study-kit then uses the
  school's normal web login. The password is sent only to the school and is never saved, only the
  web session is kept in the keychain (log in again when it expires). Deadlines, announcements
  (with pictures) and lecture files work the same way. Sites with Microsoft/Google-only login
  use a calendar link instead.
