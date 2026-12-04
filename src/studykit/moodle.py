"""Read deadlines and lecture files from a school's Moodle site (eCampus, APU Moodle, ...).

Many universities run Moodle. This uses Moodle's web service, the same one the official
Moodle mobile app uses, so it works for any school that allows that app.

Two ways to log in, depending on the school (study-kit asks the site which one):
- ID and password (for example Kookmin eCampus): the password goes only to the school site.
- Browser login (for example APU, with Microsoft accounts): the browser opens the school's
  login page, and the school hands study-kit a token afterwards.

Either way only the token (a long key) is saved, in Windows Credential Manager or the macOS
Keychain. Your password is never saved.

Everything here works without the window, so it can be tested and used from the command line.
Network access goes through one function (`http_post`), so tests can replace it.
"""

import base64
import hashlib
import http.cookiejar
import html
import json
import random
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from studykit import net

SERVICE = "moodle_mobile_app"
URL_SCHEME = "moodlemobile"  # the address the school sends the browser back to
KEYRING_SERVICE = "study-kit-school"
TIMEOUT = 30  # seconds per request
# Moodle gives a web login (needed for 공지사항 boards and team pages) only to requests that
# say they come from the Moodle app, so study-kit says so, like other Moodle desktop tools.
USER_AGENT = "Mozilla/5.0 (study-kit) MoodleMobile"

FILE_TYPES = (".pdf", ".ppt", ".pptx", ".doc", ".docx", ".hwp", ".hwpx")


class MoodleError(Exception):
    """A problem the user can understand: no internet, wrong password, the site changed."""


class NotLecture(MoodleError):
    """A course item that is a web page or a link, not a lecture file. Not an error."""


WEB_TOKEN = "web-session"  # saved in place of a token when the school has no app login


class LoginExpired(MoodleError):
    """The saved token no longer works. Log in again."""


# ---------- Network ----------


def flatten(params: dict) -> list[tuple[str, str]]:
    """Moodle wants lists as courseids[0]=5&courseids[1]=7, and dicts as a[key]=value."""
    pairs = []

    def add(prefix, value):
        if isinstance(value, dict):
            for key, inner in value.items():
                add(f"{prefix}[{key}]", inner)
        elif isinstance(value, (list, tuple)):
            for index, inner in enumerate(value):
                add(f"{prefix}[{index}]", inner)
        elif isinstance(value, bool):
            pairs.append((prefix, "1" if value else "0"))
        else:
            pairs.append((prefix, str(value)))

    for key, value in params.items():
        add(key, value)
    return pairs


