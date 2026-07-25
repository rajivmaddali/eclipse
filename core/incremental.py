"""
Incremental masking state: per-connection, per-table tracking basis (primary key
high-water mark, or a timestamp column) plus per-column checkpoints (how far masking
has already gotten). Same local-JSON-file model as connections.json -- this is a
single-user tool, no need for a real database just to remember "where did we leave off".

Basis is configured per table (it answers "how do we know a row is new/changed"),
but the checkpoint value is tracked per column, since two columns on the same table
can be masked for the first time at different times and so drift apart.

PK mode: checkpoint value is the highest primary key already masked for that column.
Only catches new rows (higher PK) -- a row that gets updated in place after being
masked once will NOT be re-masked. Works on any table, no schema requirement.

Timestamp mode: checkpoint value is the highest value seen in the chosen timestamp
column. Catches new rows AND in-place updates (as long as the app updates that column
on write), but needs the table to actually have a reliable updated_at-style column.
"""
import json
import os

STORE_PATH = os.path.join(os.path.dirname(__file__), "..", "incremental_state.json")


def _load():
    if not os.path.exists(STORE_PATH):
        return {}
    with open(STORE_PATH) as f:
        return json.load(f)


def _save(data):
    with open(STORE_PATH, "w") as f:
        json.dump(data, f, indent=2)


def _conn_bucket(data, conn_id):
    return data.setdefault(conn_id, {"table_config": {}, "checkpoints": {}})


def get_table_config(conn_id, table):
    data = _load()
    bucket = data.get(conn_id, {})
    return bucket.get("table_config", {}).get(table) or {"mode": "pk", "timestamp_column": None}


def set_table_config(conn_id, table, mode, timestamp_column=None):
    if mode not in ("pk", "timestamp"):
        raise ValueError("mode must be 'pk' or 'timestamp'.")
    if mode == "timestamp" and not timestamp_column:
        raise ValueError("timestamp_column is required when mode is 'timestamp'.")
    data = _load()
    bucket = _conn_bucket(data, conn_id)
    bucket["table_config"][table] = {"mode": mode, "timestamp_column": timestamp_column if mode == "timestamp" else None}
    _save(data)
    return bucket["table_config"][table]


def get_checkpoint(conn_id, table, column):
    data = _load()
    key = f"{table}.{column}"
    return data.get(conn_id, {}).get("checkpoints", {}).get(key)


def set_checkpoint(conn_id, table, column, value, rows_masked, run_at):
    data = _load()
    bucket = _conn_bucket(data, conn_id)
    key = f"{table}.{column}"
    bucket["checkpoints"][key] = {"value": value, "rows_masked": rows_masked, "last_run_at": run_at}
    _save(data)


def reset_checkpoint(conn_id, table, column):
    data = _load()
    bucket = data.get(conn_id)
    if not bucket:
        return
    bucket.get("checkpoints", {}).pop(f"{table}.{column}", None)
    _save(data)


def reset_table(conn_id, table):
    data = _load()
    bucket = data.get(conn_id)
    if not bucket:
        return
    prefix = f"{table}."
    bucket["checkpoints"] = {k: v for k, v in bucket.get("checkpoints", {}).items() if not k.startswith(prefix)}
    _save(data)
