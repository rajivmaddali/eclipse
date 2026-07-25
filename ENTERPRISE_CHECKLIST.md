# Enterprise readiness checklist

Consolidated from everything discussed so far. Organized by priority, not by area — the
question this answers is "what has to happen before this is safe to run for real," not
"what's technically interesting to build." Companion docs have the full design detail for
the items marked with a link; this file is the tracker.
[DESIGN_AUTH_AND_LOGGING.md](DESIGN_AUTH_AND_LOGGING.md) covers local auth/RBAC/Entra ID SSO
design; [ENTERPRISE_DEPLOYMENT_GUIDE.md](ENTERPRISE_DEPLOYMENT_GUIDE.md) covers AD/Vault
placeholders and Linux + Windows production setup;
[PRODUCTION_PLACEHOLDERS.md](PRODUCTION_PLACEHOLDERS.md) is the full fill-in-the-blank
worksheet covering every auth/secrets/platform option, to hand to the relevant teams.

Legend: ✅ already built · ⬜ not started

---

## Tier 1 — blocking. Don't run this against real PHI at enterprise scale without these.

### Auth
- ⬜ Real per-user accounts (currently: **one fixed shared username/password for the entire
  system** — confirmed in `app.py`, not a per-person credential at all). See
  [DESIGN_AUTH_AND_LOGGING.md](DESIGN_AUTH_AND_LOGGING.md) Phase 1.
- ⬜ Role-based access control — at minimum, separate "can view" from "can apply masking."
  Full route-by-role table in the design doc.
- ⬜ Hashed passwords (bcrypt) — currently compared against a plaintext env var.
- ⬜ Login lockout / rate limiting — currently unlimited attempts.
- ⬜ Session hardening — secure/HttpOnly/SameSite cookies, real expiry, CSRF protection.

### Transport & runtime
- ⬜ TLS in front of the app — logins and PHI sample previews currently travel in plaintext
  over HTTP with no reverse proxy in front. **Still open even after the Windows Service
  work below** — that solves "stays running," not "encrypted in transit."
- ✅ Production WSGI server — `windows_service.py` runs the app under `waitress` (pure
  Python, Windows-compatible; gunicorn does not run on Windows at all, it needs `fork()`).
- ✅ Process supervision with auto-restart — deployment target is confirmed as **Windows
  Service on one shared machine** (not per-person desktop installs). `windows_service.py`
  registers Eclipse as a real Windows Service via `pywin32`; auto-restart-on-crash is
  configured via `sc failure` / the Services app's Recovery tab (documented in the bundle's
  `INSTALL_WINDOWS.txt`, not automatic — needs to be set once at install time).
- ⬜ Linux production deployment path — no `systemd` unit / `gunicorn` config exists yet;
  today's only production runtime story is the Windows Service above. See
  [ENTERPRISE_DEPLOYMENT_GUIDE.md](ENTERPRISE_DEPLOYMENT_GUIDE.md) for the placeholder unit
  file and reverse-proxy config.
- ⬜ Security headers (HSTS, `X-Content-Type-Options`, `X-Frame-Options`, CSP) — none set today.
- ⬜ Rate limiting on `/login` and API routes — unlimited requests today, beyond the login
  lockout above.
- ⬜ Health check endpoint (`/healthz`) for a load balancer or Windows Service watchdog to poll.

### Secrets
- ✅ DB credentials via HashiCorp Vault, resolved fresh per connect, never written to disk
  (the "Vault" connection type).
- ⬜ Vault auth method — currently expects a static `VAULT_TOKEN` env var. Enterprise Vault
  deployments generally expect AppRole or another short-lived auth method instead of a
  long-lived static token. See [ENTERPRISE_DEPLOYMENT_GUIDE.md](ENTERPRISE_DEPLOYMENT_GUIDE.md)
  for the AppRole policy/env var placeholders and the `core/vault.py` change needed.
- ⬜ App's own login secrets (`MASKFORGE_USERNAME`/`PASSWORD`) currently passed as raw shell
  env vars in the run command — move to a proper secrets manager or systemd
  `EnvironmentFile` once Phase 1 auth replaces this mechanism anyway.

### Process / governance (not code)
- ⬜ Decide and document: does Eclipse ever run against true production, or only against a
  copy/replica? Masking is irreversible — there should be a written answer to "what do we do
  if the wrong column gets masked" before this touches anything that matters, independent of
  any code change.
- ✅ Deployment platform decided: **Windows Service, one shared machine, air-gapped**, via
  `scripts/build_offline_bundle.sh` + `windows_service.py`. Team reaches it over the browser
  at `http://<machine>:5050` (until TLS lands, above).

---

## Tier 2 — should follow shortly after Tier 1 lands

### Auth
- ⬜ SSO via Entra ID (confirmed target IdP) — see design doc Phase 2. Needs an app
  registration on your side (redirect URI, client secret, group claims) before it can be
  finished.
- ⬜ Decide: do local accounts stay as break-glass access once SSO is live, or get retired.
  (Open question in the design doc.)
- ⬜ Fix "active connection" being one global value shared across every session instead of
  per-user — surfaced while mapping RBAC routes; two people using Eclipse at once currently
  fight over which connection is active. (Open question in the design doc.)

### Logging
- ✅ Audit log exists — every login, connection change, scan, apply request/result,
  incremental config change, and schedule action writes a line with timestamp/user/IP/detail.
- ⬜ Structured (JSON) log format — currently plain `key=value` text lines, not directly
  SIEM-ingestible.
- ⬜ Ship logs off-box (syslog forwarding to Splunk/Datadog/Sentinel/ELK, whatever you run) —
  currently only a locally-rotated file, which the app's own service account could delete.
- ⬜ General request/error logging, separate from the business-event audit trail — currently
  no structured application log exists at all outside the audit events.

### Data durability
- ⬜ Persistent volume + backup plan for the local state files (`connections.json`,
  `schedules.json`, `incremental_state.json`, `logs/`) if this runs in a container — currently
  plain files on local disk with no backup story.

---

## Tier 3 — worth doing, not blocking

- ⬜ Full tamper-evident/write-once audit storage, if compliance eventually requires it beyond
  "shipped to an external SIEM in near-real-time."
- ⬜ Per-schedule masking-strategy overrides (currently every scheduled run uses each column's
  default strategy only).

---

## Suggested order

1. Confirm deployment platform + the production-vs-copy governance question (unblocks
   everything else).
2. Tier 1 auth (Phase 1 in the design doc) — I have the design ready, waiting on your go-ahead
   and answers to its five open questions.
3. TLS + WSGI server + process supervision, in parallel with #2 since they don't depend on it.
4. Tier 1 secrets hardening (Vault AppRole).
5. Tier 2 logging upgrades (independent, can start anytime).
6. Entra ID SSO once #2 has landed.
