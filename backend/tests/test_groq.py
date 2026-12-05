"""Groq provider (OpenAI-compatible API) with a fake openai client. No real API calls."""

import base64
import json
from types import SimpleNamespace
from typing import Any

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app import db, llm
from app.config import Settings, get_settings
from app.main import app
from tests.conftest import make_jpeg

client = TestClient(app)
ORIGIN = get_settings().cors_origins_list[0]
URL = "https://api.groq.com/openai/v1/chat/completions"


class Color(BaseModel):
    name: str
    hex: str


# ---------------------------------------------------------------- fake openai client


def reply(content: str | None = None, tool_calls: list | None = None, tokens=(11, 7)) -> SimpleNamespace:
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg)],
                           usage=SimpleNamespace(prompt_tokens=tokens[0], completion_tokens=tokens[1]))


def tool_call(id_: str, name: str, args: Any) -> SimpleNamespace:
    arguments = args if isinstance(args, str) else json.dumps(args)
    return SimpleNamespace(id=id_, type="function", function=SimpleNamespace(name=name, arguments=arguments))


def status_error(code: int, message: str) -> openai.APIStatusError:
    response = httpx.Response(code, request=httpx.Request("POST", URL), json={"error": {"message": message}})
    return openai.APIStatusError(message, response=response, body={"error": {"message": message}})


class FakeGroq:
    """Returns queued replies (an Exception in the queue is raised); records every request."""

    def __init__(self) -> None:
        self.queue: list[Any] = []
        self.requests: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs: Any) -> Any:
        # Snapshot the messages: the tool loop keeps appending to the same list.
        self.requests.append({**kwargs, "messages": json.loads(json.dumps(kwargs["messages"]))})
        out = self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]
        if isinstance(out, Exception):
            raise out
        return out


@pytest.fixture
def groq(monkeypatch: pytest.MonkeyPatch):
    settings = Settings(_env_file=None, LLM_PROVIDER="groq", GROQ_API_KEY="test",
                        GROQ_MODEL="qwen/qwen3.8-27b", GROQ_FALLBACK_MODEL="openai/gpt-oss-120b",
                        ALLOW_FALLBACK=True)
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    monkeypatch.setattr(llm, "_sleep", lambda s: None)
    fake = FakeGroq()
    monkeypatch.setattr(llm, "get_groq_client", lambda: fake)
    rows: list[dict] = []
    monkeypatch.setattr(db, "log_llm_call", rows.append)
    fake.rows = rows  # type: ignore[attr-defined]
    fake.settings = settings  # type: ignore[attr-defined]
    return fake


# ---------------------------------------------------------------- text + images


def test_text_call_strips_reasoning_and_logs_provider(groq) -> None:
    groq.queue = [reply("<think>let me think</think>\nHello there")]
    assert llm.generate_text("hi", node="t", variant="n2") == "Hello there"
    req = groq.requests[0]
    assert req["model"] == "qwen/qwen3.8-27b"
    assert req["messages"] == [{"role": "user", "content": "hi"}]
    row = groq.rows[0]
    assert (row["provider"], row["model"], row["variant"], row["ok"]) == ("groq", "qwen/qwen3.8-27b", "n2", True)
    assert (row["input_tokens"], row["output_tokens"]) == (11, 7)