def http_post(url: str, pairs: list[tuple[str, str]]) -> bytes:
    """Send a form POST and return the raw answer."""
    data = urllib.parse.urlencode(pairs).encode()
    request = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    try:
        with net.urlopen(request, TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise MoodleError(f"The school site answered with error {error.code}.") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise MoodleError(f"Could not reach the school site: {net.reason(error)}.") from error


def http_get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with net.urlopen(request, TIMEOUT) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise MoodleError(f"The school site answered with error {error.code}.") from error
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise MoodleError(f"Could not reach the school site: {net.reason(error)}.") from error


def parse_json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise MoodleError(
            "The school site sent an answer study-kit could not read. Is this a Moodle site?"
        ) from error


# ---------- Which school, and how to log in ----------


def normalize_site(address: str) -> str:
    """'ecampus.kookmin.ac.kr/login/index.php' -> 'https://ecampus.kookmin.ac.kr'."""
    address = address.strip()
    if not address:
        raise MoodleError("Paste your school's e-learning address, e.g. ecampus.myuni.ac.kr")
    if not re.match(r"^https?://", address, re.IGNORECASE):
        address = "https://" + address
    parts = urllib.parse.urlsplit(address)
    if not parts.netloc:
        raise MoodleError(f"'{address}' is not a web address.")
    path = parts.path
    for marker in ("/login/", "/my/", "/course/", "/mod/", "/user/", "/admin/", "/index.php"):
        if marker in path:
            path = path[: path.index(marker)]
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{path.rstrip('/')}"


def site_config(site: str, get=None) -> dict:
    """Ask the site (no login needed) for its name and how its app login works."""
    get = get or http_get
    args = json.dumps([{"index": 0, "methodname": "tool_mobile_get_public_config", "args": {}}])
    url = f"{site}/lib/ajax/service-nologin.php?" + urllib.parse.urlencode({"args": args})
    answer = parse_json(get(url))
    if not isinstance(answer, list) or not answer or answer[0].get("error"):
        raise MoodleError("This site does not look like Moodle, or it blocks app logins.")
    data = answer[0].get("data", {})
    if not data.get("enablemobilewebservice"):
        raise MoodleError("This school has switched off logins from apps.")
    login_type = int(data.get("typeoflogin") or 1)
    return {
        "site": (data.get("httpswwwroot") or data.get("wwwroot") or site).rstrip("/"),
        "name": data.get("sitename", site),
        "login": "password" if login_type == 1 else "browser",
    }


def detect(site: str, get=None) -> dict:
    """How to log in to this site: the app way, or (when apps are switched off) the web form."""
    try:
        return site_config(site, get)
    except MoodleError as error:
        try:
            page = (get or http_get)(site + "/login/index.php").decode("utf-8", errors="replace")
        except MoodleError:
            raise error from None
        if 'name="username"' in page and 'name="password"' in page:
            return {"site": site, "name": urllib.parse.urlsplit(site).netloc, "login": "web"}
        raise MoodleError(
            "This site does not allow app logins and has no ID and password form "
            "(it may use Microsoft or Google). Use File > Calendar links for deadlines."
        ) from None


# ---------- Login with ID and password ----------


def get_token(username: str, password: str, base_url: str, post=None) -> str:
    """Exchange an ID and password for a token. The password goes only to the school (HTTPS)."""
    return get_tokens(username, password, base_url, post)[0]


def get_tokens(username: str, password: str, base_url: str, post=None) -> tuple[str, str]:
    """(token, private token). The private token lets study-kit read pages that have no app
    version, such as eCampus's 공지사항 board. It is empty when the school does not send one."""
    post = post or http_post
    raw = post(
        f"{base_url}/login/token.php",
        [("username", username), ("password", password), ("service", SERVICE)],
    )
    answer = parse_json(raw)
    if isinstance(answer, dict) and answer.get("token"):
        return answer["token"], answer.get("privatetoken") or ""
    code = answer.get("errorcode", "") if isinstance(answer, dict) else ""
    if code == "invalidlogin":
        raise MoodleError("Wrong ID or password.")
    if code in ("servicenotavailable", "enablewsdescription"):
        raise MoodleError(
            "This school does not allow app logins with ID and password. Try the browser login."
        )
    message = answer.get("error", "unknown error") if isinstance(answer, dict) else "unknown"
    raise MoodleError(f"Login failed: {message}")


# ---------- Login in the browser (schools with Microsoft/Google or single sign-on) ----------


def new_passport() -> str:
    """A random number the school sends back, so study-kit knows the answer is for it."""
    return str(random.SystemRandom().randint(10**8, 10**12))


def browser_login_url(site: str, passport: str) -> str:
    query = urllib.parse.urlencode(
        {"service": SERVICE, "passport": passport, "urlscheme": URL_SCHEME}
    )
    return f"{site}/admin/tool/mobile/launch.php?{query}"


def token_from_callback(callback: str, site: str, passport: str) -> str:
    return tokens_from_callback(callback, site, passport)[0]


def tokens_from_callback(callback: str, site: str, passport: str) -> tuple[str, str]:
    """Read the token from 'moodlemobile://token=...', and check it is really for us.

    The school sends base64 of 'md5(site + passport):::token[:::private token]'.
    """
    match = re.search(r"token=([A-Za-z0-9+/=_-]+)", callback)
    if not match:
        raise MoodleError("The school's answer has no token in it.")
    encoded = match.group(1)
    try:
        decoded = base64.b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
    except ValueError as error:
        raise MoodleError("The school's answer could not be read.") from error
    parts = decoded.split(":::")
    if len(parts) < 2 or not parts[1]:
        raise MoodleError("The school's answer could not be read.")
    expected = {
        hashlib.md5((root + passport).encode()).hexdigest()  # noqa: S324 - Moodle's format
        for root in (site, site.replace("https://", "http://", 1))
    }
    if parts[0] not in expected:
        raise MoodleError("This login answer was not for this study-kit login. Try again.")
    return parts[1], (parts[2] if len(parts) > 2 else "")


def handler_command() -> str:
    """The command Windows runs when the browser opens a moodlemobile:// address.

    It starts study-kit without a console window; study-kit saves the login and quits.
    """
    if getattr(sys, "frozen", False):  # the .exe
        return f'"{sys.executable}" --school-callback "%1"'
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")  # no black terminal window
    if windowless.exists():
        python = windowless
    return f'"{python}" -m studykit.gui --school-callback "%1"'


def browser_login_supported(platform: str | None = None, frozen: bool | None = None) -> bool:
    """Can the browser hand the login back to study-kit here?

    Windows: always (study-kit registers itself for moodlemobile:// addresses).
    macOS: in the study-kit.app download, whose Info.plist claims moodlemobile://.
    Running from source on a Mac there is no app to claim it, so ID and password are used."""
    platform = platform or sys.platform
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    return platform == "win32" or (platform == "darwin" and frozen)


def register_url_handler(command: str | None = None) -> None:
    """Let the browser hand the login back to study-kit (Windows, current user only).

    On a Mac nothing needs to be done: study-kit.app claims the address in its Info.plist,
    and the running app receives it through Tk's ::tk::mac::LaunchURL."""
    if sys.platform == "darwin" and browser_login_supported():
        return
    if sys.platform != "win32":
        raise MoodleError(
            "Browser login needs the study-kit app (Windows .exe or macOS .app). "
            "From source on a Mac, use ID and password: studykit school login --password <site>"
        )
    import winreg

    key_path = rf"Software\Classes\{URL_SCHEME}"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:study-kit school login")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path + r"\shell\open\command") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command or handler_command())


def make_client(saved: dict):
    """The right client for a saved login: app token, or the school's normal web login."""
    if saved.get("token") == WEB_TOKEN:
        from studykit import moodle_web

        return moodle_web.WebClient(saved["site"])
    return Client(saved["token"], saved["site"], private=saved.get("private", ""))


# ---------- Saved login ----------


def save_login(site: str, username: str, token: str, private: str = "") -> None:
    keyring = _keyring()
    keyring.set_password(KEYRING_SERVICE, "site", site)
    keyring.set_password(KEYRING_SERVICE, "username", username)
    keyring.set_password(KEYRING_SERVICE, "token", token)
    keyring.set_password(KEYRING_SERVICE, "private", private)


def load_login() -> dict | None:
    """{'site', 'username', 'token'}, or None when nobody is logged in."""
    keyring = _keyring()
    token = keyring.get_password(KEYRING_SERVICE, "token")
    if not token:
        return None
    return {
        "site": keyring.get_password(KEYRING_SERVICE, "site") or "",
        "username": keyring.get_password(KEYRING_SERVICE, "username") or "",
        "token": token,
        "private": keyring.get_password(KEYRING_SERVICE, "private") or "",
    }


def delete_login() -> None:
    keyring = _keyring()
    for name in ("token", "private", "web", "username", "site"):
        try:
            keyring.delete_password(KEYRING_SERVICE, name)
        except Exception:  # noqa: BLE001 - nothing saved is fine
            pass


def _keyring():
    try:
        import keyring
    except ImportError as error:
        raise MoodleError("The 'keyring' package is missing. Run: pip install keyring") from error
    return keyring


# ---------- Reading data ----------


def from_timestamp(value) -> datetime | None:
    """Moodle times are seconds since 1970. 0 means 'not set'. Returns local time."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return datetime.fromtimestamp(value) if value > 0 else None


class Client:
    """Talks to a Moodle site with a token. Each method returns plain dicts and lists."""

    def __init__(self, token: str, base_url: str, post=None, private: str = "", web=None):
        self.userid = None
        self.token = token
        self.private = private
        self.base_url = base_url
        self.post = post or http_post
        self.web = web  # a logged-in web session, made on first use (see web_page)
        self._contents = {}

    def source(self, kind: str, item_id) -> str:
        """A key that stays the same between syncs: 'moodle:ecampus.kookmin.ac.kr:assign:12'."""
        return f"moodle:{urllib.parse.urlsplit(self.base_url).netloc}:{kind}:{item_id}"

    def call(self, function: str, **params):
        pairs = [("wstoken", self.token), ("wsfunction", function)]
        pairs += [("moodlewsrestformat", "json")] + flatten(params)
        answer = parse_json(self.post(f"{self.base_url}/webservice/rest/server.php", pairs))
        if isinstance(answer, dict) and "exception" in answer:
            code = answer.get("errorcode", "")
            if code in ("invalidtoken", "accessexception"):
                raise LoginExpired("Your school login expired. Please log in again.")
            raise MoodleError(f"{function}: {answer.get('message', code)}")
        return answer

    def site_info(self) -> dict:
        info = self.call("core_webservice_get_site_info")
        self.userid = info.get("userid")
        return {
            "userid": info.get("userid"),
            "name": info.get("fullname", ""),
            "site": info.get("sitename", ""),
            "functions": {f.get("name") for f in info.get("functions", [])},
        }

    def courses(self, userid: int) -> list[dict]:
        """Every course you are enrolled in, also old ones, with its semester and dates.

        `current` is True for courses the school counts as running now, False for past or
        future ones, and None when the school does not say.
        """
        items = self.call("core_enrol_get_users_courses", userid=userid)
        courses = [
            {
                "id": c["id"],
                "name": c.get("fullname") or c.get("shortname", ""),
                "start": from_timestamp(c.get("startdate")),
                "end": from_timestamp(c.get("enddate")),
                "category": "",
                "current": None,
            }
            for c in items
            if isinstance(c, dict) and "id" in c
        ]
        by_id = {c["id"]: c for c in courses}
        try:  # the list behind the Moodle dashboard: which courses are running now
            for classification in ("all", "inprogress"):
                answer = self.call(
                    "core_course_get_enrolled_courses_by_timeline_classification",
                    classification=classification,
                )
                for c in answer.get("courses", []):
                    course = by_id.get(c.get("id"))
                    if course is None:
                        continue
                    if classification == "all":
                        course["category"] = (c.get("coursecategory") or "").strip()
                        course["current"] = False
                    else:
                        course["current"] = True
        except LoginExpired:
            raise
        except MoodleError:
            pass  # older Moodle: semester from the start date only
        for course in courses:
            course["semester"] = semester_label(course)
            course["semester_key"] = semester_key(course)
        return courses

    def assignments(self, courses: list[dict]) -> list[dict]:
        """Assignments with a due date, as deadlines: exact date and time."""
        if not courses:
            return []
        names = {c["id"]: c["name"] for c in courses}
        answer = self.call("mod_assign_get_assignments", courseids=[c["id"] for c in courses])
        result = []
        for course in answer.get("courses", []):
            for item in course.get("assignments", []):
                due = from_timestamp(item.get("duedate"))
                if due is None:
                    continue
                result.append(
                    {
                        "source": self.source("assign", item.get("id")),
                        "kind": "assignment",
                        "instance": item.get("id"),
                        "title": item.get("name", ""),
                        "course_id": course.get("id"),
                        "subject": names.get(course.get("id"), course.get("fullname", "")),
                        "due": due,
                        "url": f"{self.base_url}/mod/assign/view.php?id={item.get('cmid')}",
                    }
                )
        return result

    def quizzes(self, courses: list[dict]) -> list[dict]:
        """Quizzes with a closing time."""
        if not courses:
            return []
        names = {c["id"]: c["name"] for c in courses}
        answer = self.call("mod_quiz_get_quizzes_by_courses", courseids=[c["id"] for c in courses])
        result = []
        for item in answer.get("quizzes", []):
            due = from_timestamp(item.get("timeclose"))
            if due is None:
                continue
            result.append(
                {
                    "source": self.source("quiz", item.get("id")),
                    "kind": "quiz",
                    "instance": item.get("id"),
                    "title": item.get("name", ""),
                    "course_id": item.get("course"),
                    "subject": names.get(item.get("course"), ""),
                    "due": due,
                    "url": f"{self.base_url}/mod/quiz/view.php?id={item.get('coursemodule')}",
                }
            )
        return result

    # ---------- Videos, team selections, events: everything with a date ----------

    def activities(self, courses: list[dict], now: datetime | None = None) -> list[dict]:
        """Other things with a due date from the calendar: videos to watch, team selections,
        surveys, course events. Assignments and quizzes come from their own lists.

        `finished` comes from activity completion (for a video: watched), when the course
        tracks it; otherwise it is None.
        """
        if not courses:
            return []
        now = now or datetime.now()
        names = {c["id"]: c["name"] for c in courses}
        answer = self.call(
            "core_calendar_get_calendar_events",
            events={"courseids": [c["id"] for c in courses]},
            options={
                "userevents": 0,
                "siteevents": 0,
                "timestart": int(now.timestamp()) - 200 * 86400,
                "timeend": int(now.timestamp()) + 200 * 86400,
            },
        )
        completion = {}
        result = {}
        for event in answer.get("events", []):
            module = event.get("modulename") or ""
            event_type = event.get("eventtype") or ""
            if module in ("assign", "quiz") or event_type in SKIP_EVENT_TYPES:
                continue
            if module and event_type not in DUE_EVENT_TYPES:
                continue
            due = from_timestamp(event.get("timestart"))
            if due is not None and (event.get("timeduration") or 0) > 0:
                due = due + timedelta(seconds=int(event["timeduration"]))  # the end of the span
            course_id = event.get("courseid")
            if due is None or course_id not in names:
                continue
            if module:
                key = self.source(module, event.get("instance"))
                if key in result and result[key]["due"] >= due:
                    continue  # an item with several dates: the last one is the deadline
                if course_id not in completion:
                    completion[course_id] = self.completion(course_id)
                finished = completion[course_id].get((module, event.get("instance")))
                if finished is None:
                    finished = self.page_completion(course_id, module, event.get("instance"))
                cmid = self.cmid(course_id, module, event.get("instance"))
                if cmid:
                    url = self.item_url(module, cmid)
                else:
                    url = (
                        event.get("url") or f"{self.base_url}/mod/{module}/index.php?id={course_id}"
                    )
            else:
                key = self.source("event", event.get("id"))
                finished = None
                url = f"{self.base_url}/calendar/view.php?view=day&time={event.get('timestart')}"
            title = (event.get("name") or "").strip()
            for suffix in (" is due", " closes", " 마감", " 종료"):  # Moodle adds these
                if title.endswith(suffix):
                    title = title[: -len(suffix)].strip()
            if module:
                due = self.latest_date(course_id, module, event.get("instance"), due)
            result[key] = {
                "source": key,
                "kind": kind_label(module, event_type),
                "title": title,
                "course_id": course_id,
                "subject": names[course_id],
                "due": due,
                "url": url,
                "finished": finished,
            }
        return list(result.values())

    def latest_date(self, course_id, module: str, instance, due: datetime) -> datetime:
        """Some items show a period ("Progress check period: 12-04 ~ 12-18") and the calendar
        only knows its start. If the course page says the period ends later, that is the
        deadline."""
        try:
            for _, item in self.modules(course_id):
                if item.get("modname") == module and item.get("instance") == instance:
                    return later_date(item, due)
        except LoginExpired:
            raise
        except MoodleError:
            pass
        return due

    def completion(self, course_id) -> dict:
        """{(module, instance): True/False} for activities whose completion is tracked."""
        try:
            info = self.userid or self.site_info()["userid"]
            answer = self.call(
                "core_completion_get_activities_completion_status", courseid=course_id, userid=info
            )
        except LoginExpired:
            raise
        except MoodleError:
            return {}
        return {
            (s.get("modname"), s.get("instance")): int(s.get("state") or 0) >= 1
            for s in answer.get("statuses", [])
        }

    def page_completion(self, course_id, module: str, instance) -> bool | None:
        """Completion as shown by the tick on the course page, if the course has one."""
        try:
            for _, item in self.modules(course_id):
                if item.get("modname") == module and item.get("instance") == instance:
                    state = (item.get("completiondata") or {}).get("state")
                    return None if state is None else int(state) >= 1
        except LoginExpired:
            raise
        except MoodleError:
            pass
        return None

    def contents(self, course_id) -> list:
        """The course page, week by week. Read once per sync and reused."""
        if course_id not in self._contents:
            answer = self.call("core_course_get_contents", courseid=course_id)
            self._contents[course_id] = answer if isinstance(answer, list) else []
        return self._contents[course_id]

    def modules(self, course_id):
        """(section name, module) for every item on the course page."""
        for section in self.contents(course_id):
            for module in section.get("modules", []) or []:
                yield section.get("name", ""), module

    def page_deadlines(self, courses: list[dict], known: set[str] | None = None) -> list[dict]:
        """Dates shown on the course page itself (Moodle 4+), for items the calendar missed:
        team selections, videos, surveys. `known` are sources already found elsewhere."""
        known = known or set()
        result = []
        for course in courses:
            for _, module in self.modules(course["id"]):
                name = module.get("modname", "")
                if name in ("assign", "quiz") or name in NOT_TASKS:
                    continue
                key = self.source(name, module.get("instance"))
                if key in known:
                    continue
                due = page_due(module)
                state = (module.get("completiondata") or {}).get("state")
                finished = None if state is None else int(state) >= 1
                if kind_label(name) == "Team selection":
                    team = self.team_page(module.get("id"))
                    due = due or team["due"] or course.get("end")
                    if team["joined"] is not None:
                        finished = team["joined"]
                if due is None:
                    continue
                result.append(
                    {
                        "source": key,
                        "kind": kind_label(name),
                        "title": (module.get("name") or "").strip(),
                        "course_id": course["id"],
                        "subject": course["name"],
                        "due": due,
                        "url": self.item_url(name, module.get("id")),
                        "finished": finished,
                    }
                )
        return result

    def team_page(self, cmid) -> dict:
        """Read a team selection page: its closing date, and whether you are in a team.
        Both are None when the page can't be read or doesn't say."""
        try:
            return team_info(self.web_page(f"{self.base_url}/mod/ubgroup/view.php?id={cmid}"))
        except LoginExpired:
            raise
        except MoodleError:
            return {"due": None, "joined": None}

    def cmid(self, course_id, module: str, instance):
        """The item's number on the course page (the id=... in its link), or None."""
        try:
            for _, item in self.modules(course_id):
                if item.get("modname") == module and item.get("instance") == instance:
                    return item.get("id")
        except LoginExpired:
            raise
        except MoodleError:
            pass
        return None

    def item_url(self, module: str, cmid) -> str:
        """The page that opens the item itself: the video player for videos."""
        page = VIEWER_PAGES.get(module, "view.php")
        return f"{self.base_url}/mod/{module}/{page}?id={cmid}"

    def team_selections(self, courses: list[dict]) -> list[dict]:
        """Team selections on the course pages, with or without a deadline (for `check`)."""
        result = []
        for course in courses:
            for _, module in self.modules(course["id"]):
                if kind_label(module.get("modname", "")) != "Team selection":
                    continue
                team = self.team_page(module.get("id"))
                result.append(
                    {
                        "subject": course["name"],
                        "title": module.get("name", ""),
                        "due": page_due(module) or team["due"],
                        "joined": team["joined"],
                    }
                )
        return result

    # ---------- Announcements (공지사항) ----------

    def announcements(
        self, courses: list[dict], per_course: int = 10, known: dict | None = None
    ) -> list[dict]:
        """The newest announcements of each course.

        Two places are read: Moodle's announcements forum (most schools), and a board called
        공지사항 / Notice made with 'ubboard' (Kookmin eCampus and other Korean schools).
        `known` maps sources already saved to their text, so those pages are not read again.
        """
        if not courses:
            return []
        result, errors = [], []
        for reader in (self.forum_announcements, self.board_announcements):
            try:
                result += reader(courses, per_course, known or {})
            except LoginExpired:
                raise
            except MoodleError as error:
                errors.append(str(error))
        if errors and not result:
            raise MoodleError("; ".join(errors))
        unique = {}
        for item in result:  # a post shown on two boards comes once
            unique.setdefault(item["source"], item)
        result = list(unique.values())
        result.sort(key=lambda a: a["time"] or datetime.min, reverse=True)
        return result

    def forum_announcements(self, courses, per_course, known) -> list[dict]:
        names = {c["id"]: c["name"] for c in courses}
        forums = self.call("mod_forum_get_forums_by_courses", courseids=[c["id"] for c in courses])
        result = []
        for forum in forums if isinstance(forums, list) else []:
            if forum.get("type") != "news" or forum.get("course") not in names:
                continue
            for post in self.forum_discussions(forum["id"], per_course):
                discussion = post.get("discussion") or post.get("id")
                result.append(
                    {
                        "source": self.source("news", discussion),
                        "course": names[forum["course"]],
                        "title": (post.get("name") or post.get("subject") or "").strip(),
                        "author": post.get("userfullname", ""),
                        "time": from_timestamp(post.get("timemodified") or post.get("created")),
                        "text": plain_text(post.get("message", "")),
                        "images": message_images(post.get("message", ""), self.base_url),
                        "url": f"{self.base_url}/mod/forum/discuss.php?d={discussion}",
                    }
                )
        return result

    def notice_boards(self, course: dict) -> list[dict]:
        """Every board of the course, the ones called 공지/Notice first.

        Professors often post in a board of their own ('강의공지', '과제 안내'...) while the
        default 공지사항 stays empty, so all boards are read."""
        boards = [m for _, m in self.modules(course["id"]) if m.get("modname") == "ubboard"]
        return sorted(boards, key=lambda b: not NOTICE_WORDS.search(b.get("name") or ""))

    def board_announcements(self, courses, per_course, known) -> list[dict]:
        """Posts on ubboard boards. These have no app version, so their web pages are read
        with a short web login made from your private token."""
        boards = [(course, board) for course in courses for board in self.notice_boards(course)]
        if not boards:
            return []
        result, errors = [], []
        for course, board in boards:
            try:
                page = self.web_page(f"{self.base_url}/mod/ubboard/view.php?id={board.get('id')}")
            except LoginExpired:
                raise
            except MoodleError as error:
                errors.append(error)
                continue
            for post in board_posts(page, self.base_url, board.get("id"))[:per_course]:
                source = self.source("ubboard", post["bwid"])
                if any(item["source"] == source for item in result):
                    continue  # the same post on a second board
                text = known.get(source)
                images = None  # None: not read this time, the saved ones stay
                if text is None:
                    try:
                        article = self.web_page(post["url"])
                        text = article_text(article)
                        images = article_images(article, post["url"])
                        post["time"] = article_time(article) or post["time"]
                    except MoodleError:
                        text = ""
                item = {
                    "source": source,
                    "course": course["name"],
                    "board": (board.get("name") or "").strip(),
                    "title": post["title"],
                    "author": post["author"],
                    "time": post["time"],
                    "text": text,
                    "url": post["url"],
                }
                if images is not None:
                    item["images"] = images
                result.append(item)
        if errors and len(errors) == len(boards):
            raise errors[0]  # not one board could be read: say why
        return result

    # ---------- Web pages (for parts with no app version) ----------

    def web_page(self, url: str) -> str:
        """A school web page, read as you (logged in). Makes the web login on first use."""
        if self.web is None:
            self.web = WebSession.restore(self.base_url)
        final, page = self.web.get(url)
        if "/login/" in final or 'name="password"' in page:
            self.web = self.new_web_session()
            final, page = self.web.get(url)
            if "/login/" in final:
                raise MoodleError("The school did not accept the web login.")
        return page

    def fetch_image(self, url: str) -> bytes:
        """One announcement picture. Forum pictures need the token, board pictures the web login."""
        if "/webservice/pluginfile.php" in url:
            try:
                data = http_get(self.download_url(url))
            except MoodleError:
                raise
        else:
            if self.web is None:
                self.web = WebSession.restore(self.base_url)
            final, data, kind = self.web.get_bytes(url)
            if "/login/" in final or kind.startswith("text/"):  # the web login ran out
                self.web = self.new_web_session()
                final, data, kind = self.web.get_bytes(url)
        if len(data) > MAX_IMAGE_BYTES or not looks_like_image(data):
            raise MoodleError("The school sent something that is not a picture.")
        return data

    def new_web_session(self) -> "WebSession":
        if not self.private:
            raise MoodleError(
                "To read the 공지사항 board, log out and log in to the school once more "
                "(the older login did not keep the key this needs)."
            )
        try:
            answer = self.call("tool_mobile_get_autologin_key", privatetoken=self.private)
        except LoginExpired:
            raise
        except MoodleError as error:
            if any(w in str(error).lower() for w in ("lockout", "wait", "too many")):
                raise MoodleError(
                    "The school allows a new web login only every few minutes. "
                    "Announcements will come with the next sync."
                ) from error
            raise
        userid = self.userid or self.site_info()["userid"]
        web = WebSession(self.base_url)
        query = urllib.parse.urlencode(
            {"userid": userid, "key": answer.get("key", ""), "urltogo": f"{self.base_url}/my/"}
        )
        web.get(f"{answer.get('autologinurl')}?{query}")
        web.save()
        return web

    def forum_discussions(self, forum_id, count: int) -> list[dict]:
        try:  # Moodle 3.7 and newer
            answer = self.call(
                "mod_forum_get_forum_discussions", forumid=forum_id, page=0, perpage=count
            )
        except LoginExpired:
            raise
        except MoodleError:
            answer = self.call(
                "mod_forum_get_forum_discussions_paginated",
                forumid=forum_id,
                sortby="timemodified",
                sortdirection="DESC",
                page=0,
                perpage=count,
            )
        return answer.get("discussions", [])

    # ---------- Is it finished? ----------

    def is_finished(self, item: dict) -> bool | None:
        """Did you already hand this in? True, False, or None when the school won't say."""
        try:
            if item["kind"] == "assignment":
                return self.assignment_submitted(item["instance"])
            if item["kind"] == "quiz":
                return self.quiz_finished(item["instance"])
        except LoginExpired:
            raise
        except MoodleError:
            return None
        return item.get("finished")  # videos and others: already known from completion

    def assignment_submitted(self, assign_id) -> bool:
        """Submitted (alone or as a group), or graded when there is nothing to upload."""
        answer = self.call("mod_assign_get_submission_status", assignid=assign_id)
        attempt = answer.get("lastattempt") or {}
        for key in ("submission", "teamsubmission"):
            if (attempt.get(key) or {}).get("status") == "submitted":
                return True
        if not attempt.get("submissionsenabled", True):  # offline task: done when graded
            grade = ((answer.get("feedback") or {}).get("grade") or {}).get("grade")
            return grade not in (None, "", "-1", "-1.00000")
        return False

    def quiz_finished(self, quiz_id) -> bool:
        answer = self.call("mod_quiz_get_user_attempts", quizid=quiz_id, status="finished")
        return bool(answer.get("attempts"))

    # ---------- Lecture files ----------

    def files(self, course: dict) -> list[dict]:
        """Lecture files (PDF, slides, documents) in one course, week by week."""
        result = []
        for section in self.contents(course["id"]):
            for module in section.get("modules", []):
                for content in module.get("contents", []) or []:
                    name = content.get("filename", "")
                    if content.get("type") != "file" or not name.lower().endswith(FILE_TYPES):
                        continue
                    result.append(
                        {
                            "course": course["name"],
                            "section": section.get("name", ""),
                            "name": name,
                            "url": content.get("fileurl", ""),
                            "size": int(content.get("filesize") or 0),
                            "modified": from_timestamp(content.get("timemodified")),
                        }
                    )
        return result

    def module_types(self, course: dict) -> list[str]:
        """The kind of every item in a course ('assign', 'vod', 'forum', ...), for `check`."""
        return [module.get("modname", "?") for _, module in self.modules(course["id"])]

    def download_url(self, file_url: str) -> str:
        """File links need the token to work outside the browser."""
        parts = urllib.parse.urlsplit(file_url)
        query = urllib.parse.parse_qsl(parts.query)
        query = [(k, v) for k, v in query if k != "token"] + [("token", self.token)]
        return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))

    def download(self, file: dict, folder: Path) -> Path:
        """Save one file into folder/<course>/<name>. Skips it if the same size is there."""
        target = Path(folder) / safe_name(file["course"]) / safe_name(file["name"])
        if target.exists() and file["size"] and target.stat().st_size == file["size"]:
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(
            self.download_url(file["url"]), headers={"User-Agent": USER_AGENT}
        )
        try:
            with net.urlopen(request, TIMEOUT) as response:
                data = response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise MoodleError(f"Could not download {file['name']}: {net.reason(error)}.") from error
        if data[:1] == b"{":  # Moodle sends a JSON error instead of the file
            raise MoodleError(f"The school site refused to send {file['name']}.")
        target.write_bytes(data)
        return target


