# Security Policy / Sicherheitsrichtlinie

> **Response times:** This is a small open-source project. All response times named in this repository are goals, not commitments.
>
> **Antwortzeiten:** Dies ist ein kleines Open-Source-Projekt. Alle in diesem Repository genannten Antwortzeiten sind Ziele, keine Zusagen.

## Supported Versions / Unterstützte Versionen

| Version | Supported / Unterstützt |
| ------- | ----------------------- |
| 0.1.x   | :white_check_mark:      |
| < 0.1   | :x:                     |

## Reporting a Vulnerability / Meldung von Sicherheitslücken

Do not open a public issue for a security vulnerability. Use GitHub Private Vulnerability
Reporting at:
[New repository security advisory](https://github.com/open201miles/accounts-core/security/advisories/new)

**Fallback if the link above shows no reporting form** (private reporting is not enabled for this repository): open a [detail-free security contact request](https://github.com/open201miles/accounts-core/issues/new?title=Security%20contact%20request) that contains only the words "Security contact request" - no vulnerability details, logs, paths or data. A maintainer will then arrange a private channel.

There is currently no monitored security mailbox; please do not report by e-mail and never put vulnerability details into a public issue.

Include affected versions, impact, and minimal reproduction steps, but never send real
credentials, private bank details, or live database dumps.

Für Sicherheitslücken darf kein öffentliches Issue angelegt werden. Verwende
GitHub Private Vulnerability Reporting unter:
[New repository security advisory](https://github.com/open201miles/accounts-core/security/advisories/new)

**Ausweichweg, falls der Link oben kein Meldeformular zeigt** (private Meldungen sind für dieses Repository nicht aktiviert): eine [detailfreie Sicherheitskontakt-Anfrage](https://github.com/open201miles/accounts-core/issues/new?title=Security%20contact%20request) eröffnen, die nur die Worte „Security contact request“ enthält - keine Schwachstellendetails, Logs, Pfade oder Daten. Ein Maintainer vereinbart dann einen vertraulichen Kanal.

Derzeit gibt es kein überwachtes Postfach für Sicherheitsmeldungen; bitte nicht per E-Mail melden und niemals Schwachstellendetails in ein öffentliches Issue schreiben.

Nenne betroffene Versionen, Auswirkungen und minimale Reproduktionsschritte, aber keine echten
Zugangsdaten, vertraulichen Kontodaten oder Live-Datenbankauszüge.

## Response SLA & Triage / Reaktionszeiten und Triage-Zusagen

- **Response target:** We aim to acknowledge receipt of reports within **48 hours** (best-effort target, not a contractual guarantee).
- **Triage target:** We aim to provide an initial triage and risk assessment within **5 business days** (best-effort target).
- **48-Stunden-Reaktionsziel:** Wir streben an, den Eingang qualifizierter Berichte binnen **48 Stunden** zu bestätigen (Best-Effort-Ziel, keine vertragliche Zusage).
- **5-Werktage-Triage-Ziel:** Wir streben an, eine erste Risikobewertung und einen Zeitplan für die Behebung innerhalb von **5 Werktagen** zu geben (Best-Effort-Ziel).

## Scope & Architectural Guarantees / Geltungsbereich und Garantien

- **Local-First & Zero-Egress:** The core Python domain module operates entirely offline without telemetry or background network egress. All operations execute strictly on the local SQLite database file provided by the host application.
- **User-Mode Non-Elevation:** All routines, balance updates, and queries run unprivileged without elevated system permissions (RunAsInvoker).
- **Single Data Canon & Table Invariance:** `AccountStore` operates directly on the consumer's existing `bank_accounts` table. It creates no tables of its own and maintains no separate state.
- **Privacy-Safe Transit Allowlist:** The transit projection explicitly allowlists only `name`, `account_type`, `balance`, `balance_date`, and `iban_masked` (masking all but the last 4 characters). Sensitive banking attributes (full account number, BIC, bank name, holder name, internal notes) never leak through the transit boundary.
- **Fail-Closed Input Validation:** CAMT balance ingestion checks IBAN normalization and rejects malformed inputs without modifying unverified records.

## Operator boundary / Betreibergrenze

The module inspects and updates the database file passed to `AccountStore(db_path)`.
Run it only with trusted consumer database paths. Keep production database backups
and cryptographic keys outside the repository.

Das Modul greift ausschließlich auf den an `AccountStore(db_path)` übergebenen
Datenbankpfad zu. Es darf nur mit vertrauenswürdigen Konsumenten-Datenbanken verwendet
werden. Produktive Datensicherungen und kryptografische Schlüssel gehören nicht in das
Repository.
