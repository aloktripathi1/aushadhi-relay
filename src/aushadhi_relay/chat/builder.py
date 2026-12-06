"""Turn a case event into the Field Chat messages it should cause. Pure and deterministic."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from aushadhi_relay.cases import Action, Case, CaseEvent, CaseState
from aushadhi_relay.chat.model import Choice, NewMessage
from aushadhi_relay.chat.templates import (
    URGENCY,
    VERIFY_NOTE,
    WHY,
    WHY_DEFAULT,
    render,
)
from aushadhi_relay.domain import Facility, FacilityType, Medicine, Role


@dataclass(frozen=True)
class Directory:
    facilities: Mapping[str, Facility]
    medicines: Mapping[str, Medicine]


def role_at(facility_type: FacilityType) -> Role:
    return {
        FacilityType.WAREHOUSE: Role.STORE_MANAGER,
        FacilityType.CHC: Role.CHC_MEDICAL_OFFICER,
        FacilityType.DISTRICT_HOSPITAL: Role.CHC_MEDICAL_OFFICER,
        FacilityType.PHC: Role.FACILITY_INCHARGE,
    }[facility_type]


def _lines_by_source(plan: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ln in plan["lines"]:
        out[ln["source_id"]].append(ln)
    return out


def _msg(
    case: Case,
    event: CaseEvent,
    role: Role,
    facility_id: str | None,
    template: str,
    choices: tuple[Choice, ...],
    **facts: object,
) -> NewMessage:
    en, hi = render(template, **facts)
    return NewMessage(
        case_id=case.case_id,
        to_role=role,
        to_facility_id=facility_id,
        template_id=template,
        text_en=en,
        text_hi=hi,
        choices=choices,
        state_at_send=case.state,
        created_at=event.at,
    )


def build_messages(
    case: Case, event: CaseEvent, plan: Mapping[str, Any] | None, d: Directory
) -> list[NewMessage]:
    medicine = d.medicines[case.medicine_id].name
    recipient = d.facilities[case.recipient_id]
    urgency_en, urgency_hi = URGENCY.get(
        case.urgency.value if case.urgency else "", ("unknown", "अज्ञात")
    )
    state = event.to_state
    out: list[NewMessage] = []

    if state is CaseState.NEEDS_VERIFICATION:
        issues = [str(i) for i in event.payload.get("issues", [])]
        known = [WHY[i] for i in issues if i in WHY] or [WHY_DEFAULT]
        why = ("; ".join(k[0] for k in known), "; ".join(k[1] for k in known))
        facts: dict[str, object] = dict(medicine=medicine, facility=recipient.name)
        msg = _msg(
            case,
            event,
            Role.FACILITY_INCHARGE,
            recipient.id,
            "verify-stock",
            (
                Choice(
                    id="confirm",
                    label_en="Yes, stock is short",
                    label_hi="हाँ, स्टॉक कम है",
                    action=Action.FACILITY_CONFIRMS,
                ),
                Choice(
                    id="refute",
                    label_en="No, stock is fine",
                    label_hi="नहीं, स्टॉक ठीक है",
                    action=Action.FACILITY_REFUTES,
                    reason_en="Facility counted the shelf via Field Chat: no shortage",
                ),
            ),
            **facts,
            why=why[0],
        )
        out.append(
            msg.model_copy(update={"text_hi": render("verify-stock", **facts, why=why[1])[1]})
        )

    elif state is CaseState.AWAITING_APPROVAL and plan is not None:
        role = Role(plan["required_approver"])
        by_source = _lines_by_source(plan)
        host = next(
            (
                s
                for s in by_source
                if role_at(d.facilities[s].type) is role and role is not Role.DISTRICT_OFFICER
            ),
            None,
        )
        names = ", ".join(d.facilities[s].name for s in plan["source_ids"])
        verify = [d.facilities[s].name for s in plan["requires_verification"]]
        note_en = VERIFY_NOTE[0].format(places=", ".join(verify)) if verify else ""
        note_hi = VERIFY_NOTE[1].format(places=", ".join(verify)) if verify else ""
        facts = dict(
            qty=plan["total_qty"],
            medicine=medicine,
            sources=names,
            recipient=recipient.name,
            need=case.need_qty,
            rule=plan["approver_rule_id"],
        )
        msg = _msg(
            case,
            event,
            role,
            host,
            "approve-plan",
            (
                Choice(
                    id="approve",
                    label_en="Approve",
                    label_hi="मंज़ूर करें",
                    action=Action.APPROVE,
                    reason_en="Approved via Field Chat",
                ),
                Choice(
                    id="reject-needed",
                    label_en="Reject: we need this stock",
                    label_hi="अस्वीकार: यह स्टॉक हमें चाहिए",
                    action=Action.REJECT,
                    reason_en="Rejected via Field Chat: stock is needed at the source",
                ),
                Choice(
                    id="reject-cannot",
                    label_en="Reject: cannot spare it",
                    label_hi="अस्वीकार: दे नहीं सकते",
                    action=Action.REJECT,
                    reason_en="Rejected via Field Chat: the source cannot spare this quantity",
                ),
                Choice(
                    id="more-info",
                    label_en="Need more information",
                    label_hi="अधिक जानकारी चाहिए",
                    action=Action.REQUEST_INFO,
                    reason_en="Approver asked for more information via Field Chat",
                ),
            ),
            **facts,
            urgency=urgency_en,
            verify_note=note_en,
        )
        out.append(
            msg.model_copy(
                update={
                    "text_hi": render(
                        "approve-plan", **facts, urgency=urgency_hi, verify_note=note_hi
                    )[1]
                }
            )
        )

    elif state is CaseState.APPROVED and plan is not None:
        for src, lines in _lines_by_source(plan).items():
            batches = ", ".join(f"{ln['batch_no']} x {ln['quantity']}" for ln in lines)
            out.append(
                _msg(
                    case,
                    event,
                    role_at(d.facilities[src].type),
                    src,
                    "dispatch-stock",
                    (
                        Choice(
                            id="dispatched",
                            label_en="Stock handed over for dispatch",
                            label_hi="स्टॉक डिस्पैच के लिए सौंप दिया",
                            action=Action.CONFIRM_DISPATCH,
                            reason_en="Dispatch confirmed via Field Chat",
                        ),
                    ),
                    qty=sum(ln["quantity"] for ln in lines),
                    medicine=medicine,
                    recipient=recipient.name,
                    batches=batches,
                )
            )

    elif state is CaseState.DISPATCHED and plan is not None:
        for src in _lines_by_source(plan):
            out.append(
                _msg(
                    case,
                    event,
                    role_at(d.facilities[src].type),
                    src,
                    "vehicle-left",
                    (
                        Choice(
                            id="left",
                            label_en="Vehicle has left",
                            label_hi="गाड़ी रवाना हो गई",
                            action=Action.MARK_IN_TRANSIT,
                        ),
                    ),
                    medicine=medicine,
                    recipient=recipient.name,
                )
            )

    elif state is CaseState.IN_TRANSIT and plan is not None:
        full = [{"batch_no": ln["batch_no"], "quantity": ln["quantity"]} for ln in plan["lines"]]
        out.append(
            _msg(
                case,
                event,
                Role.FACILITY_INCHARGE,
                recipient.id,
                "confirm-receipt",
                (
                    Choice(
                        id="received-full",
                        label_en=f"Received all {plan['total_qty']}",
                        label_hi=f"सभी {plan['total_qty']} मिल गए",
                        action=Action.CONFIRM_RECEIPT,
                        payload={"lines": full},
                    ),
                    Choice(
                        id="received-less",
                        label_en="Received less (enter number)",
                        label_hi="कम मिला (संख्या लिखें)",
                        action=Action.CONFIRM_RECEIPT,
                        needs_quantity=True,
                    ),
                ),
                qty=plan["total_qty"],
                medicine=medicine,
                facility=recipient.name,
            )
        )

    elif state is CaseState.RESOLVED:
        out.append(
            _msg(
                case,
                event,
                Role.FACILITY_INCHARGE,
                recipient.id,
                "case-resolved",
                (),
                qty=case.received_qty or 0,
                medicine=medicine,
                facility=recipient.name,
            )
        )

    elif state is CaseState.ESCALATED:
        facts = dict(medicine=medicine, recipient=recipient.name, need=case.need_qty)
        msg = _msg(
            case,
            event,
            Role.DISTRICT_OFFICER,
            None,
            "escalated",
            (
                Choice(
                    id="close",
                    label_en="Close the case and re-indent",
                    label_hi="मामला बंद करें और नई माँग भेजें",
                    action=Action.AUTHORISE_CLOSURE,
                    reason_en="Closed by the district officer via Field Chat; to be re-indented",
                ),
            ),
            **facts,
            urgency=urgency_en,
        )
        out.append(
            msg.model_copy(update={"text_hi": render("escalated", **facts, urgency=urgency_hi)[1]})
        )
    return out