MAX_IMAGE_BYTES = 12_000_000

DUE_EVENT_TYPES = {"due", "close", "expectcompletionon"}
SKIP_EVENT_TYPES = {"open", "gradingdue", "user", "site"}
NOT_TASKS = {"resource", "ubfile", "folder", "url", "page", "label", "ubboard", "forum", "book"}
VIEWER_PAGES = {"xncommons": "viewer.php"}  # eCampus videos open in a player page
JOINED_WORDS = re.compile(
    r"선택\s*취소|탈퇴|소속\s*(팀|그룹)|내\s*(팀|그룹)|선택한\s*(팀|그룹)|참여\s*중|"
    r"leave\s+(the\s+)?(group|team)|your\s+(group|team)|you\s+are\s+(a\s+)?member",
    re.IGNORECASE,
)
NOTICE_WORDS = re.compile(r"공지|notice|announce|news", re.IGNORECASE)

KINDS = {
    "assign": "Assignment",
    "assignment": "Assignment",
    "quiz": "Quiz",
    "forum": "Forum",
    "choice": "Choice",
    "choicegroup": "Team selection",
    "groupselect": "Team selection",
    "ratingallocate": "Team selection",
    "ubgroup": "Team selection",  # Kookmin eCampus
    "feedback": "Survey",
    "questionnaire": "Survey",
    "survey": "Survey",
    "workshop": "Workshop",
    "lesson": "Lesson",
    "h5pactivity": "Video",
    "hvp": "Video",
    "xncommons": "Video",  # Kookmin eCampus lecture videos
    "vod": "Video",
    "zoom": "Live class",
    "bigbluebuttonbn": "Live class",
    "ubboard": "Board",
    "ubfile": "File",
    "resource": "File",
}


