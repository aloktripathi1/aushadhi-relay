"""Cleaning text that staff typed before it goes into a prompt or a message to a model."""

from __future__ import annotations

import html
import unicodedata


def clean(text: str) -> str:
    """Remove what has no honest use in a note: control characters, zero-width and bidi marks
    (they hide or reorder text), and odd spaces. Hindi joiners (ZWJ/ZWNJ) are kept."""
    out: list[str] = []
    for ch in text:
        cat = unicodedata.category(ch)
        if ch in "\n\t" or ch in "\u200c\u200d":
            out.append(ch)
        elif cat == "Zs":
            out.append(" ")
        elif cat.startswith("C") or cat in ("Zl", "Zp"):
            continue
        else:
            out.append(ch)
    return "".join(out)


def plain(text: str, limit: int = 160, *, attr: bool = False) -> str:
    """A short single-line label (a facility or medicine name) that is safe to put in a prompt.
    Master data is staff-entered too, so it is treated as untrusted: no markup, no line breaks.
    `attr=True` also escapes quotes, for use inside a quoted attribute."""
    one_line = " ".join(clean(text).split())
    return html.escape(one_line[:limit], quote=attr)
