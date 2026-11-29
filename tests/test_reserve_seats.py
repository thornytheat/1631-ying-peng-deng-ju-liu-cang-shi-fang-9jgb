import pytest

from lightbooking.gear_reuse.allocation import reserve_seats
from lightbooking.gear_reuse.contracts import Request
from lightbooking.gear_reuse.domain import is_urgent, seat_units, still_collectable
from lightbooking.gear_reuse.reserve import estimate_reserve, urgent_arrivals
from lightbooking.gear_reuse.service import allocate_requests
from lightbooking.settings import GROUPS, URGENT_CUTOFF_CLOCK, URGENT_LEAD_HOURS


def case(
    case_id="A",
    cohort="one",
    priority=8.0,
    unit=1,
    slot=37,
    status="candidate",
    urgent=False,
):
    source = "incumbent" if status == "manual" else "trained"
    return Request(
        case_id,
        cohort,
        12,
        slot,
        cohort,
        unit,
        priority,
        None,
        None,
        priority,
        source,
        status,
        "BASE",
        (),
        "待复核",
        urgent,
    )


def signal(case_id, day, arrived, lead, units=1.0, edits=0.0):
    from lightbooking.lighting_holds.contracts import Observation

    reported = {
        "lead_hr": lead,
        "prepay": 50.0,
        "edits": edits,
        "late_returns": 0.0,
        "units": units,
        "replacement": 2.0,
        "signed": 0.0,
    }

    class Card:
        record = Observation(case_id, GROUPS[0], day, arrived, 1, 38, reported)

    return Card()


def test_reserve_seats_is_bounded_and_typed():
    assert reserve_seats(4, 15) == 4
    assert reserve_seats(20, 15) == 15
    for bad in (-1, 2.0, True, "3"):
        with pytest.raises(ValueError, match="预留席"):
            reserve_seats(bad, 15)


def test_urgent_threshold_and_seat_width():
    assert is_urgent({"lead_hr": URGENT_LEAD_HOURS})
    assert not is_urgent({"lead_hr": URGENT_LEAD_HOURS + 1})
    assert not is_urgent({"lead_hr": None})  # 缺测不冒认急单
    assert seat_units({"units": 4, "edits": 1}) == 1
    assert seat_units({"units": 8, "edits": 1}) == 2
    assert seat_units({"units": 8, "edits": 8}) == 3
    assert still_collectable(URGENT_CUTOFF_CLOCK - 1)
    assert not still_collectable(URGENT_CUTOFF_CLOCK)


def test_ordinary_candidates_leave_reserved_seats_empty():
    batch = allocate_requests(
        [
            case("A", cohort="one", unit=2, priority=9),
            case("B", cohort="two", unit=2, priority=8),
        ],
        6,
        reserved=2,
    )
    assert batch.used == 4 and batch.reserved == 2
    assert all(row.status == "allocated" for row in batch.decisions)
    blocked = allocate_requests(
        [
            case("A", cohort="one", unit=4, priority=9),
            case("B", cohort="two", unit=4, priority=8),
        ],
        8,
        reserved=2,
    )
    # 4+4 会吃掉第二个预留席，普通单不能这么做。
    assert blocked.used == 4
    deferred = [row for row in blocked.decisions if row.status == "deferred"]
    assert [row.reason for row in deferred] == ["RESERVE_HELD"]


def test_reservation_seat_is_usable_by_an_urgent_arrival():
    with_urgent = allocate_requests(
        [
            case("A", cohort="one", unit=2, priority=9),
            case("B", cohort="two", unit=2, priority=1, urgent=True),
        ],
        6,
        reserved=2,
    )
    assert with_urgent.used == 4
    assert {row.case_id for row in with_urgent.decisions if row.status == "allocated"} == {
        "A",
        "B",
    }


def test_late_urgent_record_is_not_counted_before_it_is_booked():
    # 发生日早、入账日晚的急单，入账前不能挤占当时的席位估算。
    early_history = [
        signal("H1", day=10, arrived=11, lead=8.0),
        signal("H2", day=12, arrived=12, lead=40.0),
    ]
    late_booked = early_history + [signal("H3", day=28, arrived=28, lead=8.0)]
    before = urgent_arrivals(early_history, window=14)
    after = urgent_arrivals(late_booked, window=14)
    assert before["arrivals"] == 1
    # 早先那笔急单滑出窗口，只有新入账的一笔仍在观察窗内。
    assert after["arrivals"] == 1
    assert after["first_day"] == 15 and after["last_day"] == 28


def test_late_legacy_record_excluded_from_arrival_estimate():
    # 晚到补录按入账日归属到达日，不按发生日提前计入。
    history = [
        signal("H1", day=1, arrived=20, lead=8.0),  # 发生早、入账晚
        signal("H2", day=10, arrived=10, lead=40.0),
    ]
    stats = urgent_arrivals(history, window=14)
    assert stats["last_day"] == 20 and stats["first_day"] == 7
    # 若按发生日归属，H1 早已滑出窗口；按入账日它才落到第 20 日。
    assert stats["arrivals"] == 1 and stats["late_excluded"] == 1


