"""ตรวจหน้าเว็บก่อนทำ B2: ดึงด้วย HTTP ธรรมดาได้ไหม, robots.txt, ไฟล์แนบ"""
import re
import sys
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura

sys.stdout.reconfigure(encoding="utf-8")   # กันภาษาไทยเพี้ยนบน Windows

UA = "Mozilla/5.0 (compatible; AIAgentBot/0.1)"
URLS = sys.argv[1:] or [
    "https://www.phuket-vichit.go.th/frontpage",
    "https://www.phuket-vichit.go.th/news",
]
ATTACH = re.compile(r"\.(pdf|docx?|xlsx?|pptx?|zip)(\?|$)", re.I)
SPA_HINTS = ("__NEXT_DATA__", "ng-app", "data-reactroot", 'id="app"', 'id="root"')


def main() -> None:
    first = urlparse(URLS[0])
    base = f"{first.scheme}://{first.netloc}"
    with httpx.Client(headers={"User-Agent": UA}, timeout=20, follow_redirects=True) as cli:
        r = cli.get(base + "/robots.txt")
        print("== robots.txt", r.status_code)
        print(r.text[:1500] if r.status_code == 200 else "(ไม่มี)")

        for url in URLS:
            print(f"\n== {url}")
            try:
                r = cli.get(url)
            except httpx.HTTPError as e:
                print("ERROR", type(e).__name__, e)
                continue
            html, final = r.text, str(r.url)
            print("status:", r.status_code, "| final:", final, "| type:", r.headers.get("content-type"))
            print("html chars:", len(html), "| <script>:", html.lower().count("<script"))

            text = trafilatura.extract(html, url=final) or ""
            print("text chars:", len(text))
            print("--- ตัวอย่างข้อความ ---")
            print(text[:600])

            hrefs = {urljoin(final, h) for h in re.findall(r'href=["\']([^"\'#]+)', html, re.I)}
            host = urlparse(final).netloc
            same = sorted(h for h in hrefs if urlparse(h).netloc == host)
            att = sorted(h for h in hrefs if ATTACH.search(h))
            print(f"links: {len(hrefs)} (โดเมนเดียวกัน {len(same)}) | ไฟล์แนบ: {len(att)}")
            for h in att[:10]:
                print("  file:", h)
            for h in same[:15]:
                print("  link:", h)
            print("SPA hints:", [k for k in SPA_HINTS if k in html] or "-")


if __name__ == "__main__":
    main()