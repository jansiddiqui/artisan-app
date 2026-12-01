"""db._run retries a dropped Supabase connection once (reads/updates only)."""

import httpx
import pytest

from app import db


class Query:
    def __init__(self, outcomes: list) -> None:
        self.outcomes = outcomes
        self.calls = 0

    def execute(self):
        self.calls += 1
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def test_retries_once_after_server_disconnect() -> None:
    q = Query([httpx.RemoteProtocolError("Server disconnected"), "ok"])
    assert db._run(q) == "ok" and q.calls == 2


def test_gives_up_after_second_failure() -> None:
    q = Query([httpx.ReadError("x"), httpx.ReadError("x")])
    with pytest.raises(httpx.ReadError):
        db._run(q)
    assert q.calls == 2


def test_other_errors_are_not_retried() -> None:
    q = Query([ValueError("bad query")])
    with pytest.raises(ValueError):
        db._run(q)
    assert q.calls == 1
