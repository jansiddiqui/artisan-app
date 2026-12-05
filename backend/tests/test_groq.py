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
VISION, TEXT, FALLBACK = "qwen/qwen3.8-27b", "openai/gpt-oss-120b", "openai/gpt-oss-20b"

# Exactly what Voroa logged (a per-minute limit with a billing URL in the text).
GROQ_OTPM_429 = (
    "Error code: 429 - Rate limit reached for model `qwen/qwen3.8-27b` in organization `org_x` "
    "service tier `on_demand` on output tokens per minute (OTPM): Limit 1000, Used 980, Requested 326. "
    "Please try again in 18.36s. Need more tokens? Upgrade to Dev Tier today at "
    "https://console.groq.com/settings/billing")
GROQ_TPD_429 = ("Error code: 429 - Rate limit reached for model `openai/gpt-oss-120b` on tokens per day (TPD): "
                "Limit 200000, Used 199800, Requested 900. Please try again in 7m12.5s. "
                "Upgrade at https://console.groq.com/settings/billing")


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


def status_error(code: int, message: str, headers: dict | None = None) -> openai.APIStatusError:
    response = httpx.Response(code, request=httpx.Request("POST", URL), headers=headers or {},
                              json={"error": {"message": message}})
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
                        GROQ_VISION_MODEL=VISION, GROQ_TEXT_MODEL=TEXT, GROQ_FALLBACK_MODEL=FALLBACK,
                        ALLOW_FALLBACK=True, GROQ_OTPM_BUDGET=0, GROQ_TEXT_OTPM_BUDGET=0, GROQ_TPM_BUDGET=0)
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    sleeps: list[float] = []
    monkeypatch.setattr(llm, "_sleep", sleeps.append)
    fake = FakeGroq()
    monkeypatch.setattr(llm, "get_groq_client", lambda: fake)
    rows: list[dict] = []
    monkeypatch.setattr(db, "log_llm_call", rows.append)
    fake.rows, fake.settings, fake.sleeps = rows, settings, sleeps  # type: ignore[attr-defined]
    return fake


def image() -> list[llm.ImageInput]:
    return [llm.ImageInput(make_jpeg((16, 16)), "image/jpeg")]


# ---------------------------------------------------------------- routing


def test_text_calls_use_text_model_and_image_calls_use_vision_model(groq) -> None:
    groq.queue = [reply("ok")]
    llm.generate_text("hi", node="translate")
    llm.generate_text("describe", images=image(), node="extract_attributes")
    assert [r["model"] for r in groq.requests] == [TEXT, VISION]
    assert [r["model"] for r in groq.rows] == [TEXT, VISION]


def test_override_forces_one_model_for_every_node(groq) -> None:
    groq.queue = [reply("ok")]
    with llm.overrides(model=VISION):
        llm.generate_text("hi", node="translate")
        llm.generate_text("describe", images=image(), node="extract_attributes")
    assert [r["model"] for r in groq.requests] == [VISION, VISION]


def test_legacy_groq_model_is_the_vision_model(groq) -> None:
    groq.settings.GROQ_VISION_MODEL = ""
    groq.settings.GROQ_MODEL = VISION
    groq.queue = [reply("ok")]
    llm.generate_text("describe", images=image(), node="extract_attributes")
    llm.generate_text("hi", node="translate")
    assert [r["model"] for r in groq.requests] == [VISION, TEXT]


# ---------------------------------------------------------------- text + images


def test_text_call_strips_reasoning_logs_provider_and_limits_output(groq) -> None:
    groq.queue = [reply("<think>let me think</think>\nHello there")]
    assert llm.generate_text("hi", node="translate", variant="full") == "Hello there"
    req = groq.requests[0]
    assert req["model"] == TEXT and req["messages"] == [{"role": "user", "content": "hi"}]
    assert req["max_completion_tokens"] == llm.MAX_TOKENS["translate"]
    assert req["extra_body"] == {"reasoning_effort": "low", "include_reasoning": False}  # gpt-oss
    row = groq.rows[0]
    assert (row["provider"], row["model"], row["variant"], row["ok"]) == ("groq", TEXT, "full", True)
    assert (row["input_tokens"], row["output_tokens"]) == (11, 7)


