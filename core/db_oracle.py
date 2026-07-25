"""
Oracle backend. cfg["oracle"] = {host, port, user, password, database, dsn_type} -- "database"
here is the Oracle service name or SID depending on dsn_type (kept as the same field name as
MySQL/MongoDB for a consistent add-connection form across all three engines). dsn_type is
"service_name" (default, host:port/database) or "sid" (host:port:database).

Uses python-oracledb in "thin" mode -- pure Python, no Oracle Instant Client install
required on the host. That matters for the air-gapped Windows deployment: no separate
native client library to bundle alongside the wheels.

Scope: the connecting user's own schema (USER_TABLES/USER_TAB_COLUMNS/USER_CONSTRAINTS),
mirroring how a MySQL connection is scoped to one cfg["mysql"]["database"]. If your Oracle
user needs to scan tables owned by a different schema, grant it through a view or connect
as that schema directly -- cross-schema scanning via ALL_* views isn't handled here.

NOTE: not live-tested against a real Oracle instance in this environment (none was
available) -- verify against your actual Oracle server before relying on this.
"""
import oracledb

# Native Oracle DATA_TYPE -> common vocabulary every backend normalizes into (see
# core/scanner.py). TIMESTAMP variants carry a precision suffix ("TIMESTAMP(6)"), handled
# separately below rather than as exact dict keys.
_TYPE_MAP = {
    "NUMBER": "decimal", "FLOAT": "decimal", "BINARY_FLOAT": "decimal", "BINARY_DOUBLE": "decimal",
    "INTEGER": "int", "SMALLINT": "int",
    "DATE": "datetime",  # Oracle DATE stores a time component too -- not a pure calendar date
    "VARCHAR2": "string", "NVARCHAR2": "string", "CHAR": "string", "NCHAR": "string",
    "CLOB": "string", "NCLOB": "string", "LONG": "string",
    "BLOB": "binary", "RAW": "binary", "LONG RAW": "binary", "BFILE": "binary",
}


def _normalize_type(raw_type):
    raw = (raw_type or "").upper()
    if raw.startswith("TIMESTAMP"):
        return "datetime"
    return _TYPE_MAP.get(raw, "other")


def _q(identifier):
    """Double-quote an identifier, preserving exact case as Oracle reported it."""
    return f'"{identifier}"'


def get_connection(cfg):
    o = cfg["oracle"]
    if o.get("dsn_type") == "sid":
        # Bare "host:port:sid" isn't a valid Easy Connect string in thin mode (it gets
        # misparsed as a tnsnames.ora lookup) -- build a real descriptor instead.
        dsn = oracledb.makedsn(o["host"], o["port"], sid=o["database"])
    else:
        dsn = f"{o['host']}:{o['port']}/{o['database']}"
    return oracledb.connect(user=o["user"], password=o["password"], dsn=dsn)


def _borrow(cfg, conn):
    if conn is not None:
        return conn, False
    return get_connection(cfg), True


def test_connection(cfg):
    conn = get_connection(cfg)
    conn.close()


def list_tables(cfg, conn=None):
    c, should_close = _borrow(cfg, conn)
    try:
        cur = c.cursor()
        cur.execute("SELECT table_name FROM user_tables ORDER BY table_name")
        tables = [r[0] for r in cur.fetchall()]
        cur.close()
        return tables
    finally:
        if should_close:
            c.close()


def list_columns(cfg, table, conn=None):
    c, should_close = _borrow(cfg, conn)
    try:
        cur = c.cursor()
        cur.execute(
            """
            SELECT column_name, data_type
            FROM user_tab_columns
            WHERE table_name = :1
            ORDER BY column_id
            """,
            [table],
        )
        cols = [{"name": r[0], "data_type": r[1], "type_class": _normalize_type(r[1])} for r in cur.fetchall()]
        cur.close()
        return cols
    finally:
        if should_close:
            c.close()


def get_primary_key(cfg, table, conn=None):
    """Return the single-column primary key name, or None if composite/absent."""
    c, should_close = _borrow(cfg, conn)
    try:
        cur = c.cursor()
        cur.execute(
            """
            SELECT cols.column_name
            FROM user_constraints cons
            JOIN user_cons_columns cols ON cons.constraint_name = cols.constraint_name
            WHERE cons.constraint_type = 'P' AND cons.table_name = :1
            ORDER BY cols.position
            """,
            [table],
        )
        rows = [r[0] for r in cur.fetchall()]
        cur.close()
        return rows[0] if len(rows) == 1 else None
    finally:
        if should_close:
            c.close()


