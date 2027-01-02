# SPDX-License-Identifier: MIT
"""Account forecast: recurring payments, balance day by day, monthly sheet.

Same contract as the rest of the package: no tables, no network, no file
parsing, no UI. The consumer hands in already imported bookings as dicts
``{"date": "2027-01-04", "amount": -49.9, "party": "..."}`` (``date`` may also
be a ``datetime.date``; negative amounts are outflows) and gets plain dicts or
text back.

Typical use, one account at a time::

    series = find_recurring(bookings, as_of)
    manual = read_manual_entries(old_sheet)
    result = project_balance(balance, as_of, until, series, manual,
                             everyday=everyday_per_day(bookings, series, as_of), overdraft=500)
    new_sheet = monthly_sheet("Giro", result, series, previous=old_sheet)

Everything after ``as_of`` is an estimate. The evidence (count and dates of the
bookings a series was derived from) travels with every series so that a
consumer can show why a payment is expected.
"""
from __future__ import annotations

import hashlib
import re
from calendar import monthrange
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise

from .accounts import mask_ibans_in_text

# months between two bookings -> accepted distance in days (banking-day shifts included)
_CADENCES = {1: (24, 38), 3: (80, 101), 6: (170, 195), 12: (350, 381)}
_GRACE_DAYS = 10
MANUAL_START = "<!-- manual:start -->"
MANUAL_END = "<!-- manual:end -->"


