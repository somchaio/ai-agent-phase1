"""ratelimit.py - จำกัดจำนวนครั้งต่อช่วงเวลา (หน้าต่างเลื่อน เก็บในหน่วยความจำ เหมาะกับ worker เดียว)"""
import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, limit: int, window: float = 60.0):
        self.limit, self.window = limit, window
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> int:
        """คืน 0 ถ้าผ่าน ไม่เช่นนั้นคืนจำนวนวินาทีที่ต้องรอ"""
        if self.limit <= 0:
            return 0
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return max(1, int(self.window - (now - hits[0])) + 1)
            hits.append(now)
            return 0