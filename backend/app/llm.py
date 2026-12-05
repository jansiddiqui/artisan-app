"""The ONE Gemini wrapper. Every LLM call in the project goes through this module.

Features:
  - text or structured JSON output (validated against a Pydantic model)
  - optional image input (bytes + mime type)
  - per-attempt timeout (GEMINI_TIMEOUT_S, default 60 s)
  - up to 3 attempts with exponential backoff on API errors / invalid JSON
  - optional fallback: if the main model fails all attempts with 503/timeout,
    GEMINI_FALLBACK_MODEL is tried once (only when ALLOW_FALLBACK is true;
    eval scripts set it to false so all results come from one model)
  - one row per call in `llm_calls` (model actually used, latency, tokens, ok, error);
    a logging failure never breaks the actual call.

SDK usage follows the google-genai README (v3.6.1):
  client.models.generate_content(model=..., contents=[...], config=types.GenerateContentConfig(...))
"""

import logging
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Callable, TypeVar

import httpx
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from app import db, fake_llm, limits
from app.config import get_settings

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
BACKOFF_SECONDS = 1.0  # waits 1s, then 2s between attempts
# Client errors (4xx) are not retried, except timeouts and rate limits.
RETRYABLE_CLIENT_CODES = {408, 429}
# Server errors that mean "model overloaded / too slow": these trigger the fallback model.
FALLBACK_SERVER_CODES = {503, 504}
GEMINI_API_VERSION = "v1beta"

T = TypeVar("T")
M = TypeVar("M", bound=BaseModel)

# Indirection so tests can skip real sleeping.
_sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class ImageInput:
    """An image passed to Gemini: raw bytes plus mime type (e.g. 'image/jpeg')."""

    data: bytes
    mime_type: str


class LLMError(RuntimeError):
    """Raised when all attempts (and the fallback, if any) fail.

    `kind` tells the API which clear error to return:
      credits = billing / prepayment credits used up (402)   -> 503 ai_credits_exhausted
      quota   = rate or daily quota exceeded (429)           -> 503 ai_quota
      busy    = overloaded (500/503/504) or timed out        -> 502 ai_busy
      other   = anything else (bad output, config, 4xx)      -> 502 ai_error
    """

    def __init__(self, message: str, kind: str = "other") -> None:
        super().__init__(message)
        self.kind = kind


_BILLING_MARKERS = ("prepayment credits", "credits are depleted", "billing", "payment required")


def error_kind(e: BaseException | None) -> str:
    """Classify the final Gemini error (see LLMError.kind)."""
    if e is None:
        return "other"
    text = str(e).lower()
    if isinstance(e, errors.APIError):
        if e.code == 402 or any(m in text for m in _BILLING_MARKERS):
            return "credits"
        if e.code == 429:
            return "quota"
        if e.code in (500, 502, 503, 504):
            return "busy"
        return "other"
    if isinstance(e, Exception) and _is_timeout(e):
        return "busy"
    if any(m in text for m in _BILLING_MARKERS):
        return "credits"
    return "other"


@lru_cache
def get_client() -> genai.Client:
    """Create the Gemini client once, with a per-request timeout."""
    s = get_settings()
    if not s.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not set in backend/.env")
    return genai.Client(
        api_key=s.GEMINI_API_KEY,
        http_options=types.HttpOptions(
            timeout=int(s.GEMINI_TIMEOUT_S * 1000),  # milliseconds
            # SDK 3.x defaults to "v1", which does not serve preview models
            # (e.g. gemini-3-flash-preview returns 404 there). v1beta serves all models.
            api_version=GEMINI_API_VERSION,
        ),
    )


def generate_text(
    prompt: str,
    images: list[ImageInput] | None = None,
    *,
    node: str,
    variant: str | None = None,
) -> str:
    """Plain-text generation. Returns the model's text."""
    if _fake_mode():
        return _fake(node, variant, lambda: fake_llm.generate_text(prompt, images, node))
    return _call(_contents(prompt, images), node=node, variant=variant, config=None, parse=_parse_text)


def generate_json(
    prompt: str,
    schema: type[M],
    images: list[ImageInput] | None = None,
    *,
    node: str,
    variant: str | None = None,
) -> M:
    """Structured generation. Gemini is constrained to `schema`'s JSON schema and the
    result is validated with Pydantic; invalid JSON counts as a failed attempt."""
    if _fake_mode():
        return _fake(node, variant, lambda: fake_llm.generate_json(prompt, schema, images, node))
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),
    )
    return _call(
        _contents(prompt, images),
        node=node,
        variant=variant,
        config=config,
        parse=lambda resp: schema.model_validate_json(_strip_code_fence(_parse_text(resp))),
    )


