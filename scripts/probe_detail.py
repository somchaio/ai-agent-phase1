"""ตรวจหน้าข่าว: เนื้อหาจริงอยู่ตรงไหน, ไฟล์แนบ redirect ไปไหน, ลิงก์หน้าถัดไป"""
import re
import sys
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura
from lxml import html as LH

sys.stdout.reconfigure(encoding="utf-8")

UA = "Mozilla/5.0 (compatible; AIAgentBot/0.1)"
BASE = "https://www.phuket-vichit.go.th"
LIST = BASE + "/news"
DETAIL = sys.argv[1] if len(sys.argv) > 1 else BASE + "/news/detail/126381/data.html"


def lines(text):
    return [l.strip() for l in (text or "").splitlines() if l.strip()]


with httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=True) as cli:
    list_html = cli.get(LIST).text
    detail_html = cli.get(DETAIL).text
    tree = LH.fromstring(detail_html)
    print("== <title>:", (tree.findtext(".//title") or "").strip())

    # 1) ข้อความที่มีเฉพาะหน้าข่าว (ตัดส่วนที่ซ้ำกับหน้ารายการ = เมนู/footer)
    common = set(lines(trafilatura.extract(list_html)))
    uniq = [l for l in lines(trafilatura.extract(detail_html)) if l not in common]
    print(f"\n== 1. ข้อความเฉพาะหน้าข่าว: {len(uniq)} บรรทัด, {sum(map(len, uniq))} ตัวอักษร")
    print("\n".join(uniq[:40]))

    # 2) ลองโหมด favor_precision
    prec = trafilatura.extract(detail_html, favor_precision=True) or ""
    print(f"\n== 2. favor_precision: {len(prec)} ตัวอักษร")
    print(prec[:800])

    # 3) หา element ที่ครอบเนื้อข่าว
    print("\n== 3. element ที่ครอบเนื้อข่าว (จากในสุดออกไปนอกสุด)")
    if uniq:
        key = max(uniq, key=len)[:20]
        print("คำที่ใช้ค้น:", key)
        hits = tree.xpath("//*[contains(text(), $k)]", k=key)
        if hits:
            for el in [hits[0], *hits[0].iterancestors()][:12]:
                print(f"  <{el.tag} id={el.get('id')!r} class={el.get('class')!r}> "
                      f"text={len(el.text_content().strip())}")
        else:
            print("  ไม่พบ element ที่มีข้อความนี้ตรงตัว")

    # 4) ไฟล์แนบ: redirect ไปไหน, เป็น PDF จริงไหม
    print("\n== 4. ไฟล์แนบ")
    files = sorted({urljoin(DETAIL, h) for h in re.findall(r'href=["\']([^"\']*/download/[^"\']*)', detail_html)})
    for f in files[:3]:
        print("url:", f)
        with cli.stream("GET", f) as r:
            for h in r.history:
                print("  redirect:", h.status_code, "->", h.headers.get("location"))
            print("  final:", r.url, "| status:", r.status_code)
            print("  type:", r.headers.get("content-type"), "| size:", r.headers.get("content-length"))
            print("  disposition:", r.headers.get("content-disposition"))
            print("  first bytes:", next(r.iter_bytes(), b"")[:8])
            if urlparse(str(r.url)).path.startswith("/files"):
                print("  ⚠ ปลายทางอยู่ใต้ /files ซึ่ง robots ไม่อนุญาต")

    # 5) ลิงก์หน้าถัดไปของรายการข่าว
    print("\n== 5. ลิงก์ใน /news ที่ไม่ใช่หน้า detail")
    hrefs = {urljoin(LIST, h) for h in re.findall(r'href=["\']([^"\'#]+)', list_html)}
    for h in sorted(hrefs):
        if urlparse(h).netloc.endswith("phuket-vichit.go.th") and "news" in h and "/detail/" not in h:
            print("  ", h)