def kind_label(module: str, event_type: str = "") -> str:
    """'xncommons' -> 'Video', 'ubgroup' -> 'Team selection', no module -> 'Event'."""
    if not module:
        return "Event"
    module = module.lower()
    if module in KINDS:
        return KINDS[module]
    if any(word in module for word in ("vod", "video", "movie", "media")):
        return "Video"
    return module.capitalize()


def display_kind(kind: str) -> str:
    """The type to show for a saved deadline (older versions saved 'assignment', 'Xncommons')."""
    if not kind:
        return ""
    return KINDS.get(kind.lower(), kind)


TERM = re.compile(
    r"(1|2|봄|여름|가을|겨울|spring|summer|fall|autumn|winter)\s*(학기|semester|term)?", re.I
)
TERM_ORDER = {
    "1": 1,
    "봄": 1,
    "spring": 1,
    "여름": 2,
    "summer": 2,
    "2": 3,
    "가을": 3,
    "fall": 3,
    "autumn": 3,
    "겨울": 4,
    "winter": 4,
}


def is_term(category: str) -> bool:
    """'2학기', '2026-1학기', 'Semester 1', 'Fall 2026' are semesters; '비교과프로그램' is not."""
    text = category.strip()
    return (
        bool(re.search(r"학기|semester|term", text, re.I))
        or bool(
            re.fullmatch(r"(19|20)\d\d\s*[-./ ]?\s*(1|2|spring|summer|fall|winter)", text, re.I)
        )
        or bool(re.fullmatch(r"(spring|summer|fall|autumn|winter)\s*(19|20)\d\d", text, re.I))
    )


