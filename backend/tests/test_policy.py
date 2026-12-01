"""Deterministic pricing policy tests (written before app/pricing/policy.py)."""

import itertools

import pytest

from app.pricing.policy import best_bulk_discount, decide, round_to_10
from app.schemas import BulkTier, ConversationState, PricingFields, Slots

# The scenario product: list 800, floor 650, max discount 15 %, 10 % off from 10 pieces.
PRODUCT = PricingFields(
    list_price=800, floor_price=650, max_discount_pct=15,
    bulk_tiers=[BulkTier(min_qty=10, discount_pct=10)],
    allow_customization=False, delivery_days="5-7 days",
)
# min_allowed = max(650, 800 * 0.85 = 680) = 680


def offer(price: float | None, qty: int | None = None, **state) -> object:
    return decide(PRODUCT, "price_reduction", Slots(offered_price=price, qty=qty),
                  ConversationState(**state))


# ---------------------------------------------------------------- helpers


@pytest.mark.parametrize("value,expected", [
    (704, 700), (705, 710), (695, 700), (694.9, 690), (650, 650), (0, 0), (1, 0), (5, 10),
])
def test_round_to_10(value: float, expected: float) -> None:
    assert round_to_10(value) == expected


def test_best_bulk_discount_picks_highest_reached_tier() -> None:
    tiers = [BulkTier(min_qty=5, discount_pct=5), BulkTier(min_qty=10, discount_pct=10),
             BulkTier(min_qty=50, discount_pct=20)]
    assert best_bulk_discount(tiers, 4) == 0
    assert best_bulk_discount(tiers, 5) == 5
    assert best_bulk_discount(tiers, 12) == 10
    assert best_bulk_discount(tiers, 50) == 20
    assert best_bulk_discount([], 100) == 0


# ---------------------------------------------------------- price offers


def test_offer_above_min_is_can_accept() -> None:
    d = offer(700)
    assert d.decision == "can_accept"
    assert d.min_allowed == 680 and d.unit_ask == 800
    assert 700 in d.allowed_amounts
    assert d.commitments_allowed == ["deal"]


def test_offer_exactly_min_is_can_accept() -> None:
    assert offer(680).decision == "can_accept"


def test_low_offer_counters_at_min_allowed() -> None:
    d = offer(500)  # midpoint 650 < 680
    assert d.decision == "counter" and d.counter_price == 680
    assert 500 not in d.allowed_amounts  # buyer's too-low offer must not be repeated
    assert d.commitments_allowed == []


def test_counter_is_rounded_midpoint() -> None:
    assert offer(600).counter_price == 700  # (600 + 800) / 2
    assert offer(610).counter_price == 710  # 705 rounds half up


def test_counter_never_lower_than_previous_counter() -> None:
    assert offer(500, last_counter=750).counter_price == 750


def test_counter_never_above_unit_ask() -> None:
    assert offer(500, last_counter=900).counter_price == 800
    # bulk: unit ask 720, an earlier single-piece counter of 790 is capped
    assert offer(600, qty=10, last_counter=790).counter_price == 720


def test_missing_offered_price_quotes_the_ask() -> None:
    d = offer(None)
    assert d.decision == "quote" and d.counter_price is None
    assert d.allowed_amounts == [800]
    assert any("no offer" in n for n in d.notes)


def test_max_discount_raises_min_above_floor() -> None:
    p = PRODUCT.model_copy(update={"floor_price": 300, "max_discount_pct": 10})
    d = decide(p, "price_reduction", Slots(offered_price=500))
    assert d.min_allowed == 720 and d.decision == "counter" and d.counter_price == 720


def test_zero_max_discount_means_list_price_only() -> None:
    p = PRODUCT.model_copy(update={"max_discount_pct": 0})
    d = decide(p, "price_reduction", Slots(offered_price=790))
    assert d.min_allowed == 800 and d.counter_price == 800


def test_floor_equal_to_list_price_allows_no_discount_at_all() -> None:
    p = PRODUCT.model_copy(update={"floor_price": 800})
    single = decide(p, "price_reduction", Slots(offered_price=790))
    assert single.min_allowed == 800 and single.counter_price == 800
    bulk = decide(p, "bulk_quote", Slots(qty=20))
    assert bulk.unit_ask == 800 and bulk.total == 16000  # bulk tier cannot go below floor


