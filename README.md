# Eclipse

![CI](https://github.com/rajivmaddali/eclipse/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Engines](https://img.shields.io/badge/engines-MySQL%20%7C%20Oracle%20%7C%20MongoDB-informational)
![Status](https://img.shields.io/badge/status-internal%20tool-lightgrey)

Delphix-style PHI/PII discovery and masking tool: point it at a database, it scans every
table/column (or collection, for MongoDB) for sensitive data, shows what it found with a
confidence score, and masks selected columns with synthetic replacements that stay
consistent everywhere the same value recurs.

<p align="center">
  <img src="docs/screenshots/findings.png" alt="Eclipse scan findings — flagged PHI columns with category, confidence, sample values, and masking strategy" width="850">
</p>

**Internal tool** — built for one org's own databases, not a multi-tenant product. Handles
PHI; treat every environment running it accordingly (see [Security notes](#security-notes)).

## Contents

- [Quick start](#quick-start)
- [Configuration](#configuration)
- [How it works](#how-it-works)
- [Masking strategies](#masking-strategies)
- [Scope / what's not here](#scope--whats-not-here)
- [Security notes](#security-notes)
- [Roadmap / docs](#roadmap--docs)
- [Contributing](#contributing)

---

## Quick start

```bash
git clone https://github.com/rajivmaddali/eclipse.git
cd eclipse
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

<p align="center">
  <img src="docs/screenshots/login.png" alt="Eclipse login screen" width="500">
</p>

Open `http://localhost:5050`, sign in (see [Configuration](#configuration) for the
username/password env vars), click **+ Add Connection**, point it at a MySQL/Oracle/MongoDB
database, then **Scan for PHI**.

New to the codebase? Read [CONTRIBUTING.md](CONTRIBUTING.md) for a full walkthrough — project
layout, how each piece fits together, and how to make a change.

---

## Configuration

| Env var | Required | Purpose |
|---|---|---|
| `MASKFORGE_USERNAME` / `MASKFORGE_PASSWORD` | No — auto-generates a one-time password and prints it if unset | App login (single shared account today) |
| `VAULT_ADDR` / `VAULT_TOKEN` | No | Only needed if you use a **Vault**-type connection instead of **Direct** (see below) |

`config.yaml` holds global tool settings (`scan.sample_size`, `scan.confidence_threshold`,
`mask.batch_size`) — safe to commit, contains no secrets.

### Connections

Two independent choices per connection, set from the **+ Add Connection** modal:

<p align="center">
  <img src="docs/screenshots/add-connection-oracle.png" alt="Add Connection modal showing the Oracle engine picker with Service Name / SID toggle" width="500">
</p>

- **Credential source**: **Vault** (only `{name, vault_path}` stored; host/user/password
  resolved from HashiCorp Vault fresh on every use — use this for anything beyond local dev)
  or **Direct** (host/port/user/password stored in `connections.json`, plaintext — local
  dev/testing only, **never commit this file**, it's already in `.gitignore`).
- **Database engine**: MySQL, Oracle (Service Name or SID, per the toggle above), or MongoDB
  (optional separate Auth Source).

---

## How it works

1. **Scan** — walks every table/column (MySQL/Oracle) or samples up to 100 documents per
   collection (MongoDB), flags PHI/PII using two signals: column-name keywords (`ssn`, `dob`,
   `email`, `mrn`, `diagnosis`, ...) and regex match against sampled values (SSN/email/
   phone/zip/ICD-10/MAC/VIN/IPv4/credit-card shape). ~25 categories covered, plus
   org-defined custom categories. Tables/collections without a usable single-column primary
   key (MongoDB always has `_id`, so this only applies to MySQL/Oracle) are flagged
   `maskable: false` — see `actor_movie.actor_ssn` in the screenshot above.
2. **Preview** — dry run, original vs. masked value for a few rows. No writes.
3. **Apply** — masks selected columns for real, requires typing `CONFIRM`. Streams rows in
   keyset-paginated batches (`mask.batch_size`), one connection for the whole run, committed
   per batch — large tables don't load into memory at once, and partial progress survives an
   interruption. Can also run **incrementally** (only rows changed since the last run, by PK
   or timestamp checkpoint — persisted in `incremental_state.json`, survives a restart) and on
   a **schedule** (in-process, APScheduler).

**Masking is deterministic**: the same `(category, original_value)` always produces the same
masked output (seeded from `sha256(category:value)`), so a value duplicated across tables
masks to the *same* fake value everywhere, preserving referential integrity.

## Masking strategies

Per column: `fake` (realistic synthetic value via Faker), `redact`, or `hash` (SHA-256) where
offered. Numeric-typed columns get digit-only masked values instead of a string that would
fail the write.

## Scope / what's not here

<details>
<summary>Expand — known limitations, read before relying on this for compliance</summary>

- Free-text/unstructured PHI (e.g. an SSN embedded in a `notes` sentence) isn't detected —
  this is a column-level scanner, not NLP entity extraction.
- JSON columns are opaque text; nested PHI inside JSON fields isn't detected.
- BLOB/photo columns aren't scanned or maskable.
- No saved scan history — each scan is in-memory, lost on restart (incremental/masking
  checkpoints *do* persist — see "How it works" above).
- Applying masks is irreversible unless you've taken a backup first. **Always snapshot the
  target database before Apply.**

</details>

## Security notes

<details>
<summary>Expand</summary>

- `connections.json` (Direct-type credentials), `logs/`, and other runtime state files are
  gitignored — never commit them. See `.gitignore`.
- The current login is **one shared username/password for the whole system** — real per-user
  accounts + RBAC are designed but not yet built (see Roadmap below).
- No TLS is set up by the app itself — put a reverse proxy (nginx/IIS) with TLS in front
  before pointing real users at anything beyond `localhost`.

</details>

## Roadmap / docs

Deeper design and deployment docs, in rough reading order for someone picking this up fresh:

| Doc | Covers |
|---|---|
| [PROMPT.md](PROMPT.md) | Full build spec — what to build and *why*; the best single doc to read to understand the whole system |
| [DESIGN_DOCUMENT.md](DESIGN_DOCUMENT.md) | Architecture, tech stack, NFRs, current state vs. requirements |
| [ALGORITHMS.md](ALGORITHMS.md) | Scan/mask algorithm detail (keyset pagination, deterministic masking, confidence scoring) |
| [DESIGN_AUTH_AND_LOGGING.md](DESIGN_AUTH_AND_LOGGING.md) | Planned multi-user auth + RBAC + Entra ID SSO + logging upgrades |
| [ENTERPRISE_CHECKLIST.md](ENTERPRISE_CHECKLIST.md) | Prioritized "what's done vs. not" tracker for production readiness |
| [ENTERPRISE_DEPLOYMENT_GUIDE.md](ENTERPRISE_DEPLOYMENT_GUIDE.md) | AD/Vault/Linux(+Podman)/Windows production setup, with code sketches |
| [PRODUCTION_PLACEHOLDERS.md](PRODUCTION_PLACEHOLDERS.md) | Every config placeholder across every auth/platform option, organized by which team to hand each section to |

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Every push/PR to `main` runs `ruff` (correctness rules
only — unused imports, undefined names, duplicate keys, syntax errors) via
[GitHub Actions](.github/workflows/ci.yml).
