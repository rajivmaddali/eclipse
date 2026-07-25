import hmac
import os
import secrets
import threading

from flask import Flask, jsonify, redirect, render_template, request, session, url_for

from config import load_config
from core import audit, connections, custom_categories, db, incremental, jobs, masker, scanner, scheduler, vault

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)  # new every process start -- a restart logs everyone out, on purpose

settings = load_config(os.path.join(os.path.dirname(__file__), "config.yaml"))

# In-memory cache of the last scan's findings, per connection: conn_id -> {"table::column": finding}
LAST_SCAN = {}

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

AUTH_USERNAME = os.environ.get("MASKFORGE_USERNAME", "admin")
AUTH_PASSWORD = os.environ.get("MASKFORGE_PASSWORD")
if not AUTH_PASSWORD:
    AUTH_PASSWORD = secrets.token_urlsafe(12)
    print("MASKFORGE_PASSWORD not set -- generated a one-time password for this session:")
    print(f"  username: {AUTH_USERNAME}")
    print(f"  password: {AUTH_PASSWORD}")
    print("Set MASKFORGE_USERNAME / MASKFORGE_PASSWORD env vars to use fixed credentials instead.")


@app.before_request
def require_login():
    if request.path.startswith("/static/") or request.path in ("/login",):
        return
    if not session.get("logged_in"):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": "Not authenticated."}), 401
        return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        # hmac.compare_digest avoids leaking match-length via response timing
        if hmac.compare_digest(username, AUTH_USERNAME) and hmac.compare_digest(password, AUTH_PASSWORD):
            session["logged_in"] = True
            session["username"] = username
            audit.log("login_success", username=username, ip=request.remote_addr)
            return redirect(url_for("index"))
        audit.log("login_failure", username=username or None, ip=request.remote_addr)
        error = "Invalid username or password."
    return render_template("login.html", error=error)


@app.route("/logout", methods=["POST"])
def logout():
    audit.log("logout", username=session.get("username"), ip=request.remote_addr)
    session.clear()
    return redirect(url_for("login"))


def build_cfg(conn):
    """Credentials are fetched from Vault fresh on every call -- never cached, never
    written to disk. `conn` is just the {id, name, vault_path} metadata record.

    cfg["db_type"] plus cfg[<db_type>] (e.g. cfg["mysql"], cfg["oracle"], cfg["mongo"])
    is what core/db.py's dispatcher reads to pick the right backend -- every backend is
    stored with the same host/port/user/password/database shape regardless of engine."""
    db_type = conn.get("db_type", "mysql")
    cfg_key = "mongo" if db_type == "mongodb" else db_type
    return {
        "db_type": db_type,
        cfg_key: connections.resolve_credentials(conn["id"]),
        "scan": settings["scan"],
        "mask": settings["mask"],
    }


def active_connection_or_error():
    conn = connections.get_active()
    if not conn:
        return None, (jsonify({"ok": False, "error": "No active connection. Add one first."}), 400)
    return conn, None


def build_cfg_or_error(conn):
    """build_cfg() hits Vault over the network -- wrap failures (Vault down, token
    expired, secret deleted) as a clean JSON error instead of an unhandled 500."""
    try:
        return build_cfg(conn), None
    except Exception as e:
        return None, (jsonify({"ok": False, "error": f"Could not resolve credentials from Vault: {e}"}), 502)


@app.route("/")
def index():
    return render_template("index.html", username=session.get("username"))


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------

@app.route("/api/connections")
def api_connections():
    data_conns = [connections.public(c) for c in connections.list_connections()]
    active = connections.get_active()
    return jsonify({"ok": True, "connections": data_conns, "active_id": active["id"] if active else None})


_VALID_DB_TYPES = ("mysql", "oracle", "mongodb")


def _cfg_key(db_type):
    return "mongo" if db_type == "mongodb" else db_type


