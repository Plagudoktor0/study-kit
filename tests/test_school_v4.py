"""Fixes from the first real eCampus check: semesters with years, old leftovers, video type,
course-page dates, and the 공지사항 board (ubboard)."""

from datetime import datetime

from studykit import moodle, sync


def course(cid, name, category, start, current=False):
    c = {
        "id": cid,
        "name": name,
        "category": category,
        "start": start,
        "end": None,
        "current": current,
    }
    c["semester"] = moodle.semester_label(c)
    c["semester_key"] = moodle.semester_key(c)
    return c


# ---------- Semesters ----------


def test_same_term_name_in_different_years_is_split():
    old = course(1, "OOP", "2학기", datetime(2025, 9, 1))
    new = course(2, "Algorithms", "2학기", datetime(2026, 9, 1), current=True)
    assert old["semester"] == "2025 2학기"
    assert new["semester"] == "2026 2학기"


def test_year_in_category_is_kept():
    assert course(1, "A", "2026-1학기", datetime(2026, 3, 1))["semester"] == "2026-1학기"


def test_trainings_are_other_and_sorted_last():
    courses = [
        course(1, "Training", "긴급복지지원 신고자 교육", datetime(2026, 3, 1), current=True),
        course(2, "Networks", "1학기", datetime(2026, 3, 1)),
        course(3, "Algorithms", "2학기", datetime(2026, 9, 1), current=True),
        course(4, "OOP", "2학기", datetime(2025, 9, 1)),
    ]
    order = [label for label, _ in sync.semesters(courses)]
    assert order == ["2026 2학기", "2026 1학기", "2025 2학기", "Other: 긴급복지지원 신고자 교육"]


def test_no_category_uses_start_date():
    assert course(1, "A", "", datetime(2026, 9, 1))["semester"] == "Started Sep 2026"


# ---------- Types ----------


def test_kookmin_types_have_readable_names():
    assert moodle.kind_label("xncommons") == "Video"
    assert moodle.kind_label("ubgroup") == "Team selection"
    assert moodle.kind_label("zoom") == "Live class"
    assert moodle.display_kind("assignment") == "Assignment"
    assert moodle.display_kind("Xncommons") == "Video"  # saved by the older version
    assert moodle.display_kind("") == ""


def test_wrong_year_deadlines_are_kept():
    """A 2026 course with 'HW11 due 2024' (a typo by the professor) keeps HW11."""
    client = PageClient()
    client.assignments = lambda courses: [
        {
            "source": "a",
            "kind": "assignment",
            "course_id": 5,
            "title": "HW11",
            "due": datetime(2024, 12, 2, 23, 59),
        }
    ]
    client.quizzes = lambda courses: []
    client.activities = lambda courses: []
    found = moodle.all_deadlines(client, [COURSE], [])
    assert "HW11" in [f["title"] for f in found]


# ---------- Course page dates and completion ----------


PAGE = [
    {
        "name": "1주차",
        "modules": [
            {
                "id": 11,
                "modname": "ubgroup",
                "instance": 3,
                "name": "팀 선택",
                "dates": [
                    {
                        "dataid": "timeclose",
                        "label": "마감:",
                        "timestamp": int(datetime(2026, 12, 3, 18, 0).timestamp()),
                    }
                ],
            },
            {
                "id": 12,
                "modname": "xncommons",
                "instance": 8,
                "name": "1주차 강의",
                "completiondata": {"state": 1},
            },
            {
                "id": 13,
                "modname": "ubfile",
                "instance": 9,
                "name": "slides",
                "dates": [{"dataid": "timeclose", "label": "Due", "timestamp": 1}],
            },
            {"id": 14, "modname": "ubboard", "instance": 1, "name": "공지사항"},
            {"id": 15, "modname": "ubboard", "instance": 2, "name": "Q&A"},
        ],
    }
]


class NoWeb:
    """No web pages in tests unless a test gives some."""

    def get(self, url):
        raise moodle.MoodleError("no web in this test")


