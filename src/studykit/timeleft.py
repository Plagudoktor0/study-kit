"""One place that decides how 'time left' is calculated and shown.

Used by the window, the command line and the reminders, so they always agree.

A deadline's due time is saved as text:
- "2026-12-01"           a day only; it means the end of that day (23:59)
- "2026-12-01T14:30:00"  an exact time, down to the second
"""

from datetime import date, datetime, time

SOON_DAYS = 3  # a deadline this close (or closer) is shown in orange
END_OF_DAY = time(23, 59)

INPUT_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
)


def parse_due(value: date | datetime | str) -> datetime:
    """The exact moment a deadline is due. A day without a time means 23:59 that day."""
    if isinstance(value, datetime):
        return value.replace(microsecond=0)
    if isinstance(value, date):
        return datetime.combine(value, END_OF_DAY)
    text = value.strip()
    if len(text) == 10:
        return datetime.combine(date.fromisoformat(text), END_OF_DAY)
    return datetime.fromisoformat(text).replace(microsecond=0, tzinfo=None)


def parse_input(text: str) -> date | datetime:
    """What a person typed: '2026-12-01', '2026-12-01 14:30' or '2026-12-01 14:30:15'."""
    text = text.strip()
    try:
        return date.fromisoformat(text) if len(text) == 10 else _parse_time(text)
    except ValueError:
        raise ValueError(
            f"'{text}' is not a date. Use 2026-12-01, 2026-12-01 14:30 or 2026-12-01 14:30:15"
        ) from None


def _parse_time(text: str) -> datetime:
    for fmt in INPUT_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(text)


def to_storage(value: date | datetime) -> str:
    """Text for the data file. A plain day stays a plain day."""
    if isinstance(value, datetime):
        return value.replace(microsecond=0, tzinfo=None).isoformat(timespec="seconds")
    return value.isoformat()


def has_time(value: str) -> bool:
    return len(value.strip()) > 10


def due_text(value: str) -> str:
    """For tables: '2026-12-01 23:59' or, when seconds are set, '2026-12-01 14:30:15'."""
    moment = parse_due(value)
    return moment.strftime("%Y-%m-%d %H:%M:%S" if moment.second else "%Y-%m-%d %H:%M")


def seconds_until(value: date | datetime | str, now: datetime | None = None) -> int:
    """Seconds from `now` until the deadline. Negative = overdue."""
    return int((parse_due(value) - (now or datetime.now())).total_seconds())


def format_duration(seconds: int) -> str:
    """'2 d 03:14:27', or '03:14:27' when less than a day is left."""
    seconds = abs(int(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    clock = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{days} d {clock}" if days else clock


def countdown(value: str, now: datetime | None = None) -> tuple[str, str]:
    """Live text and row tag: 'overdue 1 d 02:00:00', '05:12:09', '2 d 03:14:27'."""
    left = seconds_until(value, now)
    if left < 0:
        return f"overdue {format_duration(left)}", "overdue"
    return format_duration(left), "soon" if left <= SOON_DAYS * 86400 else ""


def short_countdown(value: str, now: datetime | None = None) -> tuple[str, str]:
    """Like countdown, but shorter for the table: '728 d late', 'late 05:12:09', '2 d 03:14:27'.

    Seconds only matter close to the deadline, so a deadline that is over a day late
    shows only days."""
    left = seconds_until(value, now)
    if left < 0:
        late = -left
        text = f"{late // 86400} d late" if late >= 86400 else f"late {format_duration(late)}"
        return text, "overdue"
    return countdown(value, now)


def days_until(day: date | datetime | str, today: date | None = None) -> int:
    """Calendar days from `today` to the due day. Negative = past. Times are ignored."""
    if isinstance(day, str):
        day = parse_due(day)
    if isinstance(day, datetime):
        day = day.date()
    return (day - (today or date.today())).days


def _upcoming(days: int) -> tuple[str, str]:
    """(text, color tag) for today or a future day. The tag is '' for 'no special color'."""
    if days == 0:
        return "today", "soon"
    return f"in {days} d", "soon" if days <= SOON_DAYS else ""


def deadline_label(days: int) -> tuple[str, str]:
    """Text and row tag for a deadline: 'overdue 2 d', 'today', 'in 5 d'."""
    if days < 0:
        return f"overdue {-days} d", "overdue"
    return _upcoming(days)


def exam_label(days: int) -> tuple[str, str]:
    """Text and row tag for an exam: 'passed', 'today', 'in 5 d'."""
    if days < 0:
        return "passed", "finished"
    return _upcoming(days)
