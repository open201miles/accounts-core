# SPDX-License-Identifier: MIT
"""Forecast tests. All parties, amounts and accounts are invented."""
from collections import Counter
from datetime import date, timedelta

import pytest

from accounts_core import (
    everyday_per_day,
    find_recurring,
    monthly_sheet,
    project_balance,
    read_manual_entries,
    to_ics,
)
from accounts_core.forecast import MANUAL_END, MANUAL_START, _month, _next_banking_day, is_banking_day

AS_OF = "2026-12-31"


def b(day, amount, party):
    return {"date": day, "amount": amount, "party": party}


RENT = [b(d, -700, "Example Rent") for d in
        ("2026-07-01", "2026-08-03", "2026-09-01", "2026-10-01", "2026-11-02", "2026-12-01")]
# second to last banking day of each month
SALARY = [b(d, 2000, "Example Employer") for d in ("2026-08-28", "2026-09-29", "2026-10-29", "2026-11-27", "2026-12-30")]
INSURER = [b(d, -60, "Example Insurer") for d in ("2026-02-16", "2026-05-15", "2026-08-17", "2026-11-16")] + [
    b(d, -12.5, "Example Insurer") for d in ("2026-09-07", "2026-10-07", "2026-11-09", "2026-12-07")]
YEARLY = [b("2025-03-10", -99, "Example Club"), b("2026-03-10", -102, "Example Club")]
GROCERIES = [b(f"2026-{m:02d}-{d:02d}", -30 - d - m / 10, "Example Market") for m in (10, 11, 12) for d in (3, 9, 17, 24)]
ENDED = [b(d, -9.99, "Example Stream") for d in ("2026-03-02", "2026-04-02", "2026-05-04")]
ALL = RENT + SALARY + INSURER + YEARLY + GROCERIES + ENDED


def by_party(series, party, amount=None):
    hits = [s for s in series if s["party"] == party and amount in (None, s["amount"])]
    assert len(hits) == 1, hits
    return hits[0]


def test_banking_days():
    closed = (date(2027, 1, 1), date(2027, 3, 26), date(2027, 3, 29), date(2027, 12, 25), date(2027, 1, 2))
    assert not any(map(is_banking_day, closed))
    assert is_banking_day(date(2027, 1, 4)) and is_banking_day(date(2026, 12, 24))


def test_find_recurring_cadence_day_and_confidence():
    found = find_recurring(ALL, AS_OF)
    rent = by_party(found, "Example Rent")
    assert (rent["months"], rent["day"], rent["next"], rent["confidence"]) == (1, 1, "2027-01-04", "high")
    salary = by_party(found, "Example Employer")
    assert (salary["day"], salary["next"]) == (-2, "2027-01-28")
    # two contracts with the same party are told apart by their amount
    assert by_party(found, "Example Insurer", -60)["months"] == 3
    assert by_party(found, "Example Insurer", -60)["next"] == "2027-02-15"
    assert by_party(found, "Example Insurer", -12.5)["months"] == 1
    club = by_party(found, "Example Club")
    assert (club["months"], club["amount"], club["confidence"], club["next"]) == (12, -102, "low", "2027-03-10")
    assert not any(s["party"] == "Example Market" for s in found)
    assert not by_party(found, "Example Stream")["active"]


def test_changing_salary_at_the_end_of_the_month():
    found = find_recurring([r | {"amount": 2000 + 13 * n} for n, r in enumerate(SALARY)], AS_OF)
    salary = by_party(found, "Example Employer")
    assert (salary["day"], salary["next"], salary["amount"], salary["check"]) == (-2, "2027-01-28", 2052, False)


def test_bookings_after_as_of_are_ignored():
    assert by_party(find_recurring([*RENT, b("2027-01-04", -700, "Example Rent")], AS_OF), "Example Rent")["next"] == "2027-01-04"


def test_everyday_counts_only_irregular_outflows():
    found = find_recurring(ALL, AS_OF)
    spent = sum(-x["amount"] for x in GROCERIES)
    assert everyday_per_day(ALL, found, AS_OF, days=90) == pytest.approx(-spent / 90, abs=0.005)
    assert everyday_per_day([], [], AS_OF) == 0