def test_reserve_estimate_scales_with_urgency_and_cancellation():
    history = [signal(f"H{i}", day=i, arrived=i, lead=8.0) for i in range(20, 34)]
    history += [signal(f"Q{i}", day=i, arrived=i, lead=40.0) for i in range(20, 34)]
    cheap = estimate_reserve(history, lambda row: 0.1, 15, window=14)
    pricey = estimate_reserve(history, lambda row: 0.9, 15, window=14)
    assert pricey["expected_seats"] > cheap["expected_seats"]
    assert pricey["requested"] >= cheap["requested"]
    assert pricey["lead_cutoff_hours"] == URGENT_LEAD_HOURS
    assert pricey["cutoff_clock"] == URGENT_CUTOFF_CLOCK


def test_empty_history_reserves_nothing():
    stats = estimate_reserve([], lambda row: 1.0, 15)
    assert stats["requested"] == 0 and stats["history_arrivals"] == 0


def test_retained_seat_is_sticky_under_recompute():
    base = [
        case("A", cohort="one", unit=2, priority=9),
        case("B", cohort="two", unit=2, priority=0.5, urgent=True),
    ]
    # 首轮：普通单 A 恰好填满非预留部分（4-2），急单 B 用预留席。
    first = allocate_requests(base, 4, reserved=2)
    assert {row.case_id for row in first.decisions if row.status == "allocated"} == {"A", "B"}
    # A 若已催确认，重算时仍保留原席。
    second = allocate_requests(base, 4, reserved=2, retained={"A"})
    status = {row.case_id: row for row in second.decisions}
    assert status["A"].status == "allocated"
    assert status["A"].reason == "CAPACITY_RESERVED"
    assert status["B"].status == "allocated"
    # 新增更高优先级急单 C 只能占用预留席，已催确认的 A 不被挤掉。
    third = allocate_requests(
        base + [case("C", cohort="three", unit=2, priority=99, urgent=True)],
        4,
        reserved=2,
        retained={"A"},
    )
    status = {row.case_id: row for row in third.decisions}
    assert status["A"].status == "allocated"
    assert status["C"].status == "allocated"
    # 预留席被 C 用掉，低优先的急单 B 只能排到额度外。
    assert status["B"].status == "deferred"
    assert status["B"].reason == "QUOTA_REACHED"


def test_retry_does_not_double_book_a_retained_case():
    rows = [
        case("A", cohort="one", unit=3, priority=9),
        case("B", cohort="two", unit=3, priority=8),
    ]
    once = allocate_requests(rows, 6, reserved=1, retained={"A"})
    twice = allocate_requests(rows, 6, reserved=1, retained={"A", "A"})
    assert once == twice
    assert once.used == sum(row.units for row in once.decisions if row.status == "allocated")


def test_cutoff_expiry_releases_the_reserve():
    rows = [
        case("A", cohort="one", unit=2, priority=9),
        case("B", cohort="two", unit=2, priority=8),
        case("C", cohort="three", unit=2, priority=7),
    ]
    open_window = allocate_requests(rows, 6, reserved=2, clock=URGENT_CUTOFF_CLOCK - 1)
    assert open_window.used == 4 and open_window.reserved == 2
    assert {row.status for row in open_window.decisions} == {"allocated", "deferred"}
    assert any(row.reason == "RESERVE_HELD" for row in open_window.decisions)
    expired = allocate_requests(rows, 6, reserved=2, clock=URGENT_CUTOFF_CLOCK)
    assert expired.used == 6 and expired.reserved == 0
    assert {row.status for row in expired.decisions} == {"allocated"}


def test_business_lock_never_spends_even_when_seats_remain():
    rows = [
        case("A", unit=2, status="held", priority=99),
        case("B", unit=2, status="manual", priority=98),
        case("C", unit=2, priority=9),
    ]
    batch = allocate_requests(rows, 10, reserved=2)
    spent = {row.case_id for row in batch.decisions if row.status == "allocated"}
    assert spent == {"C"}
    assert batch.used == 2
    assert {r.case_id: r.status for r in batch.decisions}["A"] == "held"


def test_resource_ceiling_still_binds_urgent_cases():
    rows = [case(f"U{i}", cohort="one", unit=3, priority=9, urgent=True, slot=i) for i in range(10)]
    batch = allocate_requests(rows, 20, reserved=4)
    from lightbooking.gear_reuse.domain import resource_limit

    assert batch.resource_use.get("one", 0) <= resource_limit(20)
    assert any(row.reason == "RESOURCE_CEILING" for row in batch.decisions)
