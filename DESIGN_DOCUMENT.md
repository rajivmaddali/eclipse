# Eclipse — System Design & Requirements Document

**Purpose of this document**: a single reference to bring to architecture review — what
Eclipse is, what it does, how it's built, and specifically what it needs from
infrastructure, so server/network/environment requirements can be finalized. Companion
documents referenced throughout: `PROMPT.md` (full build spec), `ALGORITHMS.md` (algorithm
detail), `DESIGN_AUTH_AND_LOGGING.md` (auth/RBAC/logging design), `ENTERPRISE_CHECKLIST.md`
(rollout tracker).

**Status**: core product built and running; Windows Service packaging built; auth/RBAC
upgrade and TLS are designed but not yet implemented (see §9, §12).

---

## 1. Purpose & scope

Eclipse discovers and masks PHI/PII in MySQL, Oracle, and MongoDB databases for [Org name]
— a Delphix-style tool: point it at a database, it scans every table/column (or collection,
for MongoDB) for sensitive data, shows what it found with a confidence score, and masks
selected columns with synthetic replacements that stay consistent across tables. Built for
one internal team's use against their own databases — not a multi-tenant product, not
customer-facing.

**In scope**: MySQL, Oracle, MongoDB — one dispatcher in `core/db.py` picks the right
backend per connection (`core/db_mysql.py`, `core/db_oracle.py`, `core/db_mongo.py`).
**Explicitly out of scope**: other engines (Postgres, SQL Server, etc.) — not designed for
or built.

---

## 2. System overview

| | |
|---|---|
| **Primary users** | Internal ops/data team members who need to identify and de-identify PHI/PII before data leaves a production-adjacent environment (e.g., copying to lower environments for testing). |
| **Deployment model** | One shared instance, installed as a Windows Service on a single machine, reached by the team over their browsers on the internal network. Not a per-person desktop install. |
| **Data touched** | Whatever MySQL databases are registered as connections — typically PHI-bearing tables (SSNs, names, diagnoses, MRNs, insurance IDs, etc.). |
| **Criticality** | Masking is a one-way, irreversible operation against real data. Treat with the same care as any tool with direct production-adjacent write access. |

---

## 3. Functional requirements

| ID | Requirement | Status |
|---|---|---|
| F1 | Register a database connection via HashiCorp Vault (credentials resolved live, never stored) or direct credentials (local dev only) | ✅ Built |
| F2 | Edit an existing connection, including converting between Vault and Direct | ✅ Built |
| F3 | Scan a connection's full schema and flag likely-PHI columns with a category (25 built-in categories) and confidence score | ✅ Built |
| F4 | Manually add any column to the findings list with an on-demand analysis, for anything the automatic scan misses | ✅ Built |
| F5 | Preview a masking strategy's output against sample rows before committing | ✅ Built |
| F6 | Apply masking to selected columns, with an explicit confirm step | ✅ Built |
| F7 | Track progress of a long-running apply job live | ✅ Built |
| F8 | Re-run masking incrementally (only new/changed rows) instead of the full table each time | ✅ Built |
| F9 | Schedule unattended scan-and-mask runs on a cadence | ✅ Built |
| F10 | Record an audit trail of logins, connection changes, scans, and masking actions | ✅ Built (plain-text format — see §9, §13.4) |
| F11 | Per-user accounts with role-based access (view vs. apply) | ⬜ Designed, not built — `DESIGN_AUTH_AND_LOGGING.md` |
| F12 | SSO via Azure AD / Entra ID | ⬜ Designed, not built |
| F13 | Re-categorize a finding after the fact (scanner-detected or manually-added) | ✅ Built |
| F14 | Define custom PHI/PII categories at runtime, for org-specific fields the built-in set doesn't cover | ✅ Built (manual-classification-only — never auto-detected; `redact`/`hash` strategies only, no `fake`, since there's no way to generate realistic synthetic data for a category Eclipse doesn't know the shape of) |

---

## 4. Non-functional requirements

