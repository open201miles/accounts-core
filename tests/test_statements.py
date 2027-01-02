# SPDX-License-Identifier: MIT
"""Statement import tests. All parties, amounts and accounts are invented."""
import io
import zipfile

import pytest

from accounts_core import find_recurring, merge_bookings, read_statement
from accounts_core.accounts import AccountStore

IBAN = "DE00123456780000000001"


def entry(day, amount, sign, name="", *, version="08", status="BOOK", extra="", role="Cdtr", text="", purpose="Example"):
    new = version == "08"
    party = f"<Pty><Nm>{name}</Nm></Pty>" if new else f"<Nm>{name}</Nm>"
    details = f"<TxDtls><RltdPties><{role}>{party}</{role}></RltdPties><RmtInf><Ustrd>{purpose}</Ustrd></RmtInf></TxDtls>"
    return (
        f'<Ntry><Amt Ccy="EUR">{amount}</Amt><CdtDbtInd>{sign}</CdtDbtInd>{extra}'
        f"<Sts>{f'<Cd>{status}</Cd>' if new else status}</Sts><BookgDt><Dt>{day}</Dt></BookgDt>"
        f"<NtryDtls>{details if name else ''}</NtryDtls><AddtlNtryInf>{text}</AddtlNtryInf></Ntry>"
    )


def balance(kind, day, amount, sign="CRDT"):
    return (f"<Bal><Tp><CdOrPrtry><Cd>{kind}</Cd></CdOrPrtry></Tp><Amt Ccy=\"EUR\">{amount}</Amt>"
            f"<CdtDbtInd>{sign}</CdtDbtInd><Dt><Dt>{day}</Dt></Dt></Bal>")


def camt(*parts, version="08", kind="053", iban=IBAN):
    outer, inner = {"053": ("BkToCstmrStmt", "Stmt"), "052": ("BkToCstmrAcctRpt", "Rpt"),
                    "054": ("BkToCstmrDbtCdtNtfctn", "Ntfctn")}[kind]
    return (f'<?xml version="1.0" encoding="UTF-8"?><Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.{kind}.001.{version}">'
            f"<{outer}><{inner}><Acct><Id><IBAN>{iban}</IBAN></Id></Acct>{''.join(parts)}</{inner}></{outer}></Document>").encode()


def short(result):
    return [(b["date"], b["amount"], b["party"]) for b in result["bookings"]]


@pytest.mark.parametrize("version", ["02", "08"])
def test_camt_bookings_and_closing_balance(version):
    data = camt(
        balance("OPBD", "2026-12-01", "500.00"), balance("CLBD", "2026-12-31", "12.34", "DBIT"),
        entry("2026-12-01", "700.00", "DBIT", "Example Rent", version=version),
        entry("2026-12-30", "2000.00", "CRDT", "Example Employer", role="Dbtr", version=version), version=version)
    result = read_statement(data)
    assert short(result) == [("2026-12-01", -700.0, "Example Rent"), ("2026-12-30", 2000.0, "Example Employer")]
    assert result["bookings"][0] | {"purpose": "Example", "currency": "EUR", "account": IBAN} == result["bookings"][0]
    assert result["balances"] == [{"iban": IBAN, "balance": -12.34, "currency": "EUR", "date": "2026-12-31"}]
    assert result["skipped"] == []


def test_camt_returned_debit_keeps_the_other_party_and_the_sign_of_the_bank():
    data = camt(entry("2026-12-03", "60.00", "CRDT", "Example Insurer", extra="<RvslInd>true</RvslInd>"))
    assert short(read_statement(data)) == [("2026-12-03", 60.0, "Example Insurer")]


def test_camt_names_what_it_leaves_out():
    data = camt(entry("2026-12-01", "5.00", "DBIT", "Example Shop"), entry("2026-12-02", "9.00", "DBIT", "X", status="PDNG"),
                entry("2026-12-03", "abc", "DBIT", "X"), entry("someday", "9.00", "DBIT", "X"), kind="052")
    result = read_statement(data)
    assert short(result) == [("2026-12-01", -5.0, "Example Shop")]
    assert result["skipped"] == [
        {"where": "entry 2", "reason": "not booked yet"}, {"where": "entry 3", "reason": "amount not readable"},
        {"where": "entry 4", "reason": "date not readable"}]


def test_booking_without_a_name_is_known_by_its_kind():
    assert short(read_statement(camt(entry("2026-12-31", "4.90", "DBIT", text="Account fee")))) == [
        ("2026-12-31", -4.9, "Account fee")]


def test_balances_fit_the_account_store(tmp_path):
    import sqlite3
    path = tmp_path / "bach.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE bank_accounts(id INTEGER PRIMARY KEY, name, iban, balance, balance_date, updated_at)")
    db.close()
    store = AccountStore(path)
    store.persist_camt_balances(read_statement(camt(balance("CLBD", "2026-12-31", "80.50")))["balances"])
    assert [(a["iban"], a["balance"], a["balance_date"]) for a in store.list_accounts()] == [(IBAN, 80.5, "2026-12-31")]