def sample_values(cfg, table, column, limit=50, max_chars=500, conn=None):
    """Sample up to `limit` non-null values from a column for PHI detection, truncated
    to `max_chars` at the SQL level -- same reasoning as the MySQL backend's LEFT()."""
    c, should_close = _borrow(cfg, conn)
    try:
        cur = c.cursor()
        cur.execute(
            f"""
            SELECT SUBSTR({_q(column)}, 1, :max_chars)
            FROM {_q(table)}
            WHERE {_q(column)} IS NOT NULL
            FETCH FIRST :lim ROWS ONLY
            """,
            {"max_chars": max_chars, "lim": limit},
        )
        values = [r[0] for r in cur.fetchall()]
        cur.close()
        return values
    finally:
        if should_close:
            c.close()


def fetch_rows(cfg, table, pk_col, columns, limit=None, offset=0, batch_size=None):
    conn = get_connection(cfg)
    try:
        cur = conn.cursor()
        col_list = ", ".join(_q(c) for c in columns)
        sql = f"SELECT {_q(pk_col)}, {col_list} FROM {_q(table)}"
        if limit:
            sql += f" OFFSET {int(offset)} ROWS FETCH NEXT {int(limit)} ROWS ONLY"
        cur.execute(sql)
        rows = cur.fetchall()
        cur.close()
        return rows
    finally:
        conn.close()


def count_non_null(cfg, table, column):
    conn = get_connection(cfg)
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT COUNT(*) FROM {_q(table)} WHERE {_q(column)} IS NOT NULL")
        n = cur.fetchone()[0]
        cur.close()
        return n
    finally:
        conn.close()


def estimate_row_count(cfg, table):
    """Approximate row count from USER_TABLES.NUM_ROWS -- populated by DBMS_STATS, not a
    live scan. Can be null if stats were never gathered on the table, or stale if gathered
    long ago -- same caveat as MySQL's information_schema estimate."""
    conn = get_connection(cfg)
    try:
        cur = conn.cursor()
        cur.execute("SELECT num_rows FROM user_tables WHERE table_name = :1", [table])
        row = cur.fetchone()
        cur.close()
        return int(row[0]) if row and row[0] is not None else None
    finally:
        conn.close()


def apply_masking_stream(
    cfg, table, pk_col, column, mask_fn, batch_size=500, progress_cb=None,
    checkpoint_col=None, checkpoint_value=None,
):
    """Same keyset-pagination algorithm as the MySQL backend (see db_mysql.py for the full
    rationale) -- WHERE pk > last_seen_pk instead of OFFSET, translated to Oracle bind/
    fetch syntax. checkpoint_col/checkpoint_value drive incremental masking identically."""
    conn = get_connection(cfg)
    total = 0
    max_pk_seen = checkpoint_value if checkpoint_col == pk_col else None
    max_checkpoint_seen = checkpoint_value
    timestamp_mode = checkpoint_col is not None and checkpoint_col != pk_col
    try:
        select_cur = conn.cursor()
        update_cur = conn.cursor()
        update_sql = f"UPDATE {_q(table)} SET {_q(column)} = :1 WHERE {_q(pk_col)} = :2"
        last_pk = checkpoint_value if checkpoint_col == pk_col else None
        select_cols = f"{_q(pk_col)}, {_q(column)}" + (f", {_q(checkpoint_col)}" if timestamp_mode else "")
        while True:
            where = []
            params = {}
            if last_pk is not None:
                where.append(f"{_q(pk_col)} > :last_pk")
                params["last_pk"] = last_pk
            if timestamp_mode and checkpoint_value is not None:
                where.append(f"{_q(checkpoint_col)} > :checkpoint_value")
                params["checkpoint_value"] = checkpoint_value
            where_sql = f" WHERE {' AND '.join(where)}" if where else ""
            params["batch_size"] = batch_size
            select_cur.execute(
                f"SELECT {select_cols} FROM {_q(table)}{where_sql} "
                f"ORDER BY {_q(pk_col)} FETCH FIRST :batch_size ROWS ONLY",
                params,
            )
            rows = select_cur.fetchall()
            if not rows:
                break

            last_pk = rows[-1][0]
            max_pk_seen = last_pk
            if timestamp_mode:
                seen_ts = [r[2] for r in rows if r[2] is not None]
                if seen_ts:
                    newest = max(seen_ts)
                    max_checkpoint_seen = newest if max_checkpoint_seen is None else max(max_checkpoint_seen, newest)

            update_params = [(mask_fn(row[1]), row[0]) for row in rows if row[1] is not None]
            if update_params:
                update_cur.executemany(update_sql, update_params)
                conn.commit()
                total += update_cur.rowcount
                if progress_cb:
                    progress_cb(total)

            if len(rows) < batch_size:
                break

        select_cur.close()
        update_cur.close()
        if checkpoint_col == pk_col:
            max_checkpoint_seen = max_pk_seen
        return total, max_pk_seen, max_checkpoint_seen
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
