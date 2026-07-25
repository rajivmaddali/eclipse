"""
HashiCorp Vault client for DB credentials. No secrets are ever stored on disk by
Eclipse itself -- connections.json holds only a name + Vault path; the actual
host/port/user/password/database are fetched from Vault at connect-time, every time.

Auth: token-based via env vars (the standard `vault login` convention). Point
VAULT_ADDR at your internal Vault server (intranet, not internet -- fine for an
air-gapped deployment as long as Vault itself is reachable on your network) and
VAULT_TOKEN at a token with read (and, for adding connections, write) access under
the secret path you use, e.g. secret/data/eclipse/connections/*.

Secrets are expected at KV v2 paths like "secret/eclipse/connections/hr_db" --
that's "<mount>/<sub-path>"; the mount's "data/" segment is added automatically by
the KV v2 API, you don't write it yourself.
"""
import os

import hvac


def _client():
    addr = os.environ.get("VAULT_ADDR")
    token = os.environ.get("VAULT_TOKEN")
    if not addr:
        raise RuntimeError("VAULT_ADDR environment variable is not set.")
    if not token:
        raise RuntimeError("VAULT_TOKEN environment variable is not set.")

    client = hvac.Client(url=addr, token=token)
    if not client.is_authenticated():
        raise RuntimeError("Vault authentication failed -- check VAULT_TOKEN.")
    return client


def _split_path(path):
    mount_point, sep, sub_path = path.partition("/")
    if not sep or not sub_path:
        raise ValueError(
            f"Vault path '{path}' must include a mount point and a sub-path, "
            "e.g. 'secret/eclipse/connections/hr_db'."
        )
    return mount_point, sub_path


def read_secret(path):
    """Read a KV v2 secret at `path`. Returns the dict of key/value pairs stored there."""
    client = _client()
    mount_point, sub_path = _split_path(path)
    try:
        resp = client.secrets.kv.v2.read_secret_version(
            path=sub_path, mount_point=mount_point, raise_on_deleted_version=True
        )
    except hvac.exceptions.InvalidPath:
        raise RuntimeError(f"No secret found at Vault path '{path}'.")
    return resp["data"]["data"]


def write_secret(path, data):
    """Write (or overwrite) a KV v2 secret at `path` with the given dict."""
    client = _client()
    mount_point, sub_path = _split_path(path)
    client.secrets.kv.v2.create_or_update_secret(path=sub_path, mount_point=mount_point, secret=data)


def is_configured():
    return bool(os.environ.get("VAULT_ADDR") and os.environ.get("VAULT_TOKEN"))
