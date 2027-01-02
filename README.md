<img src="assets/banner.png" width="100%" alt="accounts-core banner">

# accounts-core

[English](README.md) | [Deutsch](README_de.md)

<p align="center">
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/version-0.1.4-blue.svg" alt="Version 0.1.4"></a>
  <a href="https://github.com/open201miles/accounts-core/actions/workflows/ci.yml"><img src="https://github.com/open201miles/accounts-core/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/Contributing-Welcome-brightgreen.svg" alt="Contributing: Welcome"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-blue.svg" alt="Python"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg" alt="Platform"></a>
  <a href="https://github.com/astral-sh/ruff"><img src="https://img.shields.io/badge/code%20style-ruff-000000.svg" alt="Code style: ruff"></a>
  <a href="https://github.com/ellmos-ai"><img src="https://img.shields.io/badge/ecosystem-ellmos--ai-informational.svg" alt="Ecosystem ellmos-ai"></a>
  <a href="https://github.com/open-bricks"><img src="https://img.shields.io/badge/umbrella-open--bricks-informational.svg" alt="Umbrella open-bricks"></a>
  <a href="llms.txt"><img src="https://img.shields.io/badge/LLM-llms.txt-blueviolet.svg" alt="LLM Context"></a>
  <a href="NOTICE"><img src="https://img.shields.io/badge/attribution-NOTICE-blue.svg" alt="Attribution: NOTICE"></a>
  <a href="THIRD_PARTY_LICENSES.txt"><img src="https://img.shields.io/badge/Third--Party%20Licenses-Text%20Companion-blue.svg" alt="Third-Party Licenses Text Companion"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green.svg" alt="License: MIT"></a>
</p>

Neutral domain core for the account and bank-balance domain. Wave 1 ships bank account CRUD,
CAMT balance import, and a **privacy-safe read-only transit projection** for downstream
consumers (e.g. OCEAN).