@app.route("/api/connections", methods=["POST"])
def api_add_connection():
    """
    Two independent choices when adding a connection:
      - Credential source ("type"): "vault" (name + vault_path, credentials read from
        Vault fresh every time, never stored locally) or "direct" (name +
        host/port/user/password/database, stored as-is in connections.json -- same trust
        model as before Vault support, local single-user tool; use "vault" for a real
        deployment).
      - Database engine ("db_type"): "mysql" (default), "oracle", or "mongodb" -- which
        backend in core/db.py's dispatcher handles this connection. All three are stored
        with the identical host/port/user/password/database shape.
    Either way, we test-connect before saving.
    """
    body = request.get_json(force=True, silent=True) or {}
    conn_type = body.get("type", "vault")
    db_type = body.get("db_type", "mysql")
    name = str(body.get("name", "")).strip()
    if not name:
        return jsonify({"ok": False, "error": "Name is required."}), 400
    if db_type not in _VALID_DB_TYPES:
        return jsonify({"ok": False, "error": f"db_type must be one of: {', '.join(_VALID_DB_TYPES)}"}), 400

    if conn_type == "direct":
        required = ("host", "port", "user", "password", "database")
        missing = [f for f in required if not str(body.get(f, "")).strip()]
        if missing:
            return jsonify({"ok": False, "error": f"Missing field(s): {', '.join(missing)}"}), 400
        try:
            port = int(body["port"])
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Port must be a number."}), 400

        oracle_dsn_type = None
        mongo_auth_source = None
        engine_creds = {
            "host": body["host"], "port": port, "user": body["user"],
            "password": body["password"], "database": body["database"],
        }
        if db_type == "oracle":
            oracle_dsn_type = body.get("oracle_dsn_type") or "service_name"
            if oracle_dsn_type not in ("service_name", "sid"):
                return jsonify({"ok": False, "error": "oracle_dsn_type must be 'service_name' or 'sid'."}), 400
            engine_creds["dsn_type"] = oracle_dsn_type
        elif db_type == "mongodb":
            mongo_auth_source = str(body.get("mongo_auth_source", "")).strip() or None
            engine_creds["auth_source"] = mongo_auth_source or body["database"]

        probe_cfg = {"db_type": db_type, _cfg_key(db_type): engine_creds}
        try:
            db.test_connection(probe_cfg)
        except Exception as e:
            return jsonify({"ok": False, "error": f"Could not connect to database: {e}"}), 400

        conn = connections.add_direct_connection(
            name=name, host=body["host"], port=port, user=body["user"],
            password=body["password"], database=body["database"], db_type=db_type,
            oracle_dsn_type=oracle_dsn_type, mongo_auth_source=mongo_auth_source,
        )
        return jsonify({"ok": True, "connection": connections.public(conn)})

    # type == "vault"
    vault_path = str(body.get("vault_path", "")).strip()
    if not vault_path:
        return jsonify({"ok": False, "error": "Vault path is required."}), 400

    try:
        secret = vault.read_secret(vault_path)
    except Exception as e:
        return jsonify({"ok": False, "error": f"Could not read Vault secret: {e}"}), 400

    required = ("host", "port", "user", "password", "database")
    missing = [k for k in required if k not in secret]
    if missing:
        return jsonify({"ok": False, "error": f"Vault secret is missing field(s): {', '.join(missing)}"}), 400

    try:
        port = int(secret["port"])
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Vault secret's 'port' field must be a number."}), 400

    engine_creds = {
        "host": secret["host"], "port": port, "user": secret["user"],
        "password": secret["password"], "database": secret["database"],
    }
    if db_type == "oracle":
        engine_creds["dsn_type"] = secret.get("oracle_dsn_type", "service_name")
    elif db_type == "mongodb":
        engine_creds["auth_source"] = secret.get("mongo_auth_source") or secret["database"]

    probe_cfg = {"db_type": db_type, _cfg_key(db_type): engine_creds}
    try:
        db.test_connection(probe_cfg)
    except Exception as e:
        return jsonify({"ok": False, "error": f"Could not connect to database: {e}"}), 400

    conn = connections.add_vault_connection(name=name, vault_path=vault_path, db_type=db_type)
    return jsonify({"ok": True, "connection": connections.public(conn)})


