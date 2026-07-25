# Enterprise deployment guide — AD auth, Vault, Linux & Windows, production hardening

Status: **placeholders and design, not built.** Everything in this file is a concrete
starting point (env vars, config files, code sketches) for an enterprise rollout, written so
your team can fill in the blanks with real values (AD domain, Vault address, TLS certs) and
land each piece independently. It complements two existing docs rather than replacing them:

- [DESIGN_AUTH_AND_LOGGING.md](DESIGN_AUTH_AND_LOGGING.md) — local multi-user accounts + RBAC
  (Phase 1, no external dependencies, buildable today) and Entra ID SSO (Phase 2).
- [ENTERPRISE_CHECKLIST.md](ENTERPRISE_CHECKLIST.md) — the prioritized tracker; this file is
  the "how," that file is the "what's done."
- [PRODUCTION_PLACEHOLDERS.md](PRODUCTION_PLACEHOLDERS.md) — every placeholder value across
  every option (including ones not detailed here, like Kerberos/SPNEGO and SAML/ADFS as
  alternative auth methods, gMSA as an alternative Windows service account, Apache/HAProxy as
  alternative Linux reverse proxies) in one worksheet, organized by which team to hand each
  section to.

Assumed enterprise environment: an internal network with an existing Active Directory /
Entra ID tenant, an existing HashiCorp Vault cluster (not the dev-mode single-node Vault this
was likely built against), a mix of Linux and Windows server capacity — **Linux hosts run
Podman** (confirmed) — and a reverse proxy/load balancer already standard for other internal
apps.

---

## 1. Authentication against Active Directory

"AD auth" splits into two different integrations depending on which AD your org actually
runs — pick one, don't build both:

| | On-prem Active Directory (LDAP/Kerberos) | Entra ID (Azure AD) |
|---|---|---|
| When to use | AD is on-prem, no plan to front it with Entra ID | AD is cloud-native, or on-prem AD is synced to Entra ID via Entra Connect (most hybrid shops) |
| Protocol | LDAP bind against a domain controller | OIDC authorization-code flow (browser redirect) |
| Already designed? | No — new, this doc | Yes — [DESIGN_AUTH_AND_LOGGING.md](DESIGN_AUTH_AND_LOGGING.md) Phase 2 |
| New dependency | `ldap3` | `msal` |

If your AD is hybrid (on-prem AD + Entra Connect, the common case), **prefer Entra ID SSO**
— it's the modern front end for hybrid AD too, and it's already fully designed. Use the LDAP
option below only if there's no Entra ID tenant to redirect to at all.

### 1a. Option A — on-prem AD via LDAP bind

New file `core/ad_auth.py`:

```python
"""
LDAP bind authentication against on-prem Active Directory. Two binds per login attempt:
1. Service account bind (AD_BIND_DN/AD_BIND_PASSWORD) to search for the user's DN.
2. The user's own DN + their submitted password, to actually verify the credential --
   never compare a password against anything read out of LDAP.
"""
import ldap3

AD_SERVER = "ldaps://dc01.corp.example.com:636"        # <-- placeholder: your DC(s)
AD_BASE_DN = "DC=corp,DC=example,DC=com"                # <-- placeholder: your domain
AD_BIND_DN = "CN=svc-eclipse,OU=ServiceAccounts,DC=corp,DC=example,DC=com"  # <-- placeholder
AD_BIND_PASSWORD = "<from Vault, not hardcoded>"         # <-- placeholder
AD_USER_SEARCH_BASE = "OU=Users,DC=corp,DC=example,DC=com"                  # <-- placeholder
AD_GROUP_ADMIN_DN = "CN=Eclipse-Admins,OU=Groups,DC=corp,DC=example,DC=com" # <-- placeholder
AD_GROUP_VIEWER_DN = "CN=Eclipse-Viewers,OU=Groups,DC=corp,DC=example,DC=com" # <-- placeholder


def authenticate(username, password):
    """Returns {"username": ..., "role": "admin"|"viewer"} or None if auth/authz fails."""
    server = ldap3.Server(AD_SERVER, use_ssl=True)
    service_conn = ldap3.Connection(server, AD_BIND_DN, AD_BIND_PASSWORD, auto_bind=True)

    service_conn.search(
        AD_USER_SEARCH_BASE,
        f"(sAMAccountName={ldap3.utils.conv.escape_filter_chars(username)})",
        attributes=["distinguishedName", "memberOf"],
    )
    if not service_conn.entries:
        return None
    user_entry = service_conn.entries[0]
    user_dn = str(user_entry.distinguishedName)

    try:
        user_conn = ldap3.Connection(server, user_dn, password, auto_bind=True)
        user_conn.unbind()
    except ldap3.core.exceptions.LDAPBindError:
        return None  # wrong password

    groups = {str(g) for g in user_entry.memberOf}
    if AD_GROUP_ADMIN_DN in groups:
        role = "admin"
    elif AD_GROUP_VIEWER_DN in groups:
        role = "viewer"
    else:
        return None  # authenticated but not authorized -- not in either Eclipse group

    return {"username": username, "role": role}
```