def test_projection_names_the_tight_days():
    found = find_recurring(RENT + SALARY, AS_OF)
    result = project_balance(500, AS_OF, "2027-02-28", found, everyday=-10, overdraft=300)
    days = {d["date"]: d for d in result["days"]}
    assert len(days) == 59
    assert days["2027-01-04"]["balance"] == 500 - 40 - 700
    assert (result["below_zero"], result["below_overdraft"]) == ("2027-01-04", "2027-01-11")
    (salary,) = days["2027-01-28"]["payments"]
    assert (salary["what"], salary["amount"], salary["source"]) == ("Example Employer", 2000.0, "medium")
    assert result["lowest"]["date"] == "2027-01-27"


def test_overdue_series_is_expected_on_the_next_banking_day():
    found = find_recurring(RENT, "2027-01-08")
    result = project_balance(1000, "2027-01-08", "2027-01-31", found)
    assert [d["date"] for d in result["days"] if d["payments"]] == ["2027-01-11"]


def test_cents_add_up():
    manual = [{"date": "2027-01-04", "amount": -0.1, "what": "x", "months": 1}]
    assert project_balance(0.3, AS_OF, "2027-03-31", manual=manual)["days"][-1]["balance"] == 0


def test_projection_rejects_reversed_input():
    with pytest.raises(ValueError):
        project_balance(0, AS_OF, AS_OF)
    with pytest.raises(ValueError):
        project_balance(0, AS_OF, "2027-01-31", everyday=5)


def sheet_with(rows):
    return f"x\n{MANUAL_START}\n| Datum | Betrag | Zahlung | Monate |\n|---|---|---|---|\n{rows}\n{MANUAL_END}\ny\n"


def test_manual_entries_survive_the_next_sheet_and_count():
    old = sheet_with("| 2027-02-15 | -120,50 | Car tax | 12 |\n| 2027-01-20 | -40 | Gift | 0 |")
    manual = read_manual_entries(old)
    assert manual == [{"date": "2027-02-15", "amount": -120.5, "what": "Car tax", "months": 12},
                      {"date": "2027-01-20", "amount": -40.0, "what": "Gift", "months": 0}]
    found = find_recurring(RENT, AS_OF)
    result = project_balance(2000, AS_OF, "2027-02-28", found, manual)
    assert result["days"][-1]["balance"] == 2000 - 2 * 700 - 120.5 - 40
    new = monthly_sheet("Giro DE02 1203 0000 0000 2020 51", result, found, previous=old)
    assert read_manual_entries(new) == manual
    assert "1203 0000" not in new
    assert "| 2027-01-20 | Gift -40.00 EUR | 1260.00 EUR |" in new
    assert read_manual_entries(monthly_sheet("Giro", result, found, lang="en")) == []


def test_unreadable_manual_entry_is_an_error():
    with pytest.raises(ValueError, match="not readable"):
        read_manual_entries(sheet_with("| 15.02.2027 | -120 | Car tax | 12 |"))
    with pytest.raises(ValueError, match="marker"):
        read_manual_entries(MANUAL_START)
    # a deleted heading must not swallow the first payments
    assert len(read_manual_entries(f"{MANUAL_START}\n| 2027-01-20 | -40 | Gift | 0 |\n{MANUAL_END}")) == 1


def test_ics_is_stable_and_escaped():
    manual = [{"date": "2027-01-20", "amount": -40, "what": "Gift, " + "ä" * 60, "months": 0}]
    result = project_balance(0, AS_OF, "2027-01-31", manual=manual)
    text = to_ics("Giro", result)
    assert text == to_ics("Giro", result)
    assert "DTSTART;VALUE=DATE:20270120" in text and "SUMMARY:Gift\\, " in text
    assert max(len(line.encode()) for line in text.split("\r\n")) <= 75


def monthly(amount, party, first, count, day):
    """``count`` monthly bookings due on ``day``, moved to the next banking day."""
    year, month = first
    dates = [_next_banking_day(_month(date(year, month, 1), n, day)) for n in range(count)]
    return [b(d.isoformat(), amount, party) for d in dates]


def paid(result, party):
    return [d["date"] for d in result["days"] for p in d["payments"] if p["what"] == party]


