<img src="assets/banner.png" width="100%" alt="accounts-core banner">

# accounts-core

[English](README.md) | [Deutsch](README_de.md)

<p align="center">
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/version-0.1.4-blue.svg" alt="Version 0.1.4"></a>
  <a href="https://github.com/open201miles/accounts-core/actions/workflows/ci.yml"><img src="https://github.com/open201miles/accounts-core/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/Mitwirken-Willkommen-brightgreen.svg" alt="Mitwirken: Willkommen"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue.svg" alt="Python"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg" alt="Platform"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/badge/code%20style-ruff-000000.svg" alt="Code style: ruff"></a>
  <a href="https://github.com/ellmos-ai"><img src="https://img.shields.io/badge/ecosystem-ellmos--ai-informational.svg" alt="Ecosystem ellmos-ai"></a>
  <a href="https://github.com/open-bricks"><img src="https://img.shields.io/badge/umbrella-open--bricks-informational.svg" alt="Umbrella open-bricks"></a>
  <a href="llms.txt"><img src="https://img.shields.io/badge/LLM-llms.txt-blueviolet.svg" alt="LLM Context"></a>
  <a href="NOTICE"><img src="https://img.shields.io/badge/attribution-NOTICE-blue.svg" alt="Attribution: NOTICE"></a>
  <a href="THIRD_PARTY_LICENSES.txt"><img src="https://img.shields.io/badge/Drittanbieter--Lizenzen-Text--Begleitdatei-blue.svg" alt="Drittanbieter-Lizenzen Text-Begleitdatei"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="License: MIT"></a>
</p>

Neutraler Fachkern für die Konten- und Kontostand-Domäne. Welle 1 liefert Bankkonten-CRUD,
CAMT-Salden-Import und eine **privacy-sichere, read-only Transit-Projektion** für nachgelagerte
Konsumenten (z. B. OCEAN).

