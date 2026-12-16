"""Bilingual message templates (English and Hindi). Facts are inserted; wording is fixed.

Hindi is written for plain, field-level readability. Facility and medicine names are shown as
they appear in the records. A native-speaker review is listed as follow-up work (D-020).
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass


@dataclass(frozen=True)
class Template:
    en: str
    hi: str


TEMPLATES: dict[str, Template] = {
    "verify-stock": Template(
        en="Stock check needed: the records for {medicine} at {facility} may be wrong "
        "({why}). Please count the shelf and tell us.",
        hi="स्टॉक जाँच ज़रूरी: {facility} में {medicine} के रिकॉर्ड ग़लत हो सकते हैं ({why})। "
        "कृपया शेल्फ़ पर गिनती करके बताएँ।",
    ),
    "approve-plan": Template(
        en="Approval needed: move {qty} units of {medicine} from {sources} to {recipient}. "
        "{recipient} needs {need} units ({urgency} urgency). Rule {rule}.{verify_note}",
        hi="मंज़ूरी चाहिए: {sources} से {recipient} को {medicine} की {qty} इकाइयाँ भेजनी हैं। "
        "{recipient} को {need} इकाइयाँ चाहिए ({urgency})। नियम {rule}।{verify_note}",
    ),
    "dispatch-stock": Template(
        en="Approved. Please prepare and send {qty} units of {medicine} to {recipient} "
        "({batches}).",
        hi="मंज़ूर हो गया। कृपया {recipient} को {medicine} की {qty} इकाइयाँ तैयार करके भेजें ({batches})।",
    ),
    "vehicle-left": Template(
        en="Dispatch recorded for {medicine} to {recipient}. Tell us when the vehicle has left.",
        hi="{recipient} के लिए {medicine} का डिस्पैच दर्ज हुआ। गाड़ी रवाना होते ही बताएँ।",
    ),
    "confirm-receipt": Template(
        en="{qty} units of {medicine} are on the way to {facility}. Please confirm what you "
        "receive.",
        hi="{facility} के लिए {medicine} की {qty} इकाइयाँ रास्ते में हैं। जो मिले, कृपया उसकी पुष्टि करें।",
    ),
    "case-resolved": Template(
        en="Case closed: {qty} units of {medicine} received at {facility}. Thank you.",
        hi="मामला बंद: {facility} में {medicine} की {qty} इकाइयाँ मिल गईं। धन्यवाद।",
    ),
    "escalated": Template(
        en="No safe source found for {medicine} at {recipient}: {need} units needed "
        "({urgency} urgency). Please decide the next step.",
        hi="{recipient} में {medicine} के लिए कोई सुरक्षित स्रोत नहीं मिला: {need} इकाइयाँ चाहिए "
        "({urgency})। कृपया अगला क़दम तय करें।",
    ),
    "receipt-discrepancy": Template(
        en="The {medicine} delivery to {recipient} did not match the plan ({status}): "
        "{planned} planned, {received} received. Please accept it or reject it.",
        hi="{recipient} को {medicine} की डिलीवरी योजना से मेल नहीं खाई ({status}): "
        "योजना {planned}, मिला {received}। कृपया इसे स्वीकार करें या अस्वीकार करें।",
    ),
    "reminder": Template(
        en="Reminder: the {medicine} case for {recipient} is waiting for {waiting_for}. "
        "It is {hours} h past its deadline.",
        hi="याद दिलाना: {recipient} के लिए {medicine} का मामला {waiting_for} का इंतज़ार कर रहा है। "
        "तय समय से {hours} घंटे ऊपर हो गए हैं।",
    ),
    "overdue-alert": Template(
        en="Overdue: the {medicine} case for {recipient} has been waiting {hours} h past its "
        "deadline for {waiting_for}. Please follow up.",
        hi="देरी: {recipient} के लिए {medicine} का मामला तय समय से {hours} घंटे ऊपर "
        "{waiting_for} का इंतज़ार कर रहा है। कृपया पूछताछ करें।",
    ),
}

# What each overdue wait is for, in plain words (English, Hindi).
OVERDUE_WHAT = {
    "verification": ("a stock count and confirmation", "स्टॉक की गिनती और पुष्टि"),
    "approval": ("an approval decision", "मंज़ूरी का फ़ैसला"),
    "dispatch": ("the stock to be handed over for dispatch", "स्टॉक को डिस्पैच के लिए सौंपना"),
    "departure": ("the vehicle to leave", "गाड़ी का रवाना होना"),
    "receipt": (
        "confirmation of what arrived (the load is past its expected time)",
        "जो मिला उसकी पुष्टि (गाड़ी अपेक्षित समय से देर पर है)",
    ),
    "escalation_review": ("a decision on the next step", "अगले क़दम का फ़ैसला"),
    "discrepancy_review": (
        "a decision on a delivery that did not match the plan",
        "योजना से न मिलने वाली डिलीवरी पर फ़ैसला",
    ),
}

URGENCY = {
    "critical": ("critical", "अत्यंत गंभीर"),
    "high": ("high", "उच्च"),
    "medium": ("medium", "मध्यम"),
    "low": ("low", "कम"),
}

WHY = {
    "stale_reading": ("the last stock update is old", "पिछला स्टॉक अपडेट पुराना है"),
    "unrecorded_receipt": (
        "a delivery arrived after the last count",
        "पिछली गिनती के बाद डिलीवरी आई है",
    ),
    "insufficient_consumption_data": (
        "there is not enough usage data",
        "उपयोग का पर्याप्त डेटा नहीं है",
    ),
}
WHY_DEFAULT = ("the data looks inconsistent", "डेटा असंगत लगता है")

VERIFY_NOTE = (
    " Stock at {places} must be physically checked before dispatch.",
    " भेजने से पहले {places} का स्टॉक भौतिक रूप से जाँचना ज़रूरी है।",
)


def placeholders(text: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}


def render(template_id: str, **facts: object) -> tuple[str, str]:
    """Return (English, Hindi). Raises KeyError for a missing fact: never print a blank."""
    t = TEMPLATES[template_id]
    return t.en.format(**facts), t.hi.format(**facts)


def lint_templates() -> list[str]:
    """Problems with the template set (used by tests)."""
    problems: list[str] = []
    for tid, t in TEMPLATES.items():
        if placeholders(t.en) != placeholders(t.hi):
            problems.append(f"{tid}: English and Hindi use different placeholders")
        if not re.search(r"[ऀ-ॿ]", t.hi):
            problems.append(f"{tid}: Hindi text contains no Devanagari")
    return problems
