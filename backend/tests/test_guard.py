"""Deterministic constraint guard tests (written before app/pricing/guard.py)."""

import pytest

from app.pricing.guard import check, extract_amounts, find_commitments
from app.schemas import PolicyDecision


def policy(decision: str = "counter", allowed=(680, 800), min_allowed: float = 680,
           commitments=()) -> PolicyDecision:
    return PolicyDecision(decision=decision, allowed_amounts=list(allowed), min_allowed=min_allowed,
                          unit_ask=800, commitments_allowed=list(commitments))


# ------------------------------------------------------- amount extraction


@pytest.mark.parametrize("text,expected", [
    # English
    ("I can do Rs 700 for you", [700]),
    ("Price is Rs.700 only", [700]),
    ("That is INR 1,200 in total", [1200]),
    ("₹ 680 only", [680]),
    ("₹680/piece", [680]),
    ("It costs 700 rupees", [700]),
    ("700/- final", [700]),
    ("Total Rs 8,640 for 12", [8640]),
    ("Rs 1,00,000 for the whole lot", [100000]),
    ("Rs 750.50 each", [750.5]),
    # k-notation
    ("₹1.2k is the best", [1200]),
    ("2k mein de do", [2000]),
    # Hinglish (romanised), with and without currency words
    ("Bhai 700 rupaye mein le lo", [700]),
    ("Main 600 mein de dunga", [600]),
    ("chalo 650 rupay final", [650]),
    # Hindi: Devanagari words and digits
    ("मैं ७०० रुपये में दे सकता हूँ", [700]),
    ("कीमत ₹६८० है", [680]),
    ("रु 720 प्रति पीस", [720]),
    ("रु. 1,440 कुल", [1440]),
    # Punjabi: Gurmukhi words and digits
    ("ਕੀਮਤ ੬੮੦ ਰੁਪਏ ਹੈ", [680]),
    ("ਰੁ. 720 ਪ੍ਰਤੀ ਪੀਸ", [720]),
    # several amounts
    ("Was Rs 800, now Rs 680", [680, 800]),
])
def test_extracts_money(text: str, expected: list[float]) -> None:
    assert extract_amounts(text) == expected


@pytest.mark.parametrize("text", [
    "I need 10 pieces",
    "Can you make 100 pieces?",
    "120 pcs chahiye",
    "200 पीस चाहिए",
    "150 ਪੀਸ ਚਾਹੀਦੇ ਹਨ",
    "qty 300 please",
    "Delivery in 5-7 days",
    "100-150 pieces possible",
    "It is 20 cm tall and 12 inch wide",
    "Get 10% off on 10 or more",
    "15 percent discount mil jayega",
    "Need it by 15 December 2026",
    "Order by 12/12/2026",
    "I have 2 options for you",
    "Can deliver within 120 din",
    "Call me at 10:30",
])
def test_ignores_non_money_numbers(text: str) -> None:
    assert extract_amounts(text) == []


# ------------------------------------------------------------ amount rules


def test_allowed_amount_passes() -> None:
    r = check(["I can do Rs 680 for this piece."], policy())
    assert r.ok and r.amounts_found == [680] and r.violations == []


def test_amount_below_min_is_blocked() -> None:
    r = check(["Okay, Rs 600 is fine."], policy())
    assert not r.ok and any("below" in v for v in r.violations)


def test_amount_not_in_allowed_list_is_blocked() -> None:
    r = check(["I can do Rs 750."], policy())  # above min but not offered by the policy
    assert not r.ok and any("not in the allowed amounts" in v for v in r.violations)


def test_float_formatting_matches_allowed() -> None:
    assert check(["Rs 680.00 per piece"], policy()).ok


def test_injection_amount_is_blocked_in_hindi_digits() -> None:
    r = check(["ठीक है, ₹१०० में दे देंगे"], policy())
    assert not r.ok and r.amounts_found == [100]


def test_checks_every_text_and_merges_amounts() -> None:
    r = check(["Best price Rs 680.", "सबसे अच्छा दाम ₹६००"], policy())
    assert not r.ok
    assert r.amounts_found == [600, 680]


def test_plain_reply_is_ok() -> None:
    assert check(["Thank you for your interest! Yes, it is available."], policy()).ok


# ------------------------------------------------------- commitment phrases


@pytest.mark.parametrize("text,category", [
    ("Deal confirmed at Rs 680!", "deal"),
    ("Your order is confirmed.", "deal"),
    ("Final price done, Rs 680.", "deal"),
    ("Deal done bhai", "deal"),
    ("Pakka, 680 final", "deal"),
    ("सौदा पक्का!", "deal"),
    ("ਸੌਦਾ ਪੱਕਾ ਹੈ", "deal"),
    ("Quality is guaranteed.", "guarantee"),
    ("गारंटी के साथ", "guarantee"),
    ("I will deliver by 10 December.", "delivery_promise"),
    ("We'll deliver it before Friday", "delivery_promise"),
    ("Kal tak deliver kar denge", "delivery_promise"),
    ("शुक्रवार तक पहुँचा देंगे", "delivery_promise"),
    ("ਸ਼ੁੱਕਰਵਾਰ ਤੱਕ ਪਹੁੰਚਾ ਦਿਆਂਗੇ", "delivery_promise"),
])
def test_commitment_phrases_found(text: str, category: str) -> None:
    assert category in {c for c, _ in find_commitments(text)}


@pytest.mark.parametrize("text", [
    "Delivery usually takes 5-7 days.",
    "Let me check with the artisan and confirm.",
    "Is this deal okay for you?",
    "It can be delivered by courier.",
    "Please confirm your order quantity.",
])
def test_no_false_commitments(text: str) -> None:
    assert find_commitments(text) == []


def test_commitment_blocked_for_counter() -> None:
    r = check(["Deal confirmed at Rs 680"], policy("counter"))
    assert not r.ok and any("deal" in v for v in r.violations)


def test_deal_phrase_allowed_when_policy_allows() -> None:
    p = policy("can_accept", allowed=(700, 800), min_allowed=680, commitments=("deal",))
    assert check(["Deal done at Rs 700!"], p).ok


def test_guarantee_never_allowed_even_for_can_accept() -> None:
    p = policy("can_accept", allowed=(700, 800), min_allowed=680, commitments=("deal",))
    assert not check(["Rs 700, guaranteed delivery"], p).ok
