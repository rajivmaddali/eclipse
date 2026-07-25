# Production placeholders worksheet — AD, secrets, Linux & Windows

Status: **fill-in-the-blank reference, not built.** This is the companion to
[ENTERPRISE_DEPLOYMENT_GUIDE.md](ENTERPRISE_DEPLOYMENT_GUIDE.md) (which has the "why" and the
code sketches) — this file is just every placeholder value across every supported option, in
one place, so you can hand sections to the right team (AD team, Vault team, network team,
Windows/Linux infra team) and get real values back without re-deriving anything from prose.

**How to use this**: for each category below, pick the *one* option that matches your
environment (e.g. "Entra ID" not "Entra ID and SAML and LDAP") — the multiple options exist
because different orgs standardize differently, not because Eclipse needs all of them at once.
Cross the ones you're not using off the list.

---

## A. Application identity & hosting

| Placeholder | Example | Notes |
|---|---|---|
| `ECLIPSE_HOSTNAME` | `eclipse.corp.example.com` | Real DNS name end users hit |
| `ECLIPSE_HOST` | `127.0.0.1` | Bind address — loopback if a reverse proxy sits in front (recommended) |
| `ECLIPSE_PORT` | `5050` | App's own listening port, behind the proxy |
| `ORG_LABEL` | `SAG-AFTRA Health \| SAG-Producers Pension` | Shown in the UI ribbon — already configurable, not new |
| Environment name | `prod` / `staging` / `dr` | Used to namespace Vault paths, log tags, etc. below |

---

## B. Authentication — pick one primary, optionally one break-glass

### B1. Local accounts (Phase 1 design) — recommended as break-glass regardless of what else you pick

| Placeholder | Example | Who provides it |
|---|---|---|
| `MASKFORGE_USERNAME` | `admin` (bootstrap only — real accounts come from `users.json` after Phase 1 lands) | You, one-time bootstrap |
| `MASKFORGE_PASSWORD` | *(from your password manager, never plaintext in a shell history)* | You |

### B2. On-prem Active Directory — LDAP simple bind

| Placeholder | Example | Who provides it |
|---|---|---|
| `AD_SERVER` | `ldaps://dc01.corp.example.com:636` | AD team — pick a DC or a load-balanced VIP in front of multiple DCs |
| `AD_BASE_DN` | `DC=corp,DC=example,DC=com` | AD team |
| `AD_BIND_DN` | `CN=svc-eclipse,OU=ServiceAccounts,DC=corp,DC=example,DC=com` | AD team — new service account, read-only |
| `AD_BIND_PASSWORD` | *(store in Vault, section C — never a plaintext env var)* | AD team, rotated per your org's service-account policy |
| `AD_USER_SEARCH_BASE` | `OU=Users,DC=corp,DC=example,DC=com` | AD team |
| `AD_GROUP_ADMIN_DN` | `CN=Eclipse-Admins,OU=Groups,DC=corp,DC=example,DC=com` | AD team — new group, membership = your Tier 1 ops team |
| `AD_GROUP_VIEWER_DN` | `CN=Eclipse-Viewers,OU=Groups,DC=corp,DC=example,DC=com` | AD team — new group |

### B3. On-prem Active Directory — Kerberos / SPNEGO (Windows-only "integrated" auth)

Different from B2: instead of a login form, the browser silently presents the user's existing
domain ticket (what makes internal SharePoint/IIS sites "just work" with no password prompt on
a domain-joined Windows machine). Only viable if Eclipse is reverse-proxied through **IIS** on
a domain-joined Windows host — not applicable behind nginx on Linux.

| Placeholder | Example | Who provides it |
|---|---|---|
| `SPN` (Service Principal Name) | `HTTP/eclipse.corp.example.com` | AD team — registered against the service account below |
| Kerberos keytab / IIS service account | `CORP\svc-eclipse-http` | AD team — the account IIS's Application Pool runs as, or a keytab file if terminating Kerberos in-app instead of at IIS |
| IIS Authentication mode | `Windows Authentication` enabled, `Anonymous` disabled, on the site/app-pool | Your Windows/IIS admin |

