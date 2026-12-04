import re
from datetime import date, datetime
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from studykit import (
    backup,
    deadlines,
    exams,
    ical,
    ics,
    moodle,
    probe,
    ocr,
    pdf_tools,
    sync,
    timeleft,
)

app = typer.Typer(help="study-kit: small tools for student life.")
exam_app = typer.Typer(help="Add exams and get a day-by-day study plan.")
pdf_app = typer.Typer(help="Merge, split, rotate PDFs and extract their text.")
app.add_typer(exam_app, name="exam")
app.add_typer(pdf_app, name="pdf")
school_app = typer.Typer(help="Sync deadlines and lecture files from your school's Moodle site.")
app.add_typer(school_app, name="school")
console = Console()

DATE_FORMATS = ["%Y-%m-%d"]


def fail(message: str) -> None:
    """Print a red error and stop with a non-zero exit code."""
    console.print(f"[red]{message}[/red]")
    raise typer.Exit(code=1)


# ---------- Deadlines ----------


@app.command()
def add(
    title: str = typer.Argument(..., help="What needs to be done"),
    due: str = typer.Option(
        ...,
        "--due",
        "-d",
        help='2026-12-01 (means 23:59), "2026-12-01 14:30" or "2026-12-01 14:30:15"',
    ),
    subject: str = typer.Option("", "--subject", "-s", help="Course name"),
):
    """Add a new deadline."""
    try:
        moment = timeleft.parse_input(due)
    except ValueError as error:
        fail(str(error))
    item = deadlines.add_deadline(title, subject, moment)
    console.print(f"[green]Added #{item['id']}:[/green] {item['title']} (due {item['due']})")


@app.command("list")
def list_cmd(
    include_all: bool = typer.Option(False, "--all", "-a", help="Include finished deadlines"),
    subject: str = typer.Option("", "--subject", "-s", help="Only this subject"),
    search: str = typer.Option("", "--search", "-q", help="Only titles or subjects with this text"),
):
    """Show deadlines, closest first."""
    items = deadlines.list_deadlines(include_done=include_all)
    filtering = bool(subject.strip() or search.strip())
    items = deadlines.filter_items(items, search, subject)
    if not items:
        if filtering:
            console.print("No deadlines match this filter.")
        else:
            console.print("No deadlines yet. Add one with: studykit add")
        return

    table = Table(title="Deadlines")
    table.add_column("ID", justify="right")
    table.add_column("Due")
    table.add_column("Subject")
    table.add_column("Title")
    table.add_column("Done")
    for d in items:
        table.add_row(
            str(d["id"]),
            timeleft.due_text(d["due"]),
            d["subject"],
            d["title"],
            "yes" if d["done"] else "no",
        )
    console.print(table)


@app.command()
def done(deadline_id: int = typer.Argument(..., help="ID from 'studykit list'")):
    """Mark a deadline as finished."""
    item = deadlines.mark_done(deadline_id)
    if item is None:
        fail(f"No deadline with ID {deadline_id}.")
    console.print(f"[green]Done:[/green] {item['title']}")


@app.command()
def restore(deadline_id: int = typer.Argument(..., help="ID from 'studykit list --all'")):
    """Move a finished deadline back to the active list."""
    item = deadlines.restore_deadline(deadline_id)
    if item is None:
        fail(f"No deadline with ID {deadline_id}.")
    console.print(f"[green]Restored:[/green] {item['title']}")


@app.command()
def delete(deadline_id: int = typer.Argument(..., help="ID from 'studykit list --all'")):
    """Delete a deadline permanently."""
    if not deadlines.delete_deadline(deadline_id):
        fail(f"No deadline with ID {deadline_id}.")
    console.print(f"[green]Deleted deadline #{deadline_id}.[/green]")


