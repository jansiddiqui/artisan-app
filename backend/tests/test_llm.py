"""Unit tests for app/llm.py using a fake Gemini client. No real API calls."""

from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors
from pydantic import BaseModel

from app import llm


class Color(BaseModel):
    name: str
    hex: str


class FakeModels:
    """Returns the queued responses in order; an Exception in the queue is raised."""

    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = outputs
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        usage = SimpleNamespace(prompt_token_count=10, candidates_token_count=5, thoughts_token_count=None)
        return SimpleNamespace(text=out, usage_metadata=usage)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch):
    """Patch the Gemini client, the DB logger and sleep. Returns (models, logged_rows)."""
    logged: list[dict[str, Any]] = []
    holder: dict[str, FakeModels] = {}

    def install(outputs: list[Any]) -> FakeModels:
        holder["m"] = FakeModels(outputs)
        return holder["m"]

    monkeypatch.setattr(llm, "get_client", lambda: SimpleNamespace(models=holder["m"]))
    monkeypatch.setattr(llm.db, "log_llm_call", logged.append)
    monkeypatch.setattr(llm, "_sleep", lambda s: None)
    return install, logged


def test_generate_text_logs_one_row(fake) -> None:
    install, logged = fake
    install(["hello"])
    assert llm.generate_text("hi", node="test", variant="full") == "hello"
    assert len(logged) == 1
    row = logged[0]
    assert row["ok"] is True and row["node"] == "test" and row["variant"] == "full"
    assert row["input_tokens"] == 10 and row["output_tokens"] == 5


def test_generate_json_retries_invalid_json_then_succeeds(fake) -> None:
    install, logged = fake
    models = install(["not json", '```json\n{"name": "red", "hex": "#f00"}\n```'])
    result = llm.generate_json("color?", Color, node="test")
    assert result == Color(name="red", hex="#f00")
    assert len(models.calls) == 2
    assert models.calls[0]["config"].response_mime_type == "application/json"
    # One row per call, tokens summed across attempts.
    assert len(logged) == 1 and logged[0]["ok"] is True and logged[0]["input_tokens"] == 20


def test_image_is_sent_as_part(fake) -> None:
    install, _ = fake
    models = install(["ok"])
    llm.generate_text("describe", images=[llm.ImageInput(b"\x89PNG", "image/png")], node="test")
    contents = models.calls[0]["contents"]
    assert contents[0].inline_data.mime_type == "image/png"
    assert contents[-1] == "describe"


def test_gives_up_after_three_attempts(fake) -> None:
    install, logged = fake
    models = install([errors.ServerError(500, {"error": {"message": "boom"}})] * 3)
    with pytest.raises(llm.LLMError):
        llm.generate_text("hi", node="test")
    assert len(models.calls) == 3
    assert len(logged) == 1 and logged[0]["ok"] is False and "boom" in logged[0]["error"]


def test_client_error_is_not_retried(fake) -> None:
    install, _ = fake
    models = install([errors.ClientError(400, {"error": {"message": "bad request"}})])
    with pytest.raises(llm.LLMError):
        llm.generate_text("hi", node="test")
    assert len(models.calls) == 1


def test_logging_failure_does_not_break_call(fake, monkeypatch: pytest.MonkeyPatch) -> None:
    install, _ = fake
    install(["still works"])

    def broken_logger(row: dict[str, Any]) -> None:
        raise RuntimeError("supabase down")

    monkeypatch.setattr(llm.db, "log_llm_call", broken_logger)
    assert llm.generate_text("hi", node="test") == "still works"
