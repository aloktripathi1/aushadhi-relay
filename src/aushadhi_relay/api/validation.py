"""Input hygiene for the HTTP edge: what a string or a JSON object may contain.

The database cannot store a NUL byte or a lone surrogate, and JSON happily carries both, so
without this a single hostile request becomes a 500 (found by tests/test_hostile_inputs.py).
Identifiers are held to a stricter rule than prose, because an invisible character in an id
makes two different ids look the same.
"""

from __future__ import annotations

import math
import unicodedata
from typing import Annotated, Any

from pydantic import AfterValidator, StringConstraints

MAX_DEPTH = 6
MAX_NODES = 500
MAX_TEXT = 2000
MAX_INT = 2**53  # beyond this a JSON number is no longer exact in many clients
_BIDI = set("‪‫‬‭‮⁦⁧⁨⁩")
_ID_BAD = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs"}


def clean_id(value: str) -> str:
    for ch in value:
        if unicodedata.category(ch) in _ID_BAD:
            raise ValueError("contains a control, invisible or whitespace character")
    return value


def clean_text(value: str) -> str:
    for ch in value:
        cat = unicodedata.category(ch)
        if cat in ("Cs", "Cn", "Co") or ch in _BIDI:
            raise ValueError("contains a character that cannot be stored or can disguise text")
        if cat == "Cc" and ch not in "\n\r\t":
            raise ValueError("contains a control character")
    return value


def clean_payload(value: dict[str, Any]) -> dict[str, Any]:
    """A bounded, plain JSON object: limited depth and size, finite numbers, clean strings."""
    nodes = 0

    def walk(v: Any, depth: int) -> None:
        nonlocal nodes
        nodes += 1
        if depth > MAX_DEPTH or nodes > MAX_NODES:
            raise ValueError("payload is too deeply nested or too large")
        if isinstance(v, dict):
            for k, x in v.items():
                if not isinstance(k, str) or len(k) > 64:
                    raise ValueError("payload keys must be short strings")
                clean_text(k)
                walk(x, depth + 1)
        elif isinstance(v, list):
            for x in v:
                walk(x, depth + 1)
        elif isinstance(v, str):
            if len(v) > MAX_TEXT:
                raise ValueError("a payload string is too long")
            clean_text(v)
        elif isinstance(v, bool) or v is None:
            return
        elif isinstance(v, int):
            if abs(v) > MAX_INT:
                raise ValueError("a payload number is out of range")
        elif isinstance(v, float):
            if not math.isfinite(v) or abs(v) > MAX_INT:
                raise ValueError("a payload number is out of range")
        else:
            raise ValueError("unsupported payload value")

    walk(value, 0)
    return value


ShortId = Annotated[str, StringConstraints(min_length=1, max_length=64), AfterValidator(clean_id)]
Reason = Annotated[str, StringConstraints(max_length=MAX_TEXT), AfterValidator(clean_text)]
Payload = Annotated[dict[str, Any], AfterValidator(clean_payload)]
