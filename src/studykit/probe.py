"""Find out how a school's e-learning site can be connected to study-kit.

Needs no login. Reads only the public login page and the public app settings, then says in
plain words which way to connect works: the app service, a browser login, or a calendar link.
"""

import json
import re
import urllib.parse

from studykit import moodle


def _find(pattern: str, text: str) -> str:
    match = re.search(pattern, text, re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else ""


def public_config(site: str, get=None) -> dict | None:
    """The raw public app settings, or None when the site does not give them."""
    get = get or moodle.http_get
    args = json.dumps([{"index": 0, "methodname": "tool_mobile_get_public_config", "args": {}}])
    url = f"{site}/lib/ajax/service-nologin.php?" + urllib.parse.urlencode({"args": args})
    try:
        answer = json.loads(get(url).decode("utf-8", errors="replace"))
        if isinstance(answer, list) and answer and not answer[0].get("error"):
            return answer[0].get("data") or {}
    except (moodle.MoodleError, ValueError, AttributeError):
        pass
    return None


def probe(address: str, get=None) -> dict:
    """Facts about the site and a recommendation. Never raises for a site that misbehaves."""
    get = get or moodle.http_get
    site = moodle.normalize_site(address)
    report = {
        "site": site,
        "reachable": False,
        "moodle": False,
        "name": "",
        "local_login": False,
        "single_sign_on": [],
        "app_service": None,  # True / False / None = unknown
        "login_type": "",
        "ways": [],
        "advice": [],
    }
    page = ""
    try:
        page = get(site + "/login/index.php").decode("utf-8", errors="replace")
        report["reachable"] = True
    except moodle.MoodleError:
        pass
    low = page.lower()
    report["moodle"] = any(m in low for m in ("m.cfg", "moodle", "login/token.php", "logintoken"))
    report["local_login"] = 'name="username"' in low and 'name="password"' in low
    report["name"] = _find(r"<title>(.*?)</title>", page)
    for name in re.findall(r'class="[^"]*login-identityprovider-btn[^"]*"[^>]*>(.*?)</a>', page, re.S):
        label = re.sub(r"<[^>]+>", "", name).strip()
        if label:
            report["single_sign_on"].append(label)
    if not report["single_sign_on"] and ("oauth2" in low or "login.microsoftonline" in low):
        report["single_sign_on"].append("Microsoft / OAuth")

    data = public_config(site, get)
    if data is None:
        report["app_service"] = False if report["moodle"] else None
    else:
        report["moodle"] = True
        report["app_service"] = bool(data.get("enablemobilewebservice"))
        report["login_type"] = {1: "password", 2: "browser", 3: "embedded browser"}.get(
            int(data.get("typeoflogin") or 1), ""
        )
        report["name"] = data.get("sitename") or report["name"]

    if report["app_service"]:
        report["ways"].append("app service")
        report["advice"].append(
            "Full connection works: deadlines, announcements and lecture files "
            f"({report['login_type'] or 'browser'} login)."
        )
    elif report["moodle"] and report["local_login"]:
        report["ways"].append("web login")
        report["advice"].append(
            "This Moodle site has no app login, but it has an ID and password form. "
            "In study-kit use File > School account: it logs in like a browser and reads "
            "deadlines, announcements and lecture files. A calendar link also works for deadlines."
        )
    elif report["moodle"]:
        report["advice"].append(
            "This Moodle site does not give out app logins. Use a calendar link for "
            "deadlines (Moodle: Calendar > Import or export calendars > Export)."
        )
    elif report["reachable"]:
        report["advice"].append(
            "This does not look like Moodle. If the system has a calendar subscription "
            "link, study-kit can read deadlines from it."
        )
    else:
        report["advice"].append("The site could not be reached. Check the address and internet.")
    if report["moodle"]:
        report["ways"].append("calendar link")
    if report["single_sign_on"] and not report["app_service"]:
        report["advice"].append(
            "Login is by " + ", ".join(report["single_sign_on"]) + ": a calendar link is the "
            "way that does not need your password."
        )
    return report


def explain(report: dict) -> str:
    def yes(value):
        return {True: "yes", False: "no", None: "unknown"}[value]

    lines = [
        f"Site: {report['site']}",
        f"Reachable: {yes(report['reachable'])}",
        f"Moodle: {yes(report['moodle'])}",
        f"Name: {report['name'] or '-'}",
        f"Own login form (ID + password): {yes(report['local_login'])}",
        f"Single sign-on buttons: {', '.join(report['single_sign_on']) or 'none'}",
        f"App service enabled: {yes(report['app_service'])}",
        f"App login type: {report['login_type'] or '-'}",
        "",
        "What to do:",
    ]
    lines += [f"- {a}" for a in report["advice"]]
    return "\n".join(lines)
