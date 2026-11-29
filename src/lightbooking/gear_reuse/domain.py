from ..settings import ACTION_LABEL, FIELD_BOUNDS, URGENT_CUTOFF_CLOCK, URGENT_LEAD_HOURS
from .contracts import Request


def is_urgent(reported: dict, cutoff: float = URGENT_LEAD_HOURS) -> bool:
    """临近取灯才入账的预约视为急单；缺测时不冒认急单。"""
    value = reported.get("lead_hr")
    return value is not None and value <= cutoff


def still_collectable(clock: int, cutoff: int = URGENT_CUTOFF_CLOCK) -> bool:
    """收单时限未过，预留席对仍赶得上取灯的单开放。"""
    return clock < cutoff


def seat_units(reported: dict) -> int:
    """一张预约占用的席位：套件越大、改动越多，占位越宽。"""
    units = reported.get("units")
    edits = reported.get("edits")
    units = 6.5 if units is None else units
    edits = 4.5 if edits is None else edits
    return 1 + int(units > 6) + int(edits > 6)


def project_request(card, gate, calendar_day=None) -> Request:
    record = card.signal.record
    values = {
        key: record.reported[key]
        if record.reported.get(key) is not None
        else (lo + hi) / 2
        for key, (lo, hi) in FIELD_BOUNDS.items()
    }
    lead_hr = values["lead_hr"]
    units = values["units"]
    replacement = values["replacement"]
    signed = values["signed"]
    score = card.estimate if gate.allowed else card.prior
    blocked = signed >= 1 or units > replacement + 5
    priority = max(0, score - 0.20) * (1 + units / 10) * (1.2 - lead_hr / 120)
    units = seat_units(record.reported)
    status = "candidate"
    reason = "RULE_ELIGIBLE"
    details = ()
    if blocked and all(
        record.reported.get(k) is not None for k in ("units", "replacement", "signed")
    ):
        status, reason, details = (
            "held",
            "BUSINESS_LOCK",
            ("合同签订或无法维持套件完整性",),
        )
    elif not gate.allowed:
        status, reason, details = "manual", "TRUST_REVIEW", gate.reasons
    elif priority <= 0:
        status, reason, details = "monitor", "BELOW_ACTION", ("预计收益未达到处置阈值",)

    return Request(
        record.case_id,
        record.group,
        record.day if calendar_day is None else calendar_day,
        record.clock,
        record.group,
        units,
        round(score, 7),
        card.lower if gate.allowed else None,
        card.upper if gate.allowed else None,
        round(priority, 7),
        gate.source,
        status,
        reason,
        details,
        ACTION_LABEL,
        is_urgent(record.reported),
    )


def resource_limit(day_budget: int) -> int:
    return max(1, day_budget * 3 // 5)