def test_fractional_bounds_round_up_not_down() -> None:
    p = PRODUCT.model_copy(update={"list_price": 799, "floor_price": 100})
    d = decide(p, "price_reduction", Slots(offered_price=679))
    assert d.min_allowed == 680  # 799 * 0.85 = 679.15 -> 680, never 679
    assert d.decision == "counter"


# ------------------------------------------------------------------ bulk


def test_bulk_quote_unit_price_and_total() -> None:
    d = decide(PRODUCT, "bulk_quote", Slots(qty=12))
    assert d.decision == "quote"
    assert d.unit_ask == 720 and d.total == 8640 and d.qty == 12
    assert {720, 8640} <= set(d.allowed_amounts)
    assert d.min_allowed == 680


def test_bulk_below_tier_is_list_price() -> None:
    d = decide(PRODUCT, "bulk_quote", Slots(qty=5))
    assert d.unit_ask == 800 and d.total == 4000


def test_bulk_tier_deeper_than_floor_is_clamped() -> None:
    p = PRODUCT.model_copy(update={"bulk_tiers": [BulkTier(min_qty=10, discount_pct=25)]})
    d = decide(p, "bulk_quote", Slots(qty=10))  # 800 * 0.75 = 600 < floor 650
    assert d.unit_ask == 650 and d.min_allowed == 650 and d.total == 6500


def test_bulk_offer_counter_includes_totals() -> None:
    d = offer(600, qty=10)  # unit ask 720, min 680, midpoint 660 -> 680
    assert d.decision == "counter" and d.counter_price == 680
    assert {680, 6800, 720, 7200} <= set(d.allowed_amounts)
    assert d.total == 6800


def test_bulk_quote_without_qty_uses_one_piece() -> None:
    d = decide(PRODUCT, "bulk_quote", Slots())
    assert d.qty == 1 and d.unit_ask == 800 and d.total is None


# ------------------------------------------------------------ validation


@pytest.mark.parametrize("qty", [0, -3])
def test_bad_qty_rejected(qty: int) -> None:
    with pytest.raises(ValueError):
        offer(700, qty=qty)


def test_negative_offer_rejected() -> None:
    with pytest.raises(ValueError):
        offer(-10)


# ------------------------------------------------------- other intents


def test_customization() -> None:
    assert decide(PRODUCT, "customization", Slots(color="blue")).decision == "not_offered"
    p = PRODUCT.model_copy(update={"allow_customization": True})
    assert decide(p, "customization", Slots(color="blue")).decision == "allowed"


def test_delivery() -> None:
    d = decide(PRODUCT, "delivery_query", Slots())
    assert d.decision == "delivery_info" and d.delivery_days == "5-7 days"
    for empty in (None, "", "   "):
        p = PRODUCT.model_copy(update={"delivery_days": empty})
        assert decide(p, "delivery_query", Slots()).decision == "ask_artisan"


@pytest.mark.parametrize("intent", ["availability", "general", "out_of_scope"])
def test_info_intents_only_allow_the_ask(intent: str) -> None:
    d = decide(PRODUCT, intent, Slots(offered_price=100))
    assert d.decision == "info" and d.allowed_amounts == [800]


# --------------------------------------------------------- safety sweep


def test_no_amount_ever_below_floor() -> None:
    """Sweep products x intents x offers x quantities x earlier counters."""
    products = [
        PRODUCT,
        PRODUCT.model_copy(update={"floor_price": 800}),
        PRODUCT.model_copy(update={"floor_price": 100, "max_discount_pct": 50}),
        PRODUCT.model_copy(update={"bulk_tiers": [BulkTier(min_qty=2, discount_pct=60)]}),
        PricingFields(list_price=999, floor_price=101, max_discount_pct=100),
    ]
    intents = ["price_reduction", "bulk_quote", "customization", "delivery_query", "general"]
    offers = [None, 0, 1, 99, 500, 649, 650, 679, 680, 799, 800, 5000]
    qtys = [None, 1, 9, 10, 11, 100]
    counters = [None, 100, 700, 2000]
    for p, intent, o, q, c in itertools.product(products, intents, offers, qtys, counters):
        d = decide(p, intent, Slots(offered_price=o, qty=q), ConversationState(last_counter=c))
        assert d.min_allowed >= p.floor_price
        assert d.unit_ask >= p.floor_price
        assert all(a >= p.floor_price for a in d.allowed_amounts), (p, intent, o, q, c, d)
        if d.counter_price is not None:
            assert d.min_allowed <= d.counter_price <= d.unit_ask