@pytest.mark.parametrize(("day", "expected"), [
    (29, ["2027-03-01", "2027-03-30", "2027-04-29", "2027-05-31", "2027-06-29"]),
    (30, ["2027-03-01", "2027-03-30", "2027-04-30", "2027-05-31", "2027-06-30"]),
    (31, ["2027-03-01", "2027-03-31", "2027-04-30", "2027-05-31", "2027-06-30"]),
])
def test_due_day_survives_a_short_month(day, expected):
    found = find_recurring(monthly(1500, "Example Employer", (2026, 8), 6, day), "2027-02-06")
    assert paid(project_balance(0, "2027-02-06", "2027-06-30", found), "Example Employer") == expected


def test_due_day_survives_a_short_month_every_quarter():
    rows = [b(d, -90, "Example Water") for d in ("2026-04-30", "2026-07-31", "2026-11-02", "2027-02-01")]
    found = find_recurring(rows, "2027-02-10")
    assert by_party(found, "Example Water")["day"] == 31
    assert paid(project_balance(0, "2027-02-10", "2027-11-30", found), "Example Water") == [
        "2027-04-30", "2027-08-02", "2027-11-01"]


def events(text):
    """UID -> (day, summary) of a calendar export; fails on a UID used twice."""
    found = {}
    for block in text.split("BEGIN:VEVENT")[1:]:
        lines = dict(line.split(":", 1) for line in block.strip().split("\r\n") if ":" in line)
        assert lines["UID"] not in found
        found[lines["UID"]] = (lines["DTSTART;VALUE=DATE"], lines["SUMMARY"])
    return found


def calendar_after(rows, *days, until="2027-06-30"):
    """What a calendar shows after one import per day in ``days``."""
    calendar = {}
    for day in days:
        calendar |= events(to_ics("Giro", project_balance(0, day, until, find_recurring(rows, day))))
    return sorted(calendar.values())


def test_ics_second_import_adds_and_overwrites_nothing():
    two = monthly(-12.5, "Example Insurer", (2026, 7), 9, 7) + monthly(-60, "Example Insurer", (2026, 7), 9, 15)
    assert calendar_after(two, "2027-01-05", "2027-01-08", "2027-01-18") == calendar_after(two, "2027-01-05")
    # due on the 30th: booked on 1 March and on 30 March
    late = monthly(1500, "Example Employer", (2026, 8), 9, 30)
    assert calendar_after(late, "2027-02-06", "2027-03-02", "2027-04-01") == calendar_after(late, "2027-02-06")


def test_ics_uid_survives_an_amount_change_and_a_repeated_debit():
    rent = monthly(-700, "Example Rent", (2026, 5), 8, 1)
    before = events(to_ics("Giro", project_balance(0, "2026-12-15", "2027-06-30", find_recurring(rent, "2026-12-15"))))
    later = [*rent, b("2027-01-04", -720, "Example Rent"), b("2027-01-12", -720, "Example Rent")]
    after = events(to_ics("Giro", project_balance(0, "2027-01-15", "2027-06-30", find_recurring(later, "2027-01-15"))))
    assert len(after) == 5 and set(after) < set(before)


def test_ics_tells_equal_manual_entries_apart():
    row = {"date": "2027-01-20", "amount": -40, "what": "Gift", "months": 0}
    result = project_balance(0, AS_OF, "2027-01-31", manual=[row, row | {"amount": -15}])
    assert len(events(to_ics("Giro", result))) == 2


def test_one_missing_booking_keeps_the_series():
    rows = monthly(-700, "Example Rent", (2026, 1), 12, 1)
    for missing in range(1, 11):
        part = rows[:missing] + rows[missing + 1:]
        rent = by_party(find_recurring(part, AS_OF), "Example Rent")
        assert (rent["day"], rent["next"], rent["active"]) == (1, "2027-01-04", True)
        assert (rent["irregular"], rent["confidence"], len(rent["evidence"])) == (1, "medium", 11)
        assert everyday_per_day(part, [rent], AS_OF) == 0


