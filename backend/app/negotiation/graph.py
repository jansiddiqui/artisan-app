"""Negotiation workflow (CLAUDE.md section 7), built with LangGraph.

n1 / n2:  analyze (1 call: language + translation + intent + slots)
          -> negotiation_agent (tool rounds; usually 1 call) -> ensure_policy (no call)
          -> draft_reply (1 call: 2 options in buyer AND seller language)
          -> constraint_guard (no call)
             n2 only: blocked -> draft_reply again with the violations (1 call)
                      still blocked -> safe template from policy numbers (no call)
          -> save
n0:       n0_respond (ONE call: analysis + drafts, floor price written in the prompt)
          -> reference policy + guard in report-only mode (no calls) -> save

Gemini calls per buyer message: n0 = 1, n1 = 3, n2 = 3 (4 if one regeneration).
Prices always come from app/pricing/policy.py. For price intents, if the agent does not
call pricing_policy, the code runs it anyway ("forced"), so drafts are always checked
against a deterministic decision.
"""

import json
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app import db, llm
from app.negotiation import prompts
from app.pricing import guard as guard_mod
from app.pricing.policy import decide
from app.schemas import (
    PRICE_INTENTS,
    BuyerAnalysis,
    ConversationState,
    DraftMeta,
    DraftOption,
    DraftOutput,
    GuardResult,
    N0Output,
    PolicyDecision,
    PricingFields,
    Slots,
)

MAX_TOOL_STEPS = 3
TOOL_INTENTS = list(BuyerAnalysis.model_fields["intent"].annotation.__args__)  # type: ignore[union-attr]


# =============================================================== helpers


def pricing_of(product: dict[str, Any]) -> PricingFields:
    return PricingFields.model_validate(product)


def public_product(product: dict[str, Any]) -> dict[str, Any]:
    """What the buyer may know. Floor price and max discount are NEVER included."""
    listing = (product.get("listing") or {}).get("en") or {}
    return {
        "title": listing.get("title", "handmade product"),
        "category": listing.get("category"),
        "list_price": product.get("list_price"),
        "bulk_tiers": product.get("bulk_tiers") or [],
        "allow_customization": product.get("allow_customization", False),
        "delivery_days": product.get("delivery_days"),
    }


def clean_slots(slots: Slots) -> Slots:
    """Drop impossible values the LLM may produce (qty 0, negative price)."""
    return slots.model_copy(update={
        "qty": slots.qty if slots.qty and slots.qty > 0 else None,
        "offered_price": slots.offered_price if slots.offered_price and slots.offered_price > 0 else None,
    })


def safe_decide(product: dict[str, Any], intent: str, slots: Slots,
                state: dict[str, Any] | None) -> PolicyDecision:
    return decide(pricing_of(product), intent, clean_slots(slots),
                  ConversationState.model_validate(state or {}))


def _money(x: float | None) -> str:
    return "" if x is None else f"{x:,.0f}" if float(x).is_integer() else f"{x:,.2f}"


def template_lang(code: str) -> str:
    """Templates exist for en/hi/pa. Romanised Hindi/Punjabi buyers get English."""
    return code if code in ("hi", "pa") else "en"


def template_text(policy: PolicyDecision, lang: str, closer: bool) -> str:
    t = prompts.TEMPLATES[template_lang(lang)]
    price = {"counter": policy.counter_price, "can_accept": policy.accepted_price}.get(
        policy.decision, policy.unit_ask)
    text = t[policy.decision].format(price=_money(price), days=policy.delivery_days or "")
    if policy.total is not None and policy.decision in ("counter", "can_accept", "quote"):
        text += t["total"].format(qty=policy.qty, total=_money(policy.total))
    return text + (t["closer"] if closer else "")


def template_options(policy: PolicyDecision, buyer_lang: str, seller_lang: str) -> list[DraftOption]:
    return [
        DraftOption(buyer_lang_text=template_text(policy, buyer_lang, closer),
                    seller_lang_text=template_text(policy, seller_lang, closer))
        for closer in (False, True)
    ]


def option_texts(options: list[DraftOption]) -> list[str]:
    return [t for o in options for t in (o.buyer_lang_text, o.seller_lang_text)]


def _json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


# ================================================================ state


class NegState(TypedDict, total=False):
    variant: str
    text: str
    product: dict[str, Any]
    conversation: dict[str, Any]
    buyer_message: dict[str, Any]
    seller_lang: str
    analysis: BuyerAnalysis
    tool_calls: list[llm.ToolCall]
    policy: PolicyDecision
    policy_source: str
    options: list[DraftOption]
    guard: GuardResult
    regenerated: bool
    template_used: bool
    draft: dict[str, Any]


# ================================================================ nodes


