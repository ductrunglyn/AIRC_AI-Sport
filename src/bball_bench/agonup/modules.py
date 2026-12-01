"""The four AgonUp AI modules, in the exact format of the client's ClaudeVisionAnalyzer.

Contract (agonup-backoffice, app/Domain/Ai/ClaudeVisionAnalyzer.php and Insights.php):

    environment      {"setting": indoor|outdoor|unknown, "context": court|gym|home|street|field|pool|studio|other|unknown}
    products_brands  {"brands": [brand names], "products": [generic product types]}
    people           {"participation": solo|multiple|unknown, "count": int|null}
    activity         {"activity": "a few lowercase words" | "unknown"}

plus `confidence` (one number 0-1 per key) and `model_version`. Everything the model returns goes through
`normalize()` before it can be stored: unknown keys are dropped, enums are enforced, strings are trimmed and
length-limited, and anything invalid becomes "unknown". This is the schema check the client's worker lacks
(security review finding T6), done on our side.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MODULES = ("environment", "products_brands", "people", "activity")

SETTINGS = ("indoor", "outdoor", "unknown")
CONTEXTS = ("court", "gym", "home", "street", "field", "pool", "studio", "other", "unknown")
PARTICIPATION = ("solo", "multiple", "unknown")

# A fixed vocabulary keeps the client's dashboard groups clean (Insights groups by the exact string).
# Free text such as "free throws" vs "free throw" would split one activity into several rows.
ACTIVITIES = (
    "basketball shooting", "basketball dunk", "basketball dribbling", "basketball game",
    "football shooting", "football juggling", "football passing", "football ball control", "football game",
    "fitness", "dance", "other", "unknown",
)

MAX_BRANDS = 20
MAX_PRODUCTS = 15
MAX_NAME = 60
CONF_WORD = {"low": 0.4, "medium": 0.7, "high": 0.9}


def _clean_text(value: Any, limit: int = MAX_NAME) -> str | None:
    """Plain printable text, no markup or control characters; None when empty or not a string."""
    if not isinstance(value, str):
        return None
    text = unicodedata.normalize("NFKC", value)
    text = "".join(ch for ch in text if unicodedata.category(ch)[0] not in ("C",))  # control/format chars
    text = re.sub(r"[<>{}\[\]`\\]", "", text)                                         # no markup
    text = re.sub(r"\s+", " ", text).strip()
    if not text or text.lower() in ("none", "null", "n/a"):
        return None
    return text[:limit].strip()


def _enum(value: Any, allowed: tuple[str, ...]) -> str:
    v = value.strip().lower() if isinstance(value, str) else ""
    return v if v in allowed else "unknown"


def _conf(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        return CONF_WORD.get(value.strip().lower())
    if isinstance(value, (int, float)):
        return round(max(0.0, min(1.0, float(value))), 2)
    return None


def _names(values: Any, limit: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for v in values if isinstance(values, list) else []:
        name = _clean_text(v)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(name)
        if len(out) >= limit:
            break
    return out


def normalize(module: str, attributes: Any, confidence: Any = None) -> tuple[dict[str, Any], dict[str, float]]:
    """Return (attributes, confidence) in the client's format, whatever the model sent."""
    a = attributes if isinstance(attributes, dict) else {}
    c = confidence if isinstance(confidence, dict) else {}
    if module == "environment":
        attrs = {"setting": _enum(a.get("setting"), SETTINGS), "context": _enum(a.get("context"), CONTEXTS)}
    elif module == "products_brands":
        attrs = {"brands": _names(a.get("brands"), MAX_BRANDS),
                 "products": [p.lower() for p in _names(a.get("products"), MAX_PRODUCTS)]}
    elif module == "people":
        participation = _enum(a.get("participation"), PARTICIPATION)
        count = a.get("count")
        count = count if isinstance(count, int) and not isinstance(count, bool) and 0 <= count <= 500 else None
        if participation == "solo" and count not in (None, 1):
            participation = "multiple" if count and count > 1 else participation
        if count == 1 and participation == "multiple":
            count = None
        attrs = {"participation": participation, "count": count}
    elif module == "activity":
        act = _clean_text(a.get("activity"))
        act = act.lower() if act else "unknown"
        attrs = {"activity": act if act in ACTIVITIES else ("other" if act != "unknown" else "unknown")}
    else:
        raise ValueError(f"unknown module {module!r}")
    conf = {k: v for k in attrs if (v := _conf(c.get(k))) is not None}
    return attrs, conf


def validate(module: str, attributes: dict[str, Any]) -> list[str]:
    """Problems with an already-normalized result; used by tests and before every database write."""
    errs: list[str] = []
    if module == "environment":
        if set(attributes) != {"setting", "context"}:
            errs.append("environment keys")
        if attributes.get("setting") not in SETTINGS or attributes.get("context") not in CONTEXTS:
            errs.append("environment enum")
    elif module == "products_brands":
        if set(attributes) != {"brands", "products"}:
            errs.append("products_brands keys")
        for k in ("brands", "products"):
            v = attributes.get(k)
            if not isinstance(v, list) or any(not isinstance(x, str) or not x or len(x) > MAX_NAME for x in v):
                errs.append(f"products_brands {k}")
    elif module == "people":
        if set(attributes) != {"participation", "count"} or attributes.get("participation") not in PARTICIPATION:
            errs.append("people")
        cnt = attributes.get("count")
        if cnt is not None and (not isinstance(cnt, int) or isinstance(cnt, bool) or cnt < 0):
            errs.append("people count")
    elif module == "activity":
        if set(attributes) != {"activity"} or attributes.get("activity") not in ACTIVITIES:
            errs.append("activity")
    else:
        errs.append(f"unknown module {module}")
    return errs