def semester_label(course: dict) -> str:
    """'2026 2학기'. Uses the school's category and adds the year when the category has none
    (eCampus calls every autumn '2학기', so without the year 2024 and 2026 would mix).
    Categories that are not semesters (trainings, programs) are grouped under 'Other'."""
    category = (course.get("category") or "").strip()
    start = course.get("start")
    if category and not is_term(category):
        return f"Other: {category}"
    if category:
        if re.search(r"(19|20)\d\d", category) or start is None:
            return category
        return f"{start.year} {category}"
    if start is None:
        return "No dates"
    return f"Started {start:%b %Y}"


def semester_key(course: dict) -> tuple:
    """Sorts semesters newest first: (is a semester, year, term in the year)."""
    label = semester_label(course)
    if label.startswith("Other: ") or label == "No dates":
        return (0, 0, 0)
    year = re.search(r"(19|20)\d\d", label)
    start = course.get("start")
    term_text = re.sub(r"(19|20)\d\d", "", label)
    match = TERM.search(term_text)
    term = TERM_ORDER.get(match.group(1).lower(), 0) if match else 0
    if not term and start:
        term = 1 if start.month < 7 else 3
    return (1, int(year.group(0)) if year else (start.year if start else 0), term)


def page_due(module: dict) -> datetime | None:
    """The closing date shown on the course page for one item (Moodle 4+), if any."""
    for entry in module.get("dates") or []:
        label = f"{entry.get('dataid', '')} {entry.get('label', '')}".lower()
        if any(w in label for w in ("due", "close", "마감", "종료", "until", "deadline")):
            return from_timestamp(entry.get("timestamp"))
    return None


