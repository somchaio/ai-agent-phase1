"""ตัวตรวจ robots.txt ตาม RFC 9309
- กฎที่ pattern ยาวที่สุดชนะ ถ้ายาวเท่ากัน Allow ชนะ
- รองรับ * (อะไรก็ได้) และ $ (จบพาธ)
- ถ้ามี group ที่ระบุชื่อ bot ตรง ใช้ group นั้นแทน *
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

BOT_NAME = "AIAgentBot"
USER_AGENT = f"Mozilla/5.0 (compatible; {BOT_NAME}/0.1)"


def _compile(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    body = ".*".join(re.escape(part) for part in pattern.split("*"))
    return re.compile(body + ("$" if anchored else ""))


@dataclass
class Rule:
    allow: bool
    pattern: str
    regex: re.Pattern


@dataclass
class Group:
    agents: list[str] = field(default_factory=list)
    rules: list[Rule] = field(default_factory=list)
    crawl_delay: float | None = None


class Robots:
    def __init__(self, groups: list[Group], sitemaps: list[str], mode: bool | None = None):
        self.groups = groups
        self.sitemaps = sitemaps
        self.mode = mode          # True = อนุญาตทั้งหมด, False = ห้ามทั้งหมด, None = ใช้กฎ

    @classmethod
    def parse(cls, text: str) -> "Robots":
        groups: list[Group] = []
        sitemaps: list[str] = []
        cur: Group | None = None
        last_was_agent = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            key, val = (s.strip() for s in line.split(":", 1))
            key = key.lower()
            if key == "user-agent":
                if cur is None or not last_was_agent:   # UA หลายบรรทัดติดกัน = group เดียวกัน
                    cur = Group()
                    groups.append(cur)
                cur.agents.append(val.lower())
                last_was_agent = True
                continue
            if key == "sitemap":
                sitemaps.append(val)
                continue
            last_was_agent = False
            if cur is None:
                continue
            if key in ("allow", "disallow"):
                if not val:                              # "Disallow:" ว่าง = ไม่มีกฎ
                    continue
                if not val.startswith(("/", "*")):
                    val = "/" + val
                cur.rules.append(Rule(key == "allow", val, _compile(val)))
            elif key == "crawl-delay":
                try:
                    cur.crawl_delay = float(val)
                except ValueError:
                    pass
        return cls(groups, sitemaps)

    @classmethod
    def from_response(cls, status: int, text: str = "") -> "Robots":
        if 200 <= status < 300:
            return cls.parse(text)
        if 400 <= status < 500:          # ไม่มี robots.txt = อนุญาตทั้งหมด
            return cls([], [], mode=True)
        return cls([], [], mode=False)   # 5xx = เซิร์ฟเวอร์มีปัญหา ห้ามไว้ก่อน

    def _groups_for(self, agent: str) -> list[Group]:
        a = agent.lower()
        exact = [g for g in self.groups if a in g.agents]
        return exact or [g for g in self.groups if "*" in g.agents]

    def can_fetch(self, url: str, agent: str = BOT_NAME) -> bool:
        if self.mode is not None:
            return self.mode
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        if path == "/robots.txt":
            return True
        best: Rule | None = None
        for g in self._groups_for(agent):
            for r in g.rules:
                if not r.regex.match(path):
                    continue
                if (best is None or len(r.pattern) > len(best.pattern)
                        or (len(r.pattern) == len(best.pattern) and r.allow and not best.allow)):
                    best = r
        return True if best is None else best.allow

    def crawl_delay(self, agent: str = BOT_NAME) -> float | None:
        delays = [g.crawl_delay for g in self._groups_for(agent) if g.crawl_delay is not None]
        return max(delays) if delays else None