@app.command("next")
def next_cmd():
    """Show the closest unfinished deadline."""
    item = deadlines.next_deadline()
    if item is None:
        console.print("Nothing due. Enjoy the free time!")
        return
    days = deadlines.days_left(item)
    if days < 0:
        when = f"[red]overdue by {-days} day(s)[/red]"
    elif days == 0:
        when = "[yellow]due today[/yellow]"
    else:
        when = f"in {days} day(s)"
    subject = item["subject"] or "no subject"
    left, _ = timeleft.countdown(item["due"])
    console.print(
        f"[bold]{item['title']}[/bold] ({subject}), due {timeleft.due_text(item['due'])}, "
        f"{when} ({left})"
    )


# ---------- Backup and calendar ----------


@app.command("export")
def export_cmd(
    output: Path = typer.Argument(..., help="Backup file to write, e.g. backup.json"),
):
    """Save all deadlines and exams to a backup file."""
    try:
        counts = backup.export_data(output)
    except backup.BackupError as error:
        fail(str(error))
    console.print(
        f"[green]Saved:[/green] {output} ({counts['deadlines']} deadlines, {counts['exams']} exams)"
    )


@app.command("import")
def import_cmd(
    source: Path = typer.Argument(..., help="Backup file made by 'studykit export'"),
    replace: bool = typer.Option(
        False, "--replace", help="Replace ALL current data (a copy of it is kept)"
    ),
):
    """Load a backup. By default it is merged with your current data."""
    try:
        result = backup.import_data(source, replace=replace)
    except backup.BackupError as error:
        fail(str(error))
    console.print(
        f"[green]Imported:[/green] {result['deadlines']} deadlines, {result['exams']} exams "
        f"({result['skipped']} already there)"
    )


@app.command("ics")
def ics_cmd(
    output: Path = typer.Argument(..., help="Calendar file to write, e.g. study.ics"),
    include_done: bool = typer.Option(False, "--all", "-a", help="Include finished deadlines"),
    no_exams: bool = typer.Option(False, "--no-exams", help="Deadlines only"),
):
    """Export deadlines and exams to a calendar file (.ics)."""
    try:
        count = ics.export_ics(output, include_done=include_done, include_exams=not no_exams)
    except OSError as error:
        fail(f"Could not write {output.name}: {error.strerror}")
    console.print(f"[green]Saved:[/green] {output} ({count} events)")


# ---------- Exams ----------


def find_exam(exam_id: int) -> dict:
    for exam in exams.list_exams():
        if exam["id"] == exam_id:
            return exam
    fail(f"No exam with ID {exam_id}.")


@exam_app.command("add")
def exam_add(
    subject: str = typer.Argument(..., help="Course name"),
    exam_date: datetime = typer.Option(
        ..., "--date", "-d", formats=DATE_FORMATS, help="Exam date, e.g. 2026-12-08"
    ),
    topics: str = typer.Option(
        ..., "--topics", "-t", help='Comma-separated, e.g. "RISC-V, datapath, caches"'
    ),
):
    """Add an exam with its topics."""
    topic_list = exams.parse_topics(topics)
    if not topic_list:
        fail("Add at least one topic.")
    item = exams.add_exam(subject, exam_date.date(), topic_list)
    console.print(
        f"[green]Added exam #{item['id']}:[/green] {item['subject']} "
        f"({len(topic_list)} topics, on {item['date']})"
    )


@exam_app.command("list")
def exam_list():
    """Show exams, closest first."""
    items = exams.list_exams()
    if not items:
        console.print("No exams yet. Add one with: studykit exam add")
        return
    table = Table(title="Exams")
    table.add_column("ID", justify="right")
    table.add_column("Date")
    table.add_column("Left")
    table.add_column("Subject")
    table.add_column("Topics", justify="right")
    today = date.today()
    for e in items:
        left, _ = timeleft.exam_label(timeleft.days_until(e["date"], today))
        table.add_row(str(e["id"]), e["date"], left, e["subject"], str(len(exams.plan_items(e))))
    console.print(table)