@app.route("/api/connections/<conn_id>", methods=["PUT"])
def api_update_connection(conn_id):
    """Same validation as adding a connection (test-connect before saving), applied
    to an in-place edit instead of a new row. The requested type in the body wins --
    editing can convert a connection between vault and direct, not just tweak fields
    within its current type."""
    existing = connections.get_connection(conn_id)
    if not existing:
        return jsonify({"ok": False, "error": "Connection not found."}), 404

    body = request.get_json(force=True, silent=True) or {}
    name = str(body.get("name", "")).strip()
    if not name:
        return jsonify({"ok": False, "error": "Name is required."}), 400

    db_type = body.get("db_type") or existing.get("db_type", "mysql")
    if db_type not in _VALID_DB_TYPES:
        return jsonify({"ok": False, "error": f"db_type must be one of: {', '.join(_VALID_DB_TYPES)}"}), 400

    target_type = body.get("type") or existing["type"]

    if target_type == "direct":
        same_type = existing["type"] == "direct"
        merged = {f: body.get(f) or (existing.get(f) if same_type else None) for f in ("host", "port", "user", "database")}
        merged["password"] = body.get("password") or (existing.get("password") if same_type else None)
        missing = [f for f in ("host", "port", "user", "password", "database") if not str(merged.get(f, "")).strip()]
        if missing:
            return jsonify({"ok": False, "error": f"Missing field(s): {', '.join(missing)}"}), 400
        try:
            port = int(merged["port"])
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "Port must be a number."}), 400

        oracle_dsn_type = None
        mongo_auth_source = None
        engine_creds = {**merged, "port": port}
        if db_type == "oracle":
            oracle_dsn_type = body.get("oracle_dsn_type") or (existing.get("oracle_dsn_type") if same_type else None) or "service_name"
            if oracle_dsn_type not in ("service_name", "sid"):
                return jsonify({"ok": False, "error": "oracle_dsn_type must be 'service_name' or 'sid'."}), 400
            engine_creds["dsn_type"] = oracle_dsn_type
        elif db_type == "mongodb":
            mongo_auth_source = str(body.get("mongo_auth_source", "")).strip() or (existing.get("mongo_auth_source") if same_type else None)
            engine_creds["auth_source"] = mongo_auth_source or merged["database"]

        probe_cfg = {"db_type": db_type, _cfg_key(db_type): engine_creds}
        try:
            db.test_connection(probe_cfg)
        except Exception as e:
            return jsonify({"ok": False, "error": f"Could not connect to database: {e}"}), 400

        conn = connections.update_connection(
            conn_id, type="direct", db_type=db_type, name=name, host=merged["host"], port=port,
            user=merged["user"], password=merged["password"], database=merged["database"],
            oracle_dsn_type=oracle_dsn_type, mongo_auth_source=mongo_auth_source,
        )
        audit.log("connection_updated", username=session.get("username"), ip=request.remote_addr, connection=name)
        return jsonify({"ok": True, "connection": connections.public(conn)})

    # target_type == "vault"
    same_type = existing["type"] == "vault"
    vault_path = str(body.get("vault_path", "")).strip() or (existing.get("vault_path") if same_type else "")
    if not vault_path:
        return jsonify({"ok": False, "error": "Vault path is required."}), 400
    try:
        secret = vault.read_secret(vault_path)
    except Exception as e:
        return jsonify({"ok": False, "error": f"Could not read Vault secret: {e}"}), 400

    required = ("host", "port", "user", "password", "database")
    missing = [k for k in required if k not in secret]
    if missing:
        return jsonify({"ok": False, "error": f"Vault secret is missing field(s): {', '.join(missing)}"}), 400
    try:
        port = int(secret["port"])
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Vault secret's 'port' field must be a number."}), 400

    engine_creds = {
        "host": secret["host"], "port": port, "user": secret["user"],
        "password": secret["password"], "database": secret["database"],
    }
    if db_type == "oracle":
        engine_creds["dsn_type"] = secret.get("oracle_dsn_type", "service_name")
    elif db_type == "mongodb":
        engine_creds["auth_source"] = secret.get("mongo_auth_source") or secret["database"]

    probe_cfg = {"db_type": db_type, _cfg_key(db_type): engine_creds}
    try:
        db.test_connection(probe_cfg)
    except Exception as e:
        return jsonify({"ok": False, "error": f"Could not connect to database: {e}"}), 400

    conn = connections.update_connection(conn_id, type="vault", db_type=db_type, name=name, vault_path=vault_path)
    audit.log("connection_updated", username=session.get("username"), ip=request.remote_addr, connection=name)
    return jsonify({"ok": True, "connection": connections.public(conn)})


