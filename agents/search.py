"""agents/search.py - ค้นเว็บผ่าน provider ที่เลือกใน .env แล้วคืนผลเป็นข้อความ (รองรับจำกัดโดเมน)"""
import requests

from providers import get_env

SNIPPET_LIMIT = 500  # ตัดเนื้อหาแต่ละผลลัพธ์ กันกินโทเคนและลดผลของข้อความแปลกปลอม


def _allowed_domains() -> list[str]:
    raw = get_env("SEARCH_ALLOWED_DOMAINS", "") or ""
    return [d.strip().lower() for d in raw.split(",") if d.strip()]


def _apply_site_query(query: str, domains: list[str]) -> str:
    if not domains:
        return query
    sites = " OR ".join(f"site:{d}" for d in domains)
    return f"{query} ({sites})"


def _tavily(query: str, n: int, timeout: int) -> list[dict]:
    key = get_env("TAVILY_API_KEY", required=True)
    domains = _allowed_domains()
    payload: dict = {"query": query, "max_results": n, "search_depth": "basic"}
    if domains:
        payload["include_domains"] = domains
    resp = requests.post(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {key}"},
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")}
            for r in resp.json().get("results", [])]


def _brave(query: str, n: int, timeout: int) -> list[dict]:
    key = get_env("BRAVE_API_KEY", required=True)
    q = _apply_site_query(query, _allowed_domains())
    resp = requests.get(
        "https://api.search.brave.com/res/v1/web/search",
        headers={"X-Subscription-Token": key, "Accept": "application/json"},
        params={"q": q, "count": n, "country": "TH", "search_lang": "th"},
        timeout=timeout,
    )
    resp.raise_for_status()
    return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("description", "")}
            for r in resp.json().get("web", {}).get("results", [])]


def _duckduckgo(query: str, n: int, timeout: int) -> list[dict]:
    from ddgs import DDGS
    q = _apply_site_query(query, _allowed_domains())
    results = DDGS(timeout=timeout).text(q, region="th-th", max_results=n)
    return [{"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")}
            for r in results]


_PROVIDERS = {"tavily": _tavily, "brave": _brave, "duckduckgo": _duckduckgo}


def search_web(query: str) -> str:
    """ค้นเว็บแล้วคืนผลเป็นข้อความ ถ้าพังจะคืนข้อความแจ้งเตือน (ไม่ raise) ให้ Agent บอกผู้ใช้ได้"""
    provider = get_env("SEARCH_PROVIDER", "tavily").lower()
    n = int(get_env("SEARCH_MAX_RESULTS", "5"))
    timeout = int(get_env("SEARCH_TIMEOUT", "15"))

    if provider not in _PROVIDERS:
        return f"ตั้งค่า SEARCH_PROVIDER ไม่ถูกต้อง: {provider} (เลือกได้: {', '.join(_PROVIDERS)})"

    try:
        results = _PROVIDERS[provider](query, n, timeout)
    except Exception as e:
        return f"ค้นเว็บไม่สำเร็จ ({type(e).__name__}) จึงไม่มีข้อมูลยืนยัน ห้ามเดาคำตอบ"

    if not results:
        return "ไม่พบผลการค้นหา จึงไม่มีข้อมูลยืนยัน ห้ามเดาคำตอบ"

    blocks = []
    for i, r in enumerate(results, 1):
        snippet = (r["snippet"] or "").strip().replace("\n", " ")[:SNIPPET_LIMIT]
        blocks.append(f"[{i}] {r['title']}\nURL: {r['url']}\n{snippet}")
    return ("\n\n".join(blocks)
            + "\n\n(หมายเหตุ: ผลค้นหานี้อาจไม่ครบ การที่ไม่พบข้อมูลไม่ได้แปลว่าไม่มี "
              "ถ้าไม่พบ ให้ตอบว่า 'ไม่พบข้อมูลยืนยัน' ห้ามสรุปว่า 'ไม่ใช่' หรือ 'ไม่มี')")