| Category | Requirement | Current state |
|---|---|---|
| **Performance** | Masking must scale to tables with hundreds of millions of rows without unbounded memory growth or quadratic slowdown | ✅ Keyset pagination, not OFFSET — see `ALGORITHMS.md` §3 |
| **Consistency** | The same real value must mask to the same synthetic value everywhere it recurs, across tables | ✅ Deterministic hash-seeded generation — `ALGORITHMS.md` §2 |
| **Reversibility** | Masked output must not be reversible to the original value | ✅ One-way hash → PRNG seed, not an encoding of the value |
| **Availability** | The service should stay running unattended, survive reboots, and recover from a crash | ✅ Windows Service + `sc failure` auto-restart (configured at install time, not automatic out of the box) |
| **Confidentiality in transit** | Login credentials and PHI sample previews must not travel in plaintext | ⬜ **Not built.** No TLS in front of the app today — see §9, §12 |
| **Confidentiality at rest** | DB credentials must never be written to disk in plaintext | ✅ for Vault-backed connections. ⚠️ Direct-type connections *do* store credentials in plaintext locally, by design, as a local-dev-only fallback — see §12 |
| **Auditability** | Every sign-in and masking action must be attributable to an individual and timestamped | ⬜ Partially — audit log records actions, but **there is currently only one valid login for the entire system** (a single fixed username/password pair), so the "individual" attribution isn't real yet. See §9 |
| **Air-gapped operation** | Must run with no outbound internet access at runtime | ✅ Offline install bundle (`scripts/build_offline_bundle.sh`); Vault and the target databases (MySQL/Oracle/MongoDB) are the only network dependencies, all internal |

---

## 5. Architecture overview

### 5.1 Component diagram

```
                    ┌─────────────────────────────┐
  Team browsers ───▶│   Reverse proxy (TLS)       │  ◀── NOT YET BUILT (§9, §12)
  (internal net)     │   IIS / nginx, port 443     │
                    └──────────────┬──────────────┘
                                   │ HTTP, port 5050 (configurable)
                                   ▼
                    ┌─────────────────────────────┐
                    │  Eclipse — Windows Service   │
                    │  ┌───────────────────────┐  │
                    │  │ Flask app (routes,     │  │
                    │  │ auth, request glue)    │  │
                    │  ├───────────────────────┤  │
                    │  │ waitress (WSGI server) │  │
                    │  ├───────────────────────┤  │
                    │  │ APScheduler            │  │
                    │  │ (in-process, unattended│  │
                    │  │  scan+mask firing)     │  │
                    │  ├───────────────────────┤  │
                    │  │ In-memory: scan cache, │  │
                    │  │ job progress tracking  │  │
                    │  └───────────────────────┘  │
                    │                              │
                    │  Local disk:                 │
                    │   connections.json            │
                    │   schedules.json               │
                    │   incremental_state.json        │
                    │   logs/audit.log (rotating)      │
                    └──────────┬────────────┬───────┘
                               │            │
                    ┌──────────▼───┐   ┌────▼──────────────┐
                    │ HashiCorp     │   │ Target MySQL       │
                    │ Vault          │   │ database(s)        │
                    │ (credential    │   │ (one or more,      │
                    │  resolution)   │   │  wherever they live)│
                    └───────────────┘   └────────────────────┘
```

### 5.2 Tech stack

