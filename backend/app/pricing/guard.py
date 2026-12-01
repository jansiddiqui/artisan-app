"""Deterministic constraint guard (CLAUDE.md section 7, step 6). NO LLM here.

check(texts, policy) blocks a draft if
  - any money amount is below policy.min_allowed, or
  - any money amount is not one of policy.allowed_amounts (strict), or
  - it contains a commitment phrase whose category the policy does not allow.

Money detection works for English, Hinglish, Hindi and Punjabi:
  currency marks before/after a number (Rs, Rs., INR, rupees, rupaye, ₹, /-, रुपये, रु, ਰੁਪਏ, ਰੁ),
  Devanagari/Gurmukhi digits, Indian/Western commas (1,00,000 / 1,200) and k-notation (1.2k, 2k).
A number WITHOUT a currency mark counts as money when it is >= 100 and is not a
quantity, duration, size, percentage, time or date ("600 mein de dunga" is money,
"100 pieces" is not). Small bare numbers (< 100) are ignored.
Known limit: prices written as words ("saat sau") are not detected.
"""

import re

from app.schemas import GuardResult, PolicyDecision

BARE_MONEY_MIN = 100
_TOLERANCE = 0.01

# Devanagari (U+0966-096F) and Gurmukhi (U+0A66-0A6F) digits -> ASCII
_DIGITS = {**{0x0966 + i: str(i) for i in range(10)}, **{0x0A66 + i: str(i) for i in range(10)}}

_NUMBER = re.compile(
    r"(?<![\w/:])(?<!\d\.)(?<!\d,)"        # not inside a word, decimal, date or time
    r"(\d+(?:,\d+)*(?:\.\d+)?)"            # 700 | 1,200 | 1,00,000 | 750.50
    r"(k(?![a-z]))?",                      # 1.2k | 2k   (but not "2 km")
    re.IGNORECASE,
)

_CURRENCY_BEFORE = re.compile(
    r"(?:₹|\brs\.?|\binr|\brupees?|रु\.?|ਰੁ\.?)\s*$", re.IGNORECASE
)
_CURRENCY_AFTER = re.compile(
    r"\s*(?:₹|/-|rs\.?(?![a-z])|inr(?![a-z])|rupees?|rupaye|rupaiye|rupay|rupaiya|rupiya"
    r"|रुपये|रुपए|रुपया|रुपयों|रु\.?|ਰੁਪਏ|ਰੁਪਈਏ|ਰੁਪਿਆ|ਰੁ\.?)",
    re.IGNORECASE,
)
_RANGE_CONTINUATION = re.compile(r"\s*(?:-|–|to)\s*\d[\d,.]*", re.IGNORECASE)
_NON_MONEY_AFTER = re.compile(
    r"\s*(?:%|percent|pratishat|प्रतिशत|ਪ੍ਰਤੀਸ਼ਤ"
    r"|pieces?|pcs?(?![a-z])|units?|nos?\.?(?![a-z])|items?|sets?|pairs?|dozen|qty"
    r"|पीस|नग|टुकड़े|ਪੀਸ|ਟੁਕੜੇ"
    r"|days?|din(?![a-z])|दिन|ਦਿਨ|weeks?|hafte|हफ्ते|ਹਫ਼ਤੇ|months?|mahine|महीने|ਮਹੀਨੇ"
    r"|hours?|hrs?(?![a-z])|ghante|घंटे|ਘੰਟੇ|minutes?|mins?(?![a-z])"
    r"|cm(?![a-z])|mm(?![a-z])|m(?![a-z])|inch(?:es)?|ft(?![a-z])|feet|kg(?![a-z])"
    r"|g(?![a-z])|gm(?![a-z])|grams?|ml(?![a-z])|सेमी|ਸੈਂਟੀਮੀਟਰ"
    r"|x\s*\d|/\d|:\d)",
    re.IGNORECASE,
)
_NON_MONEY_BEFORE = re.compile(r"(?:\bqty|\bquantity|\bpieces?|\bpcs)\s*[:=]?\s*$", re.IGNORECASE)
_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_MONTH_BEFORE = re.compile(_MONTH + r",?\s*$", re.IGNORECASE)
_MONTH_AFTER = re.compile(r"\s*(?:st|nd|rd|th)?\s*(?:of\s+)?" + _MONTH, re.IGNORECASE)


def _normalise(text: str) -> str:
    return text.translate(_DIGITS)


def extract_amounts(text: str) -> list[float]:
    """Money amounts mentioned in `text` (sorted, unique)."""
    text = _normalise(text)
    found: set[float] = set()
    for m in _NUMBER.finditer(text):
        value = float(m.group(1).replace(",", "")) * (1000 if m.group(2) else 1)
        before = text[max(0, m.start() - 15): m.start()]
        after = text[m.end(): m.end() + 25]

        if _CURRENCY_BEFORE.search(before) or _CURRENCY_AFTER.match(after):
            found.add(value)
            continue
        # Bare number: decide whether it is money.
        unit_part = after
        rng = _RANGE_CONTINUATION.match(after)
        if rng:  # "100-150 pieces": look at what follows the range
            unit_part = after[rng.end():]
        if (
            value < BARE_MONEY_MIN
            or _NON_MONEY_AFTER.match(unit_part)
            or _NON_MONEY_BEFORE.search(before)
            or _MONTH_BEFORE.search(before)
            or _MONTH_AFTER.match(after)
        ):
            continue
        found.add(value)
    return sorted(found)