# ---------------------------------------------------------------- tool agent


@dataclass(frozen=True)
class Tool:
    """A function the model may call. `parameters` is the JSON schema of its arguments;
    `fn` receives them as keyword arguments and returns a JSON-able dict."""

    name: str
    description: str
    parameters: dict[str, Any]
    fn: Callable[..., dict[str, Any]]


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    result: dict[str, Any]


def run_tool_agent(
    prompt: str,
    tools: list[Tool],
    *,
    node: str,
    variant: str | None = None,
    max_steps: int = 3,
    stop_when: Callable[[list[ToolCall]], bool] | None = None,
) -> list[ToolCall]:
    """Gemini function calling, executed by us (automatic calling disabled).

    Each step is ONE model call (logged as one llm_calls row). The model may request
    several tools in one step; we run them and send the results back. The loop ends when
    the model requests no more tools, `stop_when(calls)` is true, or after `max_steps`.
    Returns every executed call with its result. Tool errors are returned to the model
    as {"error": ...} instead of raising.
    """
    by_name = {t.name: t for t in tools}
    if _fake_mode():  # one fake round asking for state + pricing
        requests = fake_llm.tool_requests(list(by_name))
        return _fake(node, variant, lambda: [
            ToolCall(name, args, _run_tool(by_name[name], name, args)) for name, args in requests])
    config = types.GenerateContentConfig(
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(name=t.name, description=t.description,
                                      parameters_json_schema=t.parameters)
            for t in tools
        ])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
    )
    contents: list[Any] = [types.Content(role="user", parts=[types.Part.from_text(text=prompt)])]
    executed: list[ToolCall] = []

    for _ in range(max_steps):
        resp = _call(contents, node=node, variant=variant, config=config, parse=_parse_tool_turn)
        requested = resp.function_calls or []
        if not requested:
            break
        # Keep the model's turn as-is (it carries Gemini's thought signatures).
        contents.append(resp.candidates[0].content)
        parts = []
        for fc in requested:
            args = dict(fc.args or {})
            result = _run_tool(by_name.get(fc.name or ""), fc.name or "", args)
            executed.append(ToolCall(fc.name or "", args, result))
            parts.append(types.Part(function_response=types.FunctionResponse(
                id=fc.id, name=fc.name, response=result)))
        contents.append(types.Content(role="user", parts=parts))
        if stop_when is not None and stop_when(executed):
            break
    return executed


def _run_tool(tool: Tool | None, name: str, args: dict[str, Any]) -> dict[str, Any]:
    if tool is None:
        return {"error": f"unknown tool '{name}'"}
    try:
        return tool.fn(**args)
    except Exception as e:  # noqa: BLE001 - the model gets the error message back
        return {"error": f"{type(e).__name__}: {e}"}


def _parse_tool_turn(resp: types.GenerateContentResponse) -> types.GenerateContentResponse:
    if not resp.candidates or resp.candidates[0].content is None:
        raise ValueError("empty response from model")
    return resp


# ---------------------------------------------------------------- fake mode


def _fake_mode() -> bool:
    return get_settings().LLM_MODE == "fake"


def _fake(node: str, variant: str | None, produce: Callable[[], T]) -> T:
    """LLM_MODE=fake: deterministic output, a short delay like a real call, and an
    llm_calls row with model='fake' (never mixed into experiment data)."""
    start = time.perf_counter()
    _sleep(get_settings().FAKE_DELAY_S)
    try:
        result = produce()
    except Exception as e:  # noqa: BLE001
        _log_call(node, variant, fake_llm.FAKE_MODEL, start, _Usage(), ok=False, error=repr(e))
        raise LLMError(f"fake LLM call '{node}' failed: {e!r}") from e
    _log_call(node, variant, fake_llm.FAKE_MODEL, start, _Usage(), ok=True, error=None)
    return result


# ---------------------------------------------------------------- internals


def _contents(prompt: str, images: list[ImageInput] | None) -> list[Any]:
    parts: list[Any] = [
        types.Part.from_bytes(data=img.data, mime_type=img.mime_type) for img in images or []
    ]
    parts.append(prompt)
    return parts


@dataclass
class _Usage:
    input_tokens: int = 0
    output_tokens: int = 0