class PageClient(moodle.Client):
    def __init__(self, page=PAGE, **kwargs):
        kwargs.setdefault("web", NoWeb())
        super().__init__("tok", "https://ecampus.kookmin.ac.kr", **kwargs)
        self.page = page

    def call(self, function, **params):
        if function == "core_course_get_contents":
            return self.page
        raise moodle.MoodleError(f"{function}: not in this test")


COURSE = {"id": 5, "name": "자료구조", "start": datetime(2026, 9, 1)}


def test_page_deadlines_find_team_selection_but_not_files():
    found = PageClient().page_deadlines([COURSE])
    assert [(f["kind"], f["title"], f["due"]) for f in found] == [
        ("Team selection", "팀 선택", datetime(2026, 12, 3, 18, 0))
    ]


def test_page_deadlines_skip_items_already_found():
    client = PageClient()
    assert client.page_deadlines([COURSE], {client.source("ubgroup", 3)}) == []


def test_completion_tick_from_course_page():
    client = PageClient()
    assert client.page_completion(5, "xncommons", 8) is True
    assert client.page_completion(5, "ubgroup", 3) is None


def test_course_page_is_read_once():
    calls = []

    class Counting(PageClient):
        def call(self, function, **params):
            calls.append(function)
            return super().call(function, **params)

    client = Counting()
    client.files(COURSE)
    client.module_types(COURSE)
    client.page_deadlines([COURSE])
    assert calls == ["core_course_get_contents"]


def test_team_selections_for_check():
    teams = PageClient().team_selections([COURSE])
    assert teams == [
        {
            "subject": "자료구조",
            "title": "팀 선택",
            "due": datetime(2026, 12, 3, 18, 0),
            "joined": None,
        }
    ]


# ---------- 공지사항 board ----------


BOARD = """
<table class="ubboard_table"><tbody>
<tr class="notice"><td>공지</td>
  <td class="subject"><a href="article.php?id=14&amp;bwid=901">[필독] 기말고사 안내</a></td>
  <td class="writer">홍길동</td><td>2026-11-20</td></tr>
<tr><td>2</td>
  <td class="subject"><a href="https://ecampus.kookmin.ac.kr/mod/ubboard/article.php?id=14&bwid=880">
  휴강 공지</a></td><td class="writer">홍길동</td><td>2026.11.03 14:20</td></tr>
<tr><td>1</td><td class="subject"><a href="article.php?id=14&amp;bwid=901">[필독] 기말고사 안내</a>
  </td><td>2026-11-20</td></tr>
</tbody></table>
"""

ARTICLE = """
<div class="ubboard_view"><h3>[필독] 기말고사 안내</h3>
<div class="text_to_html"><p>기말고사는 <b>12월 15일</b>입니다.</p><div>장소: 7호관</div></div>
<div class="comments">댓글</div></div>
"""


def test_board_posts_are_read_once_each_newest_first():
    posts = moodle.board_posts(BOARD, "https://ecampus.kookmin.ac.kr")
    assert [(p["bwid"], p["title"], p["time"], p["author"]) for p in posts] == [
        ("901", "[필독] 기말고사 안내", datetime(2026, 11, 20), "홍길동"),
        ("880", "휴강 공지", datetime(2026, 11, 3, 14, 20), "홍길동"),
    ]
    assert posts[0]["url"] == "https://ecampus.kookmin.ac.kr/mod/ubboard/article.php?id=14&bwid=901"


def test_article_text_keeps_nested_parts_and_drops_comments():
    assert moodle.article_text(ARTICLE) == "기말고사는 12월 15일입니다.\n장소: 7호관"


def test_every_board_is_read_notice_first():
    assert [b["name"] for b in PageClient().notice_boards(COURSE)] == ["공지사항", "Q&A"]


def test_boards_without_notice_name_are_read_too():
    page = [
        {
            "name": "",
            "modules": [
                {"id": 1, "modname": "ubboard", "name": "게시판"},
                {"id": 2, "modname": "ubboard", "name": "자료실"},
            ],
        }
    ]
    assert [b["name"] for b in PageClient(page).notice_boards(COURSE)] == ["게시판", "자료실"]


