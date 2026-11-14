"""เทสต์ตัวตรวจ robots.txt ไม่ต้องต่ออินเทอร์เน็ต"""
from pathlib import Path

import pytest

from ingest.robots import Robots

SAMPLE = """\
# ส่วนหนึ่งของ robots.txt ของ phuket-vichit.go.th
User-agent: GPTBot
User-agent: ChatGPT-User
Disallow: /

User-agent: facebookexternalhit
Allow: /files/
Disallow: /

User-agent: *
Disallow: /
Allow: /news
Allow: /frontpage$
Allow: /activity$
Allow: /activity_boss$
"""
REAL = Path(__file__).parent / "data" / "phuket_vichit_robots.txt"


@pytest.fixture
def robots():
    return Robots.parse(SAMPLE)


@pytest.mark.parametrize("path, ok", [
    ("/", False),                                   # Disallow: / ครอบทั้งเว็บ
    ("/frontpage", True),
    ("/frontpage/x", False),                        # $ = ต้องจบพาธตรงนั้น
    ("/frontpage?lang=en", False),
    ("/news", True),
    ("/news/detail/126381/data.html", True),
    ("/news/?cid=2", True),
    ("/news_law", True),                            # Allow: /news ครอบทุกพาธที่ขึ้นต้นด้วย /news
    ("/networknews", False),
    ("/activity_boss", True),
    ("/activityboss", False),                       # ลิงก์จริงของเว็บไม่ตรงกับกฎ
    ("/files/com_networknews/2026-11_b319dfbabe7a243.pdf", False),
    ("/robots.txt", True),                          # robots.txt เปิดเสมอ
])
def test_star_group(robots, path, ok):
    assert robots.can_fetch(path) is ok


def test_full_url(robots):
    assert robots.can_fetch("https://www.phuket-vichit.go.th/news/detail/1/data.html")
    assert not robots.can_fetch("https://www.phuket-vichit.go.th/files/a.pdf")


def test_specific_group_overrides_star(robots):
    assert not robots.can_fetch("/news", agent="GPTBot")
    assert not robots.can_fetch("/news", agent="chatgpt-user")   # ตัวพิมพ์เล็กใหญ่ไม่มีผล
    assert robots.can_fetch("/files/a.pdf", agent="facebookexternalhit")


def test_wildcard_and_anchor():
    r = Robots.parse("User-agent: *\nAllow: /\nDisallow: /*.pdf$\n")
    assert not r.can_fetch("/a/b.pdf")
    assert r.can_fetch("/a/b.pdf?x=1")
    assert r.can_fetch("/a/b.html")


def test_tie_allow_wins():
    r = Robots.parse("User-agent: *\nDisallow: /p\nAllow: /p\n")
    assert r.can_fetch("/p/1")


def test_longest_match_wins():
    r = Robots.parse("User-agent: *\nAllow: /a\nDisallow: /a/b\nAllow: /a/b/c\n")
    assert r.can_fetch("/a/x")
    assert not r.can_fetch("/a/b/x")
    assert r.can_fetch("/a/b/c/x")


def test_empty_disallow_and_no_group():
    assert Robots.parse("User-agent: *\nDisallow:\n").can_fetch("/any")
    assert Robots.parse("User-agent: OtherBot\nDisallow: /\n").can_fetch("/any")


def test_comments_crlf_and_crawl_delay():
    r = Robots.parse("User-agent: * # ทุก bot\r\nCrawl-delay: 2\r\nDisallow: /tmp # ชั่วคราว\r\n"
                     "Sitemap: https://x.test/sitemap.xml\r\n")
    assert not r.can_fetch("/tmp/a")
    assert r.can_fetch("/ok")
    assert r.crawl_delay() == 2.0
    assert r.sitemaps == ["https://x.test/sitemap.xml"]


@pytest.mark.parametrize("status, ok", [(404, True), (410, True), (500, False), (503, False)])
def test_from_response_status(status, ok):
    assert Robots.from_response(status).can_fetch("/news") is ok


@pytest.mark.skipif(not REAL.exists(), reason="ยังไม่ได้บันทึก robots.txt จริง")
@pytest.mark.parametrize("path, ok", [
    ("/news/detail/126381/data.html", True),
    ("/frontpage", True),
    ("/files/com_networknews/2026-11_b319dfbabe7a243.pdf", False),
    ("/activityboss", False),
])
def test_real_robots(path, ok):
    assert Robots.parse(REAL.read_text(encoding="utf-8")).can_fetch(path) is ok