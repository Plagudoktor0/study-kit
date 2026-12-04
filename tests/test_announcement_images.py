import json
import tkinter as tk
from datetime import datetime

import pytest

from studykit import ai_study, moodle, ocr, pictures, storage, sync, widgets

BASE = "https://ecampus.example.ac.kr"
POST_URL = f"{BASE}/mod/ubboard/article.php?id=5&bwid=7"

PNG = widgets.rounded_png(30, 20, 4, "#336699", "#ffffff")

ARTICLE = """
<html><body>
<nav><img src="/theme/image.php/logo.png"></nav>
<div class="menu"><img src="/pix/i/course.png" width="16" height="16"></div>
<h2>공지사항</h2>
<div>Writer : 임은진</div><div>Date Created : 2026-11-18 22:55:03</div><div>Views : 52</div>
<p>지정된 좌석에 착석하세요.</p>
<img src="/pluginfile.php/55/mod_ubboard/article/7/seats.png" alt="seats">
<img src='../editor/map.jpg?x=1&amp;y=2'>
<img src="data:image/png;base64,AAAA">
<img src="/pluginfile.php/55/mod_ubboard/article/7/seats.png">
<a href="list.php">List</a><img src="/pluginfile.php/other_post.png">
<footer><img src="/pix/footer.png"></footer>
</body></html>
"""


def test_pictures_of_a_board_post_are_found_without_the_page_design():
    urls = moodle.article_images(ARTICLE, POST_URL)
    assert urls == [
        f"{BASE}/pluginfile.php/55/mod_ubboard/article/7/seats.png",
        f"{BASE}/mod/editor/map.jpg?x=1&y=2",
    ]


def test_pictures_are_found_inside_a_body_container_too():
    page = '<div class="menu"><img src="/a/menu.png"></div><div class="ubboard_content"><p>x</p><img src="/p/one.png"></div>'
    assert moodle.article_images(page, POST_URL) == [f"{BASE}/p/one.png"]


def test_a_post_without_pictures_gives_an_empty_list():
    assert moodle.article_images("<p>Views : 3</p><p>Only text</p><a>List</a>", POST_URL) == []


def test_forum_message_pictures_are_found():
    message = '<p>Hi</p><img src="https://s.kr/webservice/pluginfile.php/1/a.png" width="300">'
    assert moodle.message_images(message, BASE) == ["https://s.kr/webservice/pluginfile.php/1/a.png"]


def test_only_real_pictures_are_accepted():
    assert moodle.looks_like_image(PNG)
    assert moodle.looks_like_image(b"\xff\xd8\xff\xe0abc")
    assert not moodle.looks_like_image(b"<html>please log in</html>")
    assert not moodle.looks_like_image(b'{"error": "x"}')


class FakeClient:
    def __init__(self, pictures):
        self.pictures = pictures
        self.asked = []

    def fetch_image(self, url):
        self.asked.append(url)
        result = self.pictures[url]
        if isinstance(result, Exception):
            raise result
        return result