# ---------- Reading web pages (boards) ----------

DATE = re.compile(r"(20\d\d)[-./](\d{1,2})[-./](\d{1,2})(?:\.?\s+(\d{1,2}):(\d{2}))?")
PERIOD = re.compile(
    r"(20\d\d[-./]\d{1,2}[-./]\d{1,2}(?:\.?\s+\d{1,2}:\d{2}(?::\d{2})?)?)\s*(?:~|–|—|-|to)\s*"
    r"(20\d\d[-./]\d{1,2}[-./]\d{1,2}(?:\.?\s+\d{1,2}:\d{2}(?::\d{2})?)?)"
)


def period_end(text: str) -> datetime | None:
    """The end of the first 'start ~ end' date range in a text, if there is one."""
    found = PERIOD.search(strip_tags(text or ""))
    if not found:
        return None
    match = DATE.search(found.group(2))
    if not match:
        return None
    year, month, day, hour, minute = match.groups()
    try:
        return datetime(int(year), int(month), int(day), int(hour or 23), int(minute or 59))
    except ValueError:
        return None


def later_date(module: dict, due: datetime) -> datetime:
    """The latest of: `due`, the course page's closing date, the end of a period in the text."""
    best = due
    for candidate in (page_due(module), period_end(module.get("description", ""))):
        if candidate is not None and candidate > best:
            best = candidate
    return best