def test_image_is_sent_as_base64_data_url(groq) -> None:
    groq.queue = [reply("a pot")]
    jpeg = make_jpeg((64, 64))
    llm.generate_text("describe", images=[llm.ImageInput(jpeg, "image/jpeg")], node="t")
    content = groq.requests[0]["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "describe"}
    url = content[1]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    assert base64.b64decode(url.split(",", 1)[1]) == jpeg


def test_image_call_to_text_only_model_fails_clearly(groq) -> None:
    groq.settings.GROQ_MODEL = "openai/gpt-oss-120b"
    groq.queue = [reply("x")]
    with pytest.raises(llm.LLMError, match="cannot read images"):
        llm.generate_text("d", images=[llm.ImageInput(b"x", "image/jpeg")], node="t")
    assert groq.requests == []  # nothing sent


# ---------------------------------------------------------------- JSON


def test_json_schema_mode_for_supported_model(groq) -> None:
    groq.queue = [reply('{"name": "red", "hex": "#f00"}')]
    assert llm.generate_json("color?", Color, node="t") == Color(name="red", hex="#f00")
    fmt = groq.requests[0]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["name"] == "Color" and fmt["json_schema"]["strict"] is False
    assert fmt["json_schema"]["schema"]["required"] == ["name", "hex"]
    assert "JSON schema" in groq.requests[0]["messages"][0]["content"]


def test_json_object_mode_with_schema_in_prompt_for_other_models(groq) -> None:
    groq.settings.GROQ_MODEL = "minimaxai/minimax-m2.7"
    groq.queue = [reply('```json\n{"name": "red", "hex": "#f00"}\n```')]
    assert llm.generate_json("color?", Color, node="t").name == "red"
    req = groq.requests[0]
    assert req["response_format"] == {"type": "json_object"}
    prompt = req["messages"][0]["content"]
    assert "Respond with ONLY a JSON object" in prompt and '"hex"' in prompt


def test_invalid_json_is_retried_then_succeeds(groq) -> None:
    groq.queue = [reply("not json"), reply('{"name": "only-name"}'), reply('{"name": "red", "hex": "#f00"}')]
    assert llm.generate_json("color?", Color, node="t").hex == "#f00"
    assert len(groq.requests) == 3  # bad text, then schema-invalid JSON, then OK
    assert groq.rows[0]["ok"] is True and groq.rows[0]["input_tokens"] == 33


def test_invalid_json_three_times_fails_without_fallback(groq) -> None:
    groq.queue = [reply("nope")]
    with pytest.raises(llm.LLMError) as exc:
        llm.generate_json("color?", Color, node="t")
    assert exc.value.kind == "other"
    assert {r["model"] for r in groq.requests} == {"qwen/qwen3.8-27b"}


# ---------------------------------------------------------------- tool loop


def make_tools(seen: list) -> list[llm.Tool]:
    def price(qty: int = 1) -> dict:
        seen.append(qty)
        return {"unit": 680, "qty": qty}

    params = {"type": "object", "properties": {"qty": {"type": "integer"}}}
    return [llm.Tool("pricing_policy", "price", params, price),
            llm.Tool("get_product", "product", {"type": "object", "properties": {}}, lambda: {"title": "pot"})]


def test_tool_loop_runs_tools_and_sends_results_back(groq) -> None:
    seen: list = []
    groq.queue = [
        reply(None, [tool_call("c1", "pricing_policy", {"qty": 12}), tool_call("c2", "get_product", {})]),
        reply("DONE"),
    ]
    calls = llm.run_tool_agent("go", make_tools(seen), node="negotiation_agent", variant="n2")
    assert [(c.name, c.result) for c in calls] == [
        ("pricing_policy", {"unit": 680, "qty": 12}), ("get_product", {"title": "pot"})]
    assert seen == [12]
    first, second = groq.requests
    assert first["tool_choice"] == "auto"
    assert [t["function"]["name"] for t in first["tools"]] == ["pricing_policy", "get_product"]
    assistant, tool1, tool2 = second["messages"][1:]
    assert assistant["role"] == "assistant" and [c["id"] for c in assistant["tool_calls"]] == ["c1", "c2"]
    assert tool1 == {"role": "tool", "tool_call_id": "c1", "content": json.dumps({"unit": 680, "qty": 12})}
    assert tool2["tool_call_id"] == "c2"
    assert len(groq.rows) == 2 and all(r["provider"] == "groq" for r in groq.rows)


def test_tool_loop_max_steps_stop_when_and_bad_arguments(groq) -> None:
    groq.queue = [reply(None, [tool_call("c1", "pricing_policy", "{not json")])]
    calls = llm.run_tool_agent("go", make_tools([]), node="a", max_steps=3)
    assert len(groq.requests) == 3 and len(calls) == 3
    assert calls[0].result["error"].startswith("invalid tool arguments")

    groq.requests.clear()
    groq.queue = [reply(None, [tool_call("c1", "pricing_policy", {"qty": 1})])]
    llm.run_tool_agent("go", make_tools([]), node="a",
                       stop_when=lambda cs: any(c.name == "pricing_policy" for c in cs))
    assert len(groq.requests) == 1


# ---------------------------------------------------------------- errors, retries, fallback


def test_misspelt_tool_name_400_is_retried(groq) -> None:
    # Seen live: the model called 'pricingPolicy' instead of 'pricing_policy'.
    bad = status_error(400, "tool call validation failed: attempted to call tool 'pricingPolicy' "
                            "which was not in request.tools")
    groq.queue = [bad, reply(None, [tool_call("c1", "pricing_policy", {"qty": 2})]), reply("DONE")]
    calls = llm.run_tool_agent("go", make_tools([]), node="a")
    assert [c.name for c in calls] == ["pricing_policy"]
    assert len(groq.requests) == 3  # failed sample, retry with the tool call, final answer


def test_other_400s_are_not_retried(groq) -> None:
    groq.queue = [status_error(400, "messages[0].name is not supported")]
    with pytest.raises(llm.LLMError):
        llm.generate_text("hi", node="t")
    assert len(groq.requests) == 1


def test_402_billing_is_credits_never_retried_never_fallback(groq) -> None:
    groq.queue = [status_error(402, "Payment required: insufficient balance")]
    with pytest.raises(llm.LLMError) as exc:
        llm.generate_text("hi", node="t")
    assert exc.value.kind == "credits"
    assert [r["model"] for r in groq.requests] == ["qwen/qwen3.8-27b"]


def test_429_is_quota_retried_but_no_fallback(groq) -> None:
    groq.queue = [status_error(429, "Rate limit reached for requests per minute")]
    with pytest.raises(llm.LLMError) as exc:
        llm.generate_text("hi", node="t")
    assert exc.value.kind == "quota"
    assert [r["model"] for r in groq.requests] == ["qwen/qwen3.8-27b"] * 3


def test_429_daily_limit_is_not_retried(groq) -> None:
    groq.queue = [status_error(429, "Limit 500000, Used 500000 on tokens per day (TPD)")]
    with pytest.raises(llm.LLMError):
        llm.generate_text("hi", node="t")
    assert len(groq.requests) == 1


def test_503_falls_back_for_text_and_logs_model_used(groq) -> None:
    groq.queue = [status_error(503, "over capacity")] * 3 + [reply("from fallback")]
    assert llm.generate_text("hi", node="t") == "from fallback"
    assert [r["model"] for r in groq.requests] == ["qwen/qwen3.8-27b"] * 3 + ["openai/gpt-oss-120b"]
    assert groq.rows[0]["model"] == "openai/gpt-oss-120b" and "fallback from qwen" in groq.rows[0]["error"]


def test_no_fallback_to_text_only_model_for_image_calls(groq) -> None:
    groq.queue = [status_error(503, "over capacity")]
    with pytest.raises(llm.LLMError) as exc:
        llm.generate_text("d", images=[llm.ImageInput(make_jpeg((8, 8)), "image/jpeg")], node="t")
    assert exc.value.kind == "busy"
    assert {r["model"] for r in groq.requests} == {"qwen/qwen3.8-27b"}  # gpt-oss can't read images


def test_timeout_is_busy_and_uses_fallback(groq) -> None:
    groq.queue = [openai.APITimeoutError(request=httpx.Request("POST", URL))] * 3 + [reply("ok")]
    assert llm.generate_text("hi", node="t") == "ok"
    assert groq.requests[-1]["model"] == "openai/gpt-oss-120b"


def test_fallback_disabled_for_experiments(groq) -> None:
    groq.queue = [status_error(503, "over capacity")]
    with llm.overrides(allow_fallback=False), pytest.raises(llm.LLMError):
        llm.generate_text("hi", node="t")
    assert {r["model"] for r in groq.requests} == {"qwen/qwen3.8-27b"}


def test_api_maps_groq_402_to_503_with_cors(groq, fake_db) -> None:
    groq.queue = [status_error(402, "Your organization has insufficient balance (billing)")]
    seller = fake_db.insert_user({"name": "S", "role": "seller"})
    r = client.post("/catalog/analyze", headers={"Origin": ORIGIN}, data={"seller_id": seller["id"]},
                    files={"image": ("p.jpg", make_jpeg((60, 60)), "image/jpeg")})
    assert r.status_code == 503 and r.json()["code"] == "ai_credits_exhausted"
    assert r.headers.get("access-control-allow-origin") == ORIGIN


def test_api_maps_groq_429_and_503(groq, fake_db) -> None:
    seller = fake_db.insert_user({"name": "S", "role": "seller"})

    def analyze():
        return client.post("/catalog/analyze", data={"seller_id": seller["id"]},
                           files={"image": ("p.jpg", make_jpeg((60, 60)), "image/jpeg")})

    groq.queue = [status_error(429, "Rate limit reached")]
    assert analyze().json()["code"] == "ai_quota"
    groq.queue = [status_error(503, "over capacity")]
    r = analyze()
    assert r.status_code == 502 and r.json()["code"] == "ai_busy"


# ---------------------------------------------------------------- per-run configuration


def test_overrides_switch_provider_and_model_per_run(groq, monkeypatch) -> None:
    gemini_calls: list = []

    def gemini_generate(**kw):
        gemini_calls.append(kw["model"])
        return SimpleNamespace(text="from gemini", usage_metadata=None)

    monkeypatch.setattr(llm, "get_client", lambda: SimpleNamespace(models=SimpleNamespace(generate_content=gemini_generate)))
    groq.queue = [reply("from groq")]
    assert llm.generate_text("hi", node="t") == "from groq"
    with llm.overrides(provider="gemini", model="gemini-3.5-flash"):
        assert llm.generate_text("hi", node="t") == "from gemini"
        assert llm.current_config().provider == "gemini"
    with llm.overrides(model="openai/gpt-oss-20b"):
        llm.generate_text("hi", node="t")
    assert gemini_calls == ["gemini-3.5-flash"]
    assert [r["model"] for r in groq.requests] == ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
    assert [r["provider"] for r in groq.rows] == ["groq", "gemini", "groq"]
    with pytest.raises(ValueError):
        with llm.overrides(provider="other"):
            pass


def test_log_retries_without_provider_column_until_migration(monkeypatch) -> None:
    inserted: list[dict] = []

    class Table:
        def insert(self, row):
            self.row = row
            return self

        def execute(self):
            if "provider" in self.row:
                raise Exception("Could not find the 'provider' column of 'llm_calls'")
            inserted.append(self.row)

    monkeypatch.setattr(db, "get_supabase", lambda: SimpleNamespace(table=lambda name: Table()))
    db.log_llm_call({"node": "t", "provider": "groq", "model": "m", "ok": True})
    assert inserted == [{"node": "t", "model": "m", "ok": True}]