class FakeWeb:
    def __init__(self, pages):
        self.pages = pages
        self.asked = []

    def get(self, url):
        self.asked.append(url)
        return url, self.pages.get(url.split("?")[0].rsplit("/", 1)[-1], "")


def test_board_announcements_reuse_saved_text():
    web = FakeWeb({"view.php": BOARD, "article.php": ARTICLE})
    client = PageClient(web=web)
    known = {client.source("ubboard", "880"): "saved before"}
    found = client.announcements([COURSE], known=known)
    assert [(a["title"], a["text"]) for a in found] == [
        ("[필독] 기말고사 안내", "기말고사는 12월 15일입니다.\n장소: 7호관"),
        ("휴강 공지", "saved before"),
    ]
    assert sum("article.php" in url for url in web.asked) == 1  # 880 was not read again


def test_board_needs_new_login_without_private_key():
    class LoginPage:
        def get(self, url):
            return "https://ecampus.kookmin.ac.kr/login/index.php", "<form>"

    client = PageClient(web=LoginPage())
    try:
        client.announcements([COURSE])
    except moodle.MoodleError as error:
        assert "log in" in str(error)
    else:
        raise AssertionError("expected a MoodleError")


def test_private_token_is_kept_from_password_login():
    import json

    def post(url, pairs):
        return json.dumps({"token": "t", "privatetoken": "p"}).encode()

    assert moodle.get_tokens("id", "pw", "https://x", post) == ("t", "p")
    assert moodle.get_token("id", "pw", "https://x", post) == "t"


