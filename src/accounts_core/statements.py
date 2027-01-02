# SPDX-License-Identifier: MIT
"""Bank statement import: bookings and closing balances from a file the user exported at the bank.

No bank connection, no network, no tables: bytes in, plain dicts out. The
consumer decides where they are stored.

* CAMT.053 and CAMT.052 (ISO 20022 XML, versions 02 to 08), also several files in one ZIP.
* CSV with a header row that names booking day, amount and the other party in German or English.

Nothing is dropped silently: entries that are not booked yet or cannot be read
are listed in ``skipped``, as is a table without any negative amount, and a file without any readable booking or balance
is an error.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from itertools import pairwise
from xml.etree import ElementTree as ET

from .forecast import _cents

_MAX_UNZIPPED = 64 * 1024 * 1024
_IN = {"H", "C", "CRDT", "HABEN", "CREDIT"}
_OUT = {"S", "D", "DBIT", "SOLL", "DEBIT"}
# Header names after _plain(), the preferred one first.
_COLUMNS = {
    "date": ("buchungstag", "buchungsdatum", "buchung", "bookingdate", "datum", "date", "valutadatum", "valuta",
             "wertstellung", "wertstellungsdatum", "valuedate"),
    "amount": ("betrag", "umsatz", "amount"),
    "debit": ("soll", "debit", "lastschrift", "ausgang"),
    "credit": ("haben", "credit", "gutschrift", "eingang"),
    "party": ("beguenstigterzahlungspflichtiger", "namezahlungsbeteiligter", "auftraggeberempfaenger",
              "auftraggeberbeguenstigter", "beguenstigterauftraggeber", "empfaengerauftraggeber", "partnername",
              "zahlungsbeteiligter", "gegenpartei", "name", "counterparty", "partner"),
    "payee": ("zahlungsempfaengerin", "zahlungsempfaenger", "empfaenger", "beguenstigter", "payee"),
    "payer": ("zahlungspflichtiger", "zahlungspflichtige", "auftraggeber", "payer", "sender"),
    "text": ("buchungstext", "umsatztyp", "umsatzart", "vorgang", "type", "transactiontype"),
    "purpose": ("verwendungszweck", "paymentreference", "reference", "description", "purpose"),
    "status": ("status", "info", "state"),
    "currency": ("waehrung", "currency"),
    "account": ("ibanauftragskonto", "auftragskonto"),
    "balance": ("saldonachbuchung", "saldo", "balance", "kontostand"),
}


def read_statement(data: bytes) -> dict:
    """``{"bookings": [...], "balances": [...], "skipped": [...]}`` from the bytes of one exported file.

    A booking has ``date``, ``amount`` (negative = outflow), ``party``,
    ``purpose``, ``currency`` and ``account`` (the IBAN, or ``""`` if the file
    does not name it) and fits ``find_recurring``. Balances have the shape
    ``AccountStore.persist_camt_balances`` takes, the latest one last.
    ``skipped`` lists ``{"where": ..., "reason": ...}``. Raises ``ValueError``
    if the file is not a statement this function can read.
    """
    result: dict = {"bookings": [], "balances": [], "skipped": []}
    files = _unzip(data)
    for name, content in files:
        part: dict = {"bookings": [], "balances": [], "skipped": []}
        try:
            (_camt if content.lstrip(b"\xef\xbb\xbf\xff\xfe\x00 \t\r\n")[:1] == b"<" else _csv)(content, part)
        except ValueError as exc:
            if len(files) == 1:
                raise
            part["skipped"].append({"where": name, "reason": str(exc)})
        result["bookings"] = merge_bookings(result["bookings"], part["bookings"])  # the files of a ZIP may overlap
        result["balances"] += part["balances"]
        result["skipped"] += part["skipped"]
    if not result["bookings"] and not result["balances"]:
        raise ValueError(f"no booking found, {len(result['skipped'])} entries skipped")
    result["balances"].sort(key=lambda b: b["date"])
    return result


def merge_bookings(stored: Iterable[dict], new: Iterable[dict]) -> list[dict]:
    """``stored`` plus the bookings of ``new`` it does not hold yet, by date.

    Files may overlap or be imported twice. Equal payments on one day are
    counted, so two real ones stay two.
    """
    # ponytail: same party name in every export; a bank whose CSV spells it unlike its CAMT file would count twice
    merged = list(stored)
    held = Counter(map(_key, merged))
    for booking in new:
        if held[_key(booking)] > 0:
            held[_key(booking)] -= 1
        else:
            merged.append(booking)
    return sorted(merged, key=lambda b: str(b["date"]))


def _key(b: dict) -> tuple:
    party = " ".join(str(b.get("party") or "").split()).casefold()
    return b.get("account") or "", b.get("currency") or "EUR", str(b["date"])[:10], _cents(b["amount"]), party


def _unzip(data: bytes) -> list[tuple[str, bytes]]:
    if not zipfile.is_zipfile(io.BytesIO(data)):
        return [("", data)]
    files, left = [], _MAX_UNZIPPED
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                if not info.is_dir() and left >= 0:
                    with archive.open(info) as stream:
                        files.append((info.filename, stream.read(left + 1)))
                    left -= len(files[-1][1])
    except Exception as exc:  # damaged or encrypted: zipfile, zlib and lzma each raise their own kind
        raise ValueError("the ZIP file cannot be read") from exc
    if left < 0:
        raise ValueError("the ZIP file is too large")
    return files


def _booking(day: date, cents: int, party: str, text: str, purpose: str, currency: str, account: str) -> dict:
    # Without a name (bank fees, interest) the kind of booking is what repeats.
    return {
        "date": day.isoformat(), "amount": cents / 100, "party": " ".join((party or text).split()),
        "purpose": " ".join(purpose.split()), "currency": currency.strip().upper().replace("€", "EUR") or "EUR",
        "account": account.replace(" ", "").upper(),
    }


# -- CAMT ---------------------------------------------------------------------


class _NoDoctype(ET.TreeBuilder):
    def doctype(self, *_: object) -> None:  # a statement has none; entities could blow up or read files
        raise ValueError("XML with a document type is not accepted")


def _path(path: str) -> str:
    return "/".join("{*}" + tag for tag in path.split("/"))  # the namespace names the version


def _text(node: ET.Element, *paths: str) -> str:
    for path in paths:
        if text := (node.findtext(_path(path)) or "").strip():
            return text
    return ""


def _signed(node: ET.Element) -> int:
    """Cents of ``Amt`` with the sign of ``CdtDbtInd``, which already is the effect on the account for reversals too."""
    text, sign = _text(node, "Amt"), {"CRDT": 1, "DBIT": -1}.get(_text(node, "CdtDbtInd"))
    if sign is None or not re.fullmatch(r"\d{1,15}(\.\d{1,5})?", text):
        raise ValueError("amount not readable")
    return sign * _cents(Decimal(text))


def _camt(content: bytes, result: dict) -> None:
    try:
        root = ET.fromstring(content, ET.XMLParser(target=_NoDoctype()))
    except (ET.ParseError, LookupError) as exc:  # LookupError: unknown encoding
        raise ValueError("the XML file cannot be read") from exc
    statements = [n for path in ("BkToCstmrStmt/Stmt", "BkToCstmrAcctRpt/Rpt") for n in root.findall(_path(path))]
    if not statements:
        raise ValueError("not a CAMT.053 or CAMT.052 statement")
    for statement in statements:
        account = _text(statement, "Acct/Id/IBAN", "Acct/Id/Othr/Id")
        for number, entry in enumerate(statement.findall(_path("Ntry")), 1):
            try:
                if _text(entry, "Sts/Cd", "Sts") not in ("BOOK", ""):
                    raise ValueError("not booked yet")
                result["bookings"].append(_entry(entry, account))
            except ValueError as exc:
                result["skipped"].append({"where": f"entry {number}", "reason": str(exc)})
        # Only the closing balance: an opening or interim one would be taken for the current state.
        closing = [n for n in statement.findall(_path("Bal")) if _text(n, "Tp/CdOrPrtry/Cd") == "CLBD"]
        if closing:
            try:
                result["balances"].append({
                    "iban": account or "UNKNOWN", "balance": _signed(closing[-1]) / 100,
                    "currency": _currency(closing[-1]), "date": _xml_day(closing[-1], "Dt").isoformat(),
                })
            except ValueError as exc:
                result["skipped"].append({"where": "closing balance", "reason": str(exc)})


def _currency(node: ET.Element) -> str:
    amount = node.find(_path("Amt"))
    return (amount.get("Ccy") if amount is not None else "") or "EUR"


def _xml_day(node: ET.Element, *paths: str) -> date:
    text = _text(node, *(f"{p}/{kind}" for p in paths for kind in ("Dt", "DtTm")))
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ValueError("date not readable") from exc


def _entry(entry: ET.Element, account: str) -> dict:
    cents = _signed(entry)
    # In a returned payment the roles are still those of the original one.
    role = "Cdtr" if (cents < 0) != (_text(entry, "RvslInd") in ("true", "1")) else "Dbtr"
    details = entry.findall(_path("NtryDtls/TxDtls"))
    names = {
        _text(d, *(f"RltdPties/{r}/{name}" for r in (role, f"Ultmt{role}") for name in ("Pty/Nm", "Nm")))
        for d in details
    }
    purpose = [n.text or "" for d in details for n in d.findall(_path("RmtInf/Ustrd"))]
    return _booking(
        _xml_day(entry, "BookgDt", "ValDt"), cents,
        names.pop() if len(names) == 1 else "",  # a collective booking has no single other party
        _text(entry, "AddtlNtryInf"), " ".join(purpose), _currency(entry), account,
    )


# -- CSV ----------------------------------------------------------------------


def _plain(header: str) -> str:
    """``Betrag (€)`` -> ``betrag``, ``Zahlungsempfänger*in`` -> ``zahlungsempfaengerin``."""
    text = header.casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    return re.sub(r"[^a-z]", "", re.sub(r"\b(in )?(eur|euro)\b", "", text))


def _amount(text: str) -> int:
    """Cents of ``-1.234,56``, ``1,234.56 EUR`` or ``49,90-``."""
    text = re.sub(r"\s|€|EUR", "", text.replace("\u2212", "-"))
    match = re.fullmatch(r"([+-]?)(\d{1,3}([.,'])\d{3}(?:\3\d{3})*|\d+)(?:([.,])(\d{1,2}))?(-?)", text)
    if not match or (match[1] and match[6]) or (match[3] and match[3] == match[4]):
        raise ValueError("amount not readable")
    cents = int(re.sub(r"\D", "", match[2])) * 100 + int((match[5] or "").ljust(2, "0"))
    return -cents if "-" in (match[1], match[6]) else cents


def _date(text: str) -> date:
    # No slashes: 01/04 is January in one file and April in another.
    if re.match(r"\d{4}-\d\d-\d\d", text):
        return date.fromisoformat(text[:10])
    if match := re.fullmatch(r"(\d\d?)\.(\d\d?)\.(?:20)?(\d\d)", text):
        return date(2000 + int(match[3]), int(match[2]), int(match[1]))
    raise ValueError("date not readable")


def _table(content: bytes) -> tuple[list[list[str]], int, dict[str, int]]:
    """All rows, the position of the header row and the column of each known field."""
    try:
        text = content.decode("utf-16" if content[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", "replace")
    for delimiter in ";,\t":
        try:
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        except csv.Error:
            continue
        for index, row in enumerate(rows[:40]):
            names = [_plain(cell) for cell in row]
            columns = {
                field: names.index(found) for field, known in _COLUMNS.items()
                if (found := next((k for k in known if k in names), None))
            }
            if "date" in columns and ("amount" in columns or {"debit", "credit"} <= columns.keys()):
                if not {"party", "payee", "payer"} & columns.keys():
                    raise ValueError("no column names the other party; found: " + ", ".join(c for c in row if c.strip()))
                return rows, index, columns
    raise ValueError("neither a CAMT file nor a table with a header for booking day and amount")


def _csv(content: bytes, result: dict) -> None:
    rows, head, columns = _table(content)
    above = (cell.replace(" ", "") for row in rows[:head] for cell in row)
    account = next((cell for cell in above if re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", cell)), "")
    width = len(rows[head])
    body = [
        (number, [*(cell.strip() for cell in row), *[""] * (width - len(row))])
        for number, row in enumerate(rows[head + 1:], head + 2) if any(cell.strip() for cell in row)
    ]
    sign = _sign_column([row for _, row in body], columns)
    lines = []
    for number, row in body:
        cells = {field: row[column] for field, column in columns.items()}
        try:
            if re.search(r"vorgemerkt|pending", cells.get("status", ""), re.IGNORECASE):
                raise ValueError("not booked yet")
            if {"anfangssaldo", "endsaldo"} & set(map(_plain, row)):
                raise ValueError("a balance, not a booking")
            if cells.get("amount") or not {"debit", "credit"} <= cells.keys():  # some files fill only one of them
                cents = _amount(cells["amount"])
                if sign is not None:
                    cents *= 1 if row[sign].upper() in _IN else -1
            elif cells["credit"] or cells["debit"]:
                cents = abs(_amount(cells["credit"] or "0")) - abs(_amount(cells["debit"] or "0"))
            else:
                raise ValueError("amount not readable")
            other = "payee" if "payer" not in cells or (cents < 0 and "payee" in cells) else "payer"
            booking = _booking(
                _date(cells["date"]), cents, cells.get("party") or cells.get(other, ""), cells.get("text", ""),
                cells.get("purpose", ""), cells.get("currency", ""), cells.get("account") or account,
            )
        except ValueError as exc:
            result["skipped"].append({"where": f"line {number}", "reason": str(exc)})
            continue
        result["bookings"].append(booking)
        lines.append((booking, cents, cells.get("balance", "")))
    if "amount" in columns and sign is None and lines and all(cents >= 0 for _, cents, _ in lines):
        result["skipped"].append({"where": f"column {rows[head][columns['amount']]}", "reason": "no amount is negative: "
                                  "payments out may have been read as payments in"})
    result["balances"] += _closing(lines)


def _sign_column(rows: list[list[str]], columns: dict[str, int]) -> int | None:
    """Column that marks unsigned amounts as debit or credit (``S``/``H``), whatever its header says."""
    if "amount" not in columns:
        return None
    amount = columns["amount"]
    for column in range(min(map(len, rows), default=0)):
        marks = {(row[column].upper(), bool(re.search("[-\u2212]", row[amount]))) for row in rows if row[amount]}
        if marks and all(mark in _IN | _OUT for mark, _ in marks):
            # A minus on every debit and on no credit: the amounts carry their sign already.
            signed = any(minus for _, minus in marks) and all((mark in _OUT) == minus for mark, minus in marks)
            return None if signed else column
    return None


def _closing(lines: list[tuple[dict, int, str]]) -> list[dict]:
    """The balance after the newest booking, if the running balance adds up and so tells which end is the newest."""
    try:
        rows = [(booking, cents, _amount(text)) for booking, cents, text in lines]
    except ValueError:
        return []
    if len({(b["account"], b["currency"]) for b, _, _ in rows}) != 1:
        return []
    ends = {
        (order[-1][0]["date"], order[-1][2]) for order in (rows, rows[::-1])
        if order[0][0]["date"] <= order[-1][0]["date"] and all(new[2] - new[1] == old[2] for old, new in pairwise(order))
    }
    if len(ends) != 1:
        return []
    (day, cents), booking = ends.pop(), rows[0][0]
    return [{"iban": booking["account"] or "UNKNOWN", "balance": cents / 100, "currency": booking["currency"], "date": day}]
