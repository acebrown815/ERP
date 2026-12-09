"""Cash forecast: rhythms, the grace before a payment is late, learning from past forecasts (reporting/forecast.py)."""

from datetime import date, timedelta
from decimal import Decimal

from app.modules.reporting.forecast import Calibration, calibrate, grace_days, project_payments, weekly

D = Decimal
TODAY = date(2026, 12, 9)


def every(days: int, n: int, last: date, amount: str = "100") -> list[tuple[date, Decimal]]:
    return [(last - timedelta(days=days * i), D(amount)) for i in reversed(range(n))]


def test_a_payment_in_its_grace_is_due_now_not_late() -> None:
    paid = every(7, 6, TODAY - timedelta(days=8))  # due yesterday: within two days' grace
    p = project_payments(paid, TODAY, TODAY + timedelta(days=13), has_active_project=None)
    assert p.missed == 0 and p.confidence == "steady"
    assert p.payments[0].day == TODAY and p.payments[0].confidence == "steady"
    assert p.next_expected == TODAY - timedelta(days=1)


def test_past_its_grace_a_payment_is_overdue_and_two_behind_is_not_counted_on() -> None:
    late = project_payments(every(7, 6, TODAY - timedelta(days=10)), TODAY, TODAY, has_active_project=None)
    assert late.missed == 1 and late.payments[0].confidence == "overdue"
    gone = project_payments(every(7, 6, TODAY - timedelta(days=17)), TODAY, TODAY, has_active_project=None)
    assert gone.missed == 2 and gone.confidence is None and gone.payments == []


def test_grace_is_a_quarter_of_the_gap_two_days_at_least() -> None:
    assert grace_days(7) == 2 and grace_days(30) == 7


def test_one_payment_is_no_rhythm() -> None:
    p = project_payments([(TODAY, D(100))], TODAY, TODAY, has_active_project=None)
    assert p.confidence is None and p.payments == []


def test_calibration_learns_what_share_of_the_rhythm_comes_and_how_much_is_new() -> None:
    # A weekly payer for a year who stopped 8 weeks ago, and a newcomer paying weekly for the last 8 weeks.
    stopped = every(7, 44, TODAY - timedelta(days=7 * 8 + 1))
    newcomer = every(7, 8, TODAY - timedelta(days=1))
    cal = calibrate([stopped, newcomer], TODAY, 2)
    assert cal.origins > 0
    assert cal.realised[0] is not None and D(0) < cal.realised[0] < D(1)  # the stopped payer let it down
    assert D(0) < cal.new_share[0] < D(1)  # the newcomer was new business at first


def test_calibration_needs_history() -> None:
    cal = calibrate([], TODAY, 3)
    assert cal.origins == 0 and cal.realised == [None] * 3


def test_weekly_scales_the_rhythm_adds_new_business_and_takes_drawings() -> None:
    from app.modules.reporting.forecast import Payment

    incoming = [Payment(TODAY, D(1000), "steady"), Payment(TODAY + timedelta(days=7), D(1000), "rough")]
    cal = Calibration([D("0.5"), D("0.5")], [D("0.25"), D("0.5")], 10)
    rows = weekly(TODAY, 2, incoming, D(10), D(0), D(0), calibration=cal, run_rate=D(400), draw_per_day=D(5))
    assert rows[0].rhythm == D(1000) and rows[0].in_low == D(500) and rows[0].new_business == D(100)
    assert rows[0].in_expected == D(600) and rows[0].out == D(70) and rows[0].drawings == D(35)
    assert rows[0].cash_expected == D(495)
    assert rows[1].in_expected == D(700) and rows[1].cash_expected == D(495 + 700 - 105)
    plain = weekly(TODAY, 1, incoming, D(0), D(0), D(0))  # nothing learnt: the rhythm in full
    assert plain[0].in_low == plain[0].in_expected == D(1000)