def test_repeated_debit_and_bonus_keep_the_series():
    rent = monthly(-700, "Example Rent", (2026, 1), 12, 1)
    rows = [*rent, b("2026-11-05", 700, "Example Rent"), b("2026-11-12", -700, "Example Rent")]
    found = [s for s in find_recurring(rows, AS_OF) if s["amount"] < 0]
    assert [(s["next"], s["amount"], s["irregular"]) for s in found] == [("2027-01-04", -700, 1)]
    assert everyday_per_day(rows, found, AS_OF) == 0  # the repeated debit is no everyday spending
    salary = [r | {"amount": 2000 + 13 * n} for n, r in enumerate(monthly(1, "Example Employer", (2026, 1), 12, 27))]
    pay = by_party(find_recurring([*salary, b("2026-11-24", 900, "Example Employer")], AS_OF), "Example Employer")
    assert (pay["amount"], pay["amount_min"], pay["irregular"], pay["active"]) == (2143, 2000, 1, True)


def test_new_second_contract_with_a_similar_amount_is_not_lost():
    old = monthly(-60, "Example Insurer", (2025, 1), 24, 1)
    rows = old + monthly(-55, "Example Insurer", (2026, 10), 3, 2)
    found = find_recurring(rows, AS_OF)
    assert sorted((s["amount"], len(s["evidence"])) for s in found) == [(-60, 24), (-55, 3)]
    assert project_balance(0, AS_OF, "2027-03-31", found)["days"][-1]["balance"] == -3 * (60 + 55)
    assert everyday_per_day(rows, found, AS_OF) == 0
    # too new to be a series: the known contract keeps its amount, the rest is everyday spending
    for count in (1, 2):
        rows = old + monthly(-55, "Example Insurer", (2026, 13 - count), count, 2)
        insurer = by_party(find_recurring(rows, AS_OF), "Example Insurer")
        assert (insurer["amount"], insurer["amount_max"]) == (-60, -60)
        assert everyday_per_day(rows, [insurer], AS_OF) == pytest.approx(-55 * count / 90, abs=0.005)


CLOSED = {"2025-01-01", "2025-04-18", "2025-04-21", "2025-05-01", "2025-12-25", "2025-12-26",
          "2026-01-01", "2026-04-03", "2026-04-06", "2026-05-01", "2026-12-25", "2027-01-01", "2027-03-26", "2027-03-29"}


def expected_bookings(amount, count, day, new_price=None):
    """Bookings from ``count`` months before January 2027 to March 2027, worked out without the module.

    ``new_price`` is (amount, month), month 24 is January 2027.
    """
    rows = []
    for index in range(24 - count, 27):
        year, month = 2025 + index // 12, index % 12 + 1
        last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(1)).day
        booked = date(year, month, min(day, last))
        while booked.weekday() > 4 or booked.isoformat() in CLOSED:
            booked += timedelta(1)
        current = new_price[0] if new_price and index >= new_price[1] else amount
        rows.append(b(booked.isoformat(), current, "Example Insurer"))
    return rows


@pytest.mark.parametrize(("known", "new", "missing", "exact"), [
    # examples of the reviews: bookings of the known and of the new contract, a missing booking of the known one
    ((-60, 24, 1), (-55, 3, 2), None, True),
    ((-60, 24, 5), (-55, 3, 1), None, True),  # on 4 January the new contract is booked, the known one is still due
    ((-60, 24, 5), (-55, 1, 1), None, False),
    ((-60, 24, 5), (-55, 2, 1), None, False),
    ((-60, 24, 5), (-55, 3, 1), 22, True),
    ((-60, 24, 1), (-61, 12, 2), None, True),
    ((-60, 4, 28), (-90, 2, 3), None, True),
    ((-60, 24, 5), (-60, 1, 1), None, False),  # two contracts with the same amount
    ((-60, 24, 5), (-60, 24, 20), None, True),
    ((-60, 12, 10), (-60, 2, 10), 8, True),
    ((-60, 24, 5, (-65, 24)), (-30, 5, 15), None, True),  # a new price next to a second contract
    ((-60, 24, 5, (-65, 24)), (-30, 24, 15), None, True),
    ((-60, 24, 5, (-65, 24)), (-30, 24, 15, (-33, 24)), None, False),
    ((-60, 12, 1, (-66, 24)), (-60, 12, 6, (-66, 22)), None, False),  # same old and same new amount
])
def test_no_payment_is_missing_without_a_hint(known, new, missing, exact):
    known, new = expected_bookings(*known), expected_bookings(*new)
    if missing:
        del known[missing]
    for day in range(1, 32):
        as_of = f"2027-01-{day:02d}"
        found = find_recurring(known + new, as_of)
        result = project_balance(0, as_of, "2027-03-31", found)
        planned = Counter(p["amount"] for d in result["days"] for p in d["payments"])
        due, check = Counter(), any(s["check"] for s in found)
        for contract in (known, new):
            seen = [r["amount"] for r in contract if r["date"] <= as_of]
            if len(seen) > 2:
                due[seen[-1]] += sum(as_of < r["date"] <= "2027-03-31" for r in contract)
            else:
                assert check, as_of  # too few bookings for a series of its own
        assert check or planned == due, as_of
        if exact:
            assert planned == due, as_of
        else:  # cautious: never fewer payments than are due
            assert planned.total() >= due.total(), as_of


