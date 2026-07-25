# Eclipse

Delphix-style PHI/PII discovery and masking tool for MySQL, Oracle, and MongoDB: connect to one or more databases, auto-detect sensitive columns, mask them.

## Setup

```bash
cd phi_guard
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

`config.yaml` holds global tool settings (`scan`, `mask`) and, optionally, a legacy `[mysql]` block that gets migrated into the first saved connection on startup.

```bash
python app.py
```

Open http://localhost:5050 — add a database connection from the topbar ("+ Add Connection"), pick it from the dropdown, then Scan.

## How it works

1. **Connections** — named, saved MySQL connections (`connections.json`, plaintext credentials — local single-user tool, same trust model as `mysql_agent/` in the parent folder). Switch the active one from the topbar dropdown; scans are cached per connection.

2. **Scan** — walks every table/column via `information_schema`, flags PHI/PII using two signals:
   - column-name keywords (`ssn`, `dob`, `email`, `mrn`, `diagnosis`, `license_number`, `ip_address`, `credit_card`, ...)
   - regex match against sampled row values (SSN/email/phone/zip/ICD-10/MAC/VIN/IPv4/credit-card shape)

   Confidence score combines both signals. Findings below `scan.confidence_threshold` (config.yaml) are hidden. Tables without a single-column primary key are flagged `maskable: false` at scan time (composite/no-PK — no safe way to target individual rows).

   Heavy columns are handled at the SQL level, not in Python: sampling uses `LEFT(column, 500)` so a `TEXT`/`LONGTEXT`/`JSON` column holding megabytes per row never pulls more than 500 chars per sample regardless of stored size (detection patterns are short and anchored at the start of the value, so a prefix is as good as the full value). `BLOB`/`BINARY`/`VARBINARY` columns are skipped entirely — not sampled at all, since there's no safe way to pattern-match or fake-generate binary data.

   ~19 categories covered: SSN, NAME, EMAIL, PHONE, DOB, CLINICAL_DATE, MRN, DIAGNOSIS, ADDRESS, ZIP, INSURANCE_ID, ACCOUNT_NUMBER, LICENSE_NUMBER, VEHICLE_ID, DEVICE_ID, URL, IP_ADDRESS, CREDIT_CARD, BIOMETRIC.

3. **Preview** — dry run. Shows original vs. masked value for a few rows. No writes.

4. **Apply** — masks selected columns for real. Requires typing `CONFIRM` in the UI. Streams rows in PK-ordered batches (`mask.batch_size`, default 500) — one connection for the whole operation, committed per batch, so large tables don't get loaded into memory at once and partial progress survives an interruption.

## Masking strategies

Per column, pick `fake` (realistic synthetic value via Faker), `redact`, or `hash` (SHA-256) where offered. Numeric-typed columns (INT/BIGINT/DECIMAL storing e.g. an SSN or zip as a number) get digit-only masked values instead of a dashed string that would fail the `UPDATE`.

**Masking is deterministic**: the same `(category, original_value)` always produces the same masked output — a seed derived from `sha256(category:value)`, not pure random. This holds across rows, tables, and process restarts, so a value duplicated in two tables (e.g. the same SSN in `person` and a `claims` table) masks to the *same* fake value in both places, preserving referential integrity.

## Scope / what's not here

- MySQL, Oracle, and MongoDB are supported; other engines (Postgres, SQL Server, etc.) would need their own `core/db_*.py`-equivalent backend (schema introspection + row read/update look different per engine, but the scanner/masker logic above them is DB-agnostic).
- Free-text/unstructured PHI (e.g. a `notes` column containing a sentence with an SSN in it) isn't detected — detection matches a column's *whole* value against a pattern, it doesn't extract entities from inside a longer string. A `LONGTEXT` clinical-notes column with an SSN embedded in a paragraph will not be flagged. This is a column-level scanner, not NLP entity recognition.
- JSON columns are treated as opaque text — the structure isn't parsed, so PHI nested inside a JSON value's fields isn't detected either.
- BLOB/photo columns (HIPAA's "full-face photo" identifier) aren't scanned or maskable — no safe generic way to fake binary image data without a dedicated strategy.
- No saved scan history / job log — each scan is in-memory only, lost on restart.
- No multi-user auth — this is a local admin tool.
- Applying masks is irreversible unless you've taken a backup first. Always snapshot/dump the target database before Apply.