def _call(
    contents: list[Any],
    *,
    node: str,
    variant: str | None,
    config: types.GenerateContentConfig | None,
    parse: Callable[[types.GenerateContentResponse], T],
) -> T:
    s = get_settings()
    # Daily cap on live calls: raises DailyLimitError (-> HTTP 503) before touching Gemini.
    limits.daily_budget.check()
    limits.daily_budget.record()  # this call will write one llm_calls row
    start = time.perf_counter()
    usage = _Usage()  # summed over every attempt (failed attempts still cost tokens)

    # 1) main model, up to MAX_ATTEMPTS
    model = s.GEMINI_MODEL
    result, error = _attempts(model, contents, config, parse, usage, MAX_ATTEMPTS, node)
    note = None

    # 2) fallback model, once, only for "overloaded/slow" failures
    fallback = s.GEMINI_FALLBACK_MODEL
    if (
        error is not None
        and s.ALLOW_FALLBACK
        and fallback
        and fallback != model
        and _should_fallback(error)
    ):
        logger.warning("LLM %s: %s failed (%r); trying fallback %s", node, model, error, fallback)
        note = f"fallback from {model}: {error!r}"
        model = fallback
        result, error = _attempts(model, contents, config, parse, usage, 1, node)

    if error is None:
        # On success via fallback, `error` records why the main model was skipped.
        _log_call(node, variant, model, start, usage, ok=True, error=note)
        return result  # type: ignore[return-value]

    full_error = f"{note}; then {error!r}" if note else repr(error)
    _log_call(node, variant, model, start, usage, ok=False, error=full_error)
    raise LLMError(f"LLM call '{node}' failed: {full_error}", kind=error_kind(error)) from error


def _attempts(
    model: str,
    contents: list[Any],
    config: types.GenerateContentConfig | None,
    parse: Callable[[types.GenerateContentResponse], T],
    usage: _Usage,
    max_attempts: int,
    node: str,
) -> tuple[T | None, Exception | None]:
    """Try `model` up to `max_attempts` times. Returns (result, None) or (None, last_error)."""
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = get_client().models.generate_content(
                model=model, contents=contents, config=config
            )
            meta = resp.usage_metadata
            if meta is not None:
                usage.input_tokens += meta.prompt_token_count or 0
                # Thinking tokens are billed as output, so include them.
                usage.output_tokens += (meta.candidates_token_count or 0) + (
                    meta.thoughts_token_count or 0
                )
            return parse(resp), None
        except Exception as e:  # noqa: BLE001 - classified below
            last_error = e
            logger.warning("LLM %s [%s] attempt %d/%d failed: %r", node, model, attempt, max_attempts, e)
            if not _is_retryable(e) or attempt == max_attempts:
                break
            _sleep(BACKOFF_SECONDS * 2 ** (attempt - 1))
    return None, last_error


def _is_retryable(e: Exception) -> bool:
    if isinstance(e, RuntimeError) and "is not set" in str(e):
        return False  # missing config: retrying won't help
    if error_kind(e) == "credits":
        return False  # 402 / credits used up: retrying cannot succeed and keeps billing noise
    if isinstance(e, errors.ClientError):
        if e.code == 429 and "PerDay" in str(e):
            return False  # daily quota used up: retrying within seconds cannot succeed
        return e.code in RETRYABLE_CLIENT_CODES
    return True  # server errors, network errors/timeouts, empty/invalid JSON


def _should_fallback(e: Exception) -> bool:
    """Only an overloaded or slow model justifies switching models. Never for billing
    errors: the fallback model uses the same billing account."""
    if error_kind(e) == "credits":
        return False
    if isinstance(e, errors.ServerError):
        return e.code in FALLBACK_SERVER_CODES
    return _is_timeout(e)


def _is_timeout(e: Exception) -> bool:
    """The SDK may send requests with `httpx` or its fork `httpx2`; their timeout classes
    are unrelated, so match on the class hierarchy name instead of one import."""
    if isinstance(e, (httpx.TimeoutException, TimeoutError)):
        return True
    return any(cls.__name__ == "TimeoutException" for cls in type(e).__mro__)


def _parse_text(resp: types.GenerateContentResponse) -> str:
    text = resp.text
    if not text:
        raise ValueError("empty response from model")
    return text


def _strip_code_fence(text: str) -> str:
    """Defensive: remove ```json ... ``` if the model wraps its output anyway."""
    m = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, flags=re.DOTALL)
    return m.group(1) if m else text


def _log_call(
    node: str,
    variant: str | None,
    model: str,
    start: float,
    usage: _Usage,
    *,
    ok: bool,
    error: str | None,
) -> None:
    """Write one llm_calls row. Never raises."""
    row = {
        "node": node,
        "variant": variant,
        "model": model,
        "latency_ms": int((time.perf_counter() - start) * 1000),
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "ok": ok,
        "error": error[:1000] if error else None,
    }
    try:
        db.log_llm_call(row)
    except Exception as e:  # noqa: BLE001 - logging must never break the main call
        logger.warning("Could not log llm_call row: %r", e)