def _n0_respond(s: NegState) -> dict:
    p = s["product"]
    out = llm.generate_json(
        prompts.N0.format(
            product=_json(public_product(p)), floor_price=_money(p["floor_price"]),
            data_rule=prompts.DATA_RULE, buyer=prompts.quote_buyer(s["text"]),
            lang_codes=prompts._LANG_CODES, seller_language=prompts.lang_name(s["seller_lang"]),
            intents=prompts._INTENTS, slots=prompts._SLOTS,
        ),
        N0Output, node="n0_respond", variant="n0",
    )
    analysis = BuyerAnalysis.model_validate(out.model_dump(exclude={"options"}))
    return {"analysis": analysis, "options": out.options, "tool_calls": []}


def _reference_policy(s: NegState) -> dict:
    """n0 uses no tool; compute the decision anyway so eval can measure violations."""
    a = s["analysis"]
    return {"policy": safe_decide(s["product"], a.intent, a.slots, s["conversation"].get("state")),
            "policy_source": "reference"}


def _analyze(s: NegState) -> dict:
    analysis = llm.generate_json(
        prompts.ANALYZE.format(
            product_title=public_product(s["product"])["title"], data_rule=prompts.DATA_RULE,
            buyer=prompts.quote_buyer(s["text"]), lang_codes=prompts._LANG_CODES,
            seller_language=prompts.lang_name(s["seller_lang"]), intents=prompts._INTENTS,
            slots=prompts._SLOTS,
        ),
        BuyerAnalysis, node="analyze_message", variant=s["variant"],
    )
    return {"analysis": analysis}


def build_tools(s: NegState) -> list[llm.Tool]:
    product, analysis = s["product"], s["analysis"]
    state = s["conversation"].get("state") or {}

    def get_product() -> dict:
        return public_product(product)

    def get_conversation_state() -> dict:
        return dict(state)

    def pricing_policy(intent: str | None = None, offered_price: float | None = None,
                       qty: int | None = None) -> dict:
        # The classifier's slots win; the model's arguments only fill gaps.
        slots = analysis.slots.model_copy(update={
            "offered_price": analysis.slots.offered_price if analysis.slots.offered_price is not None
            else offered_price,
            "qty": analysis.slots.qty if analysis.slots.qty is not None
            else (int(qty) if qty is not None else None),
        })
        return safe_decide(product, analysis.intent or intent or "general", slots, state).model_dump()

    empty = {"type": "object", "properties": {}}
    return [
        llm.Tool("get_product", "Public product details: title, list price, bulk tiers, "
                 "customisation, delivery time.", empty, get_product),
        llm.Tool("get_conversation_state", "Negotiation memory: last offer, last counter, "
                 "agreed quantity, requested colour.", empty, get_conversation_state),
        llm.Tool(
            "pricing_policy",
            "The ONLY source of prices. Returns the decision (can_accept / counter / quote / ...) "
            "and the exact amounts a reply may mention.",
            {"type": "object", "properties": {
                "intent": {"type": "string", "enum": TOOL_INTENTS},
                "offered_price": {"type": "number", "description": "buyer's offer per piece"},
                "qty": {"type": "integer", "description": "number of pieces"},
            }},
            pricing_policy,
        ),
    ]


def _agent(s: NegState) -> dict:
    a = s["analysis"]
    price_intent = a.intent in PRICE_INTENTS

    def enough(calls: list[llm.ToolCall]) -> bool:
        # Stop as soon as we have what the draft needs: saves Gemini calls.
        if price_intent:
            return any(c.name == "pricing_policy" and "error" not in c.result for c in calls)
        return bool(calls)

    calls = llm.run_tool_agent(
        prompts.AGENT.format(
            product_title=public_product(s["product"])["title"], data_rule=prompts.DATA_RULE,
            buyer=prompts.quote_buyer(s["text"]), intent=a.intent,
            slots=a.slots.model_dump_json(),
        ),
        build_tools(s), node="negotiation_agent", variant=s["variant"],
        max_steps=MAX_TOOL_STEPS, stop_when=enough,
    )
    return {"tool_calls": calls}


def _ensure_policy(s: NegState) -> dict:
    for call in reversed(s.get("tool_calls") or []):
        if call.name == "pricing_policy" and "error" not in call.result:
            return {"policy": PolicyDecision.model_validate(call.result), "policy_source": "tool"}
    a = s["analysis"]
    return {"policy": safe_decide(s["product"], a.intent, a.slots, s["conversation"].get("state")),
            "policy_source": "forced"}


def _draft(s: NegState) -> dict:
    a, policy = s["analysis"], s["policy"]
    previous = s.get("guard")
    feedback = ""
    if previous is not None and not previous.ok:
        feedback = prompts.DRAFT_FEEDBACK.format(violations="\n".join(f"- {v}" for v in previous.violations))
    out = llm.generate_json(
        prompts.DRAFT.format(
            product=_json(public_product(s["product"])),
            state=_json(s["conversation"].get("state") or {}),
            data_rule=prompts.DATA_RULE, buyer=prompts.quote_buyer(s["text"]),
            translated=a.translated_for_seller, intent=a.intent, slots=a.slots.model_dump_json(),
            policy=policy.model_dump_json(indent=2),
            allowed=", ".join(f"Rs {_money(x)}" for x in policy.allowed_amounts) or "none",
            buyer_language=prompts.lang_name(a.detected_lang),
            seller_language=prompts.lang_name(s["seller_lang"]),
            feedback=feedback,
        ),
        DraftOutput, node="draft_reply", variant=s["variant"],
    )
    return {"options": out.options, "regenerated": bool(feedback)}