def test_xml_with_entities_is_refused():
    bomb = b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "x"><!ENTITY b "&a;&a;">]><Document>&b;</Document>'
    with pytest.raises(ValueError, match="document type"):
        read_statement(bomb)


CSV_ONE_PARTY = (
    '"Auftragskonto";"Buchungstag";"Buchungstext";"Verwendungszweck";"Beguenstigter/Zahlungspflichtiger";"Betrag";"Waehrung";"Info"\r\n'
    f'"{IBAN}";"30.12.26";"GEHALT";"Gehalt für Dezember";"Example Employer";"2.000,00";"EUR";"Umsatz gebucht"\r\n'
    f'"{IBAN}";"31.12.26";"LASTSCHRIFT";"Beitrag";"Example Insurer";"-1.234,56";"EUR";"Umsatz vorgemerkt"\r\n'
    f'"{IBAN}";"01.12.26";"DAUERAUFTRAG";"Miete";"Example Rent";"-700,00";"EUR";"Umsatz gebucht"\r\n')
CSV_TWO_PARTIES = (
    f'"Girokonto";"{IBAN}"\n""\n'
    '"Buchungsdatum";"Status";"Zahlungspflichtige*r";"Zahlungsempfänger*in";"Verwendungszweck";"Umsatztyp";"Betrag (€)"\n'
    '"30.12.2026";"Gebucht";"Example Employer";"Me";"Gehalt";"Eingang";"2.000"\n'
    '"02.12.2026";"Gebucht";"Me";"";"Entgelt";"Abschluss";"\u22124,9"\n'
    '"01.12.2026";"Gebucht";"Me";"Example Rent";"Miete";"Ausgang";"-700,00 €"\n')
CSV_ENGLISH = (
    "Booking Date,Partner Name,Type,Payment Reference,Amount (EUR)\n"
    "2026-12-01,Example Rent,Direct Debit,\"Rent, December\",-700.0\n2026-12-30,Example Employer,Income,,\"2,000.00\"\n")
CSV_SIGN_COLUMN = (
    "Buchungstag;Empfänger/Zahlungspflichtiger;Empfänger;Betrag; \n"
    "01.12.2026;;Example Rent;700,00;S\n30.12.2026;;Example Employer;2000,00;H\n")
CSV_DEBIT_CREDIT = (
    "Buchungstag;Begünstigter / Auftraggeber;Soll;Haben\n01.12.2026;Example Rent;-700,00;\n30.12.2026;Example Employer;;2.000,00\n")


@pytest.mark.parametrize("text, encoding, skipped", [
    (CSV_ONE_PARTY, "cp1252", 1), (CSV_TWO_PARTIES, "utf-8-sig", 0), (CSV_ENGLISH, "utf-8", 0),
    (CSV_SIGN_COLUMN, "cp1252", 0), (CSV_DEBIT_CREDIT, "utf-16", 0),
])
def test_csv_layouts(text, encoding, skipped):
    result = read_statement(text.encode(encoding))
    found = [row for row in short(result) if row != ("2026-12-02", -4.9, "Abschluss")]  # a fee without a name
    assert found == [("2026-12-01", -700.0, "Example Rent"), ("2026-12-30", 2000.0, "Example Employer")]
    assert [s["reason"] for s in result["skipped"]] == ["not booked yet"] * skipped


@pytest.mark.parametrize("rows, expected", [
    (("03.12.2026;B;-20,00;70,00", "02.12.2026;A;-10,00;90,00"), 70.0),  # newest first
    (("02.12.2026;A;-10,00;90,00", "03.12.2026;B;-20,00;70,00"), 70.0),
    (("02.12.2026;A;-10,00;90,00", "03.12.2026;B;-20,00;65,00"), None),  # something is missing in between
    (("02.12.2026;A;10,00;110,00", "02.12.2026;B;-10,00;100,00"), None),  # either one can be the last
])
def test_csv_balance_only_if_it_adds_up(rows, expected):
    result = read_statement("\n".join(("Buchungstag;Name;Betrag;Saldo", *rows)).encode())
    assert not result["skipped"]
    assert [b["balance"] for b in result["balances"]] == ([] if expected is None else [expected])
    assert all(b["date"] == "2026-12-03" for b in result["balances"])


@pytest.mark.parametrize("amount, expected", [
    ("1.234,56", 1234.56), ("-1,234.56", -1234.56), ("49,90-", -49.9), ("+12", 12.0), ("1.234", 1234.0),
    ("1.234.567,8", 1234567.8), ("12.345.67", None), ("1,2345", None), ("-5-", None), ("", None), ("5 USD", None),
])
def test_csv_amounts(amount, expected):
    data = f'Datum;Name;Betrag\n01.12.2026;Example;"{amount}"\n02.12.2026;Example;-1,00\n'.encode()
    result = read_statement(data)
    assert [b["amount"] for b in result["bookings"]] == ([-1.0] if expected is None else [expected, -1.0])
    assert result["skipped"] == ([{"where": "line 2", "reason": "amount not readable"}] if expected is None else [])