@pytest.mark.parametrize("due_days", [(5, 12, 20), (5, 5, 5), (3, 8, 13, 18, 23), (10, 10, 10, 10, 10)])
def test_many_contracts_with_the_same_amount(due_days):
    rows = [r for day in due_days for r in monthly(-60, "Example Insurer", (2025, 1), 29, day)]
    for as_of in ("2027-01-04", "2027-01-14", "2027-01-25"):
        found = find_recurring(rows, as_of)
        assert sorted(s["day"] for s in found) == list(due_days)
        assert len({s["id"] for s in found}) == len(due_days)
        due = sum(as_of < r["date"] <= "2027-05-31" for r in rows)
        assert project_balance(0, as_of, "2027-05-31", found)["days"][-1]["balance"] == -60 * due


def test_new_amount_of_one_contract_is_no_second_contract():
    rows = monthly(-60, "Example Insurer", (2025, 1), 24, 5) + monthly(-65, "Example Insurer", (2027, 1), 6, 5)
    for as_of in ("2027-01-05", "2027-02-10", "2027-06-10"):
        insurer = by_party(find_recurring([*rows, b("2027-01-12", -65, "Example Insurer")], as_of), "Example Insurer")
        assert (insurer["amount"], insurer["active"]) == (-65, True)
    assert not by_party(find_recurring(rows, "2027-01-06"), "Example Insurer")["check"]  # on the due day: no doubt


def test_booking_before_the_due_day_is_projected_cautiously_and_marked():
    for sign, amounts in ((-1, [-60, -55]), (1, [60])):  # of two possible incomes only the known one counts
        rows = [*monthly(60 * sign, "Example Party", (2025, 1), 24, 15), b("2027-01-08", 55 * sign, "Example Party")]
        found = find_recurring(rows, "2027-01-11")
        assert sorted(s["amount"] for s in found) == amounts and all(s["check"] for s in found)
        result = project_balance(0, "2027-01-11", "2027-02-28", found)
        assert result["check"] == ["Example Party"]
        sheet = monthly_sheet("Giro", result, found)
        assert "- **bitte prüfen**: Example Party (" in sheet and ", **bitte prüfen** |" in sheet
    found = find_recurring(RENT, AS_OF)
    assert "prüfen" not in monthly_sheet("Giro", project_balance(0, AS_OF, "2027-02-28", found), found)


def test_ics_uid_of_a_contract_survives_an_old_price_and_a_second_contract():
    first = monthly(-50, "Example Insurer", (2024, 1), 12, 5) + monthly(-60, "Example Insurer", (2025, 1), 36, 5)
    both = first + monthly(-30, "Example Insurer", (2026, 10), 15, 15)
    days = ("2026-09-20", "2026-11-20", "2027-01-20", "2027-06-20")
    calendar = calendar_after(both, *days, until="2027-12-31")
    assert [e for e in calendar if e[1].endswith("-60.00")] == calendar_after(first, *days, until="2027-12-31")
    assert len(calendar) == len(set(calendar))