| Layer | Choice (pinned version) | Why |
|---|---|---|
| App framework | Flask `3.0.3` | Lightweight, no unneeded abstraction for a single-team internal tool |
| WSGI server | `waitress` `3.0.0` | Pure Python, Windows-compatible. **gunicorn does not run on Windows at all** (requires `fork()`) — not a viable alternative here |
| DB access | `mysql-connector-python` `8.4.0` (MySQL), `oracledb` `2.5.1` thin mode (Oracle, no Instant Client), `pymongo` `4.10.1` (MongoDB) | No ORM, deliberately — keyset pagination and batch UPDATE shape need to stay fully visible and controllable; thin-mode Oracle avoids bundling a native client for the air-gapped install |
| Synthetic data | `Faker` `25.2.0` | Large realistic-looking synthetic value space without hand-authoring generators per category |
| Secrets | `hvac` `2.4.0` (HashiCorp Vault client) | Org's existing secrets management |
| Scheduling | `APScheduler` `3.10.4` (`BackgroundScheduler`) | In-process, no separate service to deploy/monitor |
| Service hosting | `pywin32` `306` | Microsoft-sanctioned, PyPI-distributed — no third-party unsigned binary in the trust chain (rejected NSSM for this reason) |
| Config parsing | `PyYAML` `6.0.1` | Reads `config.yaml` (scan/mask tunables) |
| Frontend | Vanilla JS/CSS, no framework, no build step | Small surface area, no build pipeline to maintain in an air-gapped environment |
| State storage | Local JSON files | No database of its own; matches the "small internal tool" trust model already established |