@pytest.fixture(autouse=True)
def data_file(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDYKIT_DATA", str(tmp_path / "data.json"))
    monkeypatch.setattr(ocr, "is_available", lambda: False)


def found(images=None, **extra):
    item = {
        "source": "ubboard:7",
        "course": "Architecture",
        "title": "Seats",
        "author": "x",
        "time": datetime(2026, 11, 18, 22, 55),
        "text": "Sit as assigned",
        "url": POST_URL,
    }
    if images is not None:
        item["images"] = images
    return {**item, **extra}


def test_pictures_are_saved_and_listed_with_their_files():
    sync.sync_announcements([found(["https://x/a.png", "https://x/b.png"])])
    client = FakeClient({"https://x/a.png": PNG, "https://x/b.png": moodle.MoodleError("no")})
    result = sync.download_images(client)
    assert result == {"saved": 1, "failed": 1}
    item = sync.list_announcements()[0]
    assert item["images"] == ["https://x/a.png", "https://x/b.png"]  # the link stays
    [entry] = item["image_files"]
    assert entry["url"] == "https://x/a.png" and entry["path"].endswith(".png")
    assert open(entry["path"], "rb").read() == PNG


def test_saved_pictures_are_not_downloaded_again():
    sync.sync_announcements([found(["https://x/a.png"])])
    client = FakeClient({"https://x/a.png": PNG})
    sync.download_images(client)
    sync.download_images(client)
    assert client.asked == ["https://x/a.png"]


def test_a_post_that_was_not_read_again_keeps_its_pictures():
    sync.sync_announcements([found(["https://x/a.png"])])
    sync.download_images(FakeClient({"https://x/a.png": PNG}))
    sync.sync_announcements([found()])  # next sync: text already known, no pictures key
    item = sync.list_announcements()[0]
    assert item["images"] == ["https://x/a.png"] and len(item["image_files"]) == 1


def test_a_lost_login_is_not_hidden():
    sync.sync_announcements([found(["https://x/a.png"])])
    with pytest.raises(moodle.LoginExpired):
        sync.download_images(FakeClient({"https://x/a.png": moodle.LoginExpired("bye")}))


def test_a_picture_file_can_be_shown_and_a_bad_one_cannot(tmp_path):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        good = tmp_path / "a.png"
        good.write_bytes(widgets.rounded_png(900, 300, 4, "#336699", "#ffffff"))
        photo = pictures.load_photo(good, 400, master=root)
        assert photo is not None and photo.width() == 400  # shrunk to fit
        bad = tmp_path / "b.png"
        bad.write_bytes(b"not a picture")
        assert pictures.load_photo(bad, 400, master=root) is None
        assert pictures.load_photo(tmp_path / "missing.png", 400, master=root) is None
    finally:
        root.destroy()


# ---------- the AI reads the text in pictures ----------


def test_text_in_a_picture_goes_to_the_ai_and_is_remembered(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    picture = tmp_path / "p.png"
    picture.write_bytes(PNG)
    monkeypatch.setattr(ocr, "is_available", lambda: True)
    calls = []
    monkeypatch.setattr(
        ocr, "recognize", lambda image, lang: calls.append(lang) or "Exam room 611 seat map"
    )
    item = {"image_files": [{"url": "u", "path": str(picture)}]}
    assert ai_study.announcement_pictures_text(item) == "Exam room 611 seat map"
    assert ai_study.announcement_pictures_text(item) == "Exam room 611 seat map"
    assert len(calls) == 1  # the second time comes from the saved copy


def test_picture_text_is_added_to_the_request(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    picture = tmp_path / "p.png"
    picture.write_bytes(PNG)
    monkeypatch.setattr(ocr, "is_available", lambda: True)
    monkeypatch.setattr(ocr, "recognize", lambda image, lang: "Bring a student card to room 611")
    data = storage.load()
    data["announcements"] = [
        {
            "source": "s",
            "course": "Architecture",
            "title": "Exam",
            "text": "Read this",
            "time": "2026-12-01T09:00:00",
            "image_files": [{"url": "u", "path": str(picture)}],
        }
    ]
    storage.save(data)
    bundle = ai_study.build_bundle(ai_study.collect("Architecture"))
    assert "Read this" in bundle.text
    assert "[Text found in the pictures of this announcement]" in bundle.text
    assert "Bring a student card to room 611" in bundle.text


def test_without_ocr_pictures_are_simply_skipped(tmp_path):
    item = {"image_files": [{"url": "u", "path": str(tmp_path / "none.png")}]}
    assert ai_study.announcement_pictures_text(item) == ""


def test_the_real_ecampus_post_layout():
    """The structure of a real eCampus post (the 611 seat plan), cut down."""
    page = """
    <img src="//ecampus.kookmin.ac.kr/pluginfile.php/1/theme_coursemos/logo_small/1/logo.png" alt="KMU">
    <img src="https://ecampus.kookmin.ac.kr/theme/image.php/coursemos/core/1/u/f2" class="userpicture" />
    <strong>조회수</strong> : 52
    <div class="text_to_html">지정된 좌석에 조별로 착석하세요.<br /><br /><img src="https://ecampus.kookmin.ac.kr/pluginfile.php/2364954/mod_ubboard/article/874774/611%E1%84%92.png" alt="" /><br /><p dir="ltr"></p></div>
    <img class="icon " alt="loading..." src="https://ecampus.kookmin.ac.kr/theme/image.php/x/ajax-loader" />
    """
    assert moodle.article_images(page, POST_URL) == [
        "https://ecampus.kookmin.ac.kr/pluginfile.php/2364954/mod_ubboard/article/874774/611%E1%84%92.png"
    ]
    assert moodle.article_text(page) == "지정된 좌석에 조별로 착석하세요."