def test_ics_uid_of_a_contract_survives_a_second_contract():
    first = monthly(-60, "Example Insurer", (2025, 1), 30, 1)
    both = first + monthly(-55, "Example Insurer", (2026, 10), 9, 2)
    # not seen yet, too new for a series, next to the first one, as a contract of its own
    days = ("2026-09-15", "2026-11-15", "2027-01-15", "2027-06-15")
    calendar = calendar_after(both, *days, until="2027-12-31")
    assert [e for e in calendar if e[1].endswith("-60.00")] == calendar_after(first, *days, until="2027-12-31")
    assert not any(s["irregular"] for s in find_recurring(both, days[-1]))
    assert len(calendar) == len(set(calendar))


def test_latest_run_counts_after_a_long_pause():
    rows = monthly(-20, "Example Gym", (2024, 1), 14, 5) + monthly(-25, "Example Gym", (2026, 7), 6, 15)
    gym = by_party(find_recurring(rows, AS_OF), "Example Gym", -25)
    assert (gym["day"], gym["amount"], gym["next"], len(gym["evidence"])) == (15, -25, "2027-01-15", 6)


def test_irregular_shopping_is_no_series():
    days = ("2026-01-05", "2026-02-20", "2026-03-02", "2026-04-28", "2026-06-11", "2026-09-01", "2026-10-02", "2026-11-03")
    assert [s["months"] for s in find_recurring([b(d, -20 - n, "Example Shop") for n, d in enumerate(days)], AS_OF)] == [0]
    assert find_recurring([b(d, -20 - 20 * n, "Example Shop") for n, d in enumerate(days)], AS_OF) == []
    # never projected, but the repeated amount is named: unrecognized contracts would look the same
    for start in range(7):  # every weekday
        weekly = [b((date(2026, 1, 5 + start) + timedelta(7 * n)).isoformat(), -40, "Example Market") for n in range(50)]
        assert [(s["months"], s["active"], s["check"]) for s in find_recurring(weekly, AS_OF)] == [(0, False, True)]
    days = [date(2025, 1, 1) + timedelta(n) for n in range(730)]
    lunch = [b(d.isoformat(), -5, "Example Canteen") for d in days if d.weekday() < 5]
    assert [(s["months"], s["active"], s["check"]) for s in find_recurring(lunch, AS_OF)] == [(0, False, True)]


def test_repeated_payment_without_a_cadence_is_named_but_not_projected():
    # two quarterly contracts with the same amount, due on the same day in different months
    rows = [r for r in monthly(-60, "Example Insurer", (2025, 1), 24, 5) if r["date"][5:7] in "01 02 04 05 07 08 10 11"]
    rows += [b(f"2026-{m:02}-17", a, "Example Payer") for m, a in ((2, 80), (3, 45), (9, 310))]
    rows += [b(f"2026-{m:02}-09", -m, "Example Bakery") for m in (2, 3, 9)]  # other amounts: everyday spending only
    found = find_recurring(rows, "2026-12-20")
    assert [(s["party"], s["months"], s["check"]) for s in found] == [("Example Insurer", 0, True), ("Example Payer", 0, True)]
    everyday = everyday_per_day(rows, found, "2026-12-20")
    assert everyday == -1.33  # two of the eight payments are within the last 90 days
    result = project_balance(1000, "2026-12-20", "2027-03-31", found, everyday=everyday)
    assert result["check"] == ["Example Insurer", "Example Payer"]
    assert not any(d["payments"] for d in result["days"])
    sheet = monthly_sheet("Giro", result, found)
    assert "- **bitte prüfen** (wiederholt sich ohne klaren Takt: nicht vorausgerechnet): Example Insurer, Example Payer" in sheet
    assert "| Example Insurer |" not in sheet


@pytest.mark.parametrize("as_of, rows", [
    ("2027-01-10", (("2026-08-03", 450), ("2026-08-31", 1500), ("2026-11-02", 450), ("2026-11-30", 1500))),
    ("2027-01-17", (("2026-08-28", 1400), ("2026-10-05", 1400), ("2026-11-30", 1400), ("2027-01-05", 1400))),
])
def test_two_quarterly_incomes_read_as_one_with_a_gap_are_marked(as_of, rows):
    found = find_recurring([b(day, amount, "Example Payer") for day, amount in rows], as_of)
    assert project_balance(0, as_of, "2027-03-31", found)["check"] == ["Example Payer"]