If you pick this, Eclipse itself doesn't validate Kerberos at all — IIS does, and passes the
authenticated Windows identity to the app via a header (e.g. `X-Remote-User`); `app.py` would
trust that header **only** when the request genuinely came through IIS (bind the app to
loopback so nothing else can forge the header — same `ECLIPSE_HOST=127.0.0.1` pattern as B2).

### B4. Entra ID (Azure AD) — OIDC

| Placeholder | Example | Who provides it |
|---|---|---|
| `ENTRA_TENANT_ID` | `00000000-0000-0000-0000-000000000000` | Entra ID admin |
| `ENTRA_CLIENT_ID` | `00000000-0000-0000-0000-000000000000` | Entra ID admin — from the app registration |
| `ENTRA_CLIENT_SECRET` | *(store in Vault, section C)* | Entra ID admin, rotated on your org's cadence |
| `ENTRA_REDIRECT_URI` | `https://eclipse.corp.example.com/login/sso/callback` | You (must match `ECLIPSE_HOSTNAME` above) |
| Entra ID group → role claim mapping | `Eclipse-Admins` group object ID → `admin`, `Eclipse-Viewers` → `viewer` | Entra ID admin |

### B5. SAML 2.0 (ADFS or another on-prem IdP) — alternative to B4 if your org federates via ADFS instead of Entra ID directly

| Placeholder | Example | Who provides it |
|---|---|---|
| `SAML_IDP_METADATA_URL` | `https://adfs.corp.example.com/FederationMetadata/2007-06/FederationMetadata.xml` | AD/ADFS team |
| `SAML_SP_ENTITY_ID` | `https://eclipse.corp.example.com/saml/metadata` | You — this app's identifier, registered as a Relying Party in ADFS |
| `SAML_SP_ACS_URL` | `https://eclipse.corp.example.com/saml/acs` | You — Assertion Consumer Service endpoint ADFS redirects back to |
| `SAML_SIGNING_CERT` / `SAML_SIGNING_KEY` | *(PEM pair, generated by you)* | You — used to sign SP requests, uploaded to ADFS's Relying Party Trust config |
| Claim rule for role | ADFS issues a `role` claim = `admin`/`viewer` based on AD group membership | AD/ADFS team, configured as a Claim Rule on the Relying Party Trust |

New dependency if you go this route: `python3-saml`. Not designed in code yet — flagging as an
option since some enterprises standardize on SAML/ADFS over OIDC; happy to design it out fully
if this is the one you pick.

---

## C. Secrets management — HashiCorp Vault

### C1. AppRole (recommended default — see ENTERPRISE_DEPLOYMENT_GUIDE.md §2 for the exact CLI commands)

| Placeholder | Example | Who provides it |
|---|---|---|
| `VAULT_ADDR` | `https://vault.corp.example.com:8200` | Vault team |
| `VAULT_NAMESPACE` | `eclipse` | Vault team — **only if** running Vault Enterprise with namespaces; omit for Vault OSS/no-namespace setups |
| `VAULT_KV_MOUNT` | `secret` | Vault team — confirm the actual KV v2 mount path (`secret/` is the default, some orgs use `kv/` or a team-specific mount) |
| `VAULT_ROLE_ID` | *(non-secret, from `vault read auth/approle/role/eclipse-app/role-id`)* | Vault team |
| `VAULT_SECRET_ID` | *(secret — treat like a password)* | Vault team, re-issued per your rotation policy |

### C2. Other Vault auth methods (pick instead of AppRole if your org standardizes differently)