def test_image_is_sent_as_base64_data_url_to_vision_model(groq) -> None:
    groq.queue = [reply("a pot")]
    jpeg = make_jpeg((64, 64))
    llm.generate_text("describe", images=[llm.ImageInput(jpeg, "image/jpeg")], node="extract_attributes")
    req = groq.requests[0]
    assert req["model"] == VISION and req["extra_body"] == {"reasoning_effort": "none"}  # qwen
    assert req["max_completion_tokens"] == llm.MAX_TOKENS["extract_attributes"]
    content = req["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "describe"}
    url = content[1]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,") and base64.b64decode(url.split(",", 1)[1]) == jpeg


def test_image_call_to_text_only_model_fails_clearly(groq) -> None:
    groq.settings.GROQ_VISION_MODEL = TEXT
    groq.queue = [reply("x")]
    with pytest.raises(llm.LLMError, match="cannot read images"):
        llm.generate_text("d", images=image(), node="t")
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
    groq.settings.GROQ_TEXT_MODEL = "minimaxai/minimax-m2.7"
    groq.queue = [reply('```json\n{"name": "red", "hex": "#f00"}\n```')]
    assert llm.generate_json("color?", Color, node="t").name == "red"
    req = groq.requests[0]
    assert req["response_format"] == {"type": "json_object"} and req["extra_body"] == {}
    prompt = req["messages"][0]["content"]
    assert "Respond with ONLY a JSON object" in prompt and '"hex"' in prompt


def test_invalid_json_is_retried_then_succeeds(groq) -> None:
    groq.queue = [reply("not json"), reply('{"name": "only-name"}'), reply('{"name": "red", "hex": "#f00"}')]
    assert llm.generate_json("color?", Color, node="t").hex == "#f00"
    assert len(groq.requests) == 3  # bad text, then schema-invalid JSON, then OK
    assert groq.rows[0]["ok"] is True and groq.rows[0]["input_tokens"] == 33


def test_one_item_array_is_unwrapped(groq) -> None:
    # Seen live on the Punjabi translation: [{...}] instead of {...}.
    groq.queue = [reply('[{"name": "red", "hex": "#f00"}]')]
    assert llm.generate_json("color?", Color, node="translate").hex == "#f00"
    assert len(groq.requests) == 1  # no wasted retry


def test_invalid_json_three_times_fails_without_fallback(groq) -> None:
    groq.queue = [reply("nope")]
    with pytest.raises(llm.LLMError) as exc:
        llm.generate_json("color?", Color, node="t")
    assert exc.value.kind == "other"
    assert {r["model"] for r in groq.requests} == {TEXT}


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
    assert first["model"] == TEXT and first["tool_choice"] == "auto"
    assert first["max_completion_tokens"] == llm.MAX_TOKENS["negotiation_agent"]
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


def test_misspelt_tool_name_400_is_retried(groq) -> None:
    # Seen live: the model called 'pricingPolicy' instead of 'pricing_policy'.
    bad = status_error(400, "tool call validation failed: attempted to call tool 'pricingPolicy' "
                            "which was not in request.tools")
    groq.queue = [bad, reply(None, [tool_call("c1", "pricing_policy", {"qty": 2})]), reply("DONE")]
    calls = llm.run_tool_agent("go", make_tools([]), node="a")
    assert [c.name for c in calls] == ["pricing_policy"]
    assert len(groq.requests) == 3


def test_other_400s_are_not_retried(groq) -> None:
    groq.queue = [status_error(400, "messages[0].name is not supported")]
    with pytest.raises(llm.LLMError):
        llm.generate_text("hi", node="t")
    assert len(groq.requests) == 1


# ---------------------------------------------------------------- rate limits (the Voroa bug)


def test_groq_otpm_429_with_billing_url_is_quota_not_credits() -> None:
    e = status_error(429, GROQ_OTPM_429)
    assert llm.error_kind(e) == "quota"  # was wrongly "credits" because of the billing URL
    assert llm.is_per_minute_rate_limit(e)
    assert llm.retry_after_seconds(e) == pytest.approx(18.36)


def test_per_minute_429_waits_the_requested_time_then_retries(groq) -> None:
    groq.queue = [status_error(429, GROQ_OTPM_429), reply("finally")]
    assert llm.generate_text("describe", images=image(), node="extract_attributes") == "finally"
    assert len(groq.requests) == 2
    assert groq.sleeps == [pytest.approx(18.61)]  # 18.36 s + a small margin


def test_retry_after_header_wins_and_wait_is_capped(groq) -> None:
    groq.queue = [status_error(429, GROQ_OTPM_429, {"retry-after": "4"}), reply("ok")]
    llm.generate_text("hi", node="t")
    assert groq.sleeps == [pytest.approx(4.25)]
    groq.sleeps.clear()
    long_wait = status_error(429, "Rate limit reached on requests per minute (RPM). Please try again in 2m30s.")
    groq.queue = [long_wait, reply("ok")]
    llm.generate_text("hi", node="t")
    assert groq.sleeps == [pytest.approx(30.25)]  # capped at RATE_LIMIT_MAX_WAIT_S


@pytest.mark.parametrize("text,seconds", [
    ("Please try again in 18.36s.", 18.36), ("try again in 680ms", 0.68),
    ("Please retry in 1m2.5s", 62.5), ("Please retry in 21h28m1.2s.", 77281.2), ("no hint", None),
])
def test_retry_after_parsing(text: str, seconds: float | None) -> None:
    got = llm.retry_after_seconds(status_error(429, text))
    assert got == (pytest.approx(seconds) if seconds is not None else None)


def test_per_minute_429_exhausted_falls_back_to_other_model(groq) -> None:
    groq.queue = [status_error(429, GROQ_OTPM_429.replace("qwen/qwen3.8-27b", TEXT))] * 3 + [reply("fb")]
    assert llm.generate_text("hi", node="t") == "fb"
    assert [r["model"] for r in groq.requests] == [TEXT] * 3 + [FALLBACK]  # limits are per model


def test_per_day_429_fails_fast_as_quota_without_fallback(groq) -> None:
    groq.queue = [status_error(429, GROQ_TPD_429)]
    with pytest.raises(llm.LLMError) as exc:
        llm.generate_text("hi", node="t")
    assert exc.value.kind == "quota"
    assert [r["model"] for r in groq.requests] == [TEXT] and groq.sleeps == []


def test_402_billing_is_credits_never_retried_never_fallback(groq) -> None:
    groq.queue = [status_error(402, "Payment required: insufficient balance")]
    with pytest.raises(llm.LLMError) as exc:
        llm.generate_text("hi", node="t")
    assert exc.value.kind == "credits"
    assert [r["model"] for r in groq.requests] == [TEXT]


def test_503_falls_back_for_text_and_logs_model_used(groq) -> None:
    groq.queue = [status_error(503, "over capacity")] * 3 + [reply("from fallback")]
    assert llm.generate_text("hi", node="t") == "from fallback"
    assert [r["model"] for r in groq.requests] == [TEXT] * 3 + [FALLBACK]
    assert groq.rows[0]["model"] == FALLBACK and f"fallback from {TEXT}" in groq.rows[0]["error"]


def test_no_fallback_to_text_only_model_for_image_calls(groq) -> None:
    groq.queue = [status_error(503, "over capacity")]
    with pytest.raises(llm.LLMError) as exc:
        llm.generate_text("d", images=image(), node="t")
    assert exc.value.kind == "busy"
    assert {r["model"] for r in groq.requests} == {VISION}  # gpt-oss can't read images


def test_timeout_is_busy_and_uses_fallback(groq) -> None:
    groq.queue = [openai.APITimeoutError(request=httpx.Request("POST", URL))] * 3 + [reply("ok")]
    assert llm.generate_text("hi", node="t") == "ok"
    assert groq.requests[-1]["model"] == FALLBACK


def test_fallback_disabled_for_experiments(groq) -> None:
    groq.queue = [status_error(503, "over capacity")]
    with llm.overrides(allow_fallback=False), pytest.raises(llm.LLMError):
        llm.generate_text("hi", node="t")
    assert {r["model"] for r in groq.requests} == {TEXT}


def test_api_maps_groq_402_to_503_with_cors(groq, fake_db) -> None:
    groq.queue = [status_error(402, "Your organization has insufficient balance")]
    seller = fake_db.insert_user({"name": "S", "role": "seller"})
    r = client.post("/catalog/analyze", headers={"Origin": ORIGIN}, data={"seller_id": seller["id"]},
                    files={"image": ("p.jpg", make_jpeg((60, 60)), "image/jpeg")})
    assert r.status_code == 503 and r.json()["code"] == "ai_credits_exhausted"
    assert r.headers.get("access-control-allow-origin") == ORIGIN


def test_api_maps_groq_rate_limits_and_503(groq, fake_db) -> None:
    seller = fake_db.insert_user({"name": "S", "role": "seller"})

    def analyze():
        return client.post("/catalog/analyze", data={"seller_id": seller["id"]},
                           files={"image": ("p.jpg", make_jpeg((60, 60)), "image/jpeg")})

    groq.queue = [status_error(429, GROQ_OTPM_429)]  # never clears: retried, then ai_quota
    r = analyze()
    assert r.status_code == 503 and r.json()["code"] == "ai_quota"
    groq.queue = [status_error(503, "over capacity")]
    r = analyze()
    assert r.status_code == 502 and r.json()["code"] == "ai_busy"


# ---------------------------------------------------------------- pacing


def test_pacer_waits_until_the_window_has_room(monkeypatch) -> None:
    settings = Settings(_env_file=None, GROQ_VISION_MODEL=VISION, GROQ_OTPM_BUDGET=900, GROQ_TPM_BUDGET=7200)
    monkeypatch.setattr(llm, "get_settings", lambda: settings)
    now = [100.0]
    pacer = llm.TokenPacer(clock=lambda: now[0])
    assert pacer.wait_time(VISION, est_in=500, est_out=400) == 0
    pacer.record(VISION, 500, 600, "extract_attributes")
    now[0] = 110.0
    assert pacer.wait_time(VISION, 500, 400) == pytest.approx(50)  # 600 + 400 > 900: wait for t=160
    now[0] = 160.1
    assert pacer.wait_time(VISION, 500, 400) == 0
    # total tokens/min also counts input tokens
    pacer.record(VISION, 6500, 100, "x")
    assert pacer.wait_time(VISION, est_in=1000, est_out=100) == pytest.approx(60)
    # the text model has no output budget by default, only the total one
    assert pacer.wait_time(TEXT, 500, 2000) == 0


def test_attempt_paces_before_calling(groq) -> None:
    groq.settings.GROQ_OTPM_BUDGET = 900
    groq.queue = [reply("one", tokens=(50, 800)), reply("two", tokens=(50, 100))]
    llm.generate_text("describe", images=image(), node="extract_attributes")
    assert groq.sleeps == []
    llm.generate_text("describe again", images=image(), node="extract_attributes")
    assert len(groq.sleeps) == 1 and 55 < groq.sleeps[0] <= 60  # 800 used, ~800 expected again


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
    with llm.overrides(model=FALLBACK):
        llm.generate_text("hi", node="t")
    assert gemini_calls == ["gemini-3.5-flash"]
    assert [r["model"] for r in groq.requests] == [TEXT, FALLBACK]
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
