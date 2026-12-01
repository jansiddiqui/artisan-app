"""Protection for the public deployment: a daily cap on live Gemini calls and a small
per-IP rate limiter for the AI endpoints. Both are in-memory (one Render instance)."""

import logging
import math
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Callable

from fastapi import HTTPException, Request

from app import db
from app.config import get_settings

logger = logging.getLogger(__name__)

IST = timezone(timedelta(hours=5, minutes=30))  # the "day" resets at midnight India time
SYNC_SECONDS = 60  # how often the in-memory count is re-read from llm_calls

DAILY_LIMIT_MESSAGE = "Daily AI limit reached, try tomorrow"
RATE_LIMIT_MESSAGE = "Too many AI requests. Please wait a minute and try again."


class DailyLimitError(RuntimeError):
    """Raised before a live Gemini call when today's budget is used up (-> HTTP 503)."""


# ================================================================ daily budget


def start_of_today(now: datetime | None = None) -> datetime:
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


class DailyBudget:
    """Counts today's live llm_calls rows (model != 'fake').

    The database count is re-read at most every SYNC_SECONDS (and at the start of each day);
    calls made by this process in between are added locally, so the check costs no extra
    database query on most calls. If the count query fails, calls are allowed (fail-open)
    and a warning is logged.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self._day: datetime | None = None
        self._db_count = 0
        self._local = 0
        self._synced_at = -math.inf

    def _sync(self) -> None:
        today = start_of_today()
        if self._day != today or self._clock() - self._synced_at >= SYNC_SECONDS:
            try:
                self._db_count = db.count_live_llm_calls_since(today.isoformat())
                self._local = 0
            except Exception as e:  # noqa: BLE001
                logger.warning("Could not count today's llm_calls (allowing the call): %r", e)
            self._day, self._synced_at = today, self._clock()

    def used(self) -> int:
        with self._lock:
            self._sync()
            return self._db_count + self._local

    def check(self) -> None:
        limit = get_settings().DAILY_LLM_CALL_LIMIT
        if limit > 0 and self.used() >= limit:
            raise DailyLimitError(DAILY_LIMIT_MESSAGE)

    def record(self) -> None:
        with self._lock:
            self._local += 1


daily_budget = DailyBudget()


# ================================================================ rate limiter


class RateLimiter:
    """Sliding-window limiter: at most `limit` hits per `window` seconds per key."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def hit(self, key: str, limit: int, window: float = 60.0) -> float | None:
        """Record a hit. Returns None if allowed, else seconds until the next hit is allowed."""
        now = self._clock()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] >= window:
                q.popleft()
            if len(q) >= limit:
                return window - (now - q[0])
            q.append(now)
            # Forget idle keys so memory stays small.
            if len(self._hits) > 10_000:
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= window]:
                    del self._hits[k]
            return None


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    """The caller's IP. Behind Render's proxy (TRUST_PROXY_HEADERS=true) the first
    X-Forwarded-For entry is the client. Note: a client can forge that header, so this
    limiter is a speed bump; the daily cap is the hard limit."""
    if get_settings().TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded.strip():
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def ai_rate_limit(request: Request) -> None:
    """FastAPI dependency (and plain function) for every endpoint that calls the AI."""
    limit = get_settings().AI_RATE_LIMIT_PER_MIN
    if limit <= 0:
        return
    retry_after = limiter.hit(client_ip(request), limit)
    if retry_after is not None:
        raise HTTPException(429, RATE_LIMIT_MESSAGE, headers={"Retry-After": str(math.ceil(retry_after))})