@exam_app.command("plan")
def exam_plan(exam_id: int = typer.Argument(..., help="ID from 'studykit exam list'")):
    """Print the day-by-day study plan for one exam."""
    exam = find_exam(exam_id)
    exam_date = date.fromisoformat(exam["date"])
    plan = exams.make_plan(exams.plan_items(exam), exam_date)
    if not plan:
        fail("No plan: the exam is today or has passed.")
    console.print(f"[bold]{exam['subject']}[/bold]")
    for day, day_topics in plan:
        console.print(f"{day.strftime('%a %d %b')}:  {', '.join(day_topics)}")
    console.print(f"[bold]{exam_date.strftime('%a %d %b')}:  EXAM[/bold]")


@exam_app.command("delete")
def exam_delete(exam_id: int = typer.Argument(..., help="ID from 'studykit exam list'")):
    """Delete an exam permanently."""
    if not exams.delete_exam(exam_id):
        fail(f"No exam with ID {exam_id}.")
    console.print(f"[green]Deleted exam #{exam_id}.[/green]")


# ---------- PDF tools ----------


def pdf_run(action):
    """Run a pdf_tools call and turn PdfToolError into a clean red message."""
    try:
        return action()
    except pdf_tools.PdfToolError as error:
        fail(str(error))


@pdf_app.command("merge")
def pdf_merge(
    files: list[Path] = typer.Argument(..., help="PDFs to join, in order"),
    output: Path = typer.Option(..., "--output", "-o", help="Name of the merged PDF"),
):
    """Join several PDFs into one."""
    pdf_run(lambda: pdf_tools.merge_pdfs(files, output))
    console.print(f"[green]Saved:[/green] {output}")


@pdf_app.command("split")
def pdf_split(
    source: Path = typer.Argument(..., help="PDF to take pages from"),
    pages: str = typer.Option(..., "--pages", "-p", help='Pages to keep, e.g. "1-3, 5"'),
    output: Path = typer.Option(None, "--output", "-o", help="Default: <name>_pages.pdf"),
):
    """Save only some pages of a PDF as a new file."""
    output = output or source.with_name(f"{source.stem}_pages.pdf")
    pdf_run(lambda: pdf_tools.split_pdf(source, pages, output))
    console.print(f"[green]Saved:[/green] {output}")


@pdf_app.command("rotate")
def pdf_rotate(
    source: Path = typer.Argument(..., help="PDF to rotate"),
    angle: int = typer.Option(90, "--angle", "-a", help="Clockwise: 90, 180 or 270"),
    pages: str = typer.Option("", "--pages", "-p", help="Pages to rotate (default: all)"),
    output: Path = typer.Option(None, "--output", "-o", help="Default: <name>_rotated.pdf"),
):
    """Rotate pages of a PDF clockwise."""
    output = output or source.with_name(f"{source.stem}_rotated.pdf")
    pdf_run(lambda: pdf_tools.rotate_pdf(source, output, angle, pages))
    console.print(f"[green]Saved:[/green] {output}")


@pdf_app.command("text")
def pdf_text(
    source: Path = typer.Argument(..., help="PDF to read"),
    output: Path = typer.Option(None, "--output", "-o", help="Default: <name>.txt"),
    use_ocr: bool = typer.Option(False, "--ocr", help="Also read text inside pictures (slow)"),
    lang: str = typer.Option("en", "--lang", "-l", help="OCR language: " + ", ".join(ocr.LANGUAGES)),
    all_pages: bool = typer.Option(
        False, "--all-pages", help="With --ocr: read every page as a picture"
    ),
):
    """Extract the text of a PDF into a .txt file. Add --ocr for scans and slide images."""
    output = output or source.with_suffix(".txt")
    if not use_ocr:
        count = pdf_run(lambda: pdf_tools.extract_text(source, output))
        if count == 0:
            console.print(
                "[yellow]No text found. This PDF may be a scan. Try again with --ocr.[/yellow]"
            )
        console.print(f"[green]Saved:[/green] {output} ({count} characters)")
        return

    if lang not in ocr.LANGUAGES:
        fail(f"Unknown language '{lang}'. Choose from: {', '.join(ocr.LANGUAGES)}")
    with console.status("Reading pages (the first run downloads a model)...") as status:

        def progress(done: int, total: int) -> None:
            status.update(f"Reading pages... {done}/{total}")

        result = pdf_run(lambda: ocr.extract_text_ocr(source, output, lang, all_pages, progress))
    if result["characters"] == 0:
        console.print("[yellow]No text found, even with OCR.[/yellow]")
    console.print(
        f"[green]Saved:[/green] {output} ({result['characters']} characters, "
        f"{result['ocr_pages']} of {result['pages']} pages read with OCR)"
    )