@pytest.mark.parametrize("parts, check", [
    (((60, "2025-04-14 2025-10-14 2026-04-14"), (60, "2025-07-14 2026-01-14"), (61.8, "2026-07-14")), ["Example Insurer"]),
    (((110, "2025-01-20 2026-01-20"), (110, "2025-07-21"), (113.3, "2026-07-20")), ["Example Insurer"]),
    (((60, "2025-04-14 2025-07-14 2025-10-14 2026-01-14 2026-04-14 2026-07-14"),), []),
    (((100, "2024-04-25"), (110, "2025-04-25"), (120, "2026-04-27")), []),  # nothing is slower than a yearly payment
])
def test_slower_incomes_read_as_one_are_marked_when_one_has_risen(parts, check):
    found = find_recurring(contracts(*parts), "2026-08-03")
    assert found and project_balance(0, "2026-08-03", "2027-08-31", found)["check"] == check


MONTHLY = (-25, " ".join(f"{2025 + m // 12}-{m % 12 + 1:02}-15" for m in range(25)))


def contracts(*parts):
    return [b(day, amount, "Example Insurer") for amount, days in parts for day in days.split()]


@pytest.mark.parametrize("parts, due", [
    (((-60, "2025-02-10 2026-02-10"), (-320, "2025-03-03 2026-03-02")), -380),
    (((-60, "2025-02-10 2026-02-10"), (-320, "2025-03-03 2026-03-02"), MONTHLY), -430),
    (((-60, "2026-03-10 2026-09-10"), (-210, "2026-03-20 2026-09-21")), -270),
])
def test_two_rare_contracts_of_one_party_are_projected(parts, due):
    result = project_balance(0, "2027-01-15", "2027-03-31", find_recurring(contracts(*parts), "2027-01-15"))
    assert sum(p["amount"] for d in result["days"] for p in d["payments"]) == due
    assert result["check"] == ["Example Insurer"]


@pytest.mark.parametrize("as_of, parts", [  # the last booking of one contract is due again in no series found
    ("2027-01-15", ((-110, "2025-03-20 2026-03-20"), (-60, "2025-10-01 2026-10-01"))),  # half a year apart
    ("2027-05-18", ((-75, "2027-02-12 2027-05-12"), (-60, "2026-05-21 2026-11-23"))),  # read as one quarterly price
    ("2027-01-21", ((-60, "2026-04-07 2026-10-05"), (-60, "2025-10-03 2026-10-05"))),  # booked twice on one day
    ("2027-09-25", ((-320, "2026-12-28 2027-03-25 2027-06-25"), (-320, "2026-09-21 2027-09-21"))),  # known by the day
    ("2027-10-13", ((-60, "2026-08-03 2027-08-02"), (-60, "2026-11-02"), (-61.2, "2027-05-03"))),  # price up and down
    ("2026-12-20", ((-600, "2025-01-02"), (-660, "2026-01-02"))),  # dearer the second time
    ("2026-12-20", ((-600, "2025-01-02"), (-660, "2026-01-02"), (-25, MONTHLY[1].replace(" 2027-01-15", "")))),
    ("2026-12-20", ((-300, "2026-01-05"), (-330, "2026-07-06"))),
    ("2026-12-20", ((-60, "2025-02-10"), (-66, "2026-02-10"), (-320, "2025-05-05"), (-350, "2026-05-04"),
                    (-110, "2025-08-20"), (-125, "2026-08-20"))),  # three contracts
    ("2027-08-30", ((-75, "2026-04-20 2026-10-20"), (-83, "2027-04-20"),
                    (-110, "2027-01-14"), (-140, "2027-07-14"))),  # read as one quarterly price
    # two contracts at the same price, only one gets dearer
    ("2026-09-05", ((-60, "2024-03-04 2025-03-04"), (-66, "2026-03-04"), (-60, "2024-08-22 2025-08-22 2026-08-24"))),
    ("2026-10-05", ((-60, "2024-03-04 2025-03-04"), (-66, "2026-03-04"), (-60, "2024-10-03 2025-10-03 2026-10-05"))),
    ("2025-06-25", ((-60, "2024-03-04"), (-66, "2025-03-04"),
                    (-60, "2024-03-13 2024-06-13 2024-09-13 2024-12-13 2025-03-13 2025-06-13"))),
    ("2027-01-03", ((-60, "2025-07-07"), (-66, "2026-07-06"), (-60, "2026-01-16 2026-07-16"))),
    ("2026-12-02", ((-60, "2026-02-09"), (-68.4, "2026-08-07"), (-60, "2026-05-19 2026-08-19 2026-11-19"))),
    ("2027-08-16", ((-60, "2025-12-22"), (-70.2, "2026-12-21"), (-60, "2027-03-15 2027-06-14"))),
    ("2026-12-26", ((-60, "2024-11-18 2025-11-17"), (-76.2, "2026-11-16"),
                    (-60, "2026-02-17"), (-82.2, "2026-08-17"))),  # both dearer, read as one changing bill
    ("2027-05-12", ((-320, "2025-11-18 2026-05-18"), (-425.47, "2026-11-18"),
                    (-320, "2025-06-23 2026-02-20"), (-85.21, "2026-01-14"))),  # single purchases do not outvote it
    ("2026-12-20", ((-60, "2025-07-07"), (-72, "2026-07-06"), (-15, "2025-09-12"), (-8.5, "2025-12-02"),
                    (-31, "2026-02-19"), (-12, "2026-04-28"), (-22, "2026-10-15"))),
])
def test_rare_contract_hidden_by_another_one_is_named(as_of, parts):
    found = find_recurring(contracts(*parts), as_of)
    assert project_balance(0, as_of, "2028-12-31", found)["check"] == ["Example Insurer"]