def _day(value: date | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _cents(value: float | int | str | Decimal) -> int:
    return int((Decimal(str(value)) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    r = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * r) // 451
    n = h + r - 7 * m + 114
    return date(year, n // 31, n % 31 + 1)


def is_banking_day(day: date) -> bool:
    """TARGET calendar: weekdays except 1 January, Good Friday, Easter Monday, 1 May, 25 and 26 December."""
    easter = _easter(day.year)
    return not (
        day.weekday() > 4
        or (day.month, day.day) in {(1, 1), (5, 1), (12, 25), (12, 26)}
        or day in {easter - timedelta(2), easter + timedelta(1)}
    )


def _next_banking_day(day: date) -> date:
    while not is_banking_day(day):
        day += timedelta(1)
    return day


def _month(day: date, offset: int, wanted: int) -> date:
    """Day ``wanted`` in the month ``offset`` months after ``day``, cut to the length of that month."""
    index = day.year * 12 + day.month - 1 + offset
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(wanted, monthrange(year, month)[1]))


def _from_month_end(day: date) -> int:
    """1 = last banking day of the month, 2 = the one before, ..."""
    last = monthrange(day.year, day.month)[1]
    return sum(is_banking_day(date(day.year, day.month, d)) for d in range(day.day, last + 1))


def _nth_from_month_end(day: date, n: int) -> date:
    day = date(day.year, day.month, monthrange(day.year, day.month)[1])
    while not is_banking_day(day) or n > 1:
        n -= is_banking_day(day)
        day -= timedelta(1)
    return day


def _due_day(days: list[date]) -> int:
    """Day of the month that explains most bookings when weekends and bank holidays delay them."""
    booked = Counter(d.day for d in days)

    def score(due: int) -> tuple[int, int, int]:
        hits = sum(any(_next_banking_day(_month(d, o, due)) == d for o in (-1, 0)) for d in days)
        return hits, booked[due], -due

    return max(range(1, 32), key=score)


def _occurrences(anchor: date, months: int, from_end: int = 0) -> Iterable[date]:
    """Endless booking days after ``anchor``; ``months`` 0 yields the anchor only."""
    if not months:
        yield _next_banking_day(anchor)
        return
    step = 0
    while True:
        day = _month(anchor, step * months, anchor.day)
        yield _nth_from_month_end(day, from_end) if from_end else _next_banking_day(day)
        step += 1


def _series(items: list[tuple[date, int, int]], party: str, same_amount: bool) -> dict | None:
    """One series if all distances fit one cadence, else ``None``. Items are ``(day, cents, index)``."""
    days = [i[0] for i in items]
    amounts = [i[1] for i in items]
    gaps = [(b - a).days for a, b in pairwise(days)]
    months = next((m for m, (low, high) in _CADENCES.items() if gaps and all(low <= g <= high for g in gaps)), None)
    steady = max(map(abs, amounts)) <= min(map(abs, amounts)) * 1.05
    needed = 3 if same_amount or months == 1 or not steady else 2
    if months is None or len(items) < needed:
        return None
    ends = {_from_month_end(d) for d in days}
    from_end = ends.pop() if len(ends) == 1 and len(days) > 2 and len({d.day for d in days}) > 1 else 0
    if from_end > 3:
        from_end = 0
    usual = _due_day(days)
    target = _month(days[-1], months, days[-1].day)
    # a payment due on the 30th can be booked on the 2nd: take the usual day closest to the expected date
    anchor = min((_month(target, o, usual) for o in (-1, 0, 1)), key=lambda d: abs((d - target).days))
    if from_end:
        anchor = target.replace(day=1)
    upcoming = next(iter(_occurrences(anchor, months, from_end)))
    many = len(items) >= (6 if months == 1 else 3)
    return {
        "party": mask_ibans_in_text(party),
        "months": months,
        "day": -from_end if from_end else usual,
        "amount": amounts[-1] / 100,
        "amount_min": min(amounts) / 100,
        "amount_max": max(amounts) / 100,
        "next": upcoming.isoformat(),
        "confidence": "high" if many and steady else "medium" if len(items) > 2 else "low",
        "evidence": [d.isoformat() for d in days],
        "bookings": [i[2] for i in items],
        "anchor": anchor.isoformat(),
    }


def find_recurring(bookings: Iterable[dict], as_of: date | str) -> list[dict]:
    """Monthly, quarterly, half-yearly and yearly payments in ``bookings`` up to ``as_of``.

    Bookings are grouped by party and direction. If a party as a whole is not
    regular (two contracts with one insurer, a payment service), groups of
    equal amounts are tried. ``active`` is false once a payment is overdue by
    more than ten days; such series are reported but never projected.
    """
    # ponytail: exact party names after case/space folding; add a mapping if banks start to vary them per booking
    as_of = _day(as_of)
    groups: dict[tuple[str, bool], list[tuple[date, int, int]]] = defaultdict(list)
    names: dict[tuple[str, bool], str] = {}
    for index, row in enumerate(bookings):
        day, cents = _day(row["date"]), _cents(row["amount"])
        party = " ".join(str(row.get("party") or "").split())
        if day > as_of or not cents or not party:
            continue
        key = (party.casefold(), cents > 0)
        names[key] = party
        groups[key].append((day, cents, index))
    found = []
    for key, items in groups.items():
        items.sort()
        whole = _series(items, names[key], same_amount=False)
        if whole:
            found.append(whole)
            continue
        by_amount: dict[int, list[tuple[date, int, int]]] = defaultdict(list)
        for item in items:
            by_amount[item[1]].append(item)
        found += [s for part in by_amount.values() if (s := _series(part, names[key], same_amount=True))]
    for series in found:
        series["active"] = _day(series["next"]) + timedelta(_GRACE_DAYS) >= as_of
    return sorted(found, key=lambda s: (s["next"], s["party"], s["amount"]))


def everyday_per_day(bookings: Iterable[dict], series: Iterable[dict], as_of: date | str, days: int = 90) -> float:
    """Measured everyday spending per day (zero or negative): outflows of the last ``days`` days outside any series.

    With a shorter history the average runs over the days that exist.
    """
    as_of = _day(as_of)
    taken = {index for s in series for index in s["bookings"]}
    rows = [(_day(r["date"]), _cents(r["amount"]), i) for i, r in enumerate(bookings)]
    first = min((d for d, _, _ in rows), default=as_of)
    start = max(as_of - timedelta(days), first - timedelta(1))
    total = sum(c for d, c, i in rows if start < d <= as_of and c < 0 and i not in taken)
    return round(total / max((as_of - start).days, 1) / 100, 2)


def project_balance(
    balance: float,
    as_of: date | str,
    until: date | str,
    series: Iterable[dict] = (),
    manual: Iterable[dict] = (),
    everyday: float = 0.0,
    overdraft: float = 0.0,
) -> dict:
    """Balance for every day after ``as_of`` up to and including ``until``.

    ``manual`` takes entries as returned by :func:`read_manual_entries`.
    ``overdraft`` is the positive credit line. ``below_zero`` and
    ``below_overdraft`` name the first day the evening balance falls below the
    limit, or ``None``.
    """
    as_of, until = _day(as_of), _day(until)
    if until <= as_of:
        raise ValueError("until must be after as_of")
    if everyday > 0 or overdraft < 0:
        raise ValueError("everyday must not be positive and overdraft must not be negative")
    planned = []
    for s in series:
        if s["active"]:
            dates = _occurrences(_day(s["anchor"]), s["months"], max(-s["day"], 0))
            planned.append((dates, _cents(s["amount"]), s["party"], s["confidence"]))
    for m in manual:
        dates = _occurrences(_day(m["date"]), m.get("months", 0))
        planned.append((dates, _cents(m["amount"]), mask_ibans_in_text(m["what"]), "manual"))
    payments: dict[date, list[dict]] = defaultdict(list)
    for dates, cents, what, source in planned:
        overdue_possible = source != "manual"
        for day in dates:
            if day > until:
                break
            if day <= as_of:
                if not overdue_possible:
                    continue
                day = _next_banking_day(as_of + timedelta(1))  # expected, not booked yet
                if day > until:
                    break
            payments[day].append({"what": what, "amount": cents / 100, "source": source})
            overdue_possible = False
    current, per_day, limit = _cents(balance), _cents(everyday), -_cents(overdraft)
    days, day = [], as_of
    while day < until:
        day += timedelta(1)
        current += per_day + sum(_cents(p["amount"]) for p in payments[day])
        days.append({"date": day.isoformat(), "balance": current / 100, "payments": payments[day]})
    lowest = min(days, key=lambda d: d["balance"])
    return {
        "as_of": as_of.isoformat(),
        "balance": _cents(balance) / 100,
        "everyday": per_day / 100,
        "overdraft": _cents(overdraft) / 100,
        "days": days,
        "below_zero": next((d["date"] for d in days if d["balance"] < 0), None),
        "below_overdraft": next((d["date"] for d in days if _cents(d["balance"]) < limit), None),
        "lowest": {"date": lowest["date"], "balance": lowest["balance"]},
    }


_MANUAL_ROW = re.compile(r"^\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*([+-]?\d+(?:[.,]\d{1,2})?)\s*\|\s*([^|]+?)\s*\|\s*(\d+)\s*\|$")


def _manual_block(sheet: str | None) -> str | None:
    if not sheet or (MANUAL_START not in sheet and MANUAL_END not in sheet):
        return None
    if sheet.count(MANUAL_START) != 1 or sheet.count(MANUAL_END) != 1:
        raise ValueError("manual block: start and end marker must each occur exactly once")
    return sheet.split(MANUAL_START, 1)[1].split(MANUAL_END, 1)[0].strip("\r\n")


def read_manual_entries(sheet: str | None) -> list[dict]:
    """Hand-written payments from the marked block of a sheet.

    One row per payment: ``| 2027-03-15 | -120.00 | Car tax | 12 |`` (first
    date, amount, what, repeat every n months, 0 = once). An unreadable row
    raises ``ValueError`` instead of disappearing from the forecast.
    """
    entries = []
    rows = [line.strip() for line in (_manual_block(sheet) or "").splitlines() if line.strip()]
    for index, row in enumerate(rows):
        if set(row) <= set("|-: ") or (index == 0 and not re.match(r"\|\s*\d", row)):
            continue  # divider or heading
        match = _MANUAL_ROW.match(row)
        if not match:
            raise ValueError(f"manual entry not readable: {row}")
        day, amount, what, months = match.groups()
        entries.append({"date": date.fromisoformat(day).isoformat(), "amount": float(amount.replace(",", ".")),
                        "what": what, "months": int(months)})
    return entries


_TEXT = {
    "en": {
        "title": "Monthly sheet", "start": "Starting point: {0} on {1}. Overdraft {2}. Everyday spending {3} per day.",
        "note": "Everything after that day is an estimate.", "tight": "When does it get tight?",
        "zero": "below 0 from", "limit": "overdraft not enough from", "low": "lowest balance", "never": "not in this period",
        "regular": "Regular payments", "cols": "| Payment | Amount | Every | Next | Certainty | Seen |",
        "every": {1: "month", 3: "3 months", 6: "6 months", 12: "year"}, "ended": "no longer seen",
        "sure": {"high": "high", "medium": "medium", "low": "low"},
        "manual": "Own entries", "hint": "This table survives the next import. First date, amount, payment, repeat in months (0 = once).",
        "head": "| Date | Amount | Payment | Months |", "daily": "Day by day", "day_cols": "| Day | Payments | Balance |",
    },
    "de": {
        "title": "Monatsblatt", "start": "Ausgangspunkt: {0} am {1}. Dispo {2}. Alltag {3} je Tag.",
        "note": "Alles nach diesem Tag ist eine Schätzung.", "tight": "Wann wird es eng?",
        "zero": "unter 0 ab", "limit": "Dispo reicht nicht ab", "low": "tiefster Stand", "never": "nicht im Zeitraum",
        "regular": "Regelmäßige Zahlungen", "cols": "| Zahlung | Betrag | Alle | Nächste | Sicherheit | Belege |",
        "every": {1: "Monat", 3: "3 Monate", 6: "6 Monate", 12: "Jahr"}, "ended": "nicht mehr gesehen",
        "sure": {"high": "hoch", "medium": "mittel", "low": "niedrig"},
        "manual": "Eigene Einträge", "hint": "Diese Tabelle bleibt beim nächsten Import erhalten. Erstes Datum, Betrag, Zahlung, Wiederholung in Monaten (0 = einmal).",
        "head": "| Datum | Betrag | Zahlung | Monate |", "daily": "Tag für Tag", "day_cols": "| Tag | Zahlungen | Stand |",
    },
}


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


def monthly_sheet(
    account: str, projection: dict, series: Iterable[dict], previous: str | None = None, lang: str = "de", currency: str = "EUR"
) -> str:
    """Markdown sheet for one account; the hand-written block of ``previous`` is carried over unchanged."""
    t = _TEXT[lang]

    def money(value: float) -> str:
        return f"{value:.2f} {currency}"

    low = projection["lowest"]
    block = _manual_block(previous) or t["head"] + "\n|---|---|---|---|"
    lines = [
        f"# {t['title']} {_cell(mask_ibans_in_text(account) or '')}", "",
        t["start"].format(money(projection["balance"]), projection["as_of"], money(projection["overdraft"]),
                          money(projection["everyday"])) + " " + t["note"], "",
        f"## {t['tight']}", "",
        f"- {t['zero']}: {projection['below_zero'] or t['never']}",
        f"- {t['limit']}: {projection['below_overdraft'] or t['never']}",
        f"- {t['low']}: {money(low['balance'])} ({low['date']})", "",
        f"## {t['regular']}", "", t["cols"], "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {_cell(s['party'])} | {money(s['amount'])} | {t['every'][s['months']]} | "
        f"{s['next'] if s['active'] else t['ended']} | {t['sure'][s['confidence']]} | {len(s['evidence'])} |"
        for s in series
    ]
    lines += ["", f"## {t['manual']}", "", t["hint"], "", MANUAL_START, block, MANUAL_END, "",
              f"## {t['daily']}", "", t["day_cols"], "|---|---|---|"]
    lines += [
        f"| {d['date']} | {', '.join(_cell(p['what']) + ' ' + money(p['amount']) for p in d['payments'])} | {money(d['balance'])} |"
        for d in projection["days"] if d["payments"]
    ]
    return "\n".join(lines) + "\n"


def to_ics(account: str, projection: dict) -> str:
    """Expected payments as all-day events for an existing payment calendar.

    The UID depends on account, payment and month, so a repeated import
    updates an entry instead of adding a second one.
    """
    def text(value: str) -> str:
        value = " ".join(value.split())
        for char in "\\;,":
            value = value.replace(char, "\\" + char)
        return value

    def fold(line: str) -> str:
        # RFC 5545: at most 75 octets per line, continuation lines start with a space
        out, size = "", 0
        for char in line:
            width = len(char.encode("utf-8"))
            if size + width > 75:
                out, size = out + "\r\n ", 1
            out, size = out + char, size + width
        return out

    account = mask_ibans_in_text(account) or ""
    stamp = projection["as_of"].replace("-", "")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//accounts-core//forecast//EN"]
    seen: Counter[tuple[str, str]] = Counter()
    for day in projection["days"]:
        for payment in day["payments"]:
            key = (payment["what"], day["date"][:7])
            seen[key] += 1
            uid = hashlib.sha256(f"{account}|{key[0]}|{key[1]}|{seen[key]}".encode()).hexdigest()[:24]
            lines += ["BEGIN:VEVENT", f"UID:{uid}@accounts-core", f"DTSTAMP:{stamp}T000000Z",
                      f"DTSTART;VALUE=DATE:{day['date'].replace('-', '')}",
                      fold(f"SUMMARY:{text(payment['what'])} {payment['amount']:+.2f}"),
                      fold(f"DESCRIPTION:{text(account)}"), "END:VEVENT"]
    return "\r\n".join([*lines, "END:VCALENDAR", ""])