Extracted from [BACH](https://github.com/ellmos-ai/bach) so that BACH and OCEAN read the same
account data through one implementation instead of BACH owning a second, drifting copy
(wave 1 of the account domain cut). Same wave-1
pattern as [assistant-core](https://github.com/ellmos-ai/assistant-core).

## Table of Contents

- [1. Key Features](#key-features)
- [2. Visual Architecture](#visual-architecture)
- [3. Sequence Lifecycle](#sequence-lifecycle)
- [4. Target Personas & Discoverability](#target-personas--discoverability)
- [5. At a glance](#comparative-matrix--alternatives)
- [6. Contract & Domain Boundaries](#contract--domain-boundaries)
- [7. Privacy: Strict Allowlist Projection](#privacy-allowlist-projection)
- [8. Governance & Runtime Invariants](#governance--runtime-invariants)
- [9. Installation](#installation)
- [10. Quickstart & Usage Guide](#quickstart--usage-guide)
- [11. CAMT Balance Ingestion](#camt-balance-ingestion)
- [12. Safe Transit Publisher Specification](#transit-publisher-specification)
- [13. Sibling Tools & Ecosystem](#sibling-tools--ecosystem)
- [14. Third-Party Licenses & Transparency](#third-party-licenses--transparency)
- [15. Repository Structure](#repository-structure)
- [16. Development & Test Matrix](#development--test-matrix)
- [17. Security Policy & Contact](#security-policy--contact)
- [18. Statutory Notice & Liability Limitation](#statutory-notice--liability-limitation)

---

<a id="sec-01"></a><a id="key-features"></a>
## Key Features

- **Single Data Canon:** Operates directly on the consumer's SQLite database (`bank_accounts` table); creates no tables and manages no migrations.
- **Idempotent CAMT Balance Ingestion:** Consumes pre-parsed balance dictionaries, updates balances by normalized IBAN, and returns deterministic German status reports (`aktualisiert`, `unverändert`).
- **Strict Allowlist Transit Projection:** Projects exactly 5 sanitized fields (`name`, `account_type`, `balance`, `balance_date`, `iban_masked`), eliminating data leakage risks by construction.
- **Guaranteed IBAN Masking:** Bank identifiers (account number, BIC, bank name, holder name) never leave the core boundary; IBAN strings are masked to the last 4 characters.
- **100% Local-First & Zero Egress:** Zero external network calls, zero sockets, zero telemetry. Pure standard library execution in user space (`RunAsInvoker`).
- **Statement Import:** Reads bookings and closing balances from the file exported at the bank (CAMT.053/052 or CSV), names what it leaves out and recognises bookings already imported. No bank connection.
- **Account Forecast:** Derives recurring payments from imported bookings, projects the balance day by day and writes a monthly sheet whose hand-written entries survive the next import.
- **Immutable Source Isolation:** Source database is opened with explicit `mode=ro` during publishing; source, projection, and checkpoint paths must remain strictly distinct.

---

<a id="sec-02"></a><a id="visual-architecture"></a>
## Visual Architecture

```mermaid
flowchart TD
    subgraph S1["1. Consumer Database (Local-First)"]
        DB[("SQLite Database (e.g. bach.db)")]
        BA["bank_accounts Table (Existing Schema)"]
        DB --- BA
    end

    subgraph S2["2. accounts-core Domain Boundary"]
        AS["AccountStore (CRUD & Query Engine)"]
        CP["CAMT Balances Ingestion (Idempotent)"]
        TR["to_transit_row() (Strict 5-Field Allowlist)"]
    end

    subgraph S3["3. Safe Transit Publication (Read-Only)"]
        TP["publish_transit_projection()"]
        SNAP[("Transit SQLite Snapshot (mode=ro)")]
        CHK["Publisher Checkpoint JSON"]
    end

    subgraph S4["4. Downstream Consumers"]
        OC["OCEAN (Personal Finance Companion)"]
        STS["sqlite-transit-sync (Offline Sync Engine)"]
        AI["AI Agents & CLI Tools"]
    end

    BA -->|"Direct SQLite connection"| AS
    AS -->|"Parsed balance dicts"| CP
    AS -->|"Raw rows (with PII & Bank IDs)"| TR
    TR -->|"Allowlist: name, type, balance, date, iban_masked"| TP
    TP -->|"Atomic snapshot write"| SNAP
    TP -->|"Update state"| CHK
    SNAP -->|"Read-only consumption"| OC
    SNAP -->|"Encrypted transit"| STS
    SNAP -->|"Local safe query"| AI
```

### ASCII Architectural Topology (Four-View Projection)

```text
========================================================================================
                      accounts-core: Four-View Architectural Topology
========================================================================================

[VIEW 1: CONSUMER DATA CANON & LOCAL-FIRST STORAGE]
  +----------------------------------------------------------------------------------+
  | Consumer SQLite Database (e.g., bach.db, var/data/finance.db)                    |
  | - Table: bank_accounts (existing consumer schema; accounts-core creates 0 tables)|
  | - Zero Migration Footprint: adapts dynamically to existing columns               |
  | - Multi-OS Compatibility: Windows NTFS, Linux ext4/tmpfs, macOS APFS             |
  +----------------------------------------------------------------------------------+
                                           |
                                           | (Direct unprivileged stdlib sqlite3 connection)
                                           v
[VIEW 2: DOMAIN ENGINE CORE & IDEMPOTENT BALANCE INGESTION]
  +----------------------------------------------------------------------------------+
  | AccountStore (CRUD & Account Lifecycle Engine)                                   |
  | - create_account(), list_accounts(), update_account(), delete_account()          |
  | - normalize_iban(): deterministic whitespace, punctuation & casing stripping     |
  | - persist_camt_balances(): idempotent balance updates via CAMT.052 / CAMT.053    |
  |   Returns deterministic German status feedback: 'aktualisiert', 'unverändert'    |
  +----------------------------------------------------------------------------------+
                                           |
                                           | (Raw row transformation via strict inclusion)
                                           v
[VIEW 3: DATA MINIMIZATION & ALLOWLIST TRANSIT PROJECTION]
  +----------------------------------------------------------------------------------+
  | to_transit_row() / transit_projection() (Strict 5-Field Allowlist Boundary)      |
  | - Explicit Fields: name, account_type, balance, balance_date, iban_masked        |
  | - Guaranteed IBAN Masking: ****3000 (last 4 characters preserved, rest masked)   |
  | - Zero PII / Bank ID Leakage: BIC, bank name, account number, notes excluded     |
  | - Non-Extensible Allowlist: new database columns cannot leak through             |
  +----------------------------------------------------------------------------------+
                                           |
                                           | (Staged temporary file & atomic filesystem rename)
                                           v
[VIEW 4: DOWNSTREAM CONSUMPTION & ZERO-EGRESS SECURITY PERIMETER]
  +----------------------------------------------------------------------------------+
  | publish_transit_projection() -> Closed Read-Only SQLite Snapshot (mode=ro)       |
  | - Consumer: OCEAN (Personal Finance Companion)                                   |
  | - Transport: sqlite-transit-sync (Encrypted offline peer sync)                   |
  | - Integration: Autonomous AI Agents (Claude, Codex, Antigravity) & CLI Tools     |
  | - Perimeter: 100% Local-First, Zero Egress, RunAsInvoker unprivileged execution  |
  +----------------------------------------------------------------------------------+
========================================================================================
```

---

<a id="sec-03"></a><a id="sequence-lifecycle"></a>
## Sequence Lifecycle

```mermaid
sequenceDiagram
    autonumber
    actor Consumer as "Consumer App (e.g. BACH)"
    participant Core as "accounts-core (AccountStore)"
    participant DB as "Consumer SQLite DB"
    participant Transit as "Transit Snapshot (JSON / SQLite)"
    actor Observer as "Downstream Reader (OCEAN / Agent)"

    Consumer->>Core: "AccountStore(db_path)"
    Core->>DB: "Connect to SQLite (existing bank_accounts table)"

    rect rgb(240, 248, 255)
    Note over Consumer,DB: "CAMT Balance Update Flow"
    Consumer->>Core: "persist_camt_balances(balances)"
    Core->>DB: "SELECT existing account by normalized IBAN"
    Core->>DB: "UPDATE bank_accounts SET balance = ?, balance_date = ?"
    DB-->>Core: "Rows affected"
    Core-->>Consumer: "German status report (e.g. 'aktualisiert', 'unverändert')"
    end

    rect rgb(245, 255, 245)
    Note over Core,Observer: "Safe Transit Projection (INV-ACC-02 & INV-ACC-03)"
    Consumer->>Core: "publish_transit_projection(source_db, dest_path, checkpoint)"
    Core->>DB: "Open source database with mode=ro"
    Core->>Core: "to_transit_row(): Filter strict 5-field allowlist & mask IBAN"
    Core->>Transit: "Write atomic snapshot file"
    Core->>Transit: "Record publisher checkpoint"
    Transit-->>Observer: "Query sanitized accounts (0 unmasked PII / 0 bank identifiers)"
    end
```

---

<a id="sec-04"></a><a id="target-personas--discoverability"></a>
## Target Personas & Discoverability

| Persona ID | Target Audience | Primary Needs & Operational Pain Points |
| :--- | :--- | :--- |
| `[PERSONA-01]` | **FinTech & Local Accounting Engineers** | Lightweight, robust domain primitives for bank accounts, checking accounts, credit cards, IBAN normalization, and balance tracking without heavy ORMs. |
| `[PERSONA-02]` | **Privacy-by-Design & Local-First Architects** | Sharing account information with UI components, caching layers, or external services without leaking sensitive PII or full account identifiers. |
| `[PERSONA-03]` | **Multi-Source Banking Data Integrators** | Ingesting bank balance updates from CAMT XML files (camt.052, camt.053) without duplicate records or destructive overwrites. |
| `[PERSONA-04]` | **Autonomous AI Agent & Tool Integrators** | Safe, predictable primitives for agentic systems (Claude Code, Codex, Antigravity, MCP servers) to query financial balances with deterministic error handling and zero risk of network egress or data corruption. |

---

<a id="sec-05"></a><a id="comparative-matrix--alternatives"></a>
## At a glance

| Architectural Dimension | `accounts-core` (This Module) | Invariant Alignment |
| :--- | :--- | :--- |
| **Schema Ownership** | Zero ownership; adapts to existing consumer table | `INV-ACC-01` |
| **PII & IBAN Protection** | Strict 5-field allowlist & guaranteed IBAN masking | `INV-ACC-02`, `INV-ACC-03` |
| **Network Perimeter** | 100% Local-First, zero network egress | `INV-ACC-04` |
| **Source Isolation** | Opened with explicit `mode=ro` during publishing | `INV-ACC-05` |
| **Snapshot Publishing** | Atomic staging & filesystem rename | `INV-ACC-06` |
| **CAMT Update Semantics** | Idempotent matching by normalized IBAN | `INV-ACC-07` |
| **Error Handling** | Typed standard library exceptions | `INV-ACC-08` |
| **Privilege Model** | `RunAsInvoker` (unprivileged user space) | `INV-ACC-09` |
| **Runtime Dependencies** | Zero external dependencies (100% stdlib) | `INV-ACC-04` |
| **Security Governance** | 48h SLA & public advisory workflow | `INV-ACC-10` |

---

<a id="sec-06"></a><a id="contract--domain-boundaries"></a>
## Contract & Domain Boundaries

- **One data canon:** `AccountStore` is handed the consumer's SQLite path (BACH: `bach.db`) and
  works on the existing `bank_accounts` table. It creates no tables and keeps no data of its own.
- **No UI toolkit, no HTTP, no file access:** Consumers wire endpoints against this API and hand
  `persist_camt_balances` already-parsed balance dicts (the shape BACH's `CamtParser.parse_balances()` and
  the `balances` of `read_statement` have). `read_statement` takes the bytes of a file and stores nothing.
- **Behaviour identical to BACH:** Every SQL statement is the one BACH ran before the extraction;
  only the call site moved.
- **`credits` (Kredite) is out of wave 1:** A related but separate domain per the analysis; add it
  in a later wave if a consumer needs it.

---

<a id="sec-07"></a><a id="privacy-allowlist-projection"></a>
## Privacy: Strict Allowlist Projection

`AccountStore.transit_projection()` returns **only** `name`, `account_type`, `balance`,
`balance_date`, and `iban_masked` (last 4 characters, the rest replaced by `*`). No account
number, no BIC, no bank name, no holder name, no notes -- and, critically, **no field that gets
added to `bank_accounts` later leaks through by accident**: `to_transit_row()` builds the result
by naming the five allowed fields explicitly, never by removing keys from the source row. A
denylist forgets the next column someone adds; an allowlist cannot. See
`test_to_transit_row_drops_bank_identifiers_and_unknown_columns` for the regression test.

---

<a id="sec-08"></a><a id="governance--runtime-invariants"></a>
## Governance & Runtime Invariants

The `accounts-core` package enforces 10 architectural invariants:

| Invariant | Title | Specification & Safety Guarantee |
|---|---|---|
| `INV-ACC-01` | Zero Database Ownership | `AccountStore` creates no tables and manages no migrations; operates exclusively on the consumer's existing SQLite `bank_accounts` table. |
| `INV-ACC-02` | Strict Allowlist Transit Projection | Transit projection exports exactly 5 fields: `name`, `account_type`, `balance`, `balance_date`, `iban_masked`. Built by inclusion, eliminating leakage risks. |
| `INV-ACC-03` | Masked IBAN Guarantee | Unmasked IBAN strings never leave the core boundary in transit projections; masked to last 4 characters (`****3000`). |
| `INV-ACC-04` | Pure Local-First & Zero Egress | Zero external network calls, zero sockets, zero telemetry. 100% pure standard library execution in user-mode (`RunAsInvoker`). |
| `INV-ACC-05` | Immutable Source Isolation | Source SQLite databases are opened with explicit `mode=ro` during publishing. Source, destination, and checkpoint must be 3 distinct paths. |
| `INV-ACC-06` | Atomic Snapshot Publishing | Snapshots are staged to a temporary file and atomically renamed to prevent tearing or partial reads by downstream consumers. |
| `INV-ACC-07` | Idempotent CAMT Balance Ingestion | Balances are matched strictly by normalized IBAN; yields deterministic UTF-8 German status responses (`aktualisiert`, `unverändert`). |
| `INV-ACC-08` | Deterministic Fail-Closed Error Handling | Typed exceptions (`FileNotFoundError`, `ValueError`) are raised on invalid paths or schema violations; never silently falls through. |
| `INV-ACC-09` | Unprivileged User-Mode Non-Elevation | Operates under the `RunAsInvoker` security principle; requires zero administrative elevation or root privileges across all platforms. |
| `INV-ACC-10` | 48h Security Response & 5-Day Triage SLA | Targeted vulnerability response within 48 hours and triage resolution within 5 business days per `SECURITY.md`. |

---

<a id="sec-09"></a><a id="installation"></a>
## Installation

```bash
pip install -e .            # in the consumer's environment
pip install -e ".[dev]"     # plus pytest and ruff
```

Python 3.10+, zero runtime dependencies.

### Install with your LLM

Copy the following prompt into your coding agent (Claude Code, Codex, Gemini CLI, Cursor) to install and verify `accounts-core` locally:

```text
Read https://github.com/open201miles/accounts-core (README.md and llms.txt)
and install accounts-core on my system.
1. Check prerequisites (Python >= 3.10, zero external runtime dependencies) and explain what will be installed before running commands.
2. Clone the repository or install it in an isolated virtual environment (`pip install -e .`), without modifying unrelated projects or global system packages.
3. Run a non-destructive verification check (`python -c "from accounts_core import AccountStore, __version__; print(__version__)"`) and show me a short usage example.
```

---

<a id="sec-10"></a><a id="quickstart--usage-guide"></a>
## Quickstart & Usage Guide

```python
from accounts_core import AccountStore

store = AccountStore("/path/to/bach.db")          # or default_db_path() -> BACH_DB env
account_id = store.create_account("Girokonto", bank_name="Sparkasse", iban="DE89370400440532013000", bic="SPKADE...")
store.list_accounts()
store.update_account(account_id, "Neuer Name", bank_name="Sparkasse")
store.delete_account(account_id)

# CAMT import: hand it already-parsed balances, e.g. read_statement(data)["balances"]
store.persist_camt_balances([{"iban": "DE89370400440532013000", "balance": 1234.56, "currency": "EUR", "date": "2026-09-01"}])

# Read-only projection for other consumers (OCEAN via sqlite-transit-sync, wave 3)
projection = store.transit_projection()
# -> [{"name": "Girokonto", "account_type": "girokonto", "balance": 1234.56,
#      "balance_date": "2026-09-01", "iban_masked": "****************3000"}]
```

---

### Statement import

```python
from accounts_core import merge_bookings, read_statement

statement = read_statement(uploaded_bytes)                     # CAMT.053/052, a ZIP of them, or CSV
bookings = merge_bookings(stored, statement["bookings"])       # the consumer stores them
statement["balances"]                                          # fits AccountStore.persist_camt_balances
statement["skipped"]                                           # [{"where": "line 4", "reason": "not booked yet"}]
```

- Reads a file the user exported at the bank. There is no bank connection, and nothing is stored or sent.
- **CAMT:** statements (053) and account reports (052), versions 02 to 08. Notifications (054) are refused, they repeat bookings. The sign is the effect on the account, for returned payments too.
- **CSV:** the first row that names a booking day, an amount and the other party in German or English, with lines of any kind above it. Separate debit and credit columns or a column with `S`/`H` are understood. Dates with slashes are refused because day and month cannot be told apart. The balance is taken only from a running balance that adds up.
- **Nothing is left out silently:** pending and unreadable entries are listed in `skipped`; show them to the user. A table without any negative amount is named there as well. A file that cannot be read raises a `ValueError` that says why.
- A booking is recognised again by account, currency, day, amount and party; equal payments on one day are counted. **Limits:** if a bank spells a party differently in its CSV and its CAMT file, importing both counts it twice. Two real, equal payments of one day that are spread over two files count once. In a credit card bill that lists purchases as positive and refunds as negative amounts the signs are taken as they are. A CSV that does not name its account gives `account` `""`; set it before merging.

---

### Account forecast

```python
from accounts_core import (everyday_per_day, find_recurring, monthly_sheet,
                           project_balance, read_manual_entries, to_ics)

bookings = [{"date": "2026-12-01", "amount": -700.0, "party": "Example Rent"}]  # already imported, several months
series = find_recurring(bookings, "2026-12-31")
manual = read_manual_entries(old_sheet)                                        # None for the first sheet
result = project_balance(1200.0, "2026-12-31", "2027-03-31", series, manual,
                         everyday=everyday_per_day(bookings, series, "2026-12-31"), overdraft=500)
result["below_zero"], result["below_overdraft"], result["lowest"]
new_sheet = monthly_sheet("Giro", result, series, previous=old_sheet, lang="en")
calendar = to_ics("Giro", result)                                              # for an existing payment calendar
```

- Finds monthly, quarterly, half-yearly and yearly payments with usual day, amount, evidence and certainty. Three bookings are needed for a monthly series; two similar ones are enough from quarterly on, marked `low`.
- A missing or additional booking does not end a series: up to one in four is accepted, counted in `irregular`, shown in the sheet and never marked `high`. After a longer pause the latest run counts once it has six monthly (otherwise three) bookings. Less regular payments are not projected; outflows among them count as everyday spending.
- One party can have several contracts. Each amount seen at least three times is a series, an outflow also when booked twice with a quarter, half a year or a year between; the other bookings may be one more whose price changes. With the same amount the due day tells the contracts apart. **Limits without a mark:** A quarterly, half-yearly or yearly payment can be missed while it is booked only once, or once at a price raised by more than half or cut by more than a third; also when most bookings of the party fit no contract, and rarely when several such contracts have just become more than 5 % dearer, or when a party has two contracts of the same amount, booked only two or three times each, and one of them has become dearer. When two equal amounts change, the old and the new amount can be projected together or one of them twice.
- **If the bookings of a party leave a doubt, no payment is dropped silently:** `check` is set on its series, `result["check"]` names the party and the sheet says "please check". This happens when a booking fits no series (also the first two of a new contract, which count as everyday spending), when a new amount appears next to another contract, when a booking comes before the due day, and when a payment repeated after a quarter, half a year or a year, even at another price, would not be due again in any series. Until the known payment is overdue both are then projected, rather one payment too many than one too few; of two possible incomes only the known one. The mark goes away once the bookings are clear, for a single odd booking after about 100 days. Payment services with changing amounts can keep it. A party that repeats an amount three times within a year, or pays in three times, without a clear rhythm is named too, as is one with such a repeated payment but no series: `months` is 0, nothing is projected, and its bookings stay in everyday spending.
- A payment due on the 29th, 30th or 31st moves forward in a short month only.
- Days follow the TARGET banking calendar. Salaries paid a fixed number of banking days before the month ends are recognised.
- Everything after the starting day is an estimate. Changing amounts are projected with the latest one; `amount_min` and `amount_max` show the range.
- The marked table in the sheet belongs to the user and survives the next import. An unreadable row raises an error. Do not enter a payment there that is already found automatically, it would count twice.
- Nothing is stored or sent. The sheet contains names and amounts, so the consumer decides where it is written.
- Calendar entries keep their UID when day or amount change, so a second import updates them. If one party has several contracts, the amount tells them apart: a second contract leaves the entries of the first unchanged, but a new amount can then give new entries while the old ones stay in the calendar until they are deleted there. With equal amounts or while a party is marked "please check", single entries can also end up on a wrong day or remain twice.

---

<a id="sec-11"></a><a id="camt-balance-ingestion"></a>
## CAMT Balance Ingestion

Consumers parse CAMT statements (e.g. CAMT.052, CAMT.053) into raw dictionary structures and pass them
to `persist_camt_balances()`:

```python
from accounts_core import AccountStore

store = AccountStore("var/data/finance.db")
camt_data = [
    {
        "iban": "DE89370400440532013000",
        "balance": 5420.50,
        "currency": "EUR",
        "date": "2026-09-15",
    }
]

status_report = store.persist_camt_balances(camt_data)
# Returns genuine UTF-8 status messages:
# [{'iban': 'DE89370400440532013000', 'status': 'aktualisiert', 'balance': 5420.5}]
```

---

<a id="sec-12"></a><a id="transit-publisher-specification"></a>
## Safe Transit Publisher Specification

Wave 3 publishes the allowlisted projection as an isolated, closed SQLite database for
`sqlite-transit-sync` and OCEAN. The source database is opened read-only; the
source, projection, and publisher checkpoint must be three distinct paths.

Source paths are treated as literal filesystem paths, including spaces, Unicode, `#`, and `%`;
URI encoding preserves these characters while keeping the source read-only.

```python
from accounts_core import publish_transit_projection

publish_transit_projection(
    "/path/to/bach.db",
    "/path/to/transit/accounts.sqlite",
    "/path/to/state/accounts-publisher.json",
    publisher_instance="bach-primary",
)
```

The output implements `org.ellmos.accounts.balance-projection` v1.0.0. It is a
complete replacement snapshot: consumers verify it, then replace their prior
read-only view. No source id or unmasked bank identifier is written.

---

<a id="sec-13"></a><a id="sibling-tools--ecosystem"></a>
## Sibling Tools & Ecosystem

`accounts-core` is a central domain building block within the `ellmos-ai` and `open-bricks` ecosystem:

| Repository | Role in Ecosystem | Integration Point |
|---|---|---|
| [bach](https://github.com/ellmos-ai/bach) | Primary Financial Monolith / Consumer | Source of bank account records (`bach.db`), CAMT ingestion trigger |
| [sqlite-transit-sync](https://github.com/open201miles/sqlite-transit-sync) | Offline SQLite Sync Engine | Transports read-only account snapshots between hosts |
| [assistant-core](https://github.com/ellmos-ai/assistant-core) | Domain Core for LLM Assistant State | Companion core module sharing architectural wave-1 pattern |
| [open-ocean](https://github.com/open201miles/201miles-adaptive-installer) | Local Personal Finance & Budget Companion | Downstream consumer reading privacy-safe account snapshots |
| [report-forge](https://github.com/open201miles/report-forge) | Deterministic Reporting Engine | Generates account statements & reports from snapshots |
| [open-bricks](https://github.com/open-bricks) | Umbrella Open Source Initiative | Architectural governance, standards, and packaging |

---

<a id="sec-14"></a><a id="third-party-licenses--transparency"></a>
## Third-Party Licenses & Transparency

`accounts-core` maintains a Level 1 Software Bill of Materials (SBOM) with zero external runtime dependencies:

- **Runtime Dependencies:** 100% pure Python standard library under PSF License 2.0 (`sqlite3`, `pathlib`, `typing`, `dataclasses`, `logging`, `os`, `sys`, `re`, `datetime`). Zero external wheels or packages.
- **Copyleft Isolation:** 100% MIT licensed code with zero AGPL/GPL contamination.
- **RunAsInvoker Certification:** Operates strictly within unprivileged user space without administrative elevation.
- **Plain-Text Companion:** Complete inventory, Invariant Cross-Reference Matrix, and license texts are published in [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).
- For complete attributions, see [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) and [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).

---

<a id="sec-15"></a><a id="repository-structure"></a>
## Repository Structure

```
accounts-core/
├── src/
│   └── accounts_core/
│       ├── __init__.py            # Public module exports and package version
│       ├── accounts.py            # AccountStore, transit projection, CAMT balance persistence
│       ├── forecast.py            # Recurring payments, balance day by day, monthly sheet, calendar export
│       ├── statements.py          # Bookings and balances from CAMT and CSV files
│       └── transit_publisher.py   # Atomic read-only transit snapshot publisher
├── tests/
│   ├── test_accounts.py           # Domain tests against exact BACH bank_accounts schema
│   ├── test_forecast.py           # Forecast tests with invented data
│   ├── test_statements.py         # Import tests with invented files
│   ├── test_metadata.py           # Contract tests for navigation, personas, matrix, SLAs, SBOM
│   └── test_transit_publisher.py  # Publisher snapshot and checkpoint verification
├── .github/
│   ├── workflows/
│   │   ├── auto-assign.yml        # Auto-assignment workflow for pull requests
│   │   ├── ci.yml                 # Multi-OS test matrix (Ubuntu, Windows, macOS x Python 3.10-3.13)
│   │   ├── label-sync.yml         # Label synchronization workflow
│   │   ├── stale.yml              # Automated issue and PR lifecycle management
│   │   └── welcome.yml            # Welcome greeting for first-time contributors
│   └── labels.yml                 # Standard governance labels definition
├── CHANGELOG.md                   # Chronological version history and release notes
├── CONTRIBUTING.md                # Contribution guidelines, RunAsInvoker, and quality gates
├── LICENSE                        # MIT License
├── NOTICE                         # Attribution and open-bricks umbrella relations
├── README.md                      # English documentation with 18-point quick navigation
├── README_de.md                   # German documentation with 18-point quick navigation
├── SECURITY.md                    # Security policy with 48h response and 5-day triage SLA
├── THIRD_PARTY_LICENSES.md        # Level 1 SBOM and pure stdlib dependency inventory
├── THIRD_PARTY_LICENSES.txt       # Canonical plain-text Level 1 SBOM companion
├── TODO.md                        # Task tracker with STATUS table and release gates
├── ellmos-module.v2.json          # Module manifest for ellmos catalog
├── llms.txt                       # Machine-readable LLM context document
└── pyproject.toml                 # PEP 621 package metadata and ecosystem configuration
```

---

<a id="sec-16"></a><a id="development--test-matrix"></a>
## Development & Test Matrix

```bash
pytest -ra -v
python -m ruff check src tests
python -m compileall -q src tests
```

---

<a id="sec-17"></a><a id="security-policy--contact"></a>
## Security Policy & Contact

We take security and data privacy seriously:

- **Response target:** We aim to give an initial response to vulnerability reports within **48 hours**.
- **Triage Goal:** Triage and mitigation timeline confirmed within **5 business days**.
- **Security Contacts:** none by e-mail (no monitored mailbox); use GitHub Private Vulnerability Reporting or the detail-free fallback in [`SECURITY.md`](SECURITY.md).
- **Private Advisory:** Disclosures can be submitted via [GitHub Security Advisories](https://github.com/open201miles/accounts-core/security/advisories/new).

---

<a id="sec-18"></a><a id="statutory-notice--liability-limitation"></a>
## Statutory Notice & Liability Limitation

This software is provided free of charge under the MIT License as open-source software. Under German statutory law (§ 521 BGB - *Gefälligkeitsrecht* / gratuitous contracts), liability in the case of gratuitous provision of software is limited to intent (*Vorsatz*) and gross negligence (*grobe Fahrlässigkeit*). In particular, no warranties are provided for fitness for a particular purpose or absence of defects.