def strip_tags(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def board_posts(page: str, base_url: str, board_id=None) -> list[dict]:
    """Posts listed on a ubboard page: title, link, date, writer. Each post once.

    Rows are table rows or list items. The link is usually '<a href="article.php?id=..&
    bwid=..">', but some boards open posts by script ('onclick=...bwid...'), so any bwid in
    the row counts."""
    posts, seen = [], set()
    for row in re.split(r"<tr[\s>]|<li[\s>]", page, flags=re.IGNORECASE)[1:]:
        row = re.split(r"</tr>|</li>", row, maxsplit=1, flags=re.IGNORECASE)[0]
        link = re.search(
            r'<a[^>]+href="([^"]*article\.php\?[^"]*bwid=(\d+)[^"]*)"[^>]*>(.*?)</a>',
            row,
            re.IGNORECASE | re.DOTALL,
        )
        if link:
            bwid, title_html = link.group(2), link.group(3)
            url = html.unescape(link.group(1))
            if not url.startswith("http"):
                url = urllib.parse.urljoin(f"{base_url}/mod/ubboard/", url)
        else:
            found_id = re.search(r"bwid\W{1,4}(\d+)", row, re.IGNORECASE)
            if not found_id:
                continue
            bwid = found_id.group(1)
            cell = re.search(
                r'class="[^"]*(subject|title)[^"]*"[^>]*>(.*?)</(td|div|span|a)>', row, re.I | re.S
            )
            anchors = re.findall(r"<a\b[^>]*>(.*?)</a>", row, re.I | re.S)
            longest = max(anchors, key=lambda t: len(strip_tags(t)), default="")
            title_html = cell.group(2) if cell else longest
            url = f"{base_url}/mod/ubboard/article.php?id={board_id or ''}&bwid={bwid}"
        if bwid in seen:
            continue
        found = DATE.search(strip_tags(row))
        time = None
        if found:
            y, m, d, hh, mm = found.groups()
            try:
                time = datetime(int(y), int(m), int(d), int(hh or 0), int(mm or 0))
            except ValueError:
                time = None
        author = ""
        cell = re.search(r'class="[^"]*(writer|author|name)[^"]*"[^>]*>(.*?)</', row, re.I | re.S)
        if cell:
            author = strip_tags(cell.group(2))
        title_html = re.sub(  # the 'N' (new) badge is not part of the title
            r'<(span|i|em|img)\b[^>]*class="[^"]*\b(new|badge|icon)[^"]*"[^>]*>(.*?</\1>)?',
            " ",
            title_html,
            flags=re.I | re.S,
        )
        title = strip_tags(title_html)
        if not author:  # eCampus: No. | Subject | Writer | Date Created | Views
            cells = [strip_tags(c) for c in re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.I | re.S)]
            for index, text in enumerate(cells):
                if DATE.search(text) and index > 0 and cells[index - 1] != title:
                    author = cells[index - 1]
                    break
        if title:
            seen.add(bwid)
            posts.append({"bwid": bwid, "title": title, "url": url, "time": time, "author": author})
    return posts


def team_info(page: str) -> dict:
    """Closing date and 'already in a team' from a team selection page (best guess).

    The closing date is the latest date on the page, usually the end of '신청 기간'.
    'Joined' is True when the page shows a cancel/leave button or 'my team'."""
    text = strip_tags(re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.I | re.S))
    dates = []
    for y, m, d, hh, mm in DATE.findall(text):
        try:
            dates.append(datetime(int(y), int(m), int(d), int(hh or 23), int(mm or 59)))
        except ValueError:
            continue
    joined = True if JOINED_WORDS.search(text) else (False if text else None)
    return {"due": max(dates) if dates else None, "joined": joined}


def redact(page: str) -> str:
    """A page without the keys that could log someone in (sesskey, tokens)."""
    page = re.sub(r'(name="sesskey"\s+value=")[^"]*', r"\1REMOVED", page)
    page = re.sub(r'(value=")[^"]*("\s+name="sesskey")', r"\1REMOVED\2", page)
    page = re.sub(r'(sesskey"?\s*[=:]\s*"?)[A-Za-z0-9]+', r"\1REMOVED", page)
    return re.sub(r"(token=)[A-Za-z0-9]+", r"\1REMOVED", page)


def div_inner(page: str, class_word: str) -> str | None:
    """The inside of the first <div> whose class contains `class_word`, nested divs included."""
    start = re.search(rf'<div[^>]+class="[^"]*{class_word}[^"]*"[^>]*>', page, re.IGNORECASE)
    if not start:
        return None
    depth, position = 1, start.end()
    for tag in re.finditer(r"<(/?)div\b", page[position:], re.IGNORECASE):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            return page[position : position + tag.start()]
    return page[position:]


ARTICLE_LABELS = re.compile(
    r"^(writer|작성자|date created|작성일|등록일|views|조회수?|hits)\s*[:：]", re.IGNORECASE
)
ARTICLE_END = re.compile(r"^(list|목록|이전글|다음글|previous|next|댓글|comments?)\b", re.I)


def article_lines(page: str) -> list[str]:
    """The page as lines of text, without scripts, menus and styles."""
    page = re.sub(r"<(script|style|nav|header|footer)\b.*?</\1>", " ", page, flags=re.I | re.S)
    return [line for line in plain_text(page).splitlines() if line.strip()]


def article_time(page: str) -> datetime | None:
    """'Date Created : 2026-11-30 17:47:28' on a post page."""
    for line in article_lines(page):
        if re.match(r"(date created|작성일|등록일)", line, re.I):
            found = re.search(
                r"(20\d\d)[-./](\d{1,2})[-./](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?", line
            )
            if found:
                y, m, d, hh, mm, ss = found.groups()
                return datetime(int(y), int(m), int(d), int(hh), int(mm), int(ss or 0))
    return None


def article_text(page: str) -> str:
    """The text of one board post."""
    text = article_text_by_class(page)
    if text:
        return text
    # eCampus: Writer / Date Created / Views lines, then the text, then the List button
    lines = article_lines(page)
    labels = [i for i, line in enumerate(lines) if ARTICLE_LABELS.match(line)]
    if not labels:
        return ""
    body = []
    for line in lines[labels[-1] + 1 :]:
        if ARTICLE_END.match(line.strip()):
            break
        body.append(line.strip())
    return "\n".join(body).strip()


ARTICLE_BODY_CLASSES = (
    "text_to_html",
    "ubboard_content",
    "article-content",
    "article_content",
    "content-body",
    "post-content",
    "ubboard_view_content",
    "view_content",
    "board_content",
    "content_text",
)


def article_text_by_class(page: str) -> str:
    for word in ARTICLE_BODY_CLASSES:
        inner = div_inner(page, word)
        if inner and strip_tags(inner):
            return plain_text(inner)
    return ""


IMG_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE)
# pictures that are part of the page design, not of the post
SKIP_IMAGE = re.compile(
    r"(icon|logo|spacer|blank|emoticon|/theme/|/pix/|sprite|avatar|profile|loading|btn_)", re.I
)
IMAGE_KINDS = (b"\x89PNG", b"\xff\xd8", b"GIF8", b"BM")
BODY_START = re.compile(r"(views|조회수?|hits)\s*[:\uff1a]", re.IGNORECASE)
BODY_END = re.compile(r">\s*(list|\ubaa9\ub85d)\s*<", re.IGNORECASE)


def _attribute(tag: str, name: str) -> str:
    found = re.search(rf"""\b{name}\s*=\s*(?:"([^"]*)"|'([^']*)')""", tag, re.IGNORECASE)
    return html.unescape((found.group(1) or found.group(2) or "").strip()) if found else ""