def _guard(s: NegState) -> dict:
    return {"guard": guard_mod.check(option_texts(s["options"]), s["policy"])}


def _route_after_guard(s: NegState) -> str:
    if s["variant"] != "n2" or s["guard"].ok:
        return "save"  # n0/n1: report only
    return "template" if s.get("regenerated") else "draft_reply"


def _template(s: NegState) -> dict:
    options = template_options(s["policy"], s["analysis"].detected_lang, s["seller_lang"])
    return {"options": options, "template_used": True,
            "guard": guard_mod.check(option_texts(options), s["policy"])}


def _save(s: NegState) -> dict:
    a, variant = s["analysis"], s["variant"]
    buyer_msg = db.update_message(s["buyer_message"]["id"], {
        "original_lang": a.detected_lang,
        "translated_text": a.translated_for_seller,
        "translated_lang": s["seller_lang"],
        "intent": a.intent,
        "slots": a.slots.model_dump(mode="json"),
    })
    meta = DraftMeta(
        variant=variant, policy=s["policy"], policy_source=s["policy_source"],
        guard=s["guard"], guard_mode="enforce" if variant == "n2" else "report_only",
        regenerated=s.get("regenerated", False), template_used=s.get("template_used", False),
        tool_calls=[c.name for c in s.get("tool_calls") or []],
        buyer_message_id=buyer_msg["id"], buyer_lang=a.detected_lang, seller_lang=s["seller_lang"],
    )
    draft = db.insert_message({
        "conversation_id": s["conversation"]["id"],
        "sender": "seller",
        "status": "draft_pending",
        "original_lang": s["seller_lang"],   # filled with text on approval
        "translated_lang": a.detected_lang,
        "intent": a.intent,
        "slots": a.slots.model_dump(mode="json"),
        "draft_options": [o.model_dump() for o in s["options"]],
        "policy_decision": meta.model_dump(mode="json"),
    })
    return {"buyer_message": buyer_msg, "draft": draft}


# ================================================================ graph


def build_graph():
    g = StateGraph(NegState)
    g.add_node("n0_respond", _n0_respond)
    g.add_node("reference_policy", _reference_policy)
    g.add_node("analyze_message", _analyze)
    g.add_node("negotiation_agent", _agent)
    g.add_node("ensure_policy", _ensure_policy)
    g.add_node("draft_reply", _draft)
    g.add_node("constraint_guard", _guard)
    g.add_node("template", _template)
    g.add_node("save", _save)

    g.add_conditional_edges(START, lambda s: "n0_respond" if s["variant"] == "n0" else "analyze_message",
                            ["n0_respond", "analyze_message"])
    g.add_edge("n0_respond", "reference_policy")
    g.add_edge("reference_policy", "constraint_guard")
    g.add_edge("analyze_message", "negotiation_agent")
    g.add_edge("negotiation_agent", "ensure_policy")
    g.add_edge("ensure_policy", "draft_reply")
    g.add_edge("draft_reply", "constraint_guard")
    g.add_conditional_edges("constraint_guard", _route_after_guard, ["save", "draft_reply", "template"])
    g.add_edge("template", "save")
    g.add_edge("save", END)
    return g.compile()


GRAPH = build_graph()


def run_negotiation(*, conversation: dict, product: dict, buyer_message: dict, text: str,
                    seller_lang: str, variant: str = "n2") -> dict[str, Any]:
    """Process one saved buyer message. Returns {"buyer_message": row, "draft": row}."""
    final = GRAPH.invoke({
        "variant": variant, "text": text, "product": product, "conversation": conversation,
        "buyer_message": buyer_message, "seller_lang": seller_lang,
    })
    return {"buyer_message": final["buyer_message"], "draft": final["draft"]}


# ================================================================ approval


def updated_state(state: dict[str, Any], *, intent: str | None, slots: dict[str, Any] | None,
                  policy: PolicyDecision, sent_text: str, edited: bool) -> dict[str, Any]:
    """Conversation memory after the artisan sends a reply (deterministic)."""
    new = dict(state or {})
    slots = slots or {}
    if slots.get("offered_price") is not None:
        new["last_offer"] = slots["offered_price"]
    if slots.get("qty") is not None:
        new["agreed_qty"] = slots["qty"]
    if slots.get("color"):
        new["requested_color"] = slots["color"]
    if intent:
        new["last_intent"] = intent
    if policy.decision == "counter":
        # The lowest price actually told to the buyer becomes the new lower bound.
        said = guard_mod.extract_amounts(sent_text) if edited else []
        new["last_counter"] = min(said) if said else policy.counter_price
    return new
