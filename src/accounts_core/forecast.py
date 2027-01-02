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
from functools import cache
from itertools import pairwise

from .accounts import mask_ibans_in_text

# months between two bookings -> accepted distance in days (banking-day shifts included)
_CADENCES = {1: (24, 38), 3: (80, 101), 6: (170, 195), 12: (350, 381)}
_GRACE_DAYS = 10
_RECENT_DAYS = 100  # an unexplained booking is a reason to check for about three months
MANUAL_START = "<!-- manual:start -->"
MANUAL_END = "<!-- manual:end -->"


def _day(value: date | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def _cents(value: float | int | str | Decimal) -> int:
    return int((Decimal(str(value)) * 100).quantize(Decimal(1), ROUND_HALF_UP))


@cache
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


def _due_date(day: date, due: int) -> date | None:
    """The due date a booking on ``day`` belongs to if ``due`` is the agreed day of the month (-1 = last banking day)."""
    if due < 0:
        return day if _from_month_end(day) == -due else None
    booked = _next_banking_day(day)  # some banks book on weekends too
    return next((d for o in (-1, 0) if _next_banking_day(d := _month(booked, o, due)) == booked), None)


def _due_day(days: list[date], choice: Iterable[int] = range(1, 32)) -> int:
    """Day of the month with the most payments due on it when weekends and bank holidays delay the bookings."""
    booked = Counter(d.day for d in days)

    def score(due: int) -> tuple[int, int, int]:
        return len({_due_date(d, due) for d in days} - {None}), booked[due], -due

    return max(choice, key=score)


def _occurrences(anchor: date, months: int, wanted: int, from_end: int = 0) -> Iterable[tuple[str, date]]:
    """Endless ``(month due, booking day)`` from ``anchor``'s month on; ``months`` 0 yields one.

    ``wanted`` is the agreed day of the month. It is cut in a short month only, never carried on from there.
    """
    step = 0
    while True:
        day = _month(anchor, step * months, wanted)
        yield f"{day:%Y-%m}", _nth_from_month_end(day, from_end) if from_end else _next_banking_day(day)
        if not months:
            return
        step += 1


def _latest_run(items: list[tuple[date, int, int]], months: int) -> tuple[list[int], int] | None:
    """Longest chain of bookings in step with ``months``: its positions, and missing plus additional bookings.

    Up to two payments in a row may be missing. Everything after the start of
    the chain that is not part of it counts as additional.
    """
    low, high = _CADENCES[months]
    period = months * 30.44
    # A chain changes the amount only if it has to: a second contract a day later must not take over the first.
    best: list[tuple[int, int, float, int, int]] = []  # length, -changes of amount, -cost, missing, position before
    for i, (day, cents, _) in enumerate(items):
        options = [(1, 0, 0.0, 0, -1)]
        for j in range(i - 1, -1, -1):
            gap = (day - items[j][0]).days
            if gap > high + 2 * period:
                break
            missing = max(round(gap / period) - 1, 0)
            if low <= gap - missing * period <= high:
                length, changes, cost, before, _ = best[j]
                jump = abs(cents - items[j][1]) / max(abs(cents), abs(items[j][1]))
                off = abs(gap - (missing + 1) * period) + 10 * jump
                options.append((length + 1, changes - (cents != items[j][1]), cost - off, before + missing, j))
        best.append(max(options))
    runs = []
    for end, (length, changes, cost, missing, _) in enumerate(best):
        chain, at = [], end
        while at >= 0:
            chain.append(at)
            at = best[at][4]
        chain.reverse()
        start = chain[0]
        odd = missing + len(items) - start - length
        # a run behind unrelated older bookings needs more evidence than a history that fits as a whole
        if odd * 4 <= length and ((odd + start) * 4 <= length or length >= (6 if months == 1 else 3)):
            runs.append((length - odd, changes, cost, chain, odd))
    if not runs:
        return None
    *_, chain, odd = max(runs)
    return chain, odd


def _series(items: list[tuple[date, int, int]], party: str, same_amount: bool) -> dict | None:
    """One series if the bookings fit one cadence, else ``None``. Items are ``(day, cents, index)``."""
    for months in _CADENCES:
        run = _latest_run(items, months)
        if not run:
            continue
        chain, odd = run
        amounts = [items[i][1] for i in chain]
        steady = _steady(*amounts)
        if len(chain) >= (3 if same_amount or months == 1 or not steady else 2):
            break
    else:
        return None
    days = [items[i][0] for i in chain]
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
    _, upcoming = next(iter(_occurrences(anchor, months, usual, from_end)))
    many = len(chain) >= (6 if months == 1 else 3)
    return {
        "party": mask_ibans_in_text(party),
        "months": months,
        "day": -from_end if from_end else usual,
        "amount": amounts[-1] / 100,
        "amount_min": min(amounts) / 100,
        "amount_max": max(amounts) / 100,
        "next": upcoming.isoformat(),
        "confidence": "high" if many and steady and not odd else "medium" if len(chain) > 2 else "low",
        "irregular": odd,
        "evidence": [d.isoformat() for d in days],
        # a debit repeated with a known amount belongs to the series, not to everyday spending
        "bookings": [item[2] for i, item in enumerate(items) if i in chain or item[1] in amounts],
        "anchor": anchor.isoformat(),
    }


def _overdue(series: dict, as_of: date) -> int:
    return (as_of - _day(series["next"])).days


def _punctual(series: dict) -> bool:
    return all(_due_date(_day(d), series["day"]) for d in series["evidence"])


def _same_amount(items: list[tuple[date, int, int]], party: str, as_of: date) -> list[dict]:
    """Series among bookings of one amount: one, or several contracts told apart by their due day."""
    one = _series(items, party, same_amount=True)
    due = _due_day([i[0] for i in items], (*range(1, 32), -1, -2, -3))
    first: dict[date, tuple[date, int, int]] = {}  # one contract is booked once per due date
    rest = []
    for item in items:
        when = _due_date(item[0], due)
        if when and when not in first:
            first[when] = item
        else:
            rest.append(item)
    known = _series(list(first.values()), party, same_amount=True)
    # only the latest booking is off the due day, and too early: the known payment may still come
    early = (known and rest == items[-1:] and items[0][1] < 0 and rest[0][0] < _day(known["next"])
             and _overdue(known, as_of) <= _GRACE_DAYS)
    if one and not one["irregular"] and not early:
        return [one]
    # A due day that explains few of the bookings is a coincidence, as with weekly shopping: it takes a quarter of
    # them, or an eighth and a year without a gap.
    full_year = known and not known["irregular"] and len(known["evidence"]) >= 12
    if len(first) * (8 if full_year else 4) < len(items):
        return [one] if one else []
    more = _same_amount(rest, party, as_of) if known and rest else []
    if more:
        return [known, *more]
    if known and (early or not one or known["irregular"] < one["irregular"]):
        odd = known["irregular"] + len(rest)
        return [known | {"irregular": odd, "confidence": "medium", "bookings": [i[2] for i in items]}]
    return [one] if one else []


def _hidden(items: list[tuple[date, int, int]], found: list[dict], as_of: date) -> bool:
    """Whether a payment that would be a contract on its own is due again in no series of ``found``.

    Such a payment repeats the amount and the due day of one a quarter, half a year or a year before. The series
    that holds both explains it, unless they look like a contract of their own in there, see ``_explains``. What no
    series explains counts up to half dearer too.
    """
    booked = Counter((day, cents) for day, cents, _ in items)
    chains = [
        (s, {i[0]: i[1] for i in items if i[2] in s["bookings"] and i[0].isoformat() in s["evidence"]})
        for s in found
        if s["months"] and not (s["irregular"] and _overdue(s, as_of) > _GRACE_DAYS)  # had gaps before, may go on
    ]
    # A slightly changed price counts as the same amount, among many bookings without a series it is a coincidence.
    covered = {i for s in found for i in s["bookings"]}
    alike = _steady if sum(as_of - d < timedelta(381) for d, _, i in items if i not in covered) <= 12 else int.__eq__
    for months, (low, high) in _CADENCES.items():
        if months == 1:  # a young monthly contract is a booking left over
            continue
        for (day, cents), count in booked.items():
            if (as_of - day).days > high:
                continue
            earlier = [
                (d, c) for d, c in booked if low <= (day - d).days <= high and alike(c, cents) and _same_due_day(d, day)
            ]
            if earlier and count > sum(_explains(s, chain, months, day, cents) for s, chain in chains):
                return True
            if any(booked[d, c] > sum(chain.get(d) == c for _, chain in chains) for d, c in earlier):
                return True  # one of them is left over
    # Booked twice like a contract whose price has changed, left over or in a series whose amount jumps: that may be
    # several contracts. In a shop most bookings have no such counterpart.
    jumps = [s for s in found if s["months"] > 1 and not _steady(_cents(s["amount_min"]), _cents(s["amount_max"]), most=1.5)]
    covered -= {i for s in jumps for i in s["bookings"]}
    rare = [i for i in items if i[2] not in covered and (as_of - i[0]).days <= 2 * 381]
    # What a slower series holds by the amount alone is left over, too. It can be a counterpart, but not outvote one.
    covered -= {
        i for s in found if s["months"] > 1 for d, _, i in items if i in s["bookings"] and d.isoformat() not in s["evidence"]
    }
    # Only a payment at the current price of a running monthly series speaks for itself. Any other one a series holds
    # can still be the counterpart of one left over.
    apart = {
        i for s in found for d, c, i in items if i in s["bookings"]
        and (s["months"] > 1 or _overdue(s, as_of) > _GRACE_DAYS or d.isoformat() not in s["evidence"]
             or not _steady(c, _cents(s["amount"])))
    }
    near = [i for i in items if i[2] not in covered - apart and (as_of - i[0]).days <= 2 * 381]
    alike = {
        i
        for months, (low, high) in _CADENCES.items() if months > 1
        for old in near for new in near
        if low <= (new[0] - old[0]).days <= high and (as_of - new[0]).days <= high
        and _steady(old[1], new[1], most=1.5) and _same_due_day(old[0], new[0])
        for i in (old, new) if i[2] not in covered
    }
    return (4 if len(rare) <= 12 else 2) * len(alike) >= max(len(rare), 1)  # a few purchases must not hide a contract


def _steady(*cents: int, most: float = 1.05) -> bool:
    return max(map(abs, cents)) <= min(map(abs, cents)) * most


def _same_due_day(*days: date) -> bool:
    return any(all(_due_date(day, due) for day in days) for due in (*range(1, 32), -1, -2, -3))


def _explains(series: dict, chain: dict[date, int], months: int, day: date, cents: int) -> bool:
    """Whether the booking on ``day`` and the one like it ``months`` before are just two payments of ``series``."""
    step, (low, high) = series["months"], _CADENCES[months]

    def like(day: date) -> list[date]:
        return [d for d in chain if low <= (day - d).days <= high and _steady(chain[d], chain[day])]

    if months % step or chain.get(day) != cents or not like(day) or round((_day(series["next"]) - day).days / 30.44) % step:
        return False
    prices = [chain[d] for d in sorted(chain) if like(day)[-1] <= d <= day]
    if sorted(prices) not in (prices, prices[::-1]):  # up and down again: contracts taking turns, or a changing bill
        latest = {d: chain[d] for d in chain if d > max(chain) - timedelta(low)}
        if step == 1:
            bill = _steady(*latest.values()) or not all(map(like, latest))
        else:  # an amount not seen before, though the series is long enough
            bill = any(not like(d) and (d - min(chain)).days > high for d in latest)
            days = sorted(chain)  # two contracts taking turns are booked more often than the series is due
            bill = bill and all((b - a).days >= _CADENCES[step][0] for a, b in pairwise(days))
        bill = bill and not series["irregular"]
        return bill and (cents < 0 or prices[0] != cents or min(latest.values()) >= _cents(series["amount"]))
    if not _steady(cents, _cents(series["amount"])) and len(prices) <= months // step:
        return False  # an earlier price and a gap
    off = [d for d in chain if not _due_date(d, series["day"])]
    return day not in off or 2 * sum(_same_due_day(d, day) for d in off) <= len(off)  # most of them on one other day


def _contracts(items: list[tuple[date, int, int]], party: str, as_of: date) -> list[dict]:
    """Contracts of one party in one direction.

    Amounts seen at least three times are a contract each, the other bookings may be one more with a changing price.
    Of these explanations the one with the fewest bookings left over counts. What stays in doubt is never dropped
    but marked with ``check``, and the cautious reading is projected.
    """
    by_amount: dict[int, list[tuple[date, int, int]]] = defaultdict(list)
    for item in items:
        by_amount[item[1]].append(item)
    parts = [s for part in by_amount.values() for s in _same_amount(part, party, as_of)]
    running = [s for s in parts if _overdue(s, as_of) <= _GRACE_DAYS]
    options = []
    for own in (None, *running):  # the running contract the other bookings belong to, as its earlier or new price
        others = [s for s in running if s is not own]
        taken = {i for s in others for i in s["bookings"]}
        free = [i for i in items if i[2] not in taken]
        rest = _series(free, party, same_amount=False)
        if rest and own and rest["amount"] == own["amount"]:  # the earlier price must not bring another due day
            rest |= {key: own[key] for key in ("months", "day", "next", "anchor")}
        if rest or not own:
            found = [*others, rest] if rest else others
            left = len(items) - len({i for s in found for i in s["bookings"]})
            options.append((left, sum(s["irregular"] for s in found), len(found), len(options), own, rest, free, found))
    *_, own, rest, free, found = min(options, key=lambda o: o[:4])
    outflow = items[0][1] < 0
    # A booking before the due day may be the known payment or the first one of a second contract: until the known
    # payment is overdue both are projected, of two incomes only the known one.
    if rest and not own:  # a price seen less than three times: what was known before the latest booking?
        own = _series([i for i in free if i[0] < _day(rest["evidence"][-1])], party, same_amount=False)
        if own and (_overdue(own, as_of) > _GRACE_DAYS or not _punctual(own)):
            own = None
    doubt = bool(rest and own) and own["evidence"][-1] < rest["evidence"][-1] < own["next"]
    if doubt:
        new = found.pop()
        found.append(own)
        if outflow:
            found.append(new | {"evidence": new["evidence"][-1:], "confidence": "low"})
    covered = {i for s in found for i in s["bookings"]}
    found += [s for s in parts if not covered & set(s["bookings"])]
    covered = {i for s in found for i in s["bookings"]}
    for part in by_amount.values():  # booked only twice, but like a contract: it may be due again
        pair = _series(part, party, same_amount=False) if outflow and len(part) == 2 else None
        if pair and not covered & set(pair["bookings"]) and _punctual(pair):
            found.append(pair)
            doubt = len(found) > 1
    since = as_of - timedelta(_RECENT_DAYS)
    recent = {i[2] for i in items if i[0] > since}
    settled = {i for s in parts if len(s["evidence"]) > 3 or _punctual(s) for i in s["bookings"]}
    check = (
        doubt
        or _hidden(items, found, as_of)
        or len(recent) > sum(_day(d) > since for s in found for d in s["evidence"])  # a booking left over
        or (len(found) > 1 and not recent <= settled)  # whose new price is it?
        or any(s["irregular"] > 1 for s in found)
        or (not outflow and any(s["irregular"] for s in found))  # two slower incomes look like one with gaps
        or (not outflow and any(  # or like one without: only one of them may have risen
            s["months"] in (3, 6) and i[2] in s["bookings"] and i[0] > as_of - timedelta(381) and i[1] < _cents(s["amount"])
            for s in found for i in items
        ))
        or any(  # neither the amount nor the due day is steady: two slower contracts taking turns look like that
            s["months"] > 1 and not _steady(_cents(s["amount_min"]), _cents(s["amount_max"]))
            and not _same_due_day(*map(_day, s["evidence"])) for s in found
        )
        or (len({s["amount"] for s in found}) < len(found) and any(s["irregular"] for s in found))  # told apart by day only
    )
    for series in found:
        series["check"] = check
        # unexplained bookings may be the new price of a contract that seems to have ended
        series["active"] = _overdue(series, as_of) <= (_RECENT_DAYS if check and outflow else _GRACE_DAYS)
    return found


def _unclear(items: list[tuple[date, int, int]], party: str, as_of: date) -> list[dict]:
    """A note instead of a series: one amount three times within a year, three incomes or a hidden contract."""
    year = [i for i in items if i[0] > as_of - timedelta(365)]
    often = len(year) > 2 and (year[0][1] > 0 or max(Counter(i[1] for i in year).values()) > 2)
    if not often and not _hidden(items, [], as_of):
        return []
    year = year or items
    amounts = [i[1] / 100 for i in year]
    return [{
        "party": mask_ibans_in_text(party), "months": 0, "day": 0, "amount": amounts[-1], "amount_min": min(amounts),
        "amount_max": max(amounts), "next": None, "confidence": "low", "irregular": 0,
        "evidence": [i[0].isoformat() for i in year], "bookings": [], "anchor": None, "check": True, "active": False,
    }]


def find_recurring(bookings: Iterable[dict], as_of: date | str) -> list[dict]:
    """Monthly, quarterly, half-yearly and yearly payments in ``bookings`` up to ``as_of``.

    Bookings are grouped by party and direction; one party can have several
    contracts. ``active`` is false once a payment is overdue by more than ten
    days; such series are reported but never projected. ``irregular`` counts
    missing and additional bookings: up to one in four is accepted and lowers
    the confidence. ``check`` is true if the bookings of the party leave a
    doubt (a second contract or a new price, a booking that fits no series):
    then every payment in question is projected, rather one too many than one
    too few, and a person should look. ``months`` 0 is a note, not a series: the
    party repeats an amount (or pays in) without a clear cadence or may have a
    quarterly to yearly contract that fits no series, nothing is projected and
    its bookings stay in everyday spending. ``id`` names the
    series across imports.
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
        parts = _contracts(items, names[key], as_of) or _unclear(items, names[key], as_of)
        ids: set[str] = set()
        for series in sorted(parts, key=lambda s: (s["evidence"][0], s["amount"])):
            name = "|".join([mask_ibans_in_text(key[0]), "in" if key[1] else "out", str(series["months"])])
            # the amount is part of the id of a later contract only: the first one keeps its id when another one joins
            if name in ids:
                name += f"|{_cents(series['amount'])}"
            if name in ids:  # the same amount once more
                name += f"|{len(ids)}"
            series["id"] = name
            ids.add(name)
        found += parts
    return sorted(found, key=lambda s: (s["next"] or "", s["party"], s["amount"]))


def everyday_per_day(bookings: Iterable[dict], series: Iterable[dict], as_of: date | str, days: int = 90) -> float:
    """Measured everyday spending per day (zero or negative): outflows of the last ``days`` days outside any series.

    With a shorter history the average runs over the days that exist. ``series``
    refers to positions in ``bookings``: pass the same list, in the same order,
    that went into :func:`find_recurring`.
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
    limit, or ``None``. ``check`` names the parties whose series are in doubt:
    show it next to the balance. The ``id`` of a payment stays the same when a later
    import moves the payment to another day.
    """
    as_of, until, series = _day(as_of), _day(until), list(series)
    if until <= as_of:
        raise ValueError("until must be after as_of")
    if everyday > 0 or overdraft < 0:
        raise ValueError("everyday must not be positive and overdraft must not be negative")
    planned = []
    for s in series:
        if s["active"]:
            dates = _occurrences(_day(s["anchor"]), s["months"], max(s["day"], 1), max(-s["day"], 0))
            planned.append((dates, _cents(s["amount"]), s["party"], s["confidence"], s["id"]))
    for m in manual:
        first, months, what = _day(m["date"]), m.get("months", 0), mask_ibans_in_text(m["what"])
        planned.append((_occurrences(first, months, first.day), _cents(m["amount"]), what, "manual",
                        f"manual|{what}|{first}|{months}"))
    seen: Counter[str] = Counter()
    payments: dict[date, list[dict]] = defaultdict(list)
    for dates, cents, what, source, name in planned:
        overdue_possible = source != "manual"
        seen[name] += 1
        for due, day in dates:
            if day > until:
                break
            if day <= as_of:
                if not overdue_possible:
                    continue
                day = _next_banking_day(as_of + timedelta(1))  # expected, not booked yet
                if day > until:
                    break
            payments[day].append({"what": what, "amount": cents / 100, "source": source,
                                  "id": f"{name}|{seen[name]}|{due}"})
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
        "check": sorted({s["party"] for s in series if s["check"]}),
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
        "every": {1: "month", 3: "3 months", 6: "6 months", 12: "year"}, "ended": "no longer seen", "odd": "irregular",
        "check": "please check", "why": "several contracts or a new price are possible, calculated cautiously",
        "unclear": "repeated, but without a clear rhythm: not projected",
        "sure": {"high": "high", "medium": "medium", "low": "low"},
        "manual": "Own entries", "hint": "This table survives the next import. First date, amount, payment, repeat in months (0 = once).",
        "head": "| Date | Amount | Payment | Months |", "daily": "Day by day", "day_cols": "| Day | Payments | Balance |",
    },
    "de": {
        "title": "Monatsblatt", "start": "Ausgangspunkt: {0} am {1}. Dispo {2}. Alltag {3} je Tag.",
        "note": "Alles nach diesem Tag ist eine Schätzung.", "tight": "Wann wird es eng?",
        "zero": "unter 0 ab", "limit": "Dispo reicht nicht ab", "low": "tiefster Stand", "never": "nicht im Zeitraum",
        "regular": "Regelmäßige Zahlungen", "cols": "| Zahlung | Betrag | Alle | Nächste | Sicherheit | Belege |",
        "every": {1: "Monat", 3: "3 Monate", 6: "6 Monate", 12: "Jahr"}, "ended": "nicht mehr gesehen", "odd": "unregelmäßig",
        "check": "bitte prüfen", "why": "mehrere Verträge oder ein neuer Preis möglich, vorsichtig gerechnet",
        "unclear": "wiederholt sich ohne klaren Takt: nicht vorausgerechnet",
        "sure": {"high": "hoch", "medium": "mittel", "low": "niedrig"},
        "manual": "Eigene Einträge", "hint": "Diese Tabelle bleibt beim nächsten Import erhalten. Erstes Datum, Betrag, Zahlung, Wiederholung in Monaten (0 = einmal).",
        "head": "| Datum | Betrag | Zahlung | Monate |", "daily": "Tag für Tag", "day_cols": "| Tag | Zahlungen | Stand |",
    },
}


def _cell(text: str) -> str:
    # third parties write the booking text: it must not open a comment and pose as a marker of the manual block
    return " ".join(text.replace("|", "/").replace("<!--", "<! --").split())


def monthly_sheet(
    account: str, projection: dict, series: Iterable[dict], previous: str | None = None, lang: str = "de", currency: str = "EUR"
) -> str:
    """Markdown sheet for one account; the hand-written block of ``previous`` is carried over unchanged."""
    t, series = _TEXT[lang], list(series)

    def money(value: float) -> str:
        return f"{value:.2f} {currency}"

    unclear = sorted({_cell(s["party"]) for s in series if not s["months"]})
    series = [s for s in series if s["months"]]
    low = projection["lowest"]
    block = _manual_block(previous) or t["head"] + "\n|---|---|---|---|"
    lines = [
        f"# {t['title']} {_cell(mask_ibans_in_text(account) or '')}", "",
        t["start"].format(money(projection["balance"]), projection["as_of"], money(projection["overdraft"]),
                          money(projection["everyday"])) + " " + t["note"], "",
        f"## {t['tight']}", "",
        f"- {t['zero']}: {projection['below_zero'] or t['never']}",
        f"- {t['limit']}: {projection['below_overdraft'] or t['never']}",
        f"- {t['low']}: {money(low['balance'])} ({low['date']})",
        *(f"- **{t['check']}**: {party} ({t['why']})" for party in sorted({_cell(s["party"]) for s in series if s["check"]})),
        *([f"- **{t['check']}** ({t['unclear']}): {', '.join(unclear)}"] if unclear else []), "",
        f"## {t['regular']}", "", t["cols"], "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {_cell(s['party'])} | {money(s['amount'])} | {t['every'][s['months']]} | "
        f"{s['next'] if s['active'] else t['ended']} | {t['sure'][s['confidence']]}{', **' + t['check'] + '**' if s['check'] else ''} | "
        f"{len(s['evidence'])}{', ' + str(s['irregular']) + ' ' + t['odd'] if s['irregular'] else ''} |"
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

    The UID depends on account, series and the month a payment is due, not on
    the booking day or the amount, so a repeated import updates an entry instead
    of adding a second one.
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
    for day in projection["days"]:
        for payment in day["payments"]:
            uid = hashlib.sha256(f"{account}|{payment['id']}".encode()).hexdigest()[:24]
            lines += ["BEGIN:VEVENT", f"UID:{uid}@accounts-core", f"DTSTAMP:{stamp}T000000Z",
                      f"DTSTART;VALUE=DATE:{day['date'].replace('-', '')}",
                      fold(f"SUMMARY:{text(payment['what'])} {payment['amount']:+.2f}"),
                      fold(f"DESCRIPTION:{text(account)}"), "END:VEVENT"]
    return "\r\n".join([*lines, "END:VCALENDAR", ""])
