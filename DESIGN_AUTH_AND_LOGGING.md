# Design: enterprise-grade auth & logging

Status: **draft — not yet built, pending sign-off on the open questions at the bottom.**

## Why

Confirmed in `app.py`: `AUTH_USERNAME`/`AUTH_PASSWORD` are a single fixed pair from env vars,
checked with exact equality. There is exactly one valid username in the whole system today.
That means:
- The audit log's `user=` field is only meaningful if literally one person ever uses Eclipse.
- There's no way to revoke one person's access without changing the password for everyone.
- There's no distinction between who can look at findings and who can irreversibly mask data.

This doc covers three phases: **Phase 1** (local multi-user auth + RBAC + session hardening),
**Phase 2** (Entra ID SSO), **Phase 3** (logging upgrades). Phase 1 and 3 have no external
dependencies and can ship independently of each other and of Phase 2.

---

## Phase 1 — real per-user accounts

### New: `core/users.py`
A local JSON store, same pattern as `connections.json`/`schedules.json`:

```json
{
  "users": [
    {
      "id": "uuid",
      "username": "rajiv",
      "password_hash": "$2b$12$...",
      "role": "admin",
      "disabled": false,
      "created_at": "2026-07-25T00:00:00Z",
      "failed_attempts": [],
      "locked_until": null
    }
  ]
}
```

Functions: `verify_password(username, password)`, `get_user(username)`, `create_user(username,
password, role)`, `set_password(username, new_password)`, `disable_user(username)`,
`record_failed_attempt(username)` / `is_locked(username)`.

- **Hashing**: `bcrypt` (new dependency). Passwords are never stored or compared in plaintext.
- **Bootstrap migration**: on first run, if `users.json` doesn't exist, create one `admin` user
  from the current `MASKFORGE_USERNAME`/`MASKFORGE_PASSWORD` env vars, hashed immediately.
  After that, the env vars are ignored — `users.json` is authoritative. Zero-downtime upgrade;
  nobody is locked out on deploy.
- **Provisioning**: no self-serve signup — this is admin-provisioned. New:
  `scripts/manage_users.py add --username --role [admin|viewer]`, `disable`, `reset-password`,
  listed alongside the existing `scripts/build_offline_bundle.sh`.

### Roles

Two roles, not a matrix — the line is "can look and assess" vs. "can change or execute
something irreversible":

| Action | viewer | admin |
|---|:---:|:---:|
| View connections list, active status | ✅ | ✅ |
| Scan for PHI, preview a mask (read-only, no DB writes) | ✅ | ✅ |
| Pick a column manually, view analysis | ✅ | ✅ |
| Add / edit / delete a connection | ❌ | ✅ |
| **Apply masking** | ❌ | ✅ |
| Configure or reset incremental tracking | ❌ | ✅ |
| Create / edit / delete / run-now a schedule | ❌ | ✅ |

### Route-level enforcement

One `@require_role("admin")` decorator, layered on top of the existing `require_login`
`before_request` hook — centralized, not scattered inline checks. Mapped against every current
route in `app.py`:

| Route | Method | Role |
|---|---|---|
| `/api/connections` | GET | viewer |
| `/api/connections` | POST | **admin** |
| `/api/connections/<id>` | PUT | **admin** |
| `/api/connections/<id>` | DELETE | **admin** |
| `/api/connections/<id>/activate` | POST | *see open question 1* |
| `/api/test-connection` | GET | viewer |
| `/api/scan` | POST | viewer |
| `/api/preview` | POST | viewer |
| `/api/apply` | POST | **admin** |
| `/api/categories`, `/api/tables`, `/api/tables/<t>/columns`, `.../analyze` | GET | viewer |
| `/api/findings/add` | POST | viewer *(no DB write — adds to the in-memory scan cache only)* |
| `/api/incremental/config` | GET | viewer |
| `/api/incremental/config` | POST | **admin** |
| `/api/incremental/status` | GET | viewer |
| `/api/incremental/reset` | POST | **admin** |
| `/api/jobs/<id>` | GET | viewer |
| `/api/schedules` | GET | viewer |
| `/api/schedules` | POST | **admin** |
| `/api/schedules/<id>` | PUT | **admin** |
| `/api/schedules/<id>` | DELETE | **admin** |
| `/api/schedules/<id>/run-now` | POST | **admin** |

### Session & login hardening

- Cookie flags: `SESSION_COOKIE_SECURE=True`, `HTTPONLY=True`, `SAMESITE="Lax"`. `SECURE`
  requires HTTPS in front of the app — ties to the separate TLS/reverse-proxy work.
- `PERMANENT_SESSION_LIFETIME` set (proposed: 8 hours) instead of lasting until process
  restart.