def image_urls(fragment: str, page_url: str) -> list[str]:
    """Addresses of the pictures in a piece of HTML, made absolute, each once."""
    urls = []
    for tag in IMG_TAG.findall(fragment):
        source = _attribute(tag, "src") or _attribute(tag, "data-src") or _attribute(tag, "data-original")
        if not source or source.startswith("data:"):
            continue
        full = urllib.parse.urljoin(page_url, source)
        sizes = [_attribute(tag, "width"), _attribute(tag, "height")]
        if not full.startswith("http") or SKIP_IMAGE.search(full):
            continue
        if any(v.isdigit() and int(v) <= 24 for v in sizes):  # a bullet or a tracking dot
            continue
        if full not in urls:
            urls.append(full)
    return urls


def article_images(page: str, page_url: str) -> list[str]:
    """The pictures inside one board post (not the menus around it)."""
    page = re.sub(r"<(script|style|nav|header|footer)\b.*?</\1>", " ", page, flags=re.I | re.S)
    for word in ARTICLE_BODY_CLASSES:
        inner = div_inner(page, word)
        if inner and (strip_tags(inner) or IMG_TAG.search(inner)):
            return image_urls(inner, page_url)
    starts = list(BODY_START.finditer(page))
    body = page[starts[-1].end() :] if starts else page  # after 'Views : 52'
    end = BODY_END.search(body)
    return image_urls(body[: end.start()] if end else body, page_url)


def message_images(message: str, base_url: str) -> list[str]:
    """Pictures in the HTML of a forum announcement."""
    return image_urls(message, base_url + "/")


def looks_like_image(data: bytes) -> bool:
    return data[:4] in IMAGE_KINDS or data[:2] in (b"\xff\xd8", b"BM") or (
        data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    )


class WebSession:
    """A logged-in web session (cookies only), for pages with no app version.

    Its cookie is kept in Windows Credential Manager / macOS Keychain like the token."""

    def __init__(self, base_url: str, cookies: list[dict] | None = None):
        self.base_url = base_url
        self.jar = http.cookiejar.CookieJar()
        for c in cookies or []:
            self.jar.set_cookie(
                http.cookiejar.Cookie(
                    0,
                    c["name"],
                    c["value"],
                    None,
                    False,
                    c["domain"],
                    True,
                    c["domain"].startswith("."),
                    c.get("path", "/"),
                    True,
                    True,
                    None,
                    False,
                    None,
                    None,
                    {},
                )
            )
        self.opener = net.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def get(self, url: str) -> tuple[str, str]:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                raw = response.read()
                final = response.geturl()
                charset = response.headers.get_content_charset() or "utf-8"
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise MoodleError(f"Could not read a page on the school site: {net.reason(error)}.") from error
        return final, raw.decode(charset, errors="replace")

    def get_bytes(self, url: str) -> tuple[str, bytes, str]:
        """A file read as you: (final address, content, content type)."""
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                return (
                    response.geturl(),
                    response.read(MAX_IMAGE_BYTES + 1),
                    response.headers.get_content_type() or "",
                )
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise MoodleError("Could not read a picture on the school site.") from error

    def request(self, url: str, data=None, headers=None, max_bytes: int = MAX_IMAGE_BYTES):
        """Any request as you: (final address, raw content, content type, file name header)."""
        head = {"User-Agent": USER_AGENT, **(headers or {})}
        request = urllib.request.Request(url, data=data, headers=head)
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                raw = response.read(max_bytes + 1)
                return (
                    response.geturl(),
                    raw,
                    response.headers.get_content_type() or "",
                    response.headers.get("Content-Disposition") or "",
                )
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise MoodleError(f"Could not read a page on the school site: {net.reason(error)}.") from error

    def save(self) -> None:
        cookies = [
            {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path} for c in self.jar
        ]
        try:
            _keyring().set_password(KEYRING_SERVICE, "web", json.dumps(cookies))
        except Exception:  # noqa: BLE001 - a new web login next time is fine
            pass

    @classmethod
    def restore(cls, base_url: str) -> "WebSession":
        try:
            saved = _keyring().get_password(KEYRING_SERVICE, "web")
            cookies = json.loads(saved) if saved else []
        except Exception:  # noqa: BLE001
            cookies = []
        return cls(base_url, cookies)


def plain_text(message: str) -> str:
    """Announcement HTML as readable text."""
    text = re.sub(r"<(br|/p|/div|/li|/h[1-6]|/tr|/dt|/dd)\s*/?>", "\n", message, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [line.strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def safe_name(name: str) -> str:
    """A file or folder name that Windows and macOS both accept."""
    cleaned = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name)
    return cleaned.strip(" .") or "untitled"


def all_deadlines(client: Client, courses: list[dict], problems: list[str]) -> list[dict]:
    """Every assignment, quiz, calendar item and course-page date of these courses.

    Nothing is skipped, even dates that look wrong (a professor may have typed 2024 for
    2026). When the professor fixes the date, the next sync updates it."""
    found = []
    for name, method in (
        ("assignments", client.assignments),
        ("quizzes", client.quizzes),
        ("videos and other activities", client.activities),
    ):
        try:
            found += method(courses)
        except LoginExpired:
            raise
        except MoodleError as error:
            problems.append(f"{name}: {error}")
    try:
        found += client.page_deadlines(courses, {item["source"] for item in found})
    except LoginExpired:
        raise
    except MoodleError as error:
        problems.append(f"course pages: {error}")
    return found


def check(client: Client) -> dict:
    """Try every part once and report what works. Used by `studykit school check`."""
    report = {"problems": [], "deadlines": [], "files": []}
    info = client.site_info()
    report["user"], report["site"] = info["name"], info["site"]
    courses = client.courses(info["userid"])
    report["courses"] = courses
    current = [c for c in courses if c["current"]] or courses
    report["checked"] = current
    report["deadlines"] = all_deadlines(client, current, report["problems"])
    for item in report["deadlines"]:
        item["finished"] = client.is_finished(item)
    report["web_login"] = bool(client.private)
    report["board_functions"] = sorted(
        f for f in info["functions"] if re.search(r"ubboard|ubion|board|coursemos", f or "")
    )
    report["boards"] = [
        (course["name"], board.get("name", ""))
        for course in current
        for board in client.notice_boards(course)
    ]
    try:
        report["announcements"] = client.announcements(current, per_course=3)
    except MoodleError as error:
        report["announcements"] = []
        report["problems"].append(f"announcements: {error}")
    report["teams"] = client.team_selections(current)
    report["module_types"] = {}
    for course in current:
        try:
            report["files"] += client.files(course)
            for module in client.module_types(course):
                report["module_types"][module] = report["module_types"].get(module, 0) + 1
        except MoodleError as error:
            report["problems"].append(f"files in {course['name']}: {error}")
    report["deadlines"].sort(key=lambda d: d["due"])
    return report