def test_cli_check_prints_new_parts(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from studykit import cli

    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    report = {
        "site": "eCampus",
        "user": "Kim",
        "problems": [],
        "files": [],
        "module_types": {},
        "courses": [course(5, "자료구조", "2학기", datetime(2026, 9, 1), current=True)],
        "checked": [COURSE],
        "deadlines": [
            {
                "due": datetime(2026, 12, 1, 23, 59),
                "kind": "Xncommons",
                "subject": "자료구조",
                "title": "12주차",
                "finished": True,
            }
        ],
        "teams": [{"subject": "자료구조", "title": "팀 선택", "due": None}],
        "boards": [("자료구조", "공지사항")],
        "web_login": False,
        "announcements": [],
    }
    monkeypatch.setattr(cli, "school_client", lambda: None)
    monkeypatch.setattr(moodle, "check", lambda client: report)
    out = CliRunner().invoke(cli.app, ["school", "check"], env={"COLUMNS": "200"}).output
    assert "2026 2학기" in out
    assert "Video" in out and "Xncommons" not in out
    assert "yes" in out
    assert "팀 선택 (no deadline given)" in out
    assert "log out and log in again" in out


def test_english_semester_names():
    assert moodle.is_term("Fall 2026") and moodle.is_term("2026-1") and moodle.is_term("Semester 2")
    assert not moodle.is_term("비교과프로그램") and not moodle.is_term("online_22")


# ---------- Direct links, team pages, web login ----------


def test_video_link_opens_the_player():
    client = PageClient()
    assert client.item_url("xncommons", 1948428) == (
        "https://ecampus.kookmin.ac.kr/mod/xncommons/viewer.php?id=1948428"
    )
    assert client.item_url("ubgroup", 1993452) == (
        "https://ecampus.kookmin.ac.kr/mod/ubgroup/view.php?id=1993452"
    )


def test_calendar_video_gets_player_link():
    class Calendar(PageClient):
        def call(self, function, **params):
            if function == "core_calendar_get_calendar_events":
                return {
                    "events": [
                        {
                            "modulename": "xncommons",
                            "eventtype": "close",
                            "instance": 8,
                            "courseid": 5,
                            "name": "1주차 강의",
                            "timestart": int(datetime(2026, 12, 1).timestamp()),
                            "url": "https://ecampus.kookmin.ac.kr/mod/xncommons/view.php?id=12",
                        }
                    ]
                }
            return super().call(function, **params)

    found = Calendar().activities([COURSE], now=datetime(2026, 11, 30))
    assert found[0]["url"] == "https://ecampus.kookmin.ac.kr/mod/xncommons/viewer.php?id=12"
    assert found[0]["finished"] is True  # tick on the course page


TEAM_PAGE = """<html><head><title>팀 선택</title><script>var d='2030-01-01';</script></head>
<body><div>신청 기간: 2026-11-20 09:00 ~ 2026-12-03 18:00</div>
<div class="mygroup">내 팀: 3조</div><button>선택 취소</button></body></html>"""

OPEN_TEAM_PAGE = """<div>신청 기간: 2026-11-20 ~ 2026-12-03</div><button>팀 선택하기</button>"""


def test_team_page_reads_closing_date_and_membership():
    assert moodle.team_info(TEAM_PAGE) == {"due": datetime(2026, 12, 3, 18, 0), "joined": True}
    assert moodle.team_info(OPEN_TEAM_PAGE) == {
        "due": datetime(2026, 12, 3, 23, 59),
        "joined": False,
    }


def test_team_selection_without_page_date_uses_team_page():
    page = [
        {
            "name": "",
            "modules": [{"id": 1993452, "modname": "ubgroup", "instance": 4, "name": "팀 선택"}],
        }
    ]

    class Web:
        def get(self, url):
            assert url.endswith("/mod/ubgroup/view.php?id=1993452")
            return url, TEAM_PAGE

    found = PageClient(page, web=Web()).page_deadlines([COURSE])
    assert [(f["kind"], f["due"], f["finished"], f["url"]) for f in found] == [
        (
            "Team selection",
            datetime(2026, 12, 3, 18, 0),
            True,
            "https://ecampus.kookmin.ac.kr/mod/ubgroup/view.php?id=1993452",
        )
    ]


def test_team_selection_without_any_date_uses_course_end():
    page = [
        {"name": "", "modules": [{"id": 9, "modname": "ubgroup", "instance": 4, "name": "팀 선택"}]}
    ]
    course_with_end = {**COURSE, "end": datetime(2026, 12, 20)}
    found = PageClient(page).page_deadlines([course_with_end])
    assert found[0]["due"] == datetime(2026, 12, 20)


def test_requests_say_they_are_the_moodle_app():
    assert "MoodleMobile" in moodle.USER_AGENT


def test_redact_removes_login_keys():
    page = (
        '<input name="sesskey" value="Qx7"> <input value="Rt5" name="sesskey">'
        ' M.cfg = {"sesskey":"AbC123"}; a?sesskey=Zz1&token=zz9'
    )
    cleaned = moodle.redact(page)
    for secret in ("Qx7", "Rt5", "AbC123", "Zz1", "zz9"):
        assert secret not in cleaned


def test_cli_page_command_explains_a_team_page(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from studykit import cli

    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)

    class Web:
        def get(self, url):
            return url, TEAM_PAGE.replace("팀 선택</title>", "팀 선택</title><i>sesskey=Ab9</i>")

    monkeypatch.setattr(cli, "school_client", lambda: PageClient(web=Web()))
    url = "https://ecampus.kookmin.ac.kr/mod/ubgroup/view.php?id=1993452"
    result = CliRunner().invoke(cli.app, ["school", "page", url])
    assert result.exit_code == 0, result.output
    assert "Closing date: 2026-12-03 18:00" in result.output
    assert "You are in a team: yes" in result.output
    saved = (tmp_path / "studykit-page.html").read_text(encoding="utf-8")
    assert "Ab9" not in saved


SCRIPT_BOARD = """
<ul class="board-list">
<li class="item"><span class="num">3</span>
  <a href="#" onclick="view(1982234, 879697)">x</a>
  <div class="subject">12주차 과제 안내</div><span class="date">2026.11.24</span></li>
<li class="item"><span class="num">2</span>
  <a href="javascript:void(0)" data-bwid="879001"><strong>중간고사 성적 공개</strong></a>
  <span class="date">2026-10-30 09:15</span></li>
</ul>
"""


def test_board_posts_opened_by_script():
    posts = moodle.board_posts(
        SCRIPT_BOARD.replace("view(1982234, 879697)", "view('bwid=879697')"),
        "https://ecampus.kookmin.ac.kr",
        1982234,
    )
    assert [(p["bwid"], p["title"], p["time"]) for p in posts] == [
        ("879697", "12주차 과제 안내", datetime(2026, 11, 24)),
        ("879001", "중간고사 성적 공개", datetime(2026, 10, 30, 9, 15)),
    ]
    assert posts[0]["url"] == (
        "https://ecampus.kookmin.ac.kr/mod/ubboard/article.php?id=1982234&bwid=879697"
    )


def test_one_broken_board_does_not_hide_the_others():
    class Web:
        def get(self, url):
            if "id=15" in url:
                raise moodle.MoodleError("board 15 is broken")
            return url, BOARD if "view.php" in url else ARTICLE

    found = PageClient(web=Web()).board_announcements([COURSE], 10, {})
    assert {a["board"] for a in found} == {"공지사항"}
    assert len(found) == 2


def test_all_boards_broken_says_why():
    class Web:
        def get(self, url):
            raise moodle.MoodleError("web login refused")

    try:
        PageClient(web=Web()).board_announcements([COURSE], 10, {})
    except moodle.MoodleError as error:
        assert "refused" in str(error)
    else:
        raise AssertionError("expected an error")


def test_sync_remembers_why_announcements_failed(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    sync.set_announcement_problem("web login refused")
    assert sync.announcement_problem() == "web login refused"
    sync.set_announcement_problem("")
    assert sync.announcement_problem() == ""


# Built like the real eCampus pages (screenshots of 컴퓨터구조 공지사항, 2026-12-01).
ECAMPUS_LIST = """
<div class="ubboard_list"><table class="table">
<thead><tr><th>No.</th><th>Subject</th><th>Writer</th><th>Date Created</th><th>Views</th></tr></thead>
<tbody>
<tr><td>2</td><td class="text-left"><a href="https://ecampus.kookmin.ac.kr/mod/ubboard/article.php?id=1982234&amp;bwid=879697&amp;page=1">
 <span class="new">N</span> 12/1 화요일 강의는 동영상 강의로 대체합니다.</a></td>
 <td>임은진</td><td>2026-11-30</td><td>49</td></tr>
<tr><td>1</td><td class="text-left"><a href="article.php?id=1982234&amp;bwid=870001">성취 기반 평가 등급 구간</a></td>
 <td>임은진</td><td>2026-11-02</td><td>48</td></tr>
</tbody></table></div>
"""

ECAMPUS_ARTICLE = """
<html><head><title>Computer Architecture</title><script>var x = 'Writer : no';</script></head>
<body><nav>Home / (2026-02) 컴퓨터구조 / 공지사항</nav><h2>공지사항</h2>
<div class="board"><div class="subject">12/1 화요일 강의는 동영상 강의로 대체합니다.</div>
<div class="info"><p><strong>Writer</strong> : 임은진</p>
<p><strong>Date Created</strong> : 2026-11-30 17:47:28</p><p><strong>Views</strong> : 49</p></div>
<div class="body"><p>가상 메모리 동영상을 2개 보고<br>12/2 수요일 자정까지 HW11 을 제출하세요.<br>
12/3 목요일 강의시간에 해설을 하겠습니다.</p><p></p>
<p>목감기가 심해서 말을 할 수가 없습니다. 대면 수업은 없습니다.</p></div></div>
<a class="btn" href="view.php?id=1982234">List</a>
<table><tr><th>No.</th><th>Subject</th></tr><tr><td>1</td><td>성취 기반 평가 등급 구간</td></tr></table>
</body></html>
"""


def test_ecampus_list_page():
    posts = moodle.board_posts(ECAMPUS_LIST, "https://ecampus.kookmin.ac.kr", 1982234)
    assert [(p["bwid"], p["title"], p["author"], p["time"]) for p in posts] == [
        (
            "879697",
            "12/1 화요일 강의는 동영상 강의로 대체합니다.",
            "임은진",
            datetime(2026, 11, 30),
        ),
        ("870001", "성취 기반 평가 등급 구간", "임은진", datetime(2026, 11, 2)),
    ]
    assert posts[1]["url"] == (
        "https://ecampus.kookmin.ac.kr/mod/ubboard/article.php?id=1982234&bwid=870001"
    )


def test_ecampus_article_page():
    assert moodle.article_text(ECAMPUS_ARTICLE) == (
        "가상 메모리 동영상을 2개 보고\n12/2 수요일 자정까지 HW11 을 제출하세요.\n"
        "12/3 목요일 강의시간에 해설을 하겠습니다.\n"
        "목감기가 심해서 말을 할 수가 없습니다. 대면 수업은 없습니다."
    )
    assert moodle.article_time(ECAMPUS_ARTICLE) == datetime(2026, 11, 30, 17, 47, 28)


def test_ecampus_board_end_to_end_uses_exact_post_time():
    page = [{"name": "", "modules": [{"id": 1982234, "modname": "ubboard", "name": "공지사항"}]}]

    class Web:
        def get(self, url):
            return url, ECAMPUS_ARTICLE if "article.php" in url else ECAMPUS_LIST

    found = PageClient(page, web=Web()).announcements([COURSE])
    assert found[0]["time"] == datetime(2026, 11, 30, 17, 47, 28)
    assert found[0]["board"] == "공지사항"
    assert "HW11" in found[0]["text"]


def test_short_countdown_for_the_table():
    from studykit import timeleft

    now = datetime(2026, 12, 1, 16, 0, 0)
    assert timeleft.short_countdown("2024-12-02T23:59:00", now) == ("728 d late", "overdue")
    assert timeleft.short_countdown("2026-12-01T12:00:00", now) == ("late 04:00:00", "overdue")
    assert timeleft.short_countdown("2026-12-03T18:30:15", now) == ("2 d 02:30:15", "soon")


def test_sync_saves_what_it_could_not_read(monkeypatch, tmp_path):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))

    class School(PageClient):
        def call(self, function, **params):
            if function == "core_webservice_get_site_info":
                return {"userid": 1, "fullname": "Kim", "functions": []}
            if function == "core_enrol_get_users_courses":
                return [{"id": 5, "fullname": "자료구조"}]
            return super().call(function, **params)

    sync.run(School(), with_files=False)
    problems = sync.last_problems()
    assert any(p.startswith("assignments:") for p in problems)
    assert sync.announcement_problem() == "" or "announcements" in " ".join(problems)


def test_browser_login_on_windows_and_mac_app():
    assert moodle.browser_login_supported("win32", frozen=False)
    assert moodle.browser_login_supported("win32", frozen=True)
    assert moodle.browser_login_supported("darwin", frozen=True)  # study-kit.app
    assert not moodle.browser_login_supported("darwin", frozen=False)  # from source
    assert not moodle.browser_login_supported("linux", frozen=True)


def test_mac_app_needs_no_registry(monkeypatch):
    monkeypatch.setattr(moodle.sys, "platform", "darwin")
    monkeypatch.setattr(moodle.sys, "frozen", True, raising=False)
    moodle.register_url_handler()  # nothing to do, no error


def test_mac_source_run_explains_password_login(monkeypatch):
    monkeypatch.setattr(moodle.sys, "platform", "darwin")
    monkeypatch.delattr(moodle.sys, "frozen", raising=False)
    try:
        moodle.register_url_handler()
    except moodle.MoodleError as error:
        assert "--password" in str(error)
    else:
        raise AssertionError("expected a MoodleError")