Full pin list: `requirements.txt` (cross-platform) + `requirements-windows.txt` (`pywin32`,
`waitress` — kept separate so a Mac/Linux dev install doesn't need Windows-only packages).

---

## 6. Algorithms (summary — full detail in `ALGORITHMS.md`)

| Requirement | Algorithm | Complexity |
|---|---|---|
| Detect PHI in an unknown schema, no training data, fully explainable | Keyword name-match + regex value-match → composed confidence score | O(tables × columns × sample_size) |
| Synthetic, cross-table-consistent, irreversible replacement | SHA-256(category+value) seeds Faker/PRNG | O(1) per value |
| Mask huge tables without OOM or quadratic cost | Keyset pagination (`WHERE pk > last_pk`), never OFFSET | O(n) total |
| Cheap progress-bar denominator | `information_schema` estimate above a size threshold, exact count below it | O(1) or O(n), size-gated |
| Re-run masking without redoing the whole table | Per-table PK-or-timestamp checkpoint, tracked per column | O(new rows) |
| Unattended, restart-safe scheduling | JSON-persisted schedule defs, re-registered with APScheduler on boot | O(schedules) at startup |

---

## 7. Server & infrastructure requirements

These are **starting recommendations**, not load-tested figures — validate against your
actual table sizes and concurrent-user count before finalizing with your architect.

### 7.1 Host

| | Requirement |
|---|---|
| OS | Windows Server (2019 or later recommended), or Windows 10/11 Pro if a dedicated server isn't available — one machine, not per-person |
| Python | 3.11 or 3.12 (64-bit) — must match the version the offline bundle was built for (`scripts/build_offline_bundle.sh` takes this as a parameter) |
| CPU | 2–4 vCPU baseline. Masking is I/O-bound (round trips to MySQL dominate); CPU load is light per-row hashing/generation. Scale up only if running many large masking jobs concurrently — see §7.4 |
| RAM | 4 GB baseline. See the unbounded in-memory job history caveat in §7.4 before finalizing this for a long-uptime deployment |
| Disk | < 1 GB for the app + Python venv + wheelhouse. State files (`connections.json`, `schedules.json`, `incremental_state.json`) are KB-scale; `logs/audit.log` is capped at 25 MB (5 MB × 5 rotated backups). **Disk sizing for Eclipse itself is trivial** — the real disk consideration is the target MySQL databases, which Eclipse doesn't store a copy of anything from |
| Uptime model | Runs as a Windows Service — starts on boot, restarts on crash once `sc failure` recovery is configured (a one-time install step, not automatic by default) |

### 7.2 Network

| Direction | Endpoint | Port | Purpose |
|---|---|---|---|
| Inbound | Team browsers → Eclipse host | 5050 (configurable via `ECLIPSE_PORT`), or 443 once a TLS reverse proxy is added | Web UI |
| Outbound | Eclipse host → Vault | typically 8200 (or your org's Vault port) | Credential resolution, live per connect |
| Outbound | Eclipse host → each target MySQL host | 3306 (or custom) | Scanning and masking |
| None required | Eclipse host → internet | — | Runs fully air-gapped once installed; the offline bundle is built on a separate internet-connected machine |

Firewall rules needed: inbound to the Eclipse host's chosen port from the team's network
segment; outbound from the Eclipse host to Vault and to every MySQL host it will connect to.

### 7.3 Dependencies / prerequisites

- A reachable internal Vault instance, with a token or AppRole credential provisioned for
  Eclipse's service account (see §9 re: static token vs. AppRole).
- Network line-of-sight from the Eclipse host to every MySQL instance it will scan/mask.
- A service account to run the Windows Service under — least-privilege: read/write to the
  install directory only (for the local JSON state + logs), no broader host permissions.

### 7.4 Known scaling/operational gaps — flag for architect discussion

- **No cap on concurrent masking jobs.** Each `/api/apply` call spawns its own background
  thread; there's currently no limit on how many can run at once if multiple people trigger
  applies (or schedules fire) simultaneously. Not a problem at small team scale; worth a
  decision (a max-concurrency limit, or a queue) if usage grows.
- **In-memory job history has no eviction.** Completed job records accumulate in memory for
  the life of the process with no pruning — over a long service uptime with many apply runs,
  this grows unbounded. Two ways to handle it: a periodic scheduled restart of the service
  (simple, works today), or a code fix to prune old job records after N days (cleaner,
  not yet built). Needs a decision before committing to a long-uptime SLA.
- **Single point of failure.** One process, one machine, no clustering/HA. Acceptable for
  one internal team's tool; explicitly flag if the expectation is higher availability than
  "restarts itself after a crash."

---

## 8. Deployment architecture

- **Model**: Windows Service (`windows_service.py`, via `pywin32`), running `app.py`'s Flask
  object under `waitress`. One shared install, not per-person.
- **Install path**: offline bundle (`scripts/build_offline_bundle.sh`) — downloads all
  wheels (including Windows-only `pywin32`/`waitress` from `requirements-windows.txt`) on an
  internet-connected build machine, packages the app + wheels + generated
  `INSTALL_WINDOWS.txt`, carried into the air-gapped environment on removable media/internal
  file share.
- **Configuration**: via **System** environment variables (`setx /M`) — Windows Services
  don't see a logged-in user's own env vars. `VAULT_ADDR`, `VAULT_TOKEN`,
  `MASKFORGE_USERNAME`/`PASSWORD` (until Phase 1 auth replaces these), optional
  `ECLIPSE_HOST`/`ECLIPSE_PORT`.
- **Recovery**: crash-restart is configured once at install time via the Services app's
  Recovery tab or `sc failure` — not automatic without this step.

---

## 9. Security & compliance requirements

Full design in `DESIGN_AUTH_AND_LOGGING.md`; summarized here for the architecture review.

| Requirement | Current state | Planned |
|---|---|---|
| Individual, attributable login | ❌ **One fixed shared username/password for the entire system today** — confirmed in `app.py`; not "everyone uses their own name," literally one valid credential pair exists | Phase 1: per-user accounts, bcrypt-hashed passwords, stored in a local `users.json` |
| Role separation (view vs. apply) | ❌ None — anyone who logs in can do anything | Phase 1: `admin`/`viewer` roles, full route-by-role table in the design doc |
| SSO | ❌ None | Phase 2: Entra ID (OIDC), confirmed as target IdP |
| Login lockout / rate limiting | ❌ None — unlimited attempts | Phase 1 |
| Session hardening (secure cookies, timeout, CSRF) | ❌ None | Phase 1 |
| Encrypted transport | ❌ None — plaintext HTTP | Reverse proxy with TLS, not yet scoped in detail — architect input needed on which proxy (IIS/nginx) and cert provisioning |
| Credential storage | ✅ Vault-backed connections never touch disk. ⚠️ "Direct" connection type stores credentials in local plaintext JSON by design — intended as a local-dev fallback only; **flag if this needs to be disabled entirely for this deployment** | — |
| Vault auth method | ⚠️ Static long-lived `VAULT_TOKEN` env var | Should move to AppRole or another short-lived method per your Vault team's standard practice |
| Audit log format | ⚠️ Plain-text `key=value` lines, local file only | Phase 3: structured JSON + optional syslog forwarding to your SIEM |

---

## 10. Data retention & backup

| Artifact | Contents | Retention today | Notes |
|---|---|---|---|
| `logs/audit.log` | Login/logout, connection changes, scans, masking actions | Rotated at 5 MB × 5 backups (25 MB cap, oldest dropped) | If compliance requires longer retention than the rotation cap allows, this needs either a larger cap or (better) syslog forwarding to a system with its own retention policy — see §9 |
| `connections.json` | Connection metadata (Vault paths, or plaintext creds for Direct-type) | No backup today — local file only | Needs a backup/DR story if this runs in an environment with disk-loss risk |
| `schedules.json`, `incremental_state.json` | Schedule definitions, incremental checkpoints | Same as above | Loss means schedules need re-creating and incremental runs fall back to full-table on next run — not data loss, but an operational disruption |

---

## 11. Environments

Not yet formally defined — recommend at minimum:
- **Production**: the single shared Windows Service instance, connected to real (or
  production-adjacent) MySQL sources, TLS-fronted once built.
- **Test/staging**: a second instance (or the same binary run locally) against a copy of a
  representative schema, used to validate new masking strategies or scan tuning before
  they touch anything real.

---

## 12. Open decisions for architecture review

1. **TLS**: which reverse proxy (IIS vs. nginx vs. an existing internal load balancer),
   and where certs come from — needs to be decided and scoped before go-live.
2. **Vault auth method**: static token (current) vs. AppRole — depends on your Vault team's
   policy.
3. **"Direct" connection type**: should plaintext local credential storage be disabled
   entirely for this deployment, or kept available for a lower/test environment only?
4. **Concurrency limit** on masking jobs (§7.4) — needed now, or acceptable to defer?
5. **Job-history memory growth** (§7.4) — periodic restart as a stopgap, or prioritize the
   code fix?
6. **Audit log retention** — does 25 MB local rotation meet your compliance requirement, or
   does syslog/SIEM forwarding need to be in the initial rollout rather than a follow-up?
7. **Environments** (§11) — confirm whether a staging instance is required before
   production go-live.
8. **Phase 1 auth timeline** — design is ready and reviewed; go/no-go on building it before
   or after this infrastructure work lands.

---

## 13. Current setup — configuration reference

Everything below reflects **what's actually implemented today**, not aspirational/planned
state — where something is designed but not built, it says so explicitly (matches §9's
Phase 1/2/3 distinctions). Every `<PLACEHOLDER>` is a value specific to your environment;
nothing in the app defaults to a real hostname/credential.

### 13.1 Environment variables

Set as **System** environment variables on the Eclipse host (Windows Services don't see a
logged-in user's own env vars — see §8), via `setx /M` or System Properties.

| Variable | Placeholder | Required? | Notes |
|---|---|---|---|
| `VAULT_ADDR` | `https://<VAULT_HOST>:<VAULT_PORT>` | Yes, if using Vault-backed connections | e.g. `https://vault.internal.example.org:8200` |
| `VAULT_TOKEN` | `<VAULT_TOKEN>` | Yes, if using Vault-backed connections | Static token today — see §9 re: AppRole migration |
| `MASKFORGE_USERNAME` | `<ADMIN_USERNAME>` | No — auto-generated if unset (printed to console once) | The **only** valid login username system-wide today (see §9) |
| `MASKFORGE_PASSWORD` | `<ADMIN_PASSWORD>` | No — auto-generated if unset (printed to console once) | Rotate this immediately after first login if you let it auto-generate |
| `ECLIPSE_HOST` | `<BIND_ADDRESS>` | No (defaults to `0.0.0.0`, all interfaces) | Set to `127.0.0.1` to restrict to localhost-only until TLS is in front |
| `ECLIPSE_PORT` | `<PORT>` | No (defaults to `5050`) | Change if `5050` collides with something else on the host |

### 13.2 Database connections (configured in-app, not via env vars)

Each connection is added through the UI (sidebar → **Add Connection**), not a config file.
Two shapes:

**Vault-backed** (recommended path):

| Field | Placeholder | Example |
|---|---|---|
| Name | `<CONNECTION_NAME>` | `HR Production (read-copy)` |
| Vault path | `secret/eclipse/connections/<CONNECTION_NAME>` | `secret/eclipse/connections/hr_db` |

The Vault secret at that path must contain: `host=<DB_HOST>`, `port=<DB_PORT>`,
`user=<DB_USER>`, `password=<DB_PASSWORD>`, `database=<DB_NAME>`.

**Direct** (local-dev/test only — plaintext local storage, see §9):

| Field | Placeholder |
|---|---|
| Host | `<DB_HOST>` |
| Port | `<DB_PORT>` (MySQL default `3306`) |
| User | `<DB_USER>` |
| Password | `<DB_PASSWORD>` |
| Database | `<DB_NAME>` |

### 13.3 Server / network placeholders (for §7)

| Placeholder | Used for |
|---|---|
| `<ECLIPSE_SERVER_HOSTNAME>` | The one machine running the Windows Service — what the team types into their browser: `http://<ECLIPSE_SERVER_HOSTNAME>:<PORT>` |
| `<WINDOWS_SERVER_VERSION>` | e.g. `Windows Server 2022` — confirm against §7.1 |
| `<VAULT_HOST>` / `<VAULT_PORT>` | Your org's Vault instance (§7.2) |
| `<REVERSE_PROXY_HOSTNAME>` | Once TLS is added (§12 open decision #1) — what the team actually browses to, fronting the Eclipse host |
| `<SERVICE_ACCOUNT_NAME>` | The least-privilege Windows account the service runs under (§7.3) |

### 13.4 Current logging implementation

This is exactly what's built today — the Phase 3 upgrades in `DESIGN_AUTH_AND_LOGGING.md`
(structured JSON, syslog/SIEM forwarding) are **designed, not implemented**.

- **Mechanism**: Python's stdlib `logging` module, one logger (`eclipse.audit`), one
  `RotatingFileHandler`.
- **Location**: `logs/audit.log`, relative to the app's install directory.
- **Rotation**: 5 MB per file, 5 backups kept (`audit.log.1` … `audit.log.5`), oldest
  dropped — 25 MB total cap, local disk only, no external shipping.
- **Format**: plain text, one line per event, space-separated `key=value` pairs, UTC
  timestamps:
  ```
  2026-07-25T09:56:05Z event=finding_added_manually user=rajiv ip=127.0.0.1 connection=Local MySQL column=actor.ssn category=MEMBER_ID
  ```
- **What's logged**: `login_success` / `login_failure` / `logout`, `connection_updated`,
  `scan`, `finding_added_manually`, `custom_category_added` / `custom_category_removed`,
  `apply_mask_requested` / `apply_mask_column_done` / `apply_mask_column_failed`,
  `incremental_config_set` / `incremental_checkpoint_reset`, `schedule_created` /
  `schedule_updated` / `schedule_deleted` / `schedule_run_now`, and the scheduler's own
  `schedule_scan` / `schedule_scan_failed` / `schedule_run_failed` /
  `schedule_apply_column_done` / `schedule_apply_column_failed` (`user=scheduler` for
  unattended runs).
- **What's *not* logged**: general HTTP request/response access logging (only the
  business-event audit trail above exists — no separate request log today), and there is
  no log shipping off the host — see §9/§12 for the planned upgrade.

---

## Related documents

- `PROMPT.md` — full build spec, reusable as a prompt
- `ALGORITHMS.md` — algorithm requirements/design detail
- `DESIGN_AUTH_AND_LOGGING.md` — auth/RBAC/SSO/logging design, full route-by-role table
- `ENTERPRISE_CHECKLIST.md` — consolidated rollout tracker, tiered by priority