@app.route("/api/connections/<conn_id>", methods=["DELETE"])
def api_delete_connection(conn_id):
    connections.delete_connection(conn_id)
    LAST_SCAN.pop(conn_id, None)
    return jsonify({"ok": True})


@app.route("/api/connections/<conn_id>/activate", methods=["POST"])
def api_activate_connection(conn_id):
    try:
        connections.set_active(conn_id)
        return jsonify({"ok": True})
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 404


@app.route("/api/test-connection")
def api_test_connection():
    conn, err = active_connection_or_error()
    if err:
        return err
    cfg, err = build_cfg_or_error(conn)
    if err:
        return err
    try:
        db.test_connection(cfg)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ---------------------------------------------------------------------------
# Scan / preview / apply
# ---------------------------------------------------------------------------

@app.route("/api/scan", methods=["POST"])
def api_scan():
    conn, err = active_connection_or_error()
    if err:
        return err
    cfg, err = build_cfg_or_error(conn)
    if err:
        return err
    try:
        findings = scanner.scan_database(cfg)
        LAST_SCAN[conn["id"]] = {f"{f['table']}::{f['column']}": f for f in findings}
        for f in findings:
            f["strategies"] = masker.STRATEGIES.get(f["category"], ["fake", "redact"])
        audit.log(
            "scan", username=session.get("username"), ip=request.remote_addr,
            connection=conn["name"], findings=len(findings),
        )
        return jsonify({"ok": True, "findings": findings})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ---------------------------------------------------------------------------
# Manual column picking -- browse tables/columns directly and add one to the
# findings list yourself, for anything the scanner's heuristics didn't catch.
# ---------------------------------------------------------------------------

@app.route("/api/categories")
def api_categories():
    custom = custom_categories.list_names()
    all_categories = sorted(set(masker.STRATEGIES.keys()) | set(custom))
    return jsonify({"ok": True, "categories": all_categories, "custom": custom})


@app.route("/api/categories/custom", methods=["POST"])
def api_add_custom_category():
    body = request.get_json(force=True, silent=True) or {}
    name = str(body.get("name", "")).strip()
    if not name:
        return jsonify({"ok": False, "error": "Name is required."}), 400
    if name.strip().upper().replace(" ", "_").replace("-", "_") in masker.STRATEGIES:
        return jsonify({"ok": False, "error": "That name is already a built-in category."}), 400
    try:
        created = custom_categories.add(name, created_by=session.get("username"))
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    audit.log(
        "custom_category_added", username=session.get("username"), ip=request.remote_addr,
        category=created,
    )
    return jsonify({"ok": True, "category": created})


@app.route("/api/categories/custom/<name>", methods=["DELETE"])
def api_delete_custom_category(name):
    custom_categories.remove(name)
    audit.log(
        "custom_category_removed", username=session.get("username"), ip=request.remote_addr,
        category=name,
    )
    return jsonify({"ok": True})