Env vars (replace the hardcoded placeholders above with these once wired up):
`AD_SERVER`, `AD_BASE_DN`, `AD_BIND_DN`, `AD_BIND_PASSWORD` (from Vault, see §2 — never a
plaintext env var for a service account password), `AD_USER_SEARCH_BASE`,
`AD_GROUP_ADMIN_DN`, `AD_GROUP_VIEWER_DN`.

`app.py`'s `/login` route calls `ad_auth.authenticate(username, password)` instead of
`hmac.compare_digest` against the single fixed pair, and stores `session["role"]` from the
result — this is the same session contract Phase 1's RBAC decorator in the design doc
already expects, so RBAC enforcement doesn't change regardless of which auth backend feeds it.

**Requires from your AD team, before this can be tested**: a service account with read
access to search users and their `memberOf`, and two AD security groups
(`Eclipse-Admins`/`Eclipse-Viewers`, or whatever names your team prefers) with real members.

### 1b. Option B — Entra ID SSO

Fully designed already — see [DESIGN_AUTH_AND_LOGGING.md](DESIGN_AUTH_AND_LOGGING.md) Phase 2.
Placeholder env vars repeated here for convenience:

```bash
ENTRA_TENANT_ID=00000000-0000-0000-0000-000000000000      # <-- your tenant ID
ENTRA_CLIENT_ID=00000000-0000-0000-0000-000000000000      # <-- app registration's client ID
ENTRA_CLIENT_SECRET=<from Vault>                            # <-- app registration's secret
ENTRA_REDIRECT_URI=https://eclipse.corp.example.com/login/sso/callback  # <-- your real hostname
```

**Requires from your Entra ID admin, before this can be tested**: an app registration with
the redirect URI above, a client secret, and a group claim configured so `admin`/`viewer`
group membership shows up in the returned token.

---

## 2. HashiCorp Vault — production AppRole setup

Today's code (`core/vault.py`) expects a single long-lived `VAULT_TOKEN` env var — fine for
local dev against a dev-mode Vault, wrong for a real Vault cluster where long-lived static
tokens are exactly what auditors flag. Switch to **AppRole**: a role/secret-id pair that
authenticates to get a short-lived token, renewed automatically.

### One-time Vault-side setup (run by whoever administers your Vault cluster)

```bash
# Enable AppRole auth (once, cluster-wide, if not already enabled)
vault auth enable approle

# Policy: read-only access to Eclipse's own secret path -- least privilege, not root
cat <<'EOF' > eclipse-policy.hcl
path "secret/data/eclipse/connections/*" {
  capabilities = ["read"]
}
path "secret/metadata/eclipse/connections/*" {
  capabilities = ["list"]
}
EOF
vault policy write eclipse-app eclipse-policy.hcl

# Create the AppRole bound to that policy
vault write auth/approle/role/eclipse-app \
    token_policies="eclipse-app" \
    token_ttl=1h \
    token_max_ttl=4h \
    secret_id_ttl=90d

# Fetch the two values Eclipse needs -- role_id is not secret, secret_id is
vault read auth/approle/role/eclipse-app/role-id                # -> ECLIPSE_VAULT_ROLE_ID
vault write -f auth/approle/role/eclipse-app/secret-id           # -> ECLIPSE_VAULT_SECRET_ID
```

### Placeholder env vars (replace `VAULT_TOKEN`)