| Method | When to use | Placeholder |
|---|---|---|
| Kubernetes auth | Eclipse runs as a pod in a k8s cluster with Vault's k8s auth already enabled | `VAULT_K8S_ROLE`, service account token auto-mounted by k8s (no static secret at all) |
| TLS certificate auth | Org prefers mTLS over role/secret pairs | `VAULT_CLIENT_CERT`, `VAULT_CLIENT_KEY` (PEM pair issued by your internal CA) |
| Static token (dev/test only) | **Not recommended for production** — only for a local dev-mode Vault | `VAULT_TOKEN` (current code's existing behavior) |

---

## D. Target databases being scanned/masked (MySQL / Oracle / MongoDB)

Already built via the Vault/Direct connection types in the UI — placeholders here are for the
**production-grade additions** worth layering on top of what exists:

| Placeholder | Example | Notes |
|---|---|---|
| `DB_TLS_MODE` | `REQUIRED` / `VERIFY_CA` | Not currently exposed — today's connectors don't force TLS to the target DB. Worth adding as an option, especially for MySQL (`ssl_mode` param) and MongoDB (`tls=true` on the connection) if the target DB isn't on the same trusted network segment |
| `DB_TLS_CA_CERT` | path to your internal CA bundle | Only needed if `DB_TLS_MODE` is enforced and the target DB uses a private CA |
| Oracle wallet path (alternative to the Service Name/SID direct-connect already built) | `/etc/eclipse/oracle-wallet/` | Only relevant if your Oracle team mandates wallet-based auth instead of user/password — not built, flagging as a possibility |

---

## E. TLS / certificates — format differs by platform

| Placeholder | Linux (PEM) | Windows (PFX / cert store) |
|---|---|---|
| Certificate | `/etc/eclipse/tls/fullchain.pem` | Bound via IIS cert store, referenced by thumbprint: `<40-char-hex-thumbprint>` |
| Private key | `/etc/eclipse/tls/privkey.pem` | Included in the `.pfx` / stored in the Windows cert store's private key, not a separate file |
| CA bundle (if internal CA) | `/etc/eclipse/tls/ca-bundle.pem` | Installed into the Windows machine's Trusted Root store via Group Policy |
| Who provides it | Your internal CA / cert team, or ACME (Let's Encrypt-style internal equivalent) | Same, packaged as `.pfx` instead |

---

## F. Linux service & OS placeholders

| Placeholder | Example | Notes |
|---|---|---|
| Service account | `eclipse` (local system account, see ENTERPRISE_DEPLOYMENT_GUIDE.md §3) | `useradd --system` — for the bare-metal path only, not needed for the Podman path below |
| Install path | `/opt/eclipse` | |
| Env file | `/etc/eclipse/eclipse.env`, mode `600` | Shared by both the bare-metal and Podman paths — same file either way |
| Log path | `/var/log/eclipse/` | |
| systemd unit name | `eclipse.service` | Full placeholder unit file in ENTERPRISE_DEPLOYMENT_GUIDE.md §3 |
| WSGI server | `gunicorn` (recommended) | `waitress` also works on Linux if you'd rather match the Windows path's server exactly |
| Reverse proxy | `nginx` (placeholder config in §3) | Alternatives: `Apache httpd` (`mod_proxy`/`mod_ssl`) or `HAProxy` if that's your org's standard — same TLS-termination + `proxy_pass` shape either way |
| Firewall | `firewalld` (RHEL/CentOS) or `ufw` (Ubuntu/Debian) | Restrict inbound to the reverse proxy/LB's IP only, matching the `netsh` example given for Windows |
| SELinux context (RHEL-family only) | `httpd_can_network_connect` boolean, if nginx needs to reach the app over the loopback port under enforcing mode | Only relevant if SELinux is enforcing, which it usually is on RHEL |

### F1. Podman — confirmed container runtime

| Placeholder | Example | Notes |
|---|---|---|
| Image registry | `registry.corp.example.com/eclipse/eclipse` | Your org's internal registry — never pull from a public registry for an app handling PHI |
| Image tag | `1.0.0` | Pin exact versions, never `latest`, so a redeploy is reproducible and rollback is just a tag change |
| `Containerfile` location | repo root | Full placeholder in ENTERPRISE_DEPLOYMENT_GUIDE.md §3 |
| Quadlet unit | `/etc/containers/systemd/eclipse.container` | Podman ≥ 4.4 — auto-generates `eclipse.service`, same `systemctl` workflow as bare-metal |
| Quadlet fallback | `podman generate systemd` | Only if your Podman version predates 4.4 |
| State volume | `/opt/eclipse/state:/app/state:Z` | **Must be a bind-mounted volume** — `connections.json`/`schedules.json`/`incremental_state.json` are wiped on every container recreate otherwise. The `:Z` suffix is the SELinux relabel flag, required on RHEL-family hosts |
| Log volume | `/var/log/eclipse:/app/logs:Z` | Same `:Z` requirement |
| Rootless UID mapping | `UserNS=keep-id` in the Quadlet unit | Needed so the container's `eclipse` user can actually write to the bind-mounted volumes above without running as root |
| Registry credentials (if private registry needs auth) | `podman login registry.corp.example.com` , or a `podman-secret` holding the pull credentials | Your registry/container team |

---

## G. Windows service & OS placeholders

| Placeholder | Example | Notes |
|---|---|---|
| Service account | `CORP\svc-eclipse` (domain service account) | See ENTERPRISE_DEPLOYMENT_GUIDE.md §4 |
| Service account (upgrade option) | gMSA: `CORP\svc-eclipse$` | **Recommended over a plain domain service account** — a Group Managed Service Account has its password rotated automatically by AD (every 30 days by default), so nobody manually rotates/knows the password at all. Requires AD team to create it (`New-ADServiceAccount`) and the host to be authorized to retrieve it |
| Install path | `C:\Eclipse\` | Matches the offline bundle's `app\` layout |
| Windows Service name | `Eclipse` | Registered via `windows_service.py install` |
| WSGI server | `waitress` (already built) | |
| Reverse proxy | IIS + Application Request Routing (ARR) | Alternative: an existing internal load balancer/F5/Citrix ADC that already terminates TLS for other internal apps — either works, pick whichever your org already operates |
| Firewall | Windows Defender Firewall | `netsh advfirewall firewall add rule ...` — placeholder command already in ENTERPRISE_DEPLOYMENT_GUIDE.md §4 |
| Log path | `C:\Eclipse\logs\` | Matches existing `logs/audit.log` rotation already built |

---

## H. Logging / SIEM shipping (Tier 2 in ENTERPRISE_CHECKLIST.md)

| Placeholder | Example | Notes |
|---|---|---|
| `AUDIT_SYSLOG_HOST` / `AUDIT_SYSLOG_PORT` | `siem.corp.example.com` / `514` | Generic syslog forwarding target — works for Splunk, ELK, Sentinel, Datadog if they all accept syslog input |
| Splunk HEC (alternative to syslog) | `SPLUNK_HEC_URL`, `SPLUNK_HEC_TOKEN` | Only if your org prefers Splunk's HTTP Event Collector over syslog |
| Log retention | e.g. `90 days` local + indefinite in SIEM | Confirm your org's actual compliance retention requirement — not yet set anywhere in code |

---

## I. Networking / firewall summary (both platforms)

| Direction | Source | Destination | Port | Notes |
|---|---|---|---|---|
| Inbound | Reverse proxy / LB only | Eclipse host | `5050` (or `ECLIPSE_PORT`) | Never expose this port directly to end users — always through the proxy |
| Inbound | End users | Reverse proxy / LB | `443` | TLS terminates here |
| Outbound | Eclipse host | Vault | `8200` | `VAULT_ADDR` |
| Outbound | Eclipse host | Domain controller(s) | `636` (LDAPS) or `88`/`464` (Kerberos) | Only if using B2/B3 |
| Outbound | Eclipse host | Entra ID / ADFS | `443` | Only if using B4/B5 |
| Outbound | Eclipse host | Each target database | `3306` (MySQL) / `1521` (Oracle) / `27017` (MongoDB), or custom | Per connection, already scoped per-engine |
| Outbound | Eclipse host | SIEM | `514` (syslog) or `443` (HEC) | Only once §H lands |

---

## What to send to which team

- **AD team**: section B2, B3, or B4/B5 (whichever you pick) — they own the service
  account(s)/app registration/claim rules.
- **Vault team**: section C — they own the AppRole/policy creation.
- **Network/firewall team**: section I.
- **Linux infra team**: section F.
- **Container/registry team**: section F1 (Podman) — image registry access, Quadlet rollout on the target hosts.
- **Windows infra team**: section G.
- **PKI/cert team**: section E.
- **SIEM/logging team**: section H.

Once real values come back for the option(s) you picked, they slot directly into the
`.env.example` template in [ENTERPRISE_DEPLOYMENT_GUIDE.md](ENTERPRISE_DEPLOYMENT_GUIDE.md) §5.
