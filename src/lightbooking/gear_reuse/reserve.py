from math import ceil, fsum

from ..settings import URGENT_CUTOFF_CLOCK, URGENT_LEAD_HOURS
from .domain import is_urgent, seat_units, still_collectable

RESERVE_WINDOW = 28


def urgent_arrivals(
    history, *, window: int = RESERVE_WINDOW, cutoff: float = URGENT_LEAD_HOURS
) -> dict:
    """按入账日回放历史急单到达。

    晚到的预约记录在入账前不算当时待催的单，因此按 ``arrived``（入账日）
    归属到达日，而不是按 ``day``（发生日）提前计入。
    """
    empty = {
        "window": window,
        "days": 0,
        "arrivals": 0,
        "late_excluded": 0,
        "per_day": 0.0,
        "first_day": None,
        "last_day": None,
    }
    if not history:
        return empty
    last = max(row.record.arrived for row in history)
    start = last - window + 1
    scoped = [
        row
        for row in history
        if row.record.arrived >= start and is_urgent(row.record.reported, cutoff)
    ]
    late = [row for row in scoped if row.record.arrived > row.record.day]
    return {
        "window": window,
        "days": window,
        "arrivals": len(scoped),
        "late_excluded": len(late),
        "per_day": len(scoped) / window,
        "first_day": start,
        "last_day": last,
    }


def estimate_reserve(
    history,
    scorer,
    capacity: int,
    *,
    window: int = RESERVE_WINDOW,
    cutoff: float = URGENT_LEAD_HOURS,
) -> dict:
    """按历史急单到达率和取消估分估算应留的席位。"""
    arrival = urgent_arrivals(history, window=window, cutoff=cutoff)
    last = arrival["last_day"]
    scoped = (
        []
        if last is None
        else [
            row
            for row in history
            if row.record.arrived >= arrival["first_day"]
            and is_urgent(row.record.reported, cutoff)
        ]
    )
    seats = [seat_units(row.record.reported) for row in scoped]
    mean_seats = fsum(seats) / len(seats) if seats else 0.0
    mean_cancel = fsum(scorer(row) for row in scoped) / len(scoped) if scoped else 0.0
    expected = arrival["per_day"] * mean_cancel * mean_seats
    reserved = min(capacity, ceil(expected)) if expected > 0 else 0
    return {
        "window": window,
        "lead_cutoff_hours": cutoff,
        "cutoff_clock": URGENT_CUTOFF_CLOCK,
        "history_days": arrival["days"],
        "history_arrivals": arrival["arrivals"],
        "late_excluded": arrival["late_excluded"],
        "arrival_per_day": round(arrival["per_day"], 7),
        "mean_cancel": round(mean_cancel, 7),
        "mean_seats": round(mean_seats, 7),
        "expected_seats": round(expected, 7),
        "requested": reserved,
    }


def collectable(clock: int, cutoff: int = URGENT_CUTOFF_CLOCK) -> bool:
    return still_collectable(clock, cutoff)