# ---------- School site (Moodle: eCampus, APU, ...) ----------


def school_client() -> moodle.Client:
    try:
        saved = moodle.load_login()
    except moodle.MoodleError as error:
        fail(str(error))
    if saved is None:
        fail("Not logged in. Run: studykit school login")
    return moodle.make_client(saved)


@school_app.command("login")
def school_login(
    site: str = typer.Argument(
        ..., help="Your school's e-learning address, e.g. ecampus.myuni.ac.kr"
    ),
    password: bool = typer.Option(
        False, "--password", help="Type ID and password here instead of using the browser"
    ),
):
    """Log in once through your browser (the school's normal login page)."""
    try:
        config = moodle.site_config(moodle.normalize_site(site))
    except moodle.MoodleError as error:
        fail(str(error))
    console.print(f"[bold]{config['name']}[/bold] ({config['site']})")
    if password:
        username = typer.prompt("ID")
        secret = typer.prompt("Password (not saved)", hide_input=True)
        try:
            token, private = moodle.get_tokens(username, secret, config["site"])
            moodle.save_login(config["site"], username, token, private)
        except moodle.MoodleError as error:
            fail(str(error))
    else:
        browser_login(config["site"])
    console.print("[green]Logged in.[/green] Now run: studykit school sync")


def browser_login(site: str, wait_seconds: int = 300) -> None:
    """Open the school's login page and wait until the browser hands the token back."""
    import time
    import webbrowser

    try:
        moodle.delete_login()
        url = sync.start_browser_login(site)
    except moodle.MoodleError as error:
        fail(str(error))
    console.print("Log in in the browser. When it asks to open study-kit (or Python), allow it.")
    webbrowser.open(url)
    with console.status("Waiting for the login..."):
        for _ in range(wait_seconds // 2):
            time.sleep(2)
            saved = moodle.load_login()
            if saved and saved["site"] == site:
                return
    fail("No login arrived within 5 minutes. Run 'studykit school login' to try again.")


@school_app.command("callback", hidden=True)
def school_callback(address: str = typer.Argument(...)):
    """Run by Windows when the browser opens moodlemobile://... after a browser login."""
    try:
        sync.finish_browser_login(address)
    except moodle.MoodleError as error:
        fail(str(error))
    console.print("[green]Logged in.[/green] You can close this window.")


@school_app.command("logout")
def school_logout():
    """Forget the saved login."""
    try:
        moodle.delete_login()
    except moodle.MoodleError as error:
        fail(str(error))
    console.print("[green]Logged out.[/green]")


@school_app.command("probe")
def school_probe(address: str = typer.Argument(..., help="The school's e-learning address")):
    """Check how a school's site can be connected. Needs no login."""
    try:
        with console.status("Checking the site..."):
            report = probe.probe(address)
    except moodle.MoodleError as error:
        fail(str(error))
    console.print(probe.explain(report), markup=False)


@school_app.command("calendar")
def school_calendar(
    link: str = typer.Argument(None, help="A calendar (.ics / webcal) link to add"),
    remove: bool = typer.Option(False, "--remove", help="Remove the link instead of adding it"),
):
    """Add, remove or list calendar links, and read deadlines from them."""
    try:
        if link and remove:
            ical.remove_feed(ical.clean_link(link))
        elif link:
            ical.add_feed(link)
        feeds = ical.load_feeds()
        if not feeds:
            console.print("No calendar links yet. Add one: studykit school calendar <link>")
            return
        for feed in feeds:
            console.print(f"- {ical.describe(feed)}", markup=False)
        if link and not remove:
            with console.status("Reading the calendar..."):
                result = sync.run_feeds()
            d = result["deadlines"]
            console.print(f"{d['added']} new, {d['updated']} updated deadlines.")
            for p in result["problems"]:
                console.print(f"[yellow]{p}[/yellow]")
    except ical.FeedError as error:
        fail(str(error))


@school_app.command("raw")
def school_raw(text: str):
    """Show everything the school sends about items whose name contains TEXT (to find why a date is wrong)."""
    client = school_client()
    if not hasattr(client, "contents"):
        fail("This login mode cannot show raw items.")
    try:
        info = client.site_info()
        courses = [c for c in client.courses(info["userid"]) if c["current"]] or []
        for course in courses:
            for section, module in client.modules(course["id"]):
                if text.lower() in (module.get("name") or "").lower():
                    keep = {k: module.get(k) for k in ("id", "modname", "instance", "dates", "description", "completiondata")}
                    console.print(f"[bold]{course['name']}[/bold] / {section}")
                    console.print(keep)
        now = datetime.now()
        answer = client.call(
            "core_calendar_get_calendar_events",
            events={"courseids": [c["id"] for c in courses]},
            options={"userevents": 0, "siteevents": 0,
                     "timestart": int(now.timestamp()) - 200 * 86400,
                     "timeend": int(now.timestamp()) + 200 * 86400},
        )
        for event in answer.get("events", []):
            if text.lower() in (event.get("name") or "").lower():
                console.print({k: event.get(k) for k in ("name", "modulename", "instance", "eventtype", "timestart", "timeduration")})
    except moodle.MoodleError as error:
        fail(str(error))


@school_app.command("check")
def school_check():
    """Show what study-kit can read from the school site. Changes nothing."""
    client = school_client()
    try:
        with console.status("Reading the school site..."):
            report = moodle.check(client)
    except moodle.MoodleError as error:
        fail(str(error))
    console.print(f"[bold]{report['site']}[/bold], logged in as {report['user']}")
    console.print(f"Courses: {len(report['courses'])}")
    for semester, group in sync.semesters(report["courses"]):
        console.print(f"[bold]{semester}[/bold]")
        for course in group:
            now = " [green](now)[/green]" if course["current"] else ""
            console.print(f"  - {course['name']}{now}")
    console.print(f"Checked below: {len(report['checked'])} courses running now")

    table = Table(title="Deadlines found")
    for column in ("Due", "Type", "Subject", "Title", "Done"):
        table.add_column(column)
    done_marks = {True: "[green]yes[/green]", False: "no", None: "?"}
    for item in report["deadlines"]:
        table.add_row(
            item["due"].strftime("%Y-%m-%d %H:%M:%S"),
            moodle.display_kind(item["kind"]),
            item["subject"],
            item["title"],
            done_marks[item.get("finished")],
        )
    console.print(table)
    console.print("Done: yes = handed in / watched, no = not yet, ? = eCampus does not say")

    by_course = {}
    for file in report["files"]:
        by_course[file["course"]] = by_course.get(file["course"], 0) + 1
    console.print(f"Lecture files found: {len(report['files'])}")
    for name, count in by_course.items():
        console.print(f"  - {name}: {count}")

    console.print(f"Team selections: {len(report.get('teams', []))}")
    for team in report.get("teams", []):
        due = team["due"].strftime("%Y-%m-%d %H:%M") if team["due"] else "no deadline given"
        console.print(f"  - {team['subject']}: {team['title']} ({due})")

    boards = report.get("boards", [])
    console.print(f"Notice boards: {len(boards)}")
    for course, name in boards:
        console.print(f"  - {course}: {name}")
    login = "ready" if report.get("web_login") else "log out and log in again to turn it on"
    console.print(f"Web login for boards: {login}")
    functions = ", ".join(report.get("board_functions", [])) or "none"
    console.print(f"Board functions of the school's app service: {functions}")
    console.print(f"Announcements found: {len(report['announcements'])}")
    for item in report["announcements"][:5]:
        when = item["time"].strftime("%Y-%m-%d") if item.get("time") else "?"
        text = "with text" if item.get("text") else "no text"
        console.print(f"  - {when} {item['course']}: {item['title']} ({text})")
    kinds = ", ".join(f"{name} {count}" for name, count in sorted(report["module_types"].items()))
    console.print(f"Item types in these courses: {kinds}")
    for problem in report["problems"]:
        console.print(f"[yellow]Could not read {problem}[/yellow]")


@school_app.command("page")
def school_page(url: str = typer.Argument(..., help="A 공지사항 or team selection address")):
    """Read one eCampus page as you, to see what study-kit understands of it. Changes nothing.

    A copy of the page is saved (without login keys) so it can be sent for a fix.
    """
    client = school_client()
    try:
        with console.status("Reading the page..."):
            page = client.web_page(url)
    except moodle.MoodleError as error:
        fail(str(error))
    title = re.search(r"<title>(.*?)</title>", page, re.IGNORECASE | re.DOTALL)
    console.print("[green]Web login works.[/green]")
    console.print(f"Page title: {moodle.strip_tags(title.group(1)) if title else '?'}")
    if "ubboard" in url:
        posts = moodle.board_posts(page, client.base_url)
        console.print(f"Posts understood: {len(posts)}")
        for post in posts[:5]:
            when = post["time"].strftime("%Y-%m-%d %H:%M") if post["time"] else "no date"
            console.print(f"  - {when}  {post['title']}")
    if "ubgroup" in url:
        team = moodle.team_info(page)
        due = team["due"].strftime("%Y-%m-%d %H:%M") if team["due"] else "not found"
        joined = {True: "yes", False: "no", None: "?"}[team["joined"]]
        console.print(f"Closing date: {due}")
        console.print(f"You are in a team: {joined}")
    target = Path.home() / "Desktop" / "studykit-page.html"
    if not target.parent.is_dir():
        target = Path.home() / "studykit-page.html"
    target.write_text(moodle.redact(page), encoding="utf-8")
    console.print(f"Saved a copy without login keys: {target}")


@school_app.command("sync")
def school_sync(
    no_files: bool = typer.Option(False, "--no-files", help="Deadlines only, no downloads"),
):
    """Add and update school deadlines, and download new lecture files."""
    client = school_client()
    try:
        with console.status("Syncing...") as status:

            def progress(text: str, done: int, total: int) -> None:
                status.update(f"{text}... {done}/{total}" if total else f"{text}...")

            result = sync.run(client, with_files=not no_files, progress=progress)
    except moodle.MoodleError as error:
        fail(str(error))
    d = result["deadlines"]
    console.print(
        f"[green]Deadlines:[/green] {d['added']} new, {d['updated']} updated, "
        f"{d['completed']} handed in, {d['unchanged']} unchanged ({result['courses']} courses)"
    )
    console.print(f"[green]Announcements:[/green] {result.get('announcements', 0)} new")
    if "files" in result:
        f = result["files"]
        console.print(
            f"[green]Lecture files:[/green] {f['downloaded']} downloaded, {f['failed']} failed, "
            f"in {sync.lectures_folder()}"
        )
        for error in f["errors"]:
            console.print(f"[yellow]{error}[/yellow]")
    for problem in result["problems"]:
        console.print(f"[yellow]Could not read {problem}[/yellow]")


if __name__ == "__main__":
    app()