@pytest.mark.parametrize("data, reason", [
    (b"", "neither"), (b"%PDF-1.7 \x00\x01", "neither"), (b"a;b;c\n1;2;3\n", "neither"),
    (b"Buchungstag;Betrag;Kategorie\n01.12.2026;-1,00;x\n", "no column names the other party; found: Buchungstag, Betrag"),
    (b"Datum;Name;Betrag\n01/12/2026;Example;-1,00\n", "no booking found, 1 entries skipped"),
    (b"<html><body>Login</body></html>", "not a CAMT"), (b"<Document>", "cannot be read"),
    (b'<?xml version="1.0" encoding="UTF-X"?><Document/>', "cannot be read"),
    (camt(entry("2026-12-01", "5.00", "DBIT", "X"), kind="054"), "not a CAMT"), (camt(), "no booking found"),
])
def test_unusable_files_say_why(data, reason):
    with pytest.raises(ValueError, match=reason):
        read_statement(data)


def test_balance_rows_are_no_income():
    data = ("Buchungstag;Zahlungsempfänger;Vorgang;Umsatz;Soll/Haben\n01.12.2026;Example Rent;Miete;700,00;S\n"
            "02.12.2026;Example Employer;Gehalt;2.000,00;H\n01.12.2026;;Anfangssaldo;10.000,00;H\n"
            "02.12.2026;;Endsaldo;11.300,00;H\n")
    result = read_statement(data.encode("cp1252"))
    assert short(result) == [("2026-12-01", -700.0, "Example Rent"), ("2026-12-02", 2000.0, "Example Employer")]
    assert [s["reason"] for s in result["skipped"]] == ["a balance, not a booking"] * 2


@pytest.mark.parametrize("rows, expected", [
    (("49,90;S", "-20,00;S", "5,00;H"), [-49.9, 20.0, 5.0]),  # one minus does not switch the marks off
    (("-49,90;S", "-20,00;S", "5,00;H"), [-49.9, -20.0, 5.0]),  # signed already
])
def test_marks_next_to_signed_amounts(rows, expected):
    data = "\n".join(("Datum;Name;Betrag;Art", *(f"01.12.2026;Example;{row}" for row in rows))).encode()
    assert [b["amount"] for b in read_statement(data)["bookings"]] == expected


def test_amount_left_empty_next_to_debit_and_credit():
    data = b"Buchungstag;Sender;Name;Betrag;Soll;Haben\n01.12.2026;;Example Rent;;-700,00;\n02.12.2026;Example Employer;;;;2.000,00\n"
    assert short(read_statement(data)) == [("2026-12-01", -700.0, "Example Rent"), ("2026-12-02", 2000.0, "Example Employer")]


def test_unsigned_table_is_named():
    data = b"Datum;Name;Betrag\n01.12.2026;Example Rent;700,00\n"
    assert [s["where"] for s in read_statement(data)["skipped"]] == ["column Betrag"]
    assert not read_statement(data.replace(b";700", b";-700"))["skipped"]


def packed(**files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def test_zip_with_overlapping_files(monkeypatch):
    shop, rent = entry("2026-12-01", "5.00", "DBIT", "Example Shop"), entry("2026-12-02", "700.00", "DBIT", "Example Rent")
    data = packed(one=camt(shop, shop), two=camt(shop, shop, rent), note=b"hello")
    result = read_statement(data)
    assert short(result) == [("2026-12-01", -5.0, "Example Shop")] * 2 + [("2026-12-02", -700.0, "Example Rent")]
    assert [s["where"] for s in result["skipped"]] == ["note"]
    with pytest.raises(ValueError, match="cannot be read"):
        read_statement(data[:60] + b"\xff" * 40 + data[100:])
    monkeypatch.setattr("accounts_core.statements._MAX_UNZIPPED", 1000)
    with pytest.raises(ValueError, match="too large"):
        read_statement(data)


def test_second_import_adds_only_what_is_new():
    first = read_statement(camt(entry("2026-12-01", "5.00", "DBIT", "Example Shop")))["bookings"]
    shops = [entry("2026-12-01", "5.00", "DBIT", "EXAMPLE  Shop", version="02")] * 2
    second = read_statement(camt(*shops, entry("2026-12-02", "5.00", "DBIT", "Example Shop", version="02"), version="02"))
    merged = merge_bookings(first, second["bookings"])
    assert [b["date"] for b in merged] == ["2026-12-01", "2026-12-01", "2026-12-02"]
    assert merge_bookings(merged, second["bookings"]) == merged
    other = [b | {"account": "DE00123456780000000002"} for b in first]
    assert len(merge_bookings(first, other)) == 2


def test_imported_bookings_feed_the_forecast():
    days = ("2026-08-03", "2026-09-01", "2026-10-01", "2026-11-02", "2026-12-01")
    found = find_recurring(read_statement(camt(*(entry(d, "700.00", "DBIT", "Example Rent") for d in days)))["bookings"], "2026-12-31")
    assert [(s["party"], s["months"], s["amount"]) for s in found] == [("Example Rent", 1, -700.0)]