```bash
VAULT_ADDR=https://vault.corp.example.com:8200      # <-- your real Vault cluster address
VAULT_NAMESPACE=eclipse                              # <-- only if using Vault Enterprise namespaces; omit otherwise
VAULT_ROLE_ID=<from "vault read auth/approle/role/eclipse-app/role-id">
VAULT_SECRET_ID=<from "vault write -f .../secret-id" -- treat like a password, store in your Windows/Linux secret store>
```

### Code change needed in `core/vault.py`

```python
"""AppRole login: exchange role_id + secret_id for a short-lived client token, and
re-login transparently if the token has expired. Replaces the static VAULT_TOKEN model --
no long-lived credential sits in an env var indefinitely."""
import os
import time
import hvac

_client = None
_token_expires_at = 0


def _get_client():
    global _client, _token_expires_at
    if _client is not None and time.time() < _token_expires_at - 60:
        return _client

    client = hvac.Client(url=os.environ["VAULT_ADDR"], namespace=os.environ.get("VAULT_NAMESPACE"))
    login_resp = client.auth.approle.login(
        role_id=os.environ["VAULT_ROLE_ID"],
        secret_id=os.environ["VAULT_SECRET_ID"],
    )
    client.token = login_resp["auth"]["client_token"]
    _token_expires_at = time.time() + login_resp["auth"]["lease_duration"]
    _client = client
    return client
```

`read_secret(path)` changes its one line from `hvac.Client(url=..., token=os.environ["VAULT_TOKEN"])`
to `_get_client()` — nothing else in the file or its callers changes, since the rest of the
module already only calls `client.secrets.kv.v2.read_secret_version(...)`.

**Requires from your Vault admin, before this can be tested**: the AppRole created above, and
confirmation of the KV mount path (this doc assumes the default `secret/` mount — adjust the
policy paths if your org mounts KV v2 somewhere else, e.g. `kv/`).

---

## 3. Linux production setup

No Linux production path exists today — only the Windows Service bundle
(`scripts/build_offline_bundle.sh` + `windows_service.py`). Unlike Windows, **gunicorn works
fine on Linux** (the `fork()` requirement that rules it out on Windows isn't a constraint
here) — prefer it over `waitress` for the Linux path since it's the more common/better-
supported choice in that ecosystem.

### Dedicated service account + directory layout

```bash
sudo useradd --system --home-dir /opt/eclipse --shell /usr/sbin/nologin eclipse
sudo mkdir -p /opt/eclipse /etc/eclipse /var/log/eclipse
sudo chown -R eclipse:eclipse /opt/eclipse /var/log/eclipse
sudo chmod 750 /etc/eclipse
```

### `/etc/eclipse/eclipse.env` (permissions `600`, owned by `eclipse:eclipse`)

```bash
# --- App login (Phase 1 local accounts) or leave unset once AD/Entra ID auth lands ---
MASKFORGE_USERNAME=<placeholder -- remove once core/users.py or AD auth replaces this>
MASKFORGE_PASSWORD=<placeholder -- from your secret store, never committed>

# --- Vault (see section 2) ---
VAULT_ADDR=https://vault.corp.example.com:8200
VAULT_ROLE_ID=<placeholder>
VAULT_SECRET_ID=<placeholder>

# --- Active Directory (see section 1, pick one integration) ---
AD_SERVER=ldaps://dc01.corp.example.com:636
AD_BIND_DN=CN=svc-eclipse,OU=ServiceAccounts,DC=corp,DC=example,DC=com
AD_BIND_PASSWORD=<placeholder>

# --- Bind address ---
ECLIPSE_HOST=127.0.0.1     # bind to loopback only -- nginx is the public-facing edge, below
ECLIPSE_PORT=5050
```

### `/etc/systemd/system/eclipse.service`

```ini
[Unit]
Description=Eclipse PHI/PII discovery and masking tool
After=network.target

[Service]
Type=notify
User=eclipse
Group=eclipse
WorkingDirectory=/opt/eclipse
EnvironmentFile=/etc/eclipse/eclipse.env
ExecStart=/opt/eclipse/venv/bin/gunicorn \
    --workers 4 \
    --worker-class sync \
    --bind 127.0.0.1:5050 \
    --timeout 120 \
    --access-logfile /var/log/eclipse/access.log \
    --error-logfile /var/log/eclipse/error.log \
    app:app
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/opt/eclipse /var/log/eclipse
ProtectHome=true

[Install]
WantedBy=multi-user.target
```

