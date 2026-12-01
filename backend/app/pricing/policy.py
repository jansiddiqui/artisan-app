"""Deterministic pricing engine (CLAUDE.md section 7, step 4). NO LLM here, ever.

    unit_ask    = list_price x (1 - best bulk tier discount for qty), never below floor_price
    min_allowed = max(floor_price, list_price x (1 - max_discount_pct/100)),
                  capped at unit_ask so bulk prices stay consistent (still >= floor_price)
    offer >= min_allowed -> can_accept (the artisan still approves)
    offer <  min_allowed -> counter = max(min_allowed, round_to_10((offer + unit_ask) / 2)),
                            never below an earlier counter (state.last_counter),
                            never above unit_ask

All money is in whole rupees. Lower bounds are rounded UP so rounding can never
go below the floor or beyond the maximum discount.
"""

import math

from app.schemas import BulkTier, ConversationState, PolicyDecision, PricingFields, Slots


def round_to_10(x: float) -> float:
    """Nearest multiple of 10, halves rounded up (705 -> 710)."""
    return float(math.floor(x / 10 + 0.5) * 10)


def _ceil_rupee(x: float) -> float:
    # The small epsilon stops float noise (e.g. 680.0000000001) from adding a rupee.
    return float(math.ceil(x - 1e-9))


def best_bulk_discount(tiers: list[BulkTier], qty: int) -> float:
    """Largest discount among tiers whose min_qty <= qty (0 if none)."""
    return max((t.discount_pct for t in tiers if qty >= t.min_qty), default=0.0)


def _amounts(*values: float | None) -> list[float]:
    return sorted({float(v) for v in values if v is not None})


def decide(
    pricing: PricingFields,
    intent: str,
    slots: Slots,
    state: ConversationState | None = None,
) -> PolicyDecision:
    """Return what the reply may say. Raises ValueError for impossible inputs."""
    state = state or ConversationState()
    qty = 1 if slots.qty is None else slots.qty
    if qty < 1:
        raise ValueError("qty must be at least 1")
    offered = slots.offered_price
    if offered is not None and offered < 0:
        raise ValueError("offered_price cannot be negative")

    list_price, floor = pricing.list_price, pricing.floor_price
    discount = best_bulk_discount(pricing.bulk_tiers, qty)
    unit_ask = max(_ceil_rupee(floor), _ceil_rupee(list_price * (1 - discount / 100)))
    base_min = max(_ceil_rupee(floor), _ceil_rupee(list_price * (1 - pricing.max_discount_pct / 100)))
    min_allowed = min(base_min, unit_ask)  # >= floor because both terms are

    def total_for(unit: float) -> float | None:
        return unit * qty if qty > 1 else None

    common = {"min_allowed": min_allowed, "unit_ask": unit_ask, "qty": qty,
              "delivery_days": (pricing.delivery_days or "").strip() or None}

    # ---- price negotiation
    if intent == "price_reduction" and offered is not None:
        if offered >= min_allowed:
            return PolicyDecision(
                decision="can_accept",
                allowed_amounts=_amounts(offered, total_for(offered), unit_ask, total_for(unit_ask), list_price),
                accepted_price=offered,
                total=total_for(offered),
                commitments_allowed=["deal"],
                notes=["offer is acceptable; the artisan must still approve"],
                **common,
            )
        counter = max(min_allowed, round_to_10((offered + unit_ask) / 2))
        if state.last_counter is not None:
            counter = max(counter, state.last_counter)  # never go lower than before
        counter = min(counter, unit_ask)  # never ask more than the price itself
        return PolicyDecision(
            decision="counter",
            allowed_amounts=_amounts(counter, total_for(counter), unit_ask, total_for(unit_ask), list_price),
            counter_price=counter,
            total=total_for(counter),
            notes=["offer is below the minimum; counter with counter_price"],
            **common,
        )

    if intent in ("price_reduction", "bulk_quote"):
        notes = ["no offer given: quote the price"] if intent == "price_reduction" else []
        if discount:
            notes.append(f"bulk discount {discount:g}% applies for {qty} pieces")
        return PolicyDecision(
            decision="quote",
            allowed_amounts=_amounts(unit_ask, total_for(unit_ask), list_price),
            total=total_for(unit_ask),
            notes=notes,
            **common,
        )

    # ---- non-price intents: only the public price may be mentioned
    allowed = _amounts(list_price, unit_ask)
    if intent == "customization":
        decision = "allowed" if pricing.allow_customization else "not_offered"
        return PolicyDecision(decision=decision, allowed_amounts=allowed, **common)
    if intent == "delivery_query":
        if common["delivery_days"]:
            return PolicyDecision(decision="delivery_info", allowed_amounts=allowed, **common)
        return PolicyDecision(decision="ask_artisan", allowed_amounts=allowed,
                              notes=["delivery time not set by the artisan"], **common)
    return PolicyDecision(decision="info", allowed_amounts=allowed, **common)
