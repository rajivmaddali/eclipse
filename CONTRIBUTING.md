# Contributing to Eclipse

A step-by-step walkthrough for getting set up and making a change — written for someone
joining this codebase with no prior context.

---

## 1. Prerequisites

- Python 3.11+ (`python3 --version`)
- Git
- A MySQL, Oracle, or MongoDB instance to test against — or use the bundled sample data
  generator for a quick MySQL setup (§4 below)
- Optional: a HashiCorp Vault instance, only if you're testing the **Vault** connection type
  rather than **Direct**

---

## 2. Clone and set up

```bash
git clone https://github.com/rajivmaddali/eclipse.git
cd eclipse

python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate

pip install -r requirements.txt
```

No `.env` file exists yet in the repo (see the open item in
[ENTERPRISE_DEPLOYMENT_GUIDE.md](ENTERPRISE_DEPLOYMENT_GUIDE.md) §5 to add one) — for now,
export what you need directly:

```bash
export MASKFORGE_USERNAME=youruser
export MASKFORGE_PASSWORD=yourpassword
```

Leave both unset and the app auto-generates a one-time password, printed to the console on
first run — fine for a quick local check.

```bash
python app.py
```

Open `http://localhost:5050` and sign in.

---

## 3. Project structure tour

```
app.py                    Flask routes — auth, request/response glue for every /api/* endpoint
config.py, config.yaml    Scan/mask tunables (sample size, confidence threshold, batch size)

core/
  db.py                   Dispatcher — picks db_mysql/db_oracle/db_mongo by connection's db_type
  db_mysql.py             MySQL backend: connect, list tables/columns, sample, keyset-paginated UPDATE
  db_oracle.py            Oracle backend (oracledb, thin mode — no Instant Client needed)
  db_mongo.py             MongoDB backend (pymongo) — "_id"-keyed pagination, schema sampling
  scanner.py              PHI/PII detection: keyword + regex heuristics, confidence scoring
  masker.py               Deterministic synthetic replacement, strategies (fake/redact/hash), incremental wrapper
  connections.py          Connection registry (connections.json) — Vault vs. Direct, credential resolution
  vault.py                HashiCorp Vault KV v2 client
  incremental.py          Per-table/per-column checkpoint store for incremental masking
  scheduler.py            In-process scheduler (APScheduler) for scheduled masking runs
  jobs.py                 Background job tracking + progress polling for long-running scans/masks
  audit.py                Audit log (logs/audit.log) — every login, connection change, scan, apply
  custom_categories.py    Org-defined PHI categories on top of the built-in ~19

templates/                Jinja2 HTML (index.html = main app shell, login.html = login page)
static/                    app.js (vanilla JS, no framework/build step), style.css, login.css

scripts/
  build_offline_bundle.sh  Builds an air-gapped Windows install bundle (wheels + app + instructions)

windows_service.py         Registers Eclipse as a Windows Service (pywin32 + waitress)
generate_sample_data.py    Populates a MySQL "app" database with realistic test PHI data
sample_data.sql            Schema for the sample data above
```

Design docs live at the repo root — see the table in [README.md](README.md#roadmap--docs) for
what each one covers and the order to read them in.

---

## 4. Get test data quickly (MySQL)

If you don't have a database handy to scan against:

```bash
mysql -u root -e "CREATE DATABASE app;"
mysql -u root app < sample_data.sql
python3 generate_sample_data.py
```

This creates `person`, `address`, `insurance_claims`, and `prescriptions` tables with
realistic fake PHI — including the same SSN deliberately duplicated between `person` and
`insurance_claims`, so you can verify masking produces the *same* fake value in both places
(the whole point of deterministic masking).

Add a Direct connection in the UI pointing at this `app` database to try a full scan → preview
→ apply cycle safely.

---

## 5. Making a change

1. **Branch off `main`**: `git checkout -b <short-description>` (e.g. `add-postgres-backend`,
   `fix-scheduler-timezone`).
2. **Match the existing patterns, don't introduce new ones without discussion**:
   - New DB engine → a new `core/db_<engine>.py` implementing the same function signatures as
     `core/db_mysql.py`, registered in `core/db.py`'s `_BACKENDS` dict. Normalize its native
     column types into the shared vocabulary (`int`/`decimal`/`date`/`datetime`/`string`/
     `binary`/`other`) — see the `_TYPE_MAP` pattern in any existing `db_*.py`.
   - New state that needs to persist → a new local JSON file following the
     `connections.json`/`schedules.json` pattern (a `_load_raw()`/`_save_raw()` pair), not a
     new database dependency, unless you're deliberately changing that architecture (see the
     horizontal-scaling note in `ENTERPRISE_DEPLOYMENT_GUIDE.md` §5 first).
   - Frontend: vanilla JS in `static/app.js`, no framework, no build step. CSS custom
     properties for theming (light/dark).
3. **No test suite exists yet** — verify manually: run a scan, preview, and (against sample
   data, never real PHI) an actual apply, plus check the browser console for JS errors after
   any UI change.
4. **Run `ruff` before pushing** (also runs in CI on every push/PR, see
   `.github/workflows/ci.yml`):
   ```bash
   pip install -r requirements-dev.txt
   ruff check .
   ```
   Scoped to correctness rules only (unused imports, undefined names, duplicate dict keys,
   syntax errors) — not a style debate, just catches real bugs before they ship. See
   `pyproject.toml` for the exact rule selection.
5. **Commit messages**: focus on *why*, not *what* — the diff already shows what changed.
6. **Open a PR against `main`**, tag someone for review. Small internal team — no CLA, but CI
   (the `ruff` check above) does run automatically on every PR.

---

## 6. What never gets committed

Already covered by `.gitignore`, but worth knowing *why*:

- `connections.json`, `schedules.json`, `incremental_state.json`, `custom_categories.json` —
  per-environment runtime state, not shared code. `connections.json` in particular can hold
  **plaintext database credentials** for Direct-type connections.
- `logs/` — audit log, may contain usernames/IPs/connection names from real usage.
- `venv/`, `__pycache__/`, `dist/` — regenerable, and `dist/` in particular can be large
  (bundled wheels for the offline Windows installer).
- Any `.env` file — real secrets, once one exists (see the `.env.example` template referenced
  in `ENTERPRISE_DEPLOYMENT_GUIDE.md` §5).

If you're ever unsure whether something is safe to commit, check whether it contains a real
hostname/credential/token — if yes, it almost certainly belongs in `.gitignore`, not in git
history (which doesn't forget, even after a later commit removes the file).

---

## 7. Where to ask questions

- **Design rationale** ("why does X work this way") — check
  [PROMPT.md](PROMPT.md)/[DESIGN_DOCUMENT.md](DESIGN_DOCUMENT.md)/[ALGORITHMS.md](ALGORITHMS.md)
  first; most non-obvious decisions have a "why" line documented there.
- **Auth/RBAC/logging plans** — [DESIGN_AUTH_AND_LOGGING.md](DESIGN_AUTH_AND_LOGGING.md),
  including a list of open questions still needing a decision.
- **What's production-ready vs. not** — [ENTERPRISE_CHECKLIST.md](ENTERPRISE_CHECKLIST.md).
- Anything else — ask the repo owner directly.