@app.route("/api/tables")
def api_tables():
    conn, err = active_connection_or_error()
    if err:
        return err
    cfg, err = build_cfg_or_error(conn)
    if err:
        return err
    try:
        return jsonify({"ok": True, "tables": db.list_tables(cfg)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/tables/<table>/columns")
def api_table_columns(table):
    conn, err = active_connection_or_error()
    if err:
        return err
    cfg, err = build_cfg_or_error(conn)
    if err:
        return err
    try:
        return jsonify({"ok": True, "columns": db.list_columns(cfg, table)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/tables/<table>/columns/<column>/analyze")
def api_analyze_column(table, column):
    """Run the same detection heuristics the full scan uses, on one column, regardless
    of confidence threshold -- lets you see what the scanner *would* guess (category,
    confidence, sample values) for a column before you decide what to file it as."""
    conn, err = active_connection_or_error()
    if err:
        return err
    cfg, err = build_cfg_or_error(conn)
    if err:
        return err
    try:
        cols = db.list_columns(cfg, table)
        col = next((c for c in cols if c["name"] == column), None)
        if not col:
            return jsonify({"ok": False, "error": f"Column `{column}` not found on `{table}`."}), 404
        result = scanner.scan_column(cfg, table, col)
        pk_col = db.get_primary_key(cfg, table)
        result["maskable"] = pk_col is not None
        return jsonify({"ok": True, "analysis": result})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/findings/add", methods=["POST"])
def api_add_finding():
    """Manually add a table.column to the findings list with a category you pick,
    instead of relying on the scanner's keyword/regex heuristics to have caught it.
    Confidence is 1.0 -- you're asserting this, not guessing at it."""
    conn, err = active_connection_or_error()
    if err:
        return err
    cfg, err = build_cfg_or_error(conn)
    if err:
        return err

    body = request.get_json(force=True, silent=True) or {}
    table = body.get("table")
    column = body.get("column")
    category = body.get("category")
    if not table or not column:
        return jsonify({"ok": False, "error": "table and column are required."}), 400
    if category not in masker.STRATEGIES and category not in custom_categories.list_names():
        return jsonify({"ok": False, "error": "Unknown category."}), 400

    try:
        cols = db.list_columns(cfg, table)
        col = next((c for c in cols if c["name"] == column), None)
        if not col:
            return jsonify({"ok": False, "error": f"Column `{column}` not found on `{table}`."}), 404

        pk_col = db.get_primary_key(cfg, table)
        samples = db.sample_values(cfg, table, column, limit=3)
        finding = {
            "table": table,
            "column": column,
            "data_type": col["data_type"],
            "category": category,
            "confidence": 1.0,
            "sample_preview": [str(s) for s in samples],
            "is_numeric": col["data_type"] in scanner.NUMERIC_TYPES,
            "maskable": pk_col is not None,
            "pk_column": pk_col,
        }
        if not pk_col:
            finding["unmaskable_reason"] = "Table has no single-column primary key -- cannot safely target individual rows."
        # Custom categories (not in masker.STRATEGIES) only ever get redact/hash -- there's
        # no realistic synthetic value Eclipse can generate for a category it doesn't know
        # the shape of, so "fake" is never offered for one.
        finding["strategies"] = masker.STRATEGIES.get(category, ["redact", "hash"])
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

    LAST_SCAN.setdefault(conn["id"], {})[f"{table}::{column}"] = finding
    audit.log(
        "finding_added_manually", username=session.get("username"), ip=request.remote_addr,
        connection=conn["name"], column=f"{table}.{column}", category=category,
    )
    return jsonify({"ok": True, "finding": finding})


@app.route("/api/preview", methods=["POST"])
def api_preview():
    conn, err = active_connection_or_error()
    if err:
        return err
    cfg, err = build_cfg_or_error(conn)
    if err:
        return err

    body = request.get_json(force=True, silent=True) or {}
    table = body.get("table")
    column = body.get("column")
    strategy = body.get("strategy", "fake")

    finding = LAST_SCAN.get(conn["id"], {}).get(f"{table}::{column}")
    if not finding:
        return jsonify({"ok": False, "error": "Run a scan first and select a finding from the results."}), 400
    if not finding.get("maskable", True):
        return jsonify({"ok": False, "error": finding.get("unmaskable_reason", "This column cannot be masked.")}), 400

    try:
        result = masker.preview_masking(
            cfg, table, column, finding["category"], strategy, is_numeric=finding.get("is_numeric", False)
        )
        if "error" in result:
            return jsonify({"ok": False, "error": result["error"]}), 400
        return jsonify({"ok": True, **result})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/api/apply", methods=["POST"])
def api_apply():
    """
    Kicks off masking in a background thread and returns a job_id immediately instead of
    blocking the request -- a masking run on a huge table can take hours, which would
    time out the browser/any proxy in front of this if run synchronously. Poll
    GET /api/jobs/<job_id> for live progress.
    """
    conn, err = active_connection_or_error()
    if err:
        return err
    cfg, err = build_cfg_or_error(conn)
    if err:
        return err

    body = request.get_json(force=True, silent=True) or {}
    selections = body.get("selections", [])  # [{table, column, strategy}]
    confirm_text = body.get("confirm", "")
    incremental_flag = bool(body.get("incremental", False))

    if confirm_text != "CONFIRM":
        return jsonify({"ok": False, "error": "Type CONFIRM to apply masking. This overwrites real data."}), 400

    if not selections:
        return jsonify({"ok": False, "error": "No columns selected."}), 400

    username = session.get("username")
    ip = request.remote_addr
    columns_requested = ",".join(f"{s.get('table')}.{s.get('column')}" for s in selections)
    audit.log(
        "apply_mask_requested", username=username, ip=ip,
        connection=conn["name"], columns=columns_requested, incremental=incremental_flag,
    )

    scan_cache = LAST_SCAN.get(conn["id"], {})
    job_id = jobs.create_job()
    runnable = []
    for sel in selections:
        table, column, strategy = sel.get("table"), sel.get("column"), sel.get("strategy", "fake")
        key = f"{table}.{column}"
        finding = scan_cache.get(f"{table}::{column}")

        if not finding:
            jobs.init_column(job_id, key)
            jobs.finish_column(job_id, key, error="not found in last scan")
            continue
        if not finding.get("maskable", True):
            jobs.init_column(job_id, key)
            jobs.finish_column(job_id, key, error=finding.get("unmaskable_reason", "cannot be masked"))
            continue

        total, _ = masker.estimate_total(cfg, table, column)
        jobs.init_column(job_id, key, total=total)
        runnable.append((table, column, strategy, finding, key))

    def run():
        for table, column, strategy, finding, key in runnable:
            try:
                result = masker.apply_masking_tracked(
                    cfg, conn["id"], table, column, finding["category"], strategy,
                    is_numeric=finding.get("is_numeric", False),
                    progress_cb=lambda n, key=key: jobs.update_column_progress(job_id, key, n),
                    incremental=incremental_flag,
                )
                jobs.finish_column(job_id, key, rows_updated=result["rows_updated"])
                audit.log(
                    "apply_mask_column_done", username=username, ip=ip,
                    connection=conn["name"], column=key, rows_updated=result["rows_updated"],
                    incremental=incremental_flag,
                )
            except Exception as e:
                jobs.finish_column(job_id, key, error=str(e))
                audit.log(
                    "apply_mask_column_failed", username=username, ip=ip,
                    connection=conn["name"], column=key, error=str(e),
                )
        jobs.finish_job(job_id)

    threading.Thread(target=run, daemon=True).start()
    return jsonify({"ok": True, "job_id": job_id})


# ---------------------------------------------------------------------------
# Incremental masking config
# ---------------------------------------------------------------------------

@app.route("/api/incremental/config")
def api_incremental_config():
    """Current basis for a table plus the DATETIME/TIMESTAMP/DATE columns available
    to pick as the timestamp basis, so the settings UI can build its dropdown."""
    conn, err = active_connection_or_error()
    if err:
        return err
    table = request.args.get("table")
    if not table:
        return jsonify({"ok": False, "error": "table is required."}), 400

    cfg, err = build_cfg_or_error(conn)
    if err:
        return err
    try:
        cols = db.list_columns(cfg, table)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

    timestamp_cols = [c["name"] for c in cols if c["data_type"] in ("datetime", "timestamp", "date")]
    cfg_table = incremental.get_table_config(conn["id"], table)
    return jsonify({"ok": True, "config": cfg_table, "timestamp_columns": timestamp_cols})


@app.route("/api/incremental/config", methods=["POST"])
def api_incremental_set_config():
    conn, err = active_connection_or_error()
    if err:
        return err
    body = request.get_json(force=True, silent=True) or {}
    table = body.get("table")
    mode = body.get("mode")
    timestamp_column = body.get("timestamp_column")
    if not table or mode not in ("pk", "timestamp"):
        return jsonify({"ok": False, "error": "table and a valid mode are required."}), 400
    try:
        cfg_table = incremental.set_table_config(conn["id"], table, mode, timestamp_column)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    audit.log(
        "incremental_config_set", username=session.get("username"), ip=request.remote_addr,
        connection=conn["name"], table=table, mode=mode, timestamp_column=timestamp_column,
    )
    return jsonify({"ok": True, "config": cfg_table})


@app.route("/api/incremental/status")
def api_incremental_status():
    conn, err = active_connection_or_error()
    if err:
        return err
    table = request.args.get("table")
    column = request.args.get("column")
    if not table or not column:
        return jsonify({"ok": False, "error": "table and column are required."}), 400
    checkpoint = incremental.get_checkpoint(conn["id"], table, column)
    return jsonify({"ok": True, "checkpoint": checkpoint})


@app.route("/api/incremental/reset", methods=["POST"])
def api_incremental_reset():
    """Clears the checkpoint(s) for a table (or a single column) so the next
    incremental run masks everything again -- for when a table got fully reloaded."""
    conn, err = active_connection_or_error()
    if err:
        return err
    body = request.get_json(force=True, silent=True) or {}
    table = body.get("table")
    column = body.get("column")
    if not table:
        return jsonify({"ok": False, "error": "table is required."}), 400
    if column:
        incremental.reset_checkpoint(conn["id"], table, column)
    else:
        incremental.reset_table(conn["id"], table)
    audit.log(
        "incremental_checkpoint_reset", username=session.get("username"), ip=request.remote_addr,
        connection=conn["name"], table=table, column=column,
    )
    return jsonify({"ok": True})


@app.route("/api/jobs/<job_id>")
def api_job_status(job_id):
    job = jobs.get_job(job_id)
    if not job:
        return jsonify({"ok": False, "error": "Job not found."}), 404
    return jsonify({"ok": True, "job": job})


# ---------------------------------------------------------------------------
# Scheduled masking runs
# ---------------------------------------------------------------------------

@app.route("/api/schedules")
def api_schedules():
    return jsonify({"ok": True, "schedules": scheduler.list_schedules()})


@app.route("/api/schedules", methods=["POST"])
def api_add_schedule():
    body = request.get_json(force=True, silent=True) or {}
    connection_id = body.get("connection_id")
    name = str(body.get("name", "")).strip()
    frequency = body.get("frequency")

    if not connection_id or not connections.get_connection(connection_id):
        return jsonify({"ok": False, "error": "A valid connection is required."}), 400
    if not name:
        return jsonify({"ok": False, "error": "Name is required."}), 400
    if frequency not in ("hourly", "daily", "weekly"):
        return jsonify({"ok": False, "error": "frequency must be hourly, daily, or weekly."}), 400

    sched = scheduler.add_schedule(
        connection_id=connection_id, name=name, frequency=frequency,
        hour=int(body.get("hour", 2)), minute=int(body.get("minute", 0)),
        day_of_week=body.get("day_of_week", "mon"),
        incremental=bool(body.get("incremental", False)),
        enabled=bool(body.get("enabled", True)),
    )
    audit.log("schedule_created", username=session.get("username"), ip=request.remote_addr, schedule=name, frequency=frequency)
    return jsonify({"ok": True, "schedule": sched})


@app.route("/api/schedules/<schedule_id>", methods=["PUT"])
def api_update_schedule(schedule_id):
    body = request.get_json(force=True, silent=True) or {}
    fields = {}
    for key in ("connection_id", "name", "frequency", "hour", "minute", "day_of_week", "incremental", "enabled"):
        if key in body:
            fields[key] = body[key]
    try:
        sched = scheduler.update_schedule(schedule_id, **fields)
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 404
    audit.log("schedule_updated", username=session.get("username"), ip=request.remote_addr, schedule=sched["name"])
    return jsonify({"ok": True, "schedule": sched})


@app.route("/api/schedules/<schedule_id>", methods=["DELETE"])
def api_delete_schedule(schedule_id):
    scheduler.delete_schedule(schedule_id)
    audit.log("schedule_deleted", username=session.get("username"), ip=request.remote_addr, schedule=schedule_id)
    return jsonify({"ok": True})


@app.route("/api/schedules/<schedule_id>/run-now", methods=["POST"])
def api_run_schedule_now(schedule_id):
    sched = scheduler.get_schedule(schedule_id)
    if not sched:
        return jsonify({"ok": False, "error": "Schedule not found."}), 404
    scheduler.run_now(schedule_id)
    audit.log("schedule_run_now", username=session.get("username"), ip=request.remote_addr, schedule=sched["name"])
    return jsonify({"ok": True})


scheduler.start()

if __name__ == "__main__":
    print("Eclipse — open http://localhost:5050 in your browser")
    app.run(host="127.0.0.1", port=5050, debug=False)
