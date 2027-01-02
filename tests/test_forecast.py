# SPDX-License-Identifier: MIT
"""Forecast tests. All parties, amounts and accounts are invented."""
from datetime import date

import pytest

from accounts_core import (
    everyday_per_day,
    find_recurring,
    monthly_sheet,
    project_balance,
    read_manual_entries,
    to_ics,
)
from accounts_core.forecast import MANUAL_END, MANUAL_START, is_banking_day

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
    assert days["2027-01-28"]["payments"] == [{"what": "Example Employer", "amount": 2000.0, "source": "medium"}]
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