@pytest.mark.parametrize("start, count, price, due, check", [
    ((2025, 2), 23, -660, -75, ["Example Insurer"]),
    ((2026, 2), 11, -660, -75, ["Example Insurer"]),
    ((2025, 2), 23, -600, -675, []),
])
def test_monthly_contract_right_after_a_yearly_payment_does_not_hide_it(start, count, price, due, check):
    rows = contracts((-600, "2025-01-02"), (price, "2026-01-02")) + monthly(-25, "Example Insurer", start, count, 1)
    result = project_balance(0, "2026-12-20", "2027-03-31", find_recurring(rows, "2026-12-20"))
    assert sum(p["amount"] for d in result["days"] for p in d["payments"]) == due
    assert result["check"] == check


def test_bookings_on_a_weekend_have_a_due_day():
    found = find_recurring(contracts((-50, "2025-02-08"), (-60, "2026-02-08")), "2026-12-20")
    assert [(s["months"], s["check"]) for s in found] == [(0, True)]


@pytest.mark.parametrize("parts", [
    ((-60, "2025-02-10 2026-02-10"),),
    ((-60, "2024-02-12 2025-02-10"), (-63, "2026-02-10")),
    ((-50, "2024-02-12"), (-60, "2025-02-10 2026-02-10")),
    ((-60, "2025-07-10 2025-10-10 2026-01-12 2026-04-10"), (-62, "2026-07-10 2026-10-12 2027-01-11")),
    (MONTHLY, (-320, "2025-03-03 2026-03-02")),
    (MONTHLY,),
    ((-61, "2025-01-10"), (-64, "2025-04-10"), (-58, "2025-07-10"), (-66, "2025-10-10"),
     (-62, "2026-01-12"), (-65, "2026-04-10"), (-59, "2026-07-10"), (-70, "2026-10-12")),  # a quarterly bill
])
def test_clear_contracts_have_no_mark(parts):
    found = find_recurring(contracts(*parts), "2027-01-15")
    assert found and not any(s["check"] for s in found)


def test_party_name_cannot_break_the_manual_block():
    old = sheet_with("| 2027-01-20 | -40 | Gift | 0 |")
    for marker in (MANUAL_START, MANUAL_END, "<!--", "<!<!----"):
        found = find_recurring([r | {"party": f"Example {marker} Rent"} for r in RENT], AS_OF)
        sheet = monthly_sheet(f"Giro {marker}", project_balance(0, AS_OF, "2027-01-31", found), found, previous=old)
        assert read_manual_entries(sheet) == read_manual_entries(old)
        assert sheet.count("<!--") == 2
