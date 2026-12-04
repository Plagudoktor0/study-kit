"""Read deadlines from a calendar link (iCal / .ics feed).

Almost every school system can show a "subscribe to calendar" link: Moodle (Calendar >
Import or export calendars > Export), Google Classroom, Canvas, Blackboard, Platonus-like
systems that offer a calendar, Microsoft Teams... One reader serves them all, and it
works even when the school's login is Microsoft/Google single sign-on, because the link
carries its own secret key.

Calendar links are secrets (anyone with the link can read the calendar), so they are kept
in the system keychain, never in data.json.
"""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from studykit import moodle, net

KEYRING_NAME = "ics_feeds"
TIMEOUT = 30
MAX_BYTES = 5_000_000
KEEP_PAST_DAYS = 14  # older events are history, not deadlines


# Calendar events that are not a hand-in date: "X opens" (for example the day a video is
# added) and "X is expected to be completed". Moodle writes these words in the site's language.
NOT_DEADLINE = re.compile(
    r"\b(opens?|opened|opening|expected|начал|открыва|открыт|ожида|ашыла|ашық|күтіл|열림|오픈|예상)",
    re.IGNORECASE,
)


class FeedError(Exception):
    """A calendar link problem the user can understand."""


# ---------- Saved links ----------


def load_feeds() -> list[str]:
    try:
        raw = moodle._keyring().get_password(moodle.KEYRING_SERVICE, KEYRING_NAME)
        feeds = json.loads(raw) if raw else []
    except Exception:  # noqa: BLE001 - no keychain means no links
        return []
    return [f for f in feeds if isinstance(f, str)]


def save_feeds(feeds: list[str]) -> None:
    try:
        moodle._keyring().set_password(
            moodle.KEYRING_SERVICE, KEYRING_NAME, json.dumps(feeds)
        )
    except moodle.MoodleError as error:
        raise FeedError(str(error)) from None
    except Exception as error:  # noqa: BLE001
        raise FeedError(f"Could not save the link in the system keychain: {error}") from None


def clean_link(link: str) -> str:
    link = link.strip()
    if link.lower().startswith("webcal://"):
        link = "https://" + link[9:]
    parts = urllib.parse.urlsplit(link)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise FeedError("Paste the calendar link (it starts with https:// or webcal://).")
    return link


def add_feed(link: str) -> list[str]:
    link = clean_link(link)
    feeds = load_feeds()
    if link not in feeds:
        feeds.append(link)
        save_feeds(feeds)
    return feeds


def remove_feed(link: str) -> list[str]:
    feeds = [f for f in load_feeds() if f != link]
    save_feeds(feeds)
    return feeds


def describe(link: str) -> str:
    """A safe label for a link: the site only, never the secret key."""
    parts = urllib.parse.urlsplit(link)
    return f"{parts.netloc}{parts.path[:30]}"


# ---------- Reading ----------


def fetch(link: str) -> str:
    request = urllib.request.Request(link, headers={"User-Agent": moodle.USER_AGENT})
    try:
        with net.urlopen(request, TIMEOUT) as response:
            raw = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise FeedError(f"The calendar link was refused (error {error.code}). Make a new link.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise FeedError(f"Could not reach the calendar link: {net.reason(error)}.") from None
    if len(raw) > MAX_BYTES:
        raise FeedError("The calendar is too large.")
    text = raw.decode("utf-8", errors="replace")
    if "BEGIN:VCALENDAR" not in text:
        raise FeedError("This link is not a calendar (.ics) link.")
    return text


def unescape(value: str) -> str:
    out, i = [], 0
    while i < len(value):
        if value[i] == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            out.append("\n" if nxt in "nN" else nxt)
            i += 2
        else:
            out.append(value[i])
            i += 1
    return "".join(out)


def unfold(text: str) -> list[str]:
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    return lines


def parse_time(value: str, params: str = "") -> date | datetime | None:
    """A calendar time as local time; a plain day stays a plain day."""
    value = value.strip()
    try:
        if re.fullmatch(r"\d{8}", value):
            return datetime.strptime(value, "%Y%m%d").date()
        if re.fullmatch(r"\d{8}T\d{6}Z", value):
            utc = datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
            return utc.astimezone().replace(tzinfo=None)
        if re.fullmatch(r"\d{8}T\d{6}", value):
            return datetime.strptime(value, "%Y%m%dT%H%M%S")  # the calendar's own clock
    except ValueError:
        return None
    return None


def parse(text: str) -> list[dict]:
    """The events of a calendar: uid, title, start, end, description, url, category."""
    events, current = [], None
    for line in unfold(text):
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            if current is not None and current.get("start") and current.get("title"):
                events.append(current)
            current = None
        elif current is not None and ":" in line:
            head, value = line.split(":", 1)
            name, _, params = head.partition(";")
            name = name.upper()
            if name == "UID":
                current["uid"] = value.strip()
            elif name == "SUMMARY":
                current["title"] = unescape(value).strip()
            elif name == "DESCRIPTION":
                current["description"] = unescape(value).strip()
            elif name == "URL":
                current["url"] = value.strip()
            elif name == "CATEGORIES":
                current["category"] = unescape(value.split(",")[0]).strip()
            elif name == "DTSTART":
                current["start"] = parse_time(value, params)
            elif name in ("DTEND", "DUE"):
                current["end"] = parse_time(value, params)
    return events


def deadlines_from(text: str, now: datetime | None = None) -> list[dict]:
    """Calendar events as deadlines in the shape sync_deadlines wants."""
    now = now or datetime.now()
    oldest = now - timedelta(days=KEEP_PAST_DAYS)
    found = []
    for event in parse(text):
        if NOT_DEADLINE.search(event["title"]):
            continue
        due = event["start"]  # Moodle and most systems put the due time at the start
        stamp = due if isinstance(due, datetime) else datetime.combine(due, datetime.min.time())
        if stamp < oldest:
            continue
        uid = event.get("uid") or f"{event['title']}-{event['start']}"
        found.append(
            {
                "title": event["title"],
                "subject": event.get("category", ""),
                "due": due,
                "source": f"ics:{uid}",
                "url": event.get("url", ""),
                "kind": "calendar",
            }
        )
    return found
