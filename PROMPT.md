# Eclipse — build spec / reusable prompt

Copy this whole file as a prompt to rebuild, extend, or brief someone on this app. It
describes what to build and why, not just what exists — the "why" lines are load-bearing;
don't drop them when reusing pieces of this.

## What it is

Build **Eclipse**, a Delphix-style PHI/PII discovery-and-masking tool for MySQL, Oracle,
and MongoDB. It connects to one or more databases, scans every
table/column for sensitive data using name-keyword and value-pattern heuristics, shows the
findings with a confidence score, and masks selected columns with deterministic synthetic
replacements — so the same real value always masks to the same fake value everywhere it
appears, across tables. Built for a healthcare/pension org (real names like "SAG-AFTRA
Health | SAG-Producers Pension" appear in the UI as a customizable org label), so treat
PHI-handling defaults (audit logging, no plaintext secrets, confirm-before-overwrite) as
non-negotiable, not nice-to-haves.

Single-user-ish internal tool, not a multi-tenant SaaS product. Optimize for "a small ops
team runs this against their own databases," not "thousands of customers."

## Tech stack

- **Backend**: Flask (Python). Three database backends behind one dispatcher
  (`core/db.py`): `mysql-connector-python` (MySQL), `oracledb` in thin mode (Oracle, no
  Instant Client needed), `pymongo` (MongoDB). Also `PyYAML` for config, `Faker` for
  synthetic replacement values, `hvac` for HashiCorp Vault, `APScheduler` for the in-process
  scheduler. No ORM — raw SQL/driver calls, deliberately, so query shape (keyset
  pagination, batch UPDATEs) stays fully visible and controllable.
- **Frontend**: vanilla JS, no framework, no build step. CSS custom properties for theming.
  One `app.js`, one `style.css` for the main app, separate `login.css`/`login.html` for the
  login screen (different visual treatment, same token system).
- **State**: local JSON files (`connections.json`, `schedules.json`, `incremental_state.json`)
  — no database of its own. Matches the "small internal tool" trust model; don't reach for
  Postgres/SQLite here without a real reason to.
- **Auth**: Flask session + `hmac.compare_digest` username/password check against env vars.
  Not SSO. Real per-user accounts would be the natural next step, not built here.

## Core features

### 1. Authentication
- Single username/password pair via `MASKFORGE_USERNAME` / `MASKFORGE_PASSWORD` env vars
  (auto-generates a one-time password and prints it if unset, for zero-config local dev).
- `hmac.compare_digest` for the check — avoids leaking a match-length timing signal.
- Session secret regenerates every process start on purpose: a restart logs everyone out
  rather than trusting a stale secret.
- Every login success/failure and logout writes to the audit log (see below).

### 2. Connections
- Two connection types:
  - **Vault**: stores only `{name, vault_path}`. Credentials (`host/port/user/password/database`)
    are read from HashiCorp Vault fresh on *every* connect — never cached, never written to
    disk. This is the "real deployment" path.
  - **Direct**: host/port/user/password/database typed in and stored locally in
    `connections.json`, plaintext. Explicitly the "no Vault handy, local dev" fallback — label
    it as such in the UI so nobody mistakes it for the secure path.
- Adding *or editing* a connection always test-connects before saving — never persist a
  connection that doesn't actually work.
- Editing supports converting a connection between Vault and Direct in place (not just
  tweaking fields within its current type). When converting, drop the old type's
  now-irrelevant fields rather than leaving stale data alongside the new type's fields.
  Editing a Direct connection's password: leaving it blank means "keep the current one" —
  the real password never round-trips to the browser, so blank-means-unchanged is the only
  way to edit other fields without forcing a retype.
- One active connection at a time; the rest of the app (scan/apply/schedule-target) always
  operates against whichever is active, except schedules, which name their own connection
  explicitly (they shouldn't silently follow whatever's active in someone's browser).

### 3. PHI/PII scanning
- Walks every table and column in the active connection using **one shared DB connection**
  for the whole scan, not one connection per query — the difference between one connect and
  thousands on a wide schema.
- Detection is two-signal:
  - **Name-keyword match**: column name contains a keyword (`ssn`, `email`, `dob`,
    `diagnosis`, `mrn`, `account_number`, …) mapped to a category. Longest keyword match
    wins when multiple match.
  - **Value-pattern regex**: sampled values matched against a category's regex (SSN shape,
    email shape, IP shape, VIN shape, etc.).
  - Combine both: name match alone gives a baseline confidence; if the regex also confirms
    it on sampled values, confidence goes up. No name signal but a strong regex match on
    samples can still surface a finding on its own.
- ~19 PHI/PII categories: SSN, NAME, EMAIL, PHONE, DOB, CLINICAL_DATE, MRN, DIAGNOSIS,
  ADDRESS, ZIP, INSURANCE_ID, ACCOUNT_NUMBER, LICENSE_NUMBER, VEHICLE_ID, DEVICE_ID, URL,
  IP_ADDRESS, CREDIT_CARD, BIOMETRIC.
- Binary column types (`blob`, `varbinary`, …) are skipped entirely, not even sampled —
  there's no safe way to pattern-match or fake-generate replacement bytes.
- Sampling truncates to a fixed max-chars via `LEFT(column, N)` at the SQL level for heavy
  TEXT/BLOB columns, so a megabytes-per-row column never gets pulled fully into memory just
  to run a regex against its first few characters.
- Findings below a configurable confidence threshold are hidden by default.
- A table with no single-column primary key is flagged `maskable: false` with a reason —
  masking must never write to a table it can't safely target row-by-row.
- **Manual column picking**: a "Pick a column" flow lets you browse any table/column
  directly and run the *same* single-column analysis on demand (data type, sample values,
  suggested category + confidence), then confirm or override the category and add it to the
  findings list — for anything under the confidence threshold or outside what the keyword
  list knows about. Confidence for a manually-added finding is 1.0 — you're asserting it,
  not guessing.

### 4. Masking
- Deterministic seeding: `sha256(f"{category}:{value}")` → seeds both `Faker` and Python's
  `random.Random`. Same (category, exact value) always produces the same masked output,
  across tables, columns, and process restarts — this is what makes masked test data still
  joinable across a schema. Consistency depends on exact value + exact category matching;
  it does **not** survive a category mismatch or a case/whitespace difference in the source
  value, and that's a real, documented limitation, not a bug to paper over.
- Per-category default replacement uses `Faker` (realistic-looking fake name/email/SSN/
  address/etc.); a small set of categories (VIN charset, diagnosis code from a fixed ICD
  list, MAC-address-shaped device IDs) use bespoke generators instead since Faker has no
  matching provider.
- Alternate strategies selectable per column: `redact` (blank/zero) and `hash` (truncated
  SHA-256 digest — notably ignores category, so it stays consistent across categories where
  `fake` wouldn't). Not every category supports every strategy.
- Numeric columns get their masked value coerced back to a valid number
  (`sha256(...) % 10**12` or digit-extraction) rather than writing a string into an int
  column.
- **Batched streaming writes via keyset pagination** (`WHERE pk > last_seen_pk ORDER BY pk
  LIMIT batch_size`), never `OFFSET`. OFFSET makes MySQL rescan and discard every prior row
  each batch — O(n²/batch_size) total cost, fine at thousands of rows, unusable at hundreds
  of millions. Keyset pagination is O(1) per batch since the PK is always indexed. This is
  the single most important performance decision in the whole app — don't regress it by
  reaching for `LIMIT/OFFSET` convenience later.
- Row-count estimation for the UI: exact `COUNT(*)` under a size threshold, `information_schema`
  approximate count above it — an exact count on a huge table is too expensive just to show
  a progress-bar denominator.

### 5. Apply flow (UI)
- Findings table: clickable rows open a detail view (full samples, strategy picker, an
  on-demand **Preview** that shows original → masked for a handful of rows without writing
  anything).
- Selecting columns + "Apply Masking to Selected" opens **one consolidated confirm dialog**:
  the exact list of `table.column` + strategy pairs about to be overwritten, plus a
  checkbox — "I understand this overwrites real data and cannot be undone" — that must be
  checked before Apply enables. Do not require typing a confirmation phrase; a checkbox is
  the friendlier gate for something that isn't actually harder to click through by
  accident. (The backend still expects a literal `"CONFIRM"` string in the request payload —
  that's an implementation detail the UI satisfies automatically once the checkbox is
  checked, not something the user types.)
- Apply runs in a background thread, returns a `job_id` immediately (masking a huge table
  can take hours — don't block the HTTP request or you'll hit proxy/browser timeouts). The
  UI polls `GET /api/jobs/<id>` for live per-column progress.

### 6. Incremental masking
- Two bases, configured per table:
  - **Primary key high-water mark** (default): tracks the highest PK already masked for a
    column; next run only touches rows with a higher PK. Works on any table with no schema
    requirement, but only catches *new* rows — a row updated in place after being masked
    once won't be re-masked under this basis.
  - **Timestamp column**: you point it at an `updated_at`-style column; each run masks rows
    newer than the last checkpoint. Catches new rows *and* in-place updates, but needs a
    real, reliably-updated timestamp column to exist.
- Basis is a table-level setting; the checkpoint *value* is tracked per column, since two
  columns on the same table can be masked for the first time at different moments and so
  drift apart.
- A checkpoint reset (per table) forces the next incremental run to treat everything as new
  — for when a table gets fully reloaded from a fresh prod snapshot.

### 7. Scheduler
- In-process `APScheduler` (`BackgroundScheduler`) — runs inside the same Flask process, no
  separate service. Schedules persist to `schedules.json` and re-register with APScheduler
  on process start, so they survive a restart.
- A schedule names a connection, a cadence (hourly/daily/weekly + time), and an incremental
  on/off flag. A firing scans the connection fresh and masks every maskable finding using
  each column's **first/default** strategy — there's no user in the loop to pick strategies
  per column on an unattended run. If a specific strategy matters, mask that column
  manually once first so it's configured the way you want, then let the schedule keep it
  topped up incrementally.
- "Run now" fires the identical code path off the request thread, for testing a schedule
  without waiting for the clock.

### 8. Audit logging
- Append-only, rotating log file (`logs/audit.log`, 5MB × 5 backups) — this is what the
  login page's "sign-ins and mask runs are logged" claim actually refers to; don't ship
  that copy without the logging behind it being real.
- One line per event: timestamp, event name, username, IP, and whatever detail matters
  (connection name, column, row count, error). Events: login success/failure, logout,
  connection add/update, scan, manual-finding-add, apply-mask request + per-column
  done/failed, incremental config set + checkpoint reset, schedule create/update/delete/
  run-now, and the scheduler's own scan/apply events (`username="scheduler"`).

### 9. Deployment posture
- Vault is the intended production credential path; `Direct` connections are explicitly
  the local-dev fallback.
- Confirmed target: **Windows Service on one shared machine**, air-gapped, reached over the
  team's browsers — not per-person desktop installs. `windows_service.py` wraps the same
  `app.py` Flask object (importing it is enough to register every route and start the
  in-process scheduler) and serves it with `waitress` — gunicorn does not run on Windows at
  all (needs `fork()`), so this is the one real choice for a pure-Python WSGI server there.
  Auto-restart-on-crash is a one-time `sc failure` config at install time, not automatic.
- An offline-bundle build script (`scripts/build_offline_bundle.sh`) downloads all wheels
  for a target Python/platform — both `requirements.txt` and the Windows-only
  `requirements-windows.txt` (`pywin32`, `waitress`) — and packages the app plus generated
  `INSTALL_WINDOWS.txt` service-registration instructions for install on an air-gapped
  Windows machine with no internet access. Treat "no outbound network at runtime" as a real
  constraint some deployments have, not a hypothetical.
- Still open: TLS. The Windows Service work solves "stays running unattended," not
  "encrypted in transit" — a reverse proxy (IIS/nginx) with TLS in front of port 5050 is a
  separate, not-yet-done step before this should be reachable from more than one trusted
  machine.

## Design system

- **Theme**: dark by default, light via `[data-theme="light"]` on `<html>`. Auto-picked by
  local time of day on first load (6am–18:00 → light, else dark) *unless* the user has
  manually toggled it, in which case the manual choice is saved to `localStorage` and wins
  permanently over the time-of-day default — including a periodic re-check so a tab left
  open across dawn/dusk still flips automatically when there's no saved override.
- **Token architecture**: every themeable color is a CSS custom property, defined once at
  dark-default values in `:root`, overridden under `:root[data-theme="light"]`. This
  includes both the "canvas" tokens (starfield background, chrome/sidebar ink) and the
  content tokens (`--card`, `--bg`, `--text`, `--border`, `--chip-bg`, shadows) — content
  surfaces (cards, tables, modals) follow the theme too, they don't stay a fixed white
  regardless of theme.
- **Type scale**: a small fixed set of font-size tokens (`--fs-2xl` 28px title, `--fs-lg`
  16px section headers, `--fs-md` 13px body/buttons/table cells, `--fs-sm` 12px secondary
  text, `--fs-xs` 11px micro-labels/table headers) — every text element maps to one of
  these, never a one-off pixel value. This is a hard rule: don't introduce a new font-size
  outside the scale without adding it to the scale first.
- **Visual identity**: a starfield canvas background (CSS-only, base64-encoded SVG dot
  pattern via `background-image`, no canvas/JS particle system — deliberately works
  offline/air-gapped) behind light content cards, mirroring dark-mode patterns from
  Stripe/Notion. Brand mark is a crescent (eclipse) shape built from a single compound SVG
  path (outer-arc + inner-arc in one `<path>`, `Z`-closed) — self-contained, renders
  correctly on any background color without needing to match a fill color to whatever's
  behind it, unlike a two-circle-subtraction crescent trick.
- **Headline typography**: serif italic (`"New York", Iowan Old Style, Palatino, Georgia`)
  for the one or two moments of editorial voice (login headline, doc titles); everything
  else in the system sans (`-apple-system` stack).
- **Sidebar**: dockable (pushes content) when pinned, floating overlay with a dimmed
  backdrop (click to dismiss) when unpinned — styled as a deliberate flyout (rounded
  trailing edge, layered shadow), not a flat rectangle dropped on the page. Its vertical
  offset is measured live from the actual ribbon height via a `--ribbon-h` custom property
  set in JS (`ribbon.offsetHeight`) — never hardcode that offset as a guessed pixel value;
  the ribbon's real height shifts with content (org name wrapping on narrow screens, ribbon
  controls added later) and a stale hardcoded offset silently drifts out of sync.

## File layout

```
app.py                          Flask routes, auth, request/response glue
config.py, config.yaml          scan/mask tunables (sample size, confidence threshold, batch size)
core/
  db.py                         dispatcher: picks db_mysql/db_oracle/db_mongo by cfg["db_type"]
  db_mysql.py                   MySQL backend: connect, list tables/columns, sample values,
                                 keyset-paginated streaming UPDATE
  db_oracle.py                  Oracle backend (oracledb, thin mode) — same interface as db_mysql
  db_mongo.py                   MongoDB backend (pymongo) — same interface, "_id"-keyed pagination
  scanner.py                    keyword/regex PHI detection over the normalized type vocabulary
  masker.py                     deterministic synthetic replacement, strategies, incremental wrapper
  connections.py                connection registry (connections.json), Vault/Direct credential resolution
  vault.py                      HashiCorp Vault KV v2 client
  incremental.py                per-table basis + per-column checkpoint store (incremental_state.json)
  scheduler.py                  APScheduler wiring + schedule store (schedules.json)
  jobs.py                       in-memory background job/progress tracking for the apply flow
  audit.py                      rotating audit log writer
templates/
  login.html, index.html        Jinja templates
static/
  login.css, style.css, app.js  all styling + all frontend logic, no build step
scripts/build_offline_bundle.sh air-gapped Windows install bundle (app + Windows wheels + INSTALL_WINDOWS.txt)
windows_service.py              pywin32 Windows Service wrapper, serves app.py via waitress
requirements-windows.txt        Windows-only deps (pywin32, waitress) -- separate so Mac/Linux dev installs don't need them
generate_sample_data.py         Faker-seeded local test data for the "app"/"hr_db" schemas
```

## Explicit non-goals (don't build these without being asked)

- Multi-tenant / per-customer isolation — this is one org's internal tool.
- SSO / individual user accounts — current auth is one shared username/password on purpose
  (see `DESIGN_AUTH_AND_LOGGING.md` for the planned per-user + Entra ID SSO work).
- TLS termination — the Windows Service work (above) solves process supervision and a real
  WSGI server; it deliberately does not put TLS in front of the app. That's a reverse proxy
  (IIS/nginx) layered on top, not baked into the app itself.
- Per-schedule strategy overrides — schedules use each column's default strategy only.
- Cross-schema Oracle scanning (`ALL_*` views) — Oracle connections are scoped to the
  connecting user's own schema (`USER_TABLES` etc.) only.
- MongoDB heterogeneous-schema inference — `list_columns()` samples up to 100 documents
  and takes the first-seen type per field; it doesn't reconcile a field that holds
  different types across documents.