Aus [BACH](https://github.com/ellmos-ai/bach) extrahiert, damit BACH und OCEAN dieselben
Kontodaten über eine Implementierung lesen, statt dass BACH eine zweite, auseinanderdriftende
Kopie hält (Welle 1 des Konten-Domänenschnitts). Gleiches Welle-1-Muster wie
[assistant-core](https://github.com/ellmos-ai/assistant-core).

## Inhaltsverzeichnis

- [1. Hauptmerkmale](#hauptmerkmale)
- [2. Visuelle Architektur](#visuelle-architektur)
- [3. Sequenz-Lebenszyklus](#sequenz-lebenszyklus)
- [4. Zielgruppen & Auffindbarkeit](#zielgruppen--auffindbarkeit)
- [5. Eigenschaften im Überblick](#vergleichsmatrix--alternativen)
- [6. Vertrag & Domänengrenzen](#vertrag--domaenengrenzen)
- [7. Datenschutz: Strikte Allowlist-Projektion](#datenschutz-allowlist-projektion)
- [8. Governance & Laufzeit-Invarianten](#governance--laufzeit-invarianten)
- [9. Installation](#installation)
- [10. Schnellstart & Anwendungsbeispiele](#schnellstart--anwendungsbeispiele)
- [11. CAMT-Saldenverarbeitung](#camt-salden-verarbeitung)
- [12. Sichere Transit-Publisher-Spezifikation](#transit-publisher-spezifikation)
- [13. Geschwisterwerkzeuge & Ökosystem](#geschwisterwerkzeuge--oekosystem)
- [14. Drittanbieter-Lizenzen & Transparenz](#drittanbieter-lizenzen--transparenz)
- [15. Repository-Struktur](#repository-struktur)
- [16. Entwicklung & Testmatrix](#entwicklung--testmatrix)
- [17. Sicherheitsrichtlinie & Kontakt](#sicherheitsrichtlinie--kontakt)
- [18. Gesetzlicher Hinweis & Haftungsbeschränkung](#gesetzlicher-hinweis--haftungsbeschraenkung)

---

<a id="sec-01"></a><a id="hauptmerkmale"></a>
## Hauptmerkmale

- **Einheitlicher Datenkanon:** Arbeitet direkt auf der bestehenden SQLite-Tabelle `bank_accounts` des Konsumenten; legt keine eigenen Tabellen an und verwaltet keine Migrationen.
- **Idempotenter CAMT-Saldenimport:** Verarbeitet vor-geparste Salden-Dictionaries, gleicht Konten über normalisierte IBANs ab und liefert deterministische deutsche Statusmeldungen (`aktualisiert`, `unverändert`).
- **Strikte Allowlist-Transitprojektion:** Exportiert exakt 5 bereinigte Felder (`name`, `account_type`, `balance`, `balance_date`, `iban_masked`) und schließt Datenlecks konstruktionsbedingt aus.
- **Garantierte IBAN-Maskierung:** Bank-Stammdaten (Kontonummer, BIC, Bankname, Kontoinhaber) verlassen niemals die Modulgrenze; IBANs werden auf die letzten 4 Zeichen maskiert.
- **100% Local-First & Zero Egress:** Keine Netzwerkaufrufe, keine Sockets, keine Telemetrie. Reine Ausführung über die Python-Standardbibliothek im Benutzermodus (`RunAsInvoker`).
- **Auszug-Import:** Liest Buchungen und Schlusssalden aus der Datei, die du bei der Bank herunterlädst (CAMT.053/052 oder CSV), nennt alles Ausgelassene und erkennt schon importierte Buchungen wieder. Keine Bankverbindung.
- **Kontovorschau:** Leitet aus importierten Buchungen wiederkehrende Zahlungen ab, rechnet den Kontostand Tag für Tag voraus und schreibt ein Monatsblatt, dessen eigene Einträge den nächsten Import überstehen.
- **Unveränderliche Quell-Isolation:** Quell-Datenbanken werden beim Publizieren explizit mit `mode=ro` geöffnet; Quelle, Projektion und Checkpoint müssen 3 disjunkte Pfade sein.

---

<a id="sec-02"></a><a id="visuelle-architektur"></a>
## Visuelle Architektur

```mermaid
flowchart TD
    subgraph S1["1. Konsumenten-Datenbank (Local-First)"]
        DB[("SQLite-Datenbank (z. B. bach.db)")]
        BA["bank_accounts Tabelle (Bestehendes Schema)"]
        DB --- BA
    end

    subgraph S2["2. accounts-core Domänengrenze"]
        AS["AccountStore (CRUD & Abfrage-Engine)"]
        CP["CAMT-Salden-Import (Idempotent)"]
        TR["to_transit_row() (Strikte 5-Felder-Allowlist)"]
    end

    subgraph S3["3. Sichere Transit-Projektion (Read-Only)"]
        TP["publish_transit_projection()"]
        SNAP[("Transit SQLite Snapshot (mode=ro)")]
        CHK["Publisher Checkpoint JSON"]
    end

    subgraph S4["4. Nachgelagerte Konsumenten"]
        OC["OCEAN (Persönlicher Finanz-Assistent)"]
        STS["sqlite-transit-sync (Offline-Sync-Engine)"]
        AI["KI-Agenten & CLI-Werkzeuge"]
    end

    BA -->|"Direkte SQLite-Verbindung"| AS
    AS -->|"Geparste Salden-Dicts"| CP
    AS -->|"Rohzeilen (inkl. PII & Bankdaten)"| TR
    TR -->|"Allowlist: name, type, balance, date, iban_masked"| TP
    TP -->|"Atomarer Snapshot-Schreibvorgang"| SNAP
    TP -->|"Zustand aktualisieren"| CHK
    SNAP -->|"Nur-lesende Abfrage"| OC
    SNAP -->|"Verschlüsselter Transit"| STS
    SNAP -->|"Lokale sichere Abfrage"| AI
```

### ASCII-Architektur-Topologie (Vier-Sichten-Projektion)

```text
========================================================================================
                     accounts-core: Vier-Sichten Architektur-Topologie
========================================================================================

[SICHT 1: KONSUMENTEN-DATENKANON & LOCAL-FIRST SPEICHERUNG]
  +----------------------------------------------------------------------------------+
  | Konsumenten-SQLite-Datenbank (z. B. bach.db, var/data/finance.db)                |
  | - Tabelle: bank_accounts (bestehendes Konsumenten-Schema; 0 eigene Tabellen)     |
  | - Null Migrations-Footprint: passt sich dynamisch an vorhandene Spalten an       |
  | - Multi-OS-Kompatibilität: Windows NTFS, Linux ext4/tmpfs, macOS APFS            |
  +----------------------------------------------------------------------------------+
                                           |
                                           | (Direkte unprivilegierte stdlib sqlite3-Verbindung)
                                           v
[SICHT 2: DOMÄNEN-ENGINE-KERN & IDEMPOTENTE SALDEN-VERARBEITUNG]
  +----------------------------------------------------------------------------------+
  | AccountStore (CRUD & Konten-Lebenszyklus-Engine)                                 |
  | - create_account(), list_accounts(), update_account(), delete_account()          |
  | - normalize_iban(): deterministische Bereinigung von Leerzeichen & Groß-/Klein.  |
  | - persist_camt_balances(): idempotente Saldenaktualisierung via CAMT.052/CAMT.053|
  |   Liefert deterministische deutsche Statusmeldungen: 'aktualisiert', 'unverändert'|
  +----------------------------------------------------------------------------------+
                                           |
                                           | (Rohzeilen-Filterung über strikte Einschlussliste)
                                           v
[SICHT 3: DATENMINIMIERUNG & ALLOWLIST-TRANSIT-PROJEKTION]
  +----------------------------------------------------------------------------------+
  | to_transit_row() / transit_projection() (Strikte 5-Felder-Allowlist-Grenze)      |
  | - Explizite Felder: name, account_type, balance, balance_date, iban_masked       |
  | - Garantierte IBAN-Maskierung: ****3000 (letzte 4 Zeichen erhalten, Rest maskiert)|
  | - Null PII- / Bank-ID-Abfluss: BIC, Bankname, Kontonummer, Notizen ausgeschlossen|
  | - Nicht-erweiterbare Allowlist: neu hinzugefügte Spalten lecken niemals durch    |
  +----------------------------------------------------------------------------------+
                                           |
                                           | (Temporäre Bereitstellung & atomares Rename)
                                           v
[SICHT 4: DOWNSTREAM-NUTZUNG & ZERO-EGRESS SICHERHEITSPERIMETER]
  +----------------------------------------------------------------------------------+
  | publish_transit_projection() -> Isolierte Read-Only SQLite-Snapshot (mode=ro)    |
  | - Konsument: OCEAN (Lokaler persönlicher Finanz-Begleiter)                       |
  | - Transport: sqlite-transit-sync (Verschlüsselte Offline-Peer-Synchronisation)   |
  | - Integration: Autonome KI-Agenten (Claude, Codex, Antigravity) & CLI-Werkzeuge  |
  | - Perimeter: 100% Local-First, Zero Egress, RunAsInvoker Standard-Benutzerrechte |
  +----------------------------------------------------------------------------------+
========================================================================================
```

---

<a id="sec-03"></a><a id="sequenz-lebenszyklus"></a>
## Sequenz-Lebenszyklus

```mermaid
sequenceDiagram
    autonumber
    actor Consumer as "Konsumenten-App (z. B. BACH)"
    participant Core as "accounts-core (AccountStore)"
    participant DB as "Konsumenten-SQLite-DB"
    participant Transit as "Transit-Snapshot (JSON / SQLite)"
    actor Observer as "Nachgelagerter Leser (OCEAN / Agent)"

    Consumer->>Core: "AccountStore(db_path)"
    Core->>DB: "Verbindung zu SQLite (bestehende bank_accounts Tabelle)"

    rect rgb(240, 248, 255)
    Note over Consumer,DB: "CAMT-Saldenaktualisierung"
    Consumer->>Core: "persist_camt_balances(balances)"
    Core->>DB: "Bestehendes Konto über normalisierte IBAN suchen"
    Core->>DB: "UPDATE bank_accounts SET balance = ?, balance_date = ?"
    DB-->>Core: "Betroffene Zeilen"
    Core-->>Consumer: "Deutscher Statusbericht (z. B. 'aktualisiert', 'unverändert')"
    end

    rect rgb(245, 255, 245)
    Note over Core,Observer: "Sichere Transit-Projektion (INV-ACC-02 & INV-ACC-03)"
    Consumer->>Core: "publish_transit_projection(source_db, dest_path, checkpoint)"
    Core->>DB: "Quelldatenbank mit mode=ro öffnen"
    Core->>Core: "to_transit_row(): Strikte 5-Felder-Allowlist filtern & IBAN maskieren"
    Core->>Transit: "Atomare Snapshot-Datei schreiben"
    Core->>Transit: "Publisher-Checkpoint festhalten"
    Transit-->>Observer: "Bereinigte Konten abfragen (0 unmaskierte PII / 0 Bankkennungen)"
    end
```

---

<a id="sec-04"></a><a id="zielgruppen--auffindbarkeit"></a>
## Zielgruppen & Auffindbarkeit

| Persona-ID | Zielgruppe | Primäre Anforderungen & Herausforderungen |
| :--- | :--- | :--- |
| `[PERSONA-01]` | **FinTech- & Buchhaltungs-Entwickler** | Schlanke, robuste Domänen-Grundbausteine für Bankkonten, Girokonten, Kreditkarten, IBAN-Normalisierung und Saldenverfolgung ohne ORM-Ballast. |
| `[PERSONA-02]` | **Privacy-by-Design & Local-First Architekten** | Bereitstellung von Kontoinformationen für Benutzeroberflächen, Caches oder Partnersysteme ohne Weitergabe vertraulicher PII oder Bank-Stammdaten. |
| `[PERSONA-03]` | **CAMT-Bankdaten-Integratoren** | Einlesen von Saldenaktualisierungen aus CAMT-XML-Dateien (camt.052, camt.053) ohne Dubletten oder destruktives Überschreiben. |
| `[PERSONA-04]` | **Autonome KI-Agenten & Tool-Integratoren** | Sichere, deterministische Primitiven für Agentensysteme (Claude Code, Codex, Antigravity, MCP-Server) zur Kontostandsabfrage mit robuster Fehlerbehandlung und Zero-Egress. |

---

<a id="sec-05"></a><a id="vergleichsmatrix--alternativen"></a>
## Eigenschaften im Überblick

| Architektur-Dimension | `accounts-core` (Dieses Modul) | Invarianten-Bezug |
| :--- | :--- | :--- |
| **Schema-Eigentümerschaft** | Keine Eigentümerschaft; nutzt bestehende Konsumententabelle | `INV-ACC-01` |
| **PII- & IBAN-Schutz** | Strikte 5-Felder-Allowlist & garantierte IBAN-Maskierung | `INV-ACC-02`, `INV-ACC-03` |
| **Netzwerkperimeter** | 100% Local-First, null Netzwerkaufrufe | `INV-ACC-04` |
| **Quell-Isolation** | Expliziter `mode=ro` Lesezugriff beim Export | `INV-ACC-05` |
| **Snapshot-Export** | Atomare Bereitstellung & Rename auf Dateisystemebene | `INV-ACC-06` |
| **CAMT-Aktualisierungslogik** | Idempotente Zuordnung über normalisierte IBAN | `INV-ACC-07` |
| **Fehlerbehandlung** | Typisierte Ausnahmen der Standardbibliothek | `INV-ACC-08` |
| **Rechtemodell** | `RunAsInvoker` (unprivilegierter Benutzermodus) | `INV-ACC-09` |
| **Laufzeit-Abhängigkeiten** | Null externe Abhängigkeiten (100% Python-Stdlib) | `INV-ACC-04` |
| **Sicherheitsgovernance** | Angestrebte 48h-Reaktionszeit & Advisory-Prozess | `INV-ACC-10` |

---

<a id="sec-06"></a><a id="vertrag--domaenengrenzen"></a>
## Vertrag & Domänengrenzen

- **Einheitlicher Datenkanon:** `AccountStore` erhält den SQLite-Pfad des Konsumenten (BACH: `bach.db`)
  und operiert auf der existierenden Tabelle `bank_accounts`. Es werden keine Tabellen angelegt und keine
  eigenen Datenbestände vorgehalten.
- **Kein UI-Toolkit, kein HTTP, kein Dateizugriff:** Konsumenten binden Endpunkte gegen diese API an und
  übergeben `persist_camt_balances` bereits geparste Salden-Dictionaries (Format von BACHs
  `CamtParser.parse_balances()` und der `balances` aus `read_statement`). `read_statement` bekommt die Bytes
  einer Datei und speichert nichts.
- **Identisches Verhalten wie in BACH:** Jedes SQL-Statement entspricht exakt dem vor der Extraktion
  ausgeführten Code; lediglich der Aufrufumfang wurde modularisiert.
- **`credits` (Kredite) gehört nicht zu Welle 1:** Eine verwandte, aber eigenständige Domäne gemäß Analyse;
  eine Anbindung erfolgt bei Bedarf in einer späteren Phase.

---

<a id="sec-07"></a><a id="datenschutz-allowlist-projektion"></a>
## Datenschutz: Strikte Allowlist-Projektion

`AccountStore.transit_projection()` liefert **ausschließlich** `name`, `account_type`, `balance`,
`balance_date` und `iban_masked` (die letzten 4 Zeichen sichtbar, der Rest durch `*` maskiert). Keine
Kontonummer, keine BIC, kein Bankname, kein Inhabername, keine Notizen -- und entscheidend: **kein
nachträglich zu `bank_accounts` hinzugefügtes Feld kann versehentlich nach außen dringen**:
`to_transit_row()` baut das Ergebnis ausschließlich durch explizite Nennung der fünf erlaubten Felder
auf, niemals durch Entfernen von Schlüsseln aus der Quellzeile. Eine Denylist vergisst die nächste
Spalte; eine Allowlist kann dies nicht.

---

<a id="sec-08"></a><a id="governance--laufzeit-invarianten"></a>
## Governance & Laufzeit-Invarianten

Das Paket `accounts-core` erzwingt 10 architektonische Invarianten:

| Invariante | Bezeichnung | Spezifikation & Sicherheitsgarantie |
|---|---|---|
| `INV-ACC-01` | Zero Database Ownership | `AccountStore` legt keine Tabellen an und verwaltet keine Migrationen; arbeitet ausschließlich auf der bestehenden SQLite-Tabelle `bank_accounts`. |
| `INV-ACC-02` | Strict Allowlist Transit Projection | Die Transit-Projektion exportiert exakt 5 Felder: `name`, `account_type`, `balance`, `balance_date`, `iban_masked`. Konstruktionsbedingt lecksicher. |
| `INV-ACC-03` | Masked IBAN Guarantee | Unmaskierte IBAN-Strings verlassen die Modulgrenze bei Transit-Projektionen niemals; auf die letzten 4 Zeichen maskiert (`****3000`). |
| `INV-ACC-04` | Pure Local-First & Zero Egress | Keine Netzwerkaufrufe, keine Sockets, keine Telemetrie. Reine Ausführung über die Python-Standardbibliothek im Benutzermodus (`RunAsInvoker`). |
| `INV-ACC-05` | Immutable Source Isolation | Quell-Datenbanken werden beim Publizieren explizit mit `mode=ro` geöffnet. Quelle, Ziel und Checkpoint müssen 3 disjunkte Pfade sein. |
| `INV-ACC-06` | Atomic Snapshot Publishing | Snapshots werden über temporäre Dateien vorbereitet und atomar umbenannt, um unvollständige Lesevorgänge auszuschließen. |
| `INV-ACC-07` | Idempotent CAMT Balance Ingestion | Salden werden strikt über die normalisierte IBAN zugeordnet; liefert deterministische deutsche UTF-8 Rückmeldungen (`aktualisiert`, `unverändert`). |
| `INV-ACC-08` | Deterministic Fail-Closed Error Handling | Typisierte Ausnahmen (`FileNotFoundError`, `ValueError`) werden bei ungültigen Pfaden oder Schema-Verletzungen ausgelöst; kein stiller Abbruch. |
| `INV-ACC-09` | Unprivileged User-Mode Non-Elevation | Arbeitet streng nach dem `RunAsInvoker`-Prinzip; erfordert keinerlei Administrator- oder Root-Rechte auf allen Plattformen. |
| `INV-ACC-10` | 48h Security Response & 5-Day Triage SLA | Angestrebte Rückmeldung bei Sicherheitsmeldungen innerhalb von 48 Stunden und Triage-Abschluss innerhalb von 5 Werktagen gemäß `SECURITY.md`. |

---

<a id="sec-09"></a><a id="installation"></a>
## Installation

```bash
pip install -e .            # in der Konsumenten-Umgebung
pip install -e ".[dev]"     # inklusive pytest und ruff
```

Python 3.10+, null Laufzeitabhängigkeiten.

### Mit deinem LLM installieren

Kopiere diesen Prompt in deinen Coding-Agenten (Claude Code, Codex, Gemini CLI, Cursor), um `accounts-core` lokal installieren und prüfen zu lassen:

```text
Lies https://github.com/open201miles/accounts-core (README_de.md und llms.txt)
und installiere accounts-core auf meinem System.
1. Prüfe zuerst die Voraussetzungen (Python >= 3.10, null externe Laufzeitabhängigkeiten) und erkläre kurz, was installiert wird.
2. Klone das Repo bzw. führe die empfohlene Installation (`pip install -e .`) in einer isolierten Umgebung (.venv) aus, ohne fremde Projekte oder globale Systempakete ungefragt zu überschreiben.
3. Führe danach einen kurzen Smoke-/Verifikationstest (`python -c "from accounts_core import AccountStore, __version__; print(__version__)"`) aus und zeige mir ein kurzes Nutzungsbeispiel.
```

---

<a id="sec-10"></a><a id="schnellstart--anwendungsbeispiele"></a>
## Schnellstart & Anwendungsbeispiele

```python
from accounts_core import AccountStore

store = AccountStore("/pfad/zu/bach.db")          # oder default_db_path() -> BACH_DB env
account_id = store.create_account("Girokonto", bank_name="Sparkasse", iban="DE89370400440532013000", bic="SPKADE...")
store.list_accounts()
store.update_account(account_id, "Neuer Name", bank_name="Sparkasse")
store.delete_account(account_id)

# CAMT-Import: Übergabe vor-geparster Salden, z. B. read_statement(data)["balances"]
store.persist_camt_balances([{"iban": "DE89370400440532013000", "balance": 1234.56, "currency": "EUR", "date": "2026-09-01"}])

# Nur-lesbare Projektion für nachgelagerte Konsumenten (OCEAN über sqlite-transit-sync)
projection = store.transit_projection()
# -> [{"name": "Girokonto", "account_type": "girokonto", "balance": 1234.56,
#      "balance_date": "2026-09-01", "iban_masked": "****************3000"}]
```

---

### Auszug-Import

```python
from accounts_core import merge_bookings, read_statement

statement = read_statement(uploaded_bytes)                     # CAMT.053/052, eine ZIP davon oder CSV
bookings = merge_bookings(stored, statement["bookings"])       # speichern muss der Konsument
statement["balances"]                                          # passt zu AccountStore.persist_camt_balances
statement["skipped"]                                           # [{"where": "line 4", "reason": "not booked yet"}]
```

- Liest eine Datei, die bei der Bank heruntergeladen wurde. Es gibt keine Bankverbindung, nichts wird gespeichert oder gesendet.
- **CAMT:** Auszüge (053) und Kontoberichte (052), Versionen 02 bis 08. Einzelavise (054) werden abgelehnt, sie wiederholen Buchungen. Das Vorzeichen ist die Wirkung auf das Konto, auch bei Rückbuchungen.
- **CSV:** Es zählt die erste Zeile, die Buchungstag, Betrag und die andere Seite auf Deutsch oder Englisch nennt; darüber darf Beliebiges stehen. Getrennte Spalten für Soll und Haben oder eine Spalte mit `S`/`H` werden verstanden. Daten mit Schrägstrichen werden abgelehnt, weil Tag und Monat nicht zu unterscheiden sind. Der Kontostand kommt nur aus einem laufenden Saldo, der aufgeht.
- **Nichts fällt still weg:** Vorgemerkte und unlesbare Einträge stehen in `skipped`; zeig sie an. Auch eine Tabelle ohne einen einzigen negativen Betrag wird dort genannt. Eine unlesbare Datei löst einen `ValueError` mit Begründung aus.
- Eine Buchung wird an Konto, Währung, Tag, Betrag und Name wiedererkannt; gleiche Zahlungen an einem Tag werden gezählt. **Grenzen:** Schreibt eine Bank einen Namen in der CSV anders als in der CAMT-Datei, zählt die Buchung beim Import beider doppelt. Zwei echte, gleiche Zahlungen eines Tages, die auf zwei Dateien verteilt sind, zählen nur einmal. Stehen in einer Kreditkartenabrechnung Käufe positiv und Erstattungen negativ, werden die Vorzeichen so übernommen. Nennt eine CSV ihr Konto nicht, ist `account` `""`; setze es vor dem Zusammenführen.

---

### Kontovorschau

```python
from accounts_core import (everyday_per_day, find_recurring, monthly_sheet,
                           project_balance, read_manual_entries, to_ics)

bookings = [{"date": "2026-12-01", "amount": -700.0, "party": "Example Rent"}]  # bereits importiert, mehrere Monate
series = find_recurring(bookings, "2026-12-31")
manual = read_manual_entries(old_sheet)                                        # None beim ersten Blatt
result = project_balance(1200.0, "2026-12-31", "2027-03-31", series, manual,
                         everyday=everyday_per_day(bookings, series, "2026-12-31"), overdraft=500)
result["below_zero"], result["below_overdraft"], result["lowest"]
new_sheet = monthly_sheet("Giro", result, series, previous=old_sheet, lang="de")
calendar = to_ics("Giro", result)                                              # für einen vorhandenen Zahlungskalender
```

- Findet monatliche, vierteljährliche, halbjährliche und jährliche Zahlungen mit üblichem Tag, Betrag, Belegen und Sicherheit. Eine monatliche Reihe braucht drei Buchungen; ab vierteljährlich genügen zwei ähnliche, gekennzeichnet als `low`.
- Eine fehlende oder zusätzliche Buchung beendet die Reihe nicht: Bis zu eine von vier wird hingenommen, in `irregular` gezählt, im Blatt gezeigt und nie als `high` eingestuft. Nach einer längeren Pause zählt die jüngste Teilreihe, sobald sie sechs monatliche (sonst drei) Buchungen hat. Was unregelmäßiger ist, wird nicht vorausgerechnet; Ausgaben davon zählen zum Alltag.
- Ein Empfänger kann mehrere Verträge haben. Jeder mindestens dreimal gesehene Betrag ist eine Reihe, eine Ausgabe auch, wenn sie zweimal im Abstand von einem viertel, halben oder ganzen Jahr gebucht ist; die übrigen Buchungen können eine weitere mit wechselndem Preis sein. Bei gleichem Betrag unterscheidet der Fälligkeitstag die Verträge. **Grenzen ohne Hinweis:** Eine vierteljährliche, halbjährliche oder jährliche Zahlung kann übersehen werden, solange sie erst einmal gebucht ist oder erst einmal zu einem Preis, der um mehr als die Hälfte gestiegen oder um mehr als ein Drittel gesunken ist; außerdem, wenn die meisten Buchungen des Empfängers zu keinem Vertrag passen, und selten, wenn mehrere solche Verträge gerade um mehr als 5 % teurer geworden sind oder wenn ein Empfänger zwei gleich teure Verträge mit erst zwei oder drei Buchungen hat und einer davon teurer geworden ist. Nach der Änderung von zwei gleichen Beträgen können der alte und der neue zusammen oder einer doppelt gerechnet werden.
- **Lassen die Buchungen eines Empfängers einen Zweifel, fällt keine Zahlung still weg:** `check` wird an seinen Reihen gesetzt, `result["check"]` nennt den Empfänger, und im Blatt steht „bitte prüfen“. Das geschieht, wenn eine Buchung zu keiner Reihe passt (auch die ersten zwei eines neuen Vertrags, die zum Alltag zählen), wenn neben einem anderen Vertrag ein neuer Betrag auftaucht, wenn eine Buchung vor dem Fälligkeitstag kommt und wenn eine nach einem viertel, halben oder ganzen Jahr wiederholte Zahlung, auch zu einem anderen Preis, in keiner Reihe wieder fällig würde. Bis die bekannte Zahlung überfällig ist, werden dann beide gerechnet, lieber eine Zahlung zu viel als eine zu wenig; von zwei möglichen Einnahmen nur die bekannte. Der Hinweis verschwindet, sobald die Buchungen eindeutig sind, bei einer einzelnen unpassenden Buchung nach etwa 100 Tagen. Bei Zahlungsdiensten mit wechselnden Beträgen kann er bleiben. Genannt wird auch ein Empfänger, bei dem sich ein Betrag innerhalb eines Jahres dreimal wiederholt oder der dreimal eingezahlt hat, ohne dass ein klarer Takt erkennbar ist, und einer mit einer solchen wiederholten Zahlung ohne Reihe: `months` ist dann 0, es wird nichts vorausgerechnet, und seine Buchungen bleiben im Alltag.
- Eine Fälligkeit am 29., 30. oder 31. rückt nur im kurzen Monat nach vorn.
- Die Tage folgen dem TARGET-Bankkalender. Gehälter, die eine feste Zahl von Bankarbeitstagen vor Monatsende kommen, werden erkannt.
- Alles nach dem Ausgangstag ist eine Schätzung. Bei wechselnden Beträgen zählt der letzte; `amount_min` und `amount_max` zeigen die Spanne.
- Die markierte Tabelle im Blatt gehört dem Nutzer und bleibt beim nächsten Import erhalten. Eine unlesbare Zeile führt zu einem Fehler. Dort nichts eintragen, was schon automatisch gefunden wird, sonst zählt es doppelt.
- Es wird nichts gespeichert oder gesendet. Das Blatt enthält Namen und Beträge, der Aufrufer entscheidet, wo es liegt.
- Kalendereinträge behalten ihre UID, wenn sich Tag oder Betrag ändern; ein zweiter Import aktualisiert sie. Hat ein Empfänger mehrere Verträge, unterscheidet sie der Betrag: Ein zweiter Vertrag lässt die Einträge des ersten unverändert, ein neuer Betrag kann dann aber neue Einträge ergeben, und die alten bleiben im Kalender, bis sie dort gelöscht werden. Bei gleichen Beträgen oder solange ein Empfänger mit „bitte prüfen“ gekennzeichnet ist, können einzelne Einträge auch am falschen Tag stehen oder doppelt bleiben.

---

<a id="sec-11"></a><a id="camt-salden-verarbeitung"></a>
## CAMT-Saldenverarbeitung

Konsumenten überführen CAMT-Auszüge (z. B. CAMT.052, CAMT.053) in Roh-Dictionaries und übergeben
diese an `persist_camt_balances()`:

```python
from accounts_core import AccountStore

store = AccountStore("var/data/finance.db")
camt_daten = [
    {
        "iban": "DE89370400440532013000",
        "balance": 5420.50,
        "currency": "EUR",
        "date": "2026-09-15",
    }
]

status_bericht = store.persist_camt_balances(camt_daten)
# Liefert echte deutsche UTF-8 Statusmeldungen:
# [{'iban': 'DE89370400440532013000', 'status': 'aktualisiert', 'balance': 5420.5}]
```

---

<a id="sec-12"></a><a id="transit-publisher-spezifikation"></a>
## Sichere Transit-Publisher-Spezifikation

Welle 3 exportiert die bereinigte Allowlist als eigenständige, geschlossene SQLite-Datei für
`sqlite-transit-sync` und OCEAN. Die Quelldatenbank wird strikt nur-lesend geöffnet; Quelle,
Projektion und Checkpoint müssen drei getrennte Pfade sein.

Quellpfade werden als wörtliche Dateisystempfade behandelt, einschließlich Leerzeichen,
Umlauten, `#` und `%`. Die URI-Kodierung erhält diese Zeichen und den Nur-Lese-Zugriff.

```python
from accounts_core import publish_transit_projection

publish_transit_projection(
    "/pfad/zu/bach.db",
    "/pfad/zu/transit/accounts.sqlite",
    "/pfad/zu/state/accounts-publisher.json",
    publisher_instance="bach-primary",
)
```

Die Ausgabe implementiert `org.ellmos.accounts.balance-projection` v1.0.0 als vollständigen
Ersatz-Snapshot. Konsumenten verifizieren die Datei und ersetzen ihre bisherige Sicht.
Es werden weder interne IDs noch unmaskierte Bankkennungen ausgegeben.

---

<a id="sec-13"></a><a id="geschwisterwerkzeuge--oekosystem"></a>
## Geschwisterwerkzeuge & Ökosystem

`accounts-core` ist ein zentraler Domänen-Baustein innerhalb des `ellmos-ai`- und `open-bricks`-Ökosystems:

| Repository | Rolle im Ökosystem | Integrationspunkt |
|---|---|---|
| [bach](https://github.com/ellmos-ai/bach) | Primäres Finanzmonolith / Konsument | Quelle für Bankkonten (`bach.db`), Auslöser für CAMT-Ingestion |
| [sqlite-transit-sync](https://github.com/open201miles/sqlite-transit-sync) | Offline SQLite-Sync-Engine | Transportiert nur-lesbare Konten-Snapshots zwischen Rechnern |
| [assistant-core](https://github.com/ellmos-ai/assistant-core) | Fachkern für LLM-Assistentenzustände | Geschwisterkern mit identischem Welle-1-Architekturmuster |
| [open-ocean](https://github.com/open201miles/201miles-adaptive-installer) | Lokaler Finanz- und Budget-Begleiter | Nachgelagerter Konsument für bereinigte Snapshots |
| [report-forge](https://github.com/open201miles/report-forge) | Deterministische Reporting-Engine | Generiert Finanzübersichten und Auswertungen |
| [open-bricks](https://github.com/open-bricks) | Dachorganisation für Open-Source | Architektur-Standards, Governance und Paketierung |

---

<a id="sec-14"></a><a id="drittanbieter-lizenzen--transparenz"></a>
## Drittanbieter-Lizenzen & Transparenz

`accounts-core` pflegt eine vollständige Level-1-Software-Stückliste (SBOM) mit null externen Laufzeitabhängigkeiten:

- **Laufzeit-Abhängigkeiten:** 100% reine Python-Standardbibliothek unter PSF-Lizenz 2.0 (`sqlite3`, `pathlib`, `typing`, `dataclasses`, `logging`, `os`, `sys`, `re`, `datetime`). Null externe Wheels oder Pakete.
- **Copyleft-Isolation:** 100% MIT-lizenzierter Code ohne AGPL/GPL-Übertragungen.
- **RunAsInvoker-Zertifizierung:** Läuft vollständig im unprivilegierten Benutzermodus ohne Administratorrechte.
- **Text-Begleitdatei:** Vollständiges Inventar, Invarianten-Matrix und Lizenztexte sind in [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt) dokumentiert.
- Vollständige Lizenztexte siehe [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) und [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).

---

<a id="sec-15"></a><a id="repository-struktur"></a>
## Repository-Struktur

```
accounts-core/
├── src/
│   └── accounts_core/
│       ├── __init__.py            # Öffentliche Modul-Exporte und Paketversion
│       ├── accounts.py            # AccountStore, Transit-Projektion, CAMT-Verarbeitung
│       ├── forecast.py            # Wiederkehrende Zahlungen, Kontostand Tag für Tag, Monatsblatt, Kalenderexport
│       ├── statements.py          # Buchungen und Salden aus CAMT- und CSV-Dateien
│       └── transit_publisher.py   # Atomarer, nur-lesbarer Transit-Snapshot-Publisher
├── tests/
│   ├── test_accounts.py           # Domänentests gegen das exakte BACH-Schema
│   ├── test_forecast.py           # Vorschau-Tests mit erfundenen Daten
│   ├── test_statements.py         # Import-Tests mit erfundenen Dateien
│   ├── test_metadata.py           # Vertragstests für Navigation, Personas, Matrix, SLAs, SBOM
│   └── test_transit_publisher.py  # Snapshot- und Checkpoint-Verifikation
├── .github/
│   ├── workflows/
│   │   ├── auto-assign.yml        # Automatisierte Zuweisung von Pull Requests
│   │   ├── ci.yml                 # Multi-OS Testmatrix (Ubuntu, Windows, macOS x Python 3.10-3.13)
│   │   ├── label-sync.yml         # Label-Synchronisations-Workflow
│   │   ├── stale.yml              # Automatisierte Verwaltung inaktiver Issues und PRs
│   │   └── welcome.yml            # Begrüßung für Erst-Mitwirkende
│   └── labels.yml                 # Standard-Governance-Label-Definitionen
├── CHANGELOG.md                   # Chronologischer Versionsverlauf und Änderungsprotokolle
├── CONTRIBUTING.md                # Beitragsrichtlinien, RunAsInvoker und Qualitäts-Tore
├── LICENSE                        # MIT-Lizenz
├── NOTICE                         # Attribution und open-bricks Dachorganisation
├── README.md                      # Englische Dokumentation mit 18-Punkte-Schnellnavigation
├── README_de.md                   # Deutsche Dokumentation mit 18-Punkte-Schnellnavigation
├── SECURITY.md                    # Sicherheitsrichtlinie mit 48h-Reaktions- und 5-Tage-Triage-SLA
├── THIRD_PARTY_LICENSES.md        # Level 1 SBOM und reines Stdlib-Abhängigkeitsinventar
├── THIRD_PARTY_LICENSES.txt       # Kanonische Level 1 SBOM Text-Begleitdatei
├── TODO.md                        # Aufgabenverwaltung mit STATUS-Tabelle und Release-Gates
├── ellmos-module.v2.json          # Modulmanifest für den ellmos-Katalog
├── llms.txt                       # Maschinenlesbares LLM-Kontextdokument
└── pyproject.toml                 # PEP 621 Paket-Metadaten und Konfiguration
```

---

<a id="sec-16"></a><a id="entwicklung--testmatrix"></a>
## Entwicklung & Testmatrix

```bash
pytest -ra -v
python -m ruff check src tests
python -m compileall -q src tests
```

---

<a id="sec-17"></a><a id="sicherheitsrichtlinie--kontakt"></a>
## Sicherheitsrichtlinie & Kontakt

Sicherheit und Datenschutz haben oberste Priorität:

- **Reaktionsziel:** Wir streben eine erste Rückmeldung auf Sicherheitsmeldungen innerhalb von **48 Stunden** an.
- **Triage-Zielfrist:** Bestätigung des Triage- und Behebungsplans innerhalb von **5 Werktagen**.
- **Sicherheitskontakte:** keine per E-Mail (kein überwachtes Postfach); GitHub Private Vulnerability Reporting oder den detailfreien Ausweichweg aus [`SECURITY.md`](SECURITY.md) nutzen.
- **Vertrauliche Meldung:** Einreichung über [GitHub Security Advisories](https://github.com/open201miles/accounts-core/security/advisories/new).

---

<a id="sec-18"></a><a id="gesetzlicher-hinweis--haftungsbeschraenkung"></a>
## Gesetzlicher Hinweis & Haftungsbeschränkung

Diese Software wird unentgeltlich unter der MIT-Lizenz als Open-Source-Software bereitgestellt. Gemäß den gesetzlichen Bestimmungen des deutschen Schenkungs- und Gefälligkeitsrechts (§ 521 BGB) ist die Haftung bei unentgeltlicher Überlassung auf Vorsatz und grobe Fahrlässigkeit beschränkt. Insbesondere wird keine Gewährleistung für die Eignung für einen bestimmten Zweck oder die Mängelfreiheit übernommen.
