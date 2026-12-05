"""In-memory feed of SMS checked in real time. Nothing is written to disk."""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque

from app.models import CheckResult

FEED_SIZE = 25


def mask_number(number: str) -> str:
    digits = [c for c in number if c.isdigit()]
    if len(digits) < 6:
        return number[:20] or "Unknown"
    return "".join(digits[:4]) + "XXXX" + "".join(digits[-2:])


class SmsFeed:
    def __init__(self, size: int = FEED_SIZE) -> None:
        self._items: deque[dict] = deque(maxlen=size)
        self._lock = threading.Lock()

    def add(self, sender: str, text: str, result: CheckResult, source: str) -> dict:
        item = {
            "id": uuid.uuid4().hex[:12],
            "received_at": time.time(),
            "sender": mask_number(sender),
            "text": text,
            "source": source,
            "result": result.model_dump(),
        }
        with self._lock:
            self._items.appendleft(item)
        return item

    def list(self, since: float = 0.0) -> list[dict]:
        with self._lock:
            return [i for i in self._items if i["received_at"] > since]


feed = SmsFeed()