`Type=notify` needs `gunicorn`'s systemd integration (`--worker-class` compatible) or drop to
`Type=simple` if you'd rather not depend on that. `ProtectSystem=strict` +
`ReadWritePaths=...` is a sandboxing baseline — the process can't write anywhere on disk
except its own app/log directories, worth keeping given this app handles PHI.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now eclipse
sudo systemctl status eclipse
```

### `/etc/nginx/sites-available/eclipse` (TLS termination + reverse proxy)

```nginx
server {
    listen 80;
    server_name eclipse.corp.example.com;   # <-- your real hostname
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name eclipse.corp.example.com;   # <-- your real hostname

    ssl_certificate     /etc/eclipse/tls/fullchain.pem;   # <-- your real cert
    ssl_certificate_key /etc/eclipse/tls/privkey.pem;      # <-- your real key
    ssl_protocols TLSv1.2 TLSv1.3;

    add_header Strict-Transport-Security "max-age=63072000; includeSubDomains" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;

    location / {
        proxy_pass http://127.0.0.1:5050;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

`app.py` needs `SESSION_COOKIE_SECURE=True` once this is in front of it (see the code
checklist below) — that flag makes the session cookie useless over plain HTTP, so it must
land together with TLS, not before.

### Log rotation

`core/audit.py`'s `RotatingFileHandler` already caps `logs/audit.log` at 25 MB (5×5MB); add
matching `logrotate` config for gunicorn's own access/error logs:

```
/var/log/eclipse/*.log {
    weekly
    rotate 8
    compress
    missingok
    notifempty
    sharedscripts
    postrotate
        systemctl reload eclipse >/dev/null 2>&1 || true
    endscript
}
```

### Podman — containerized alternative to the bare-metal systemd unit above

If your Linux hosts run Podman (confirmed your environment does), this replaces the
bare-metal `gunicorn`-on-the-host approach with a rootless container, still supervised by
`systemd` — Podman's **Quadlet** integration (built in since Podman 4.4, the successor to the
older `podman generate systemd`) turns a container definition directly into a native systemd
unit, so you keep the same `systemctl enable/start/status` workflow as §3 above, just pointed
at a container instead of a venv.

**`Containerfile`** (Podman's preferred name for the same syntax as a `Dockerfile`; place at
the repo root):

```dockerfile
FROM python:3.11-slim

RUN groupadd --system eclipse && useradd --system --gid eclipse --home /app eclipse

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chown -R eclipse:eclipse /app

USER eclipse
EXPOSE 5050
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5050/healthz')" || exit 1

CMD ["gunicorn", "--workers", "4", "--bind", "0.0.0.0:5050", "app:app"]
```

`HEALTHCHECK` depends on the `/healthz` route from §5's code checklist below — build that
first, or drop this line until it exists.

**Build and store the image** (placeholder registry — swap for your org's internal one):

```bash
podman build -t registry.corp.example.com/eclipse/eclipse:1.0.0 -f Containerfile .
podman push registry.corp.example.com/eclipse/eclipse:1.0.0
```

**State file persistence — important**: `connections.json`, `schedules.json`,
`incremental_state.json`, and `logs/` currently live on local disk relative to the app
directory (see §5's horizontal-scaling note below, same issue, just sharper inside a
container). A container's writable layer is thrown away on every recreate — **these must be
bind-mounted volumes**, not left inside the image, or every redeploy silently wipes saved
connections and schedules.

**`/etc/containers/systemd/eclipse.container`** (a Podman Quadlet unit — installing this file
and running `systemctl daemon-reload` auto-generates and manages `eclipse.service` for you):

```ini
[Unit]
Description=Eclipse PHI/PII discovery and masking tool (Podman)
After=network-online.target

[Container]
Image=registry.corp.example.com/eclipse/eclipse:1.0.0
ContainerName=eclipse
PublishPort=127.0.0.1:5050:5050
EnvironmentFile=/etc/eclipse/eclipse.env
Volume=/opt/eclipse/state:/app/state:Z
Volume=/var/log/eclipse:/app/logs:Z
User=eclipse
UserNS=keep-id

[Service]
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

- `:Z` on each `Volume=` line is the SELinux relabel flag (matches the SELinux note in §F of
  [PRODUCTION_PLACEHOLDERS.md](PRODUCTION_PLACEHOLDERS.md)) — required on RHEL-family hosts
  running enforcing mode, or Podman will get `Permission denied` reading/writing the mount.
- `UserNS=keep-id` keeps the in-container `eclipse` UID mapped to your host user running
  Podman rootlessly — needed so the bind-mounted volumes above are actually writable without
  running the container as root.
- `EnvironmentFile` is the **same** `/etc/eclipse/eclipse.env` from §3 above — Vault/AD/Entra
  ID placeholders don't change based on bare-metal vs. containerized, only how the process is
  launched changes.

```bash
sudo mkdir -p /opt/eclipse/state /var/log/eclipse
sudo cp eclipse.container /etc/containers/systemd/
sudo systemctl daemon-reload
sudo systemctl enable --now eclipse
sudo systemctl status eclipse   # same command as the bare-metal path in §3
```

If your Podman version predates Quadlet (< 4.4), use `podman generate systemd` against a
manually-run container instead — functionally equivalent, just a generated unit file rather
than a hand-written declarative one; Quadlet is worth upgrading for if you control the Podman
version, since the unit file above is the whole config, nothing to regenerate after an image
update (`Image=` tag bump + `daemon-reload` is the entire redeploy).

Reverse proxy (nginx/Apache/HAProxy from §3/§F) sits in front exactly as before — it proxies to
`127.0.0.1:5050` same as the bare-metal case, unaware whether that port is a container or a
venv process.

---

## 4. Windows production setup (already built — hardening notes only)

The Windows path is further along than Linux: `windows_service.py` + `waitress` +
`scripts/build_offline_bundle.sh` already produce an installable offline bundle with
step-by-step instructions in `INSTALL_WINDOWS.txt`. For an enterprise rollout specifically:

- **Run the service under a dedicated low-privilege domain service account**
  (`CORP\svc-eclipse`), not `LocalSystem` — set via Services app → Eclipse → Log On tab, or
  `sc config Eclipse obj= "CORP\svc-eclipse" password= "<placeholder>"`. Grant it only what it
  needs: read/write on its own install directory, network access to Vault/AD/target DBs.
- **TLS**: `INSTALL_WINDOWS.txt` explicitly calls out that TLS isn't handled by the app —
  put IIS with Application Request Routing (ARR) as a reverse proxy in front, or an internal
  load balancer/F5 that already terminates TLS for other internal apps, mirroring the nginx
  config in §3.
- **Secrets**: replace the `setx /M` plaintext env vars in step 7 of `INSTALL_WINDOWS.txt`
  with the AppRole/AD placeholders from §1–2 above once that code lands, using
  `setx /M VAULT_ROLE_ID "..."` etc. the same way.
- **Firewall**: restrict inbound `5050` (or whatever port you bind) to the reverse
  proxy/load balancer's IP only, not the whole network, via Windows Defender Firewall —
  `netsh advfirewall firewall add rule name="Eclipse" dir=in action=allow protocol=TCP localport=5050 remoteip=<proxy-ip>`.

---

## 5. Production-grade code checklist

Concrete, file-level changes beyond what's already tracked in
[ENTERPRISE_CHECKLIST.md](ENTERPRISE_CHECKLIST.md):

| Change | Why | Files |
|---|---|---|
| Centralize env var reads into one `config.py` `Settings` object instead of scattered `os.environ[...]` calls across `app.py`/`core/vault.py` | One place to see every required env var, fails fast at startup with a clear error if one's missing, instead of a `KeyError` deep in a request | `config.py`, `app.py`, `core/vault.py` |
| `/healthz` route returning 200 + basic dependency checks (Vault reachable, active DB connection reachable) | Load balancer / Windows Service watchdog / k8s readiness probe needs something to poll | `app.py` |
| Security headers (`Flask-Talisman` or hand-rolled `after_request` hook) — HSTS, `X-Content-Type-Options`, `X-Frame-Options`, a real CSP | Currently zero security headers set; nginx config in §3 sets some at the edge, but the app should set them too (defense in depth, and it's the right layer for CSP since only the app knows its own script/style sources) | `app.py`, `requirements.txt` |
| Rate limiting on `/login` and mutating API routes (`Flask-Limiter`, backed by Redis if running >1 instance) | Currently unlimited requests; login lockout (Phase 1 design) covers brute-force on one account, this covers request-volume abuse generally | `app.py`, `requirements.txt` |
| `SESSION_COOKIE_SECURE=True`, `HTTPONLY=True`, `SAMESITE="Lax"`, real `PERMANENT_SESSION_LIFETIME` | Already scoped in Phase 1 of the design doc — called out again here because it's **only safe once TLS (§3/§4) is actually in front of the app** | `app.py` |
| Decide session-secret persistence: today it regenerates every process restart *on purpose* (a restart logs everyone out). That's fine for one instance, **breaks horizontally** if you ever run >1 app instance behind a load balancer — instance B can't read instance A's session cookies | Enterprise LB setups often run ≥2 instances for HA; this is an architecture decision, not just a config flag | `app.py` |
| State files (`connections.json`, `schedules.json`, `incremental_state.json`, `users.json` once Phase 1 lands) are plain local JSON — **not shared across instances or survivable across a container/VM rebuild** | If horizontal scaling or containerized/ephemeral hosts are in scope, these need to move to a real datastore (Postgres, or at minimum a shared network volume) before running >1 instance | `core/connections.py`, `core/schedule_store.py` (or equivalent), `core/incremental.py` |
| ✅ CI pipeline: lint (`ruff`, correctness rules only — see `pyproject.toml`) via `.github/workflows/ci.yml`. Still open: type-check (`mypy` — no type hints enforced anywhere yet), `pytest` (no test suite exists today), dependency vulnerability scan (`pip-audit`) | Nothing ran automatically before a change shipped until this landed | `.github/workflows/ci.yml`, `pyproject.toml`, `requirements-dev.txt` |
| Pin *all* transitive dependencies via a lockfile (`pip-compile` from `pip-tools`), not just top-level `requirements.txt` versions | Reproducible builds — today a fresh `pip install` can silently pull a newer transitive dependency | `requirements.txt` → add `requirements.lock` |
| `.env.example` committed to the repo (values redacted, not real secrets) listing every env var this doc introduces | New team members / new environments currently have to reverse-engineer required env vars from source | new `.env.example` |
| Custom error handlers for 500s in production — return a generic message, never a stack trace, to the browser | Flask's default debug-off 500 page is already generic, but confirm `app.run(debug=False)` (or gunicorn, which never runs the Werkzeug debugger) is what's actually deployed, and add a handler that logs the real exception server-side while returning a generic body | `app.py` |

### `.env.example` (placeholder — copy to `.env`/`eclipse.env`, fill in real values, never commit the real file)

```bash
# --- App auth (remove once AD/Entra ID auth lands) ---
MASKFORGE_USERNAME=
MASKFORGE_PASSWORD=

# --- Vault (AppRole, see section 2) ---
VAULT_ADDR=
VAULT_NAMESPACE=
VAULT_ROLE_ID=
VAULT_SECRET_ID=

# --- Active Directory (LDAP option, see section 1a) ---
AD_SERVER=
AD_BASE_DN=
AD_BIND_DN=
AD_BIND_PASSWORD=
AD_USER_SEARCH_BASE=
AD_GROUP_ADMIN_DN=
AD_GROUP_VIEWER_DN=

# --- Entra ID (SSO option, see section 1b) ---
ENTRA_TENANT_ID=
ENTRA_CLIENT_ID=
ENTRA_CLIENT_SECRET=
ENTRA_REDIRECT_URI=

# --- Bind / runtime ---
ECLIPSE_HOST=127.0.0.1
ECLIPSE_PORT=5050
```

---

## Suggested build order

1. **Phase 1 local accounts + RBAC** (design already done, zero external dependencies) — do
   this first regardless of AD/Entra ID plans, since it's what everything else's session
   contract (`session["role"]`) plugs into.
2. **Vault AppRole** (§2) — independent of auth choice, closes a real audit finding
   (long-lived static token) with no other prerequisites.
3. **Pick AD or Entra ID** (§1) and confirm the prerequisite (service account + 2 groups, or
   app registration) with the relevant team in parallel with #1–2.
4. **TLS + reverse proxy** (§3 nginx or §4 IIS/ARR) — do this before flipping
   `SESSION_COOKIE_SECURE=True`, not after.
5. **Linux systemd path** (§3) if any target host is Linux — otherwise the existing Windows
   bundle already covers you, just apply the §4 hardening notes to it.
6. **Code checklist** (§5) — the health check, security headers, and rate limiting are cheap
   and independent; the state-file/session-secret horizontal-scaling items only matter once
   you actually plan to run more than one instance.
