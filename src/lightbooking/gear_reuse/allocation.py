from collections import Counter


def reserve_seats(value, capacity):
    """预留席须是非负整数，且不能超过本轮总额度。"""
    if type(value) is not int or value < 0:
        raise ValueError("预留席必须是非负整数")
    return min(value, capacity)


def reservations(
    candidates,
    remaining,
    resource_cap,
    *,
    reserved=0,
    retained=(),
    urgent=(),
):
    """按优先级派席，并给急单留出空位。

    已催确认的 ``retained`` 单先回原席，重试与重算都不重复占位。
    其余候选按优先级单趟派席：普通单只能填到 ``剩余额度 - 预留席``，
    把空位留给临近取灯才到的急单；急单可动用预留席。组内上限始终生效。
    """
    accepted = set()
    reasons = {}
    consumed = Counter()
    held = set(retained)
    rushed = set(urgent)

    def fits(row):
        return consumed[row.resource] + row.units <= resource_cap

    def take(row):
        nonlocal remaining
        accepted.add(row.case_id)
        consumed[row.resource] += row.units
        remaining -= row.units

    # 一档：上一轮已催确认的单，重算后仍占原席。
    for row in candidates:
        if row.case_id not in held:
            continue
        if row.units <= remaining and fits(row):
            take(row)
        else:
            reasons.setdefault(row.case_id, "QUOTA_REACHED")

    # 二档：按优先级派席；普通单不能吃掉预留席，急单可以。
    for row in candidates:
        if row.case_id in accepted or row.case_id in held:
            continue
        floor = remaining - (0 if row.case_id in rushed else reserved)
        if row.units <= floor and fits(row):
            take(row)
        elif row.units > remaining:
            reasons[row.case_id] = "QUOTA_REACHED"
        elif not fits(row):
            reasons[row.case_id] = "RESOURCE_CEILING"
        elif row.case_id not in rushed and row.units > remaining - reserved:
            reasons[row.case_id] = "RESERVE_HELD"
        else:
            reasons[row.case_id] = "QUOTA_REACHED"
    return accepted, reasons