- CSRF protection via `Flask-WTF`'s `CSRFProtect` (new dependency) — covers every POST/PUT/
  DELETE automatically, no hand-rolled tokens.
- Login lockout: in-memory failed-attempt tracking per username (same pattern as the existing
  in-memory job tracking — no new infra). Proposed: 5 failures in 15 minutes → lock, audit-log
  a new `login_locked` event.

### Files touched

- **New**: `core/users.py`, `scripts/manage_users.py`, runtime `users.json` (gitignored, like
  `connections.json`).
- **Modified**: `app.py` (replace single-pair check with `core.users` lookups, add
  `require_role`, add CSRF init, add cookie/session config, add lockout checks in `/login`),
  `requirements.txt` (+ `bcrypt`, `+ Flask-WTF`).
- **Unchanged**: `templates/login.html` (same form; optionally add a "too many attempts" error
  state).

---

## Phase 2 — Entra ID SSO

Confirmed target: **Azure AD / Entra ID**. Planning only — not started, pending Phase 1 landing
first since the session contract (`session["username"]`, `session["role"]`) is what Phase 2
plugs into.

- **New**: `core/sso.py` — OIDC authorization-code flow via `msal` (new dependency): redirect to
  Entra ID, handle the callback, validate the token, read the `preferred_username` (or `email`)
  claim.
- **Role mapping**: an Entra ID group claim maps to `admin`/`viewer` — needs your tenant's group
  names/IDs before this can be finished.
- **New routes**: `/login/sso` (initiate), `/login/sso/callback` (handle the redirect back).
- **New env vars**: `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `ENTRA_CLIENT_SECRET`,
  `ENTRA_REDIRECT_URI`.
- **`templates/login.html`**: add a "Sign in with Microsoft" button.
- **Action item on your side, in parallel**: register an app in Entra ID (redirect URI, client
  secret, group claims configured) — code can't be finished/tested without those.
- **Open question 4** (below): do local accounts stay as break-glass access once SSO is live, or
  get retired.

Because Phase 1's RBAC checks key off `session["role"]` and nothing else, none of the Phase 1
work is thrown away once this lands — only how the session gets populated changes.

---

## Phase 3 — logging upgrades

Independent of Phase 1/2; can ship anytime.

- **`core/audit.py`**: switch from space-separated `key=value` lines to structured JSON lines —
  same information, ingestible by a real SIEM (Splunk, Datadog, Sentinel, ELK) instead of only
  `grep`-able. This is a breaking format change for anything already parsing the old lines; given
  the log is new and internal-only so far, a clean break is fine.
- **Optional syslog forwarding**: add a `SysLogHandler` alongside the existing
  `RotatingFileHandler`, gated on new env vars `AUDIT_SYSLOG_HOST` / `AUDIT_SYSLOG_PORT` (no-op
  if unset). Gets logs off the box in near-real-time instead of only existing as a locally
  rotated file — meaningfully closes the "same service account could delete its own audit trail"
  gap, short of full tamper-evident/write-once storage.
- **New: general access logging**, separate logger from the audit trail (different purpose,
  different retention) — method/path/status/duration/user via an `after_request` hook. Today
  there's no structured application log at all, only business-event audit entries.
- **Files touched**: `core/audit.py` (modified), possibly new `core/access_log.py`, `app.py`
  (register the `after_request` hook), `requirements.txt` unchanged (syslog handling is stdlib).

---

## Non-goals (this round)

- Self-service signup or password reset flows — admin-provisioned only.
- Full tamper-evident/write-once audit storage — syslog forwarding is the pragmatic middle
  ground; true immutability is a bigger, separate project.
- Fixing the **global "active connection"** being a single shared value across all
  sessions/users rather than per-session — see open question 1. Out of scope for this round
  unless you want it folded in.

## Open questions — need your call before/while building

1. **`/api/connections/<id>/activate`** — right now "the active connection" is one shared value
   in `connections.json`, global across every session, not per-user. Two people using Eclipse at
   the same time can fight over which connection is active. Options: (a) leave it admin-only for
   now as a stopgap, (b) make it viewer-permitted since it's just navigation, (c) fix the
   underlying issue and make "active connection" per-session (bigger change, arguably the
   *actually* correct fix, not scoped in this doc). Which one?
2. **Lockout threshold** — proposed 5 failed attempts / 15-minute window. Adjust?
3. **Session lifetime** — proposed 8 hours. Adjust?
4. **Post-SSO local accounts** — once Entra ID is live, do local `admin`/`viewer` accounts stay
   as break-glass access, or get retired entirely?
5. **Should `viewer` be allowed to run a scan?** It's read-only against the target database but
   does walk every table/column — real query load against a possibly production-adjacent
   database. Proposed yes (matches "can look and assess"); confirm.
