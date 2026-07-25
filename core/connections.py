"""
Connection registry. Two independent axes per connection:

  - Credential source ("type"): "vault" stores only {name, vault_path} -- no credentials
    on disk at all, resolve_credentials() fetches host/user/password/database from
    HashiCorp Vault fresh on every call. "direct" stores host/port/user/password/database
    directly in connections.json, plaintext -- same trust model as the original
    single-user local setup (see README); use this when you don't have a Vault server
    handy (local dev, quick testing) and "vault" when you do (real deployment).
  - Database engine ("db_type"): "mysql" (default), "oracle", or "mongodb" -- which
    backend in core/db.py's dispatcher handles this connection. All three engines are
    stored with the identical host/port/user/password/database shape regardless of type;
    for Oracle "database" holds the service name or SID, for MongoDB it holds the
    database name used as the target db (and the auth source, unless overridden).

  Two engine-specific optional fields ride alongside the base fields:
  - "oracle_dsn_type": "service_name" (default) or "sid" -- selects the DSN separator
    Oracle's backend builds (host:port/database vs host:port:database).
  - "mongo_auth_source": optional -- if set, MongoDB authenticates against this database
    instead of the target "database" (e.g. Atlas-style separate "admin" auth database).
"""
import json
import os
import uuid

from . import vault

STORE_PATH = os.path.join(os.path.dirname(__file__), "..", "connections.json")

_DIRECT_FIELDS = ("host", "port", "user", "password", "database")


def _load_raw():
    if not os.path.exists(STORE_PATH):
        return {"connections": [], "active_id": None}
    with open(STORE_PATH) as f:
        return json.load(f)


def _save_raw(data):
    with open(STORE_PATH, "w") as f:
        json.dump(data, f, indent=2)


def list_connections():
    return _load_raw()["connections"]


def get_connection(conn_id):
    for c in list_connections():
        if c["id"] == conn_id:
            return c
    return None


def resolve_credentials(conn_id):
    """Return host/port/user/password/database (plus dsn_type/auth_source for Oracle/
    MongoDB) for this connection. For "vault" connections this hits Vault fresh every
    call; for "direct" it's just read back from local storage."""
    meta = get_connection(conn_id)
    if not meta:
        raise ValueError("Connection not found.")

    db_type = meta.get("db_type", "mysql")
    secret = None
    if meta["type"] == "direct":
        creds = {k: meta[k] for k in _DIRECT_FIELDS}
        source = meta
    else:
        secret = vault.read_secret(meta["vault_path"])
        missing = [k for k in _DIRECT_FIELDS if k not in secret]
        if missing:
            raise ValueError(
                f"Vault secret at '{meta['vault_path']}' is missing field(s): {', '.join(missing)}"
            )
        creds = {
            "host": secret["host"],
            "port": int(secret["port"]),
            "user": secret["user"],
            "password": secret["password"],
            "database": secret["database"],
        }
        source = secret

    if db_type == "oracle":
        creds["dsn_type"] = source.get("oracle_dsn_type", "service_name")
    elif db_type == "mongodb":
        creds["auth_source"] = source.get("mongo_auth_source") or creds["database"]

    return creds


def add_vault_connection(name, vault_path, db_type="mysql"):
    return _add({
        "id": str(uuid.uuid4()), "name": name, "type": "vault", "db_type": db_type,
        "vault_path": vault_path,
    })


def add_direct_connection(name, host, port, user, password, database, db_type="mysql",
                           oracle_dsn_type=None, mongo_auth_source=None):
    conn = {
        "id": str(uuid.uuid4()), "name": name, "type": "direct", "db_type": db_type,
        "host": host, "port": port, "user": user, "password": password, "database": database,
    }
    if db_type == "oracle":
        conn["oracle_dsn_type"] = oracle_dsn_type or "service_name"
    elif db_type == "mongodb" and mongo_auth_source:
        conn["mongo_auth_source"] = mongo_auth_source
    return _add(conn)


def _add(conn):
    data = _load_raw()
    data["connections"].append(conn)
    if data["active_id"] is None:
        data["active_id"] = conn["id"]
    _save_raw(data)
    return conn


def update_connection(conn_id, **fields):
    """Patch an existing connection in place. For a "direct" connection, an omitted or
    blank password leaves the stored password untouched -- the edit form doesn't
    round-trip the real password to the browser, so "blank means unchanged" is the
    only way to let you edit host/port/etc. without being forced to retype it.

    A "type" field switching vault<->direct converts the connection in place: the old
    type's now-irrelevant fields (e.g. host/port/... when moving to vault) are dropped
    so they don't linger as stale data alongside the new type's fields."""
    data = _load_raw()
    conn = next((c for c in data["connections"] if c["id"] == conn_id), None)
    if not conn:
        raise ValueError("Connection not found.")

    new_type = fields.get("type", conn["type"])
    if new_type != conn["type"]:
        for key in ("vault_path", *_DIRECT_FIELDS):
            conn.pop(key, None)
        conn["type"] = new_type

    for key, value in fields.items():
        if key == "type":
            continue
        if key == "password" and not value:
            continue
        if value is not None:
            conn[key] = value

    _save_raw(data)
    return conn


def delete_connection(conn_id):
    data = _load_raw()
    data["connections"] = [c for c in data["connections"] if c["id"] != conn_id]
    if data["active_id"] == conn_id:
        data["active_id"] = data["connections"][0]["id"] if data["connections"] else None
    _save_raw(data)


def set_active(conn_id):
    data = _load_raw()
    if not any(c["id"] == conn_id for c in data["connections"]):
        raise ValueError("Connection not found.")
    data["active_id"] = conn_id
    _save_raw(data)


def get_active():
    data = _load_raw()
    if not data["active_id"]:
        return None
    return get_connection(data["active_id"])


def public(conn):
    """Strip the password before this ever reaches the frontend. "vault" connections
    have no password field to begin with; "direct" ones do and it must never leave
    this process."""
    if conn is None:
        return None
    return {k: v for k, v in conn.items() if k != "password"}