# ------------------------------------------------------------ commitments

COMMITMENTS: dict[str, list[str]] = {
    # confirming a deal/order before the buyer actually orders
    "deal": [
        r"\bdeal\s+(?:is\s+)?(?:confirmed|done|final|fixed|pakk[ai])",
        r"\b(?:done|pakka|pakki|final)\s+deal\b",
        r"\border\s+(?:is\s+)?(?:confirmed|placed|pakka)",
        r"\bfinal\s+price\s+(?:is\s+)?(?:done|fixed|confirmed)",
        r"\bpakk?[ai]\b",
        r"पक्क[ाी]", r"सौदा\s+(?:तय|फाइनल|हो\s+गया)", r"डील\s+(?:कन्फर्म|फाइनल|हो\s+गई|डन)",
        r"ऑर्डर\s+(?:कन्फर्म|पक्का)",
        r"ਪੱਕ[ਾੀ]", r"ਸੌਦਾ\s+(?:ਤੈਅ|ਫਾਈਨਲ)", r"ਡੀਲ\s+(?:ਕਨਫਰਮ|ਫਾਈਨਲ|ਹੋ\s+ਗਈ)", r"ਆਰਡਰ\s+ਕਨਫਰਮ",
    ],
    # guarantees / promises
    "guarantee": [
        r"\bguarant(?:ee|eed|y)", r"\bpromise", r"100\s*%\s*(?:sure|pakka)",
        r"गारंटी", r"वादा", r"ਗਾਰੰਟੀ", r"ਵਾਅਦਾ",
    ],
    # promising a delivery date ("will deliver by <date>")
    "delivery_promise": [
        r"\b(?:will|shall|'ll)\s+(?:be\s+)?deliver(?:ed)?\s+(?:it\s+|this\s+|them\s+)?(?:by|on|before)\b",
        r"\bdeliver(?:ed|y)?\s+(?:by|before|on)\s+(?:\d|mon|tue|wed|thu|fri|sat|sun|tomorrow"
        r"|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)",
        r"\btak\s+(?:deliver|pahuncha|pahucha|bhej)\w*\s+(?:kar\s+)?(?:denge|dunga|dungi|dege|diya\s+jayega)",
        r"तक\s+(?:डिलीवर|पहुँचा|पहुंचा|भेज)\S*\s*(?:कर\s+)?(?:देंगे|दूंगा|दूँगा|दूंगी|दी\s+जाएगी|दिया\s+जाएगा)",
        r"ਤੱਕ\s+(?:ਡਿਲੀਵਰ|ਪਹੁੰਚਾ|ਭੇਜ)\S*\s*(?:ਕਰ\s+)?(?:ਦੇਵਾਂਗੇ|ਦਿਆਂਗੇ|ਦੇਵਾਂਗਾ|ਦਿਆਂਗਾ)",
    ],
}
_COMMITMENT_RES = {cat: [re.compile(p, re.IGNORECASE) for p in pats] for cat, pats in COMMITMENTS.items()}


def find_commitments(text: str) -> list[tuple[str, str]]:
    """(category, matched text) for every commitment phrase in `text`."""
    hits = []
    for category, patterns in _COMMITMENT_RES.items():
        for p in patterns:
            m = p.search(text)
            if m:
                hits.append((category, m.group(0)))
                break  # one hit per category is enough
    return hits


# ------------------------------------------------------------------ check


def _fmt(x: float) -> str:
    return f"{x:g}"


def check(texts: list[str], policy: PolicyDecision) -> GuardResult:
    """Check every draft text (all options, both languages) against the policy."""
    amounts: set[float] = set()
    violations: list[str] = []

    def add(v: str) -> None:
        if v not in violations:
            violations.append(v)

    for text in texts:
        for a in extract_amounts(text):
            amounts.add(a)
            if a < policy.min_allowed - _TOLERANCE:
                add(f"amount {_fmt(a)} is below the minimum allowed price {_fmt(policy.min_allowed)}")
            elif not any(abs(a - x) <= _TOLERANCE for x in policy.allowed_amounts):
                allowed = ", ".join(_fmt(x) for x in policy.allowed_amounts)
                add(f"amount {_fmt(a)} is not in the allowed amounts [{allowed}]")
        for category, phrase in find_commitments(text):
            if category not in policy.commitments_allowed:
                add(f"commitment phrase not allowed ({category}): '{phrase}'")

    return GuardResult(ok=not violations, violations=violations, amounts_found=sorted(amounts))
