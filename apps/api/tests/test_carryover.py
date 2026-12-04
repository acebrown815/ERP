"""Tasks carried over from week to week, counted from the plans (work_reports/carryover.py)."""

from datetime import date, timedelta

from app.modules.work_reports.carryover import Item, carried, chains, describe, same_task

W1 = date(2026, 11, 2)
W2, W3, W4 = (W1 + timedelta(weeks=k) for k in (1, 2, 3))


def test_the_same_task_reworded_a_little_is_one_task() -> None:
    assert same_task("write tests for the login page", "write the tests for the login page")
    assert same_task("emh 142 mi triage dashboard", "finish emh 142 mi triage dashboard deploy")
    assert not same_task("write tests", "deploy to staging")
    assert not same_task("", "write tests")


def test_a_task_planned_again_without_being_done_carries_on() -> None:
    items = [
        Item(W1, "1. Write tests for <em>login</em>", "not_done"),
        Item(W1, "Deploy to staging", "done"),
        Item(W2, "- Write the tests for login", "partly"),
        Item(W2, "Fix the invoice export", "not_done"),
        Item(W3, "Write tests for login.", None),  # the latest plan: not marked yet
    ]
    found = carried(items)
    assert len(found) == 1
    c = found[0]
    assert (c.text, c.first_week, c.weeks, c.state) == ("Write tests for login.", W1, 3, "open")
    assert c.outcomes == ["not_done", "partly", None]
    assert "planned 3 weeks running from the week of 2026-11-02" in describe(c)
    # One-week chains aren't carried tasks; the invoice export was dropped (not done, not planned again).
    states = {c.text: (c.weeks, c.state) for c in chains(items)}
    assert states["Fix the invoice export"] == (1, "dropped")
    assert states["Deploy to staging"] == (1, "done")


def test_a_done_task_planned_again_is_a_new_one_and_a_gap_breaks_the_chain() -> None:
    items = [
        Item(W1, "Weekly client call", "done"),
        Item(W2, "Weekly client call", "done"),
        Item(W1, "Write the handbook", "not_done"),
        Item(W3, "Write the handbook", "not_done"),  # no report in W2: not carried
        Item(W4, "Something else", None),
    ]
    assert carried(items) == []


def test_done_in_the_end_and_dropped_after_weeks() -> None:
    items = [
        Item(W1, "Migrate the database", "not_done"),
        Item(W2, "Migrate the database", "done"),
        Item(W1, "Refactor billing", "partly"),
        Item(W2, "Refactor billing", "not_done"),
        Item(W3, "New work", None),
    ]
    found = {c.text: c.state for c in carried(items)}
    assert found == {"Migrate the database": "done", "Refactor billing": "dropped"}
