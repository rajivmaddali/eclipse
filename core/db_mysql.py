"""MySQL backend. cfg["mysql"] = {host, port, user, password, database}."""
import mysql.connector

# Native MySQL type name -> common vocabulary every backend normalizes into
# (see core/scanner.py for what reads this). Anything not listed here is "other".
_TYPE_MAP = {
    "int": "int", "integer": "int", "bigint": "int", "smallint": "int",
    "mediumint": "int", "tinyint": "int",
    "decimal": "decimal", "numeric": "decimal", "float": "decimal", "double": "decimal",
    "date": "date",
    "datetime": "datetime", "timestamp": "datetime",
    "char": "string", "varchar": "string", "text": "string", "tinytext": "string",
    "mediumtext": "string", "longtext": "string", "enum": "string", "set": "string",
    "blob": "binary", "tinyblob": "binary", "mediumblob": "binary", "longblob": "binary",
    "binary": "binary", "varbinary": "binary",
}


def _normalize_type(raw_type):
    return _TYPE_MAP.get(raw_type, "other")


def get_connection(cfg):
    m = cfg["mysql"]
    return mysql.connector.connect(
        host=m["host"],
        port=m["port"],
        user=m["user"],
        password=m["password"],
        database=m["database"],
        connection_timeout=10,
    )


def _borrow(cfg, conn):
    """Use the given connection if one was passed in, otherwise open a new one for
    just this call. Lets scan_database() reuse a single connection across every
    query in a scan instead of reconnecting per table/column, while every other
    caller keeps its simple one-call-one-connection behavior unchanged."""
    if conn is not None:
        return conn, False
    return get_connection(cfg), True


def test_connection(cfg):
    conn = get_connection(cfg)
    conn.close()


def list_tables(cfg, conn=None):
    database = cfg["mysql"]["database"]
    c, should_close = _borrow(cfg, conn)
    try:
        cur = c.cursor()
        cur.execute(
            """
            SELECT TABLE_NAME
            FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
            ORDER BY TABLE_NAME
            """,
            (database,),
        )
        tables = [r[0] for r in cur.fetchall()]
        cur.close()
        return tables
    finally:
        if should_close:
            c.close()


def list_columns(cfg, table, conn=None):
    database = cfg["mysql"]["database"]
    c, should_close = _borrow(cfg, conn)
    try:
        cur = c.cursor(dictionary=True)
        cur.execute(
            """
            SELECT COLUMN_NAME AS name, DATA_TYPE AS data_type
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
            ORDER BY ORDINAL_POSITION
            """,
            (database, table),
        )
        cols = cur.fetchall()
        for col in cols:
            col["type_class"] = _normalize_type(col["data_type"])
        cur.close()
        return cols
    finally:
        if should_close:
            c.close()


def get_primary_key(cfg, table, conn=None):
    """Return the single-column primary key name, or None if composite/absent."""
    database = cfg["mysql"]["database"]
    c, should_close = _borrow(cfg, conn)
    try:
        cur = c.cursor()
        cur.execute(
            """
            SELECT COLUMN_NAME
            FROM information_schema.KEY_COLUMN_USAGE
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND CONSTRAINT_NAME = 'PRIMARY'
            ORDER BY ORDINAL_POSITION
            """,
            (database, table),
        )
        rows = [r[0] for r in cur.fetchall()]
        cur.close()
        return rows[0] if len(rows) == 1 else None
    finally:
        if should_close:
            c.close()


def sample_values(cfg, table, column, limit=50, max_chars=500, conn=None):
    """Sample up to `limit` non-null values from a column for PHI detection.
    Truncates to `max_chars` at the SQL level (LEFT()) so a heavy TEXT/LONGTEXT/JSON
    column with megabytes per row never gets pulled into memory just to run a regex --
    every detection pattern we match is short and anchored at the start of the value,
    so a prefix is exactly as good as the full value for detection purposes."""
    c, should_close = _borrow(cfg, conn)
    try:
        cur = c.cursor()
        cur.execute(
            f"SELECT LEFT(`{column}`, %s) FROM `{table}` WHERE `{column}` IS NOT NULL LIMIT %s",
            (max_chars, limit),
        )
        values = [r[0] for r in cur.fetchall()]
        cur.close()
        return values
    finally:
        if should_close:
            c.close()


def fetch_rows(cfg, table, pk_col, columns, limit=None, offset=0, batch_size=None):
    """Fetch pk + given columns. Yields batches if batch_size set, else one list."""
    conn = get_connection(cfg)
    try:
        cur = conn.cursor()
        col_list = ", ".join(f"`{c}`" for c in columns)
        sql = f"SELECT `{pk_col}`, {col_list} FROM `{table}`"
        if limit:
            sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
        cur.execute(sql)
        rows = cur.fetchall()
        cur.close()
        return rows
    finally:
        conn.close()


def count_non_null(cfg, table, column):
    """Exact count. O(n) table scan unless `column` is indexed -- fine for small tables,
    too slow to call unconditionally on huge ones. See estimate_row_count() for that case."""
    conn = get_connection(cfg)
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT COUNT(*) FROM `{table}` WHERE `{column}` IS NOT NULL")
        n = cur.fetchone()[0]
        cur.close()
        return n
    finally:
        conn.close()


def estimate_row_count(cfg, table):
    """Approximate row count from information_schema -- metadata-only, no table scan.
    MySQL keeps this updated via ANALYZE/background stats; it can drift from the true
    count but is the only way to get a number on a huge table without paying for a
    full COUNT(*)."""
    database = cfg["mysql"]["database"]
    conn = get_connection(cfg)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT TABLE_ROWS FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
            (database, table),
        )
        row = cur.fetchone()
        cur.close()
        return int(row[0]) if row and row[0] is not None else None
    finally:
        conn.close()


def apply_masking_stream(
    cfg, table, pk_col, column, mask_fn, batch_size=500, progress_cb=None,
    checkpoint_col=None, checkpoint_value=None,
):
    """
    Stream rows in PK order using keyset pagination (WHERE pk > last_seen_pk), mask via
    mask_fn(original) -> new_value, UPDATE in batches. One connection for the whole
    operation, committed per batch -- bounds memory on large tables and survives
    interruption with partial progress kept (already-committed batches stay masked even
    if a later batch fails).

    Deliberately NOT LIMIT/OFFSET: OFFSET makes MySQL rescan and discard every prior row
    on each batch, so total cost is O(n^2/batch_size) -- fine at thousands of rows,
    unusable at hundreds of millions (the last batch of a 500M-row table would need to
    scan ~500M rows just to reach its OFFSET). Keyset pagination is O(1) per batch since
    pk_col is always indexed -- it's the primary key -- regardless of table size.

    checkpoint_col/checkpoint_value drive incremental masking:
      - checkpoint_col is None: full run, unchanged behavior.
      - checkpoint_col == pk_col: PK high-water-mark mode. Pagination starts at
        checkpoint_value instead of the top of the table, so already-masked rows are
        skipped entirely (cheap -- same keyset seek as a normal page).
      - checkpoint_col is some other (timestamp) column: pagination still walks the
        whole table in PK order (needed for stable keyset paging), but every batch
        adds `WHERE checkpoint_col > checkpoint_value`, and that column is selected
        alongside pk/value so the caller can track the new high-water mark.

    Returns (rows_updated, max_pk_seen, max_checkpoint_seen). max_checkpoint_seen
    mirrors max_pk_seen when checkpoint_col is the PK itself or unset.
    """
    conn = get_connection(cfg)
    total = 0
    max_pk_seen = checkpoint_value if checkpoint_col == pk_col else None
    max_checkpoint_seen = checkpoint_value
    timestamp_mode = checkpoint_col is not None and checkpoint_col != pk_col
    try:
        select_cur = conn.cursor()
        update_cur = conn.cursor()
        update_sql = f"UPDATE `{table}` SET `{column}` = %s WHERE `{pk_col}` = %s"
        last_pk = checkpoint_value if checkpoint_col == pk_col else None
        select_cols = f"`{pk_col}`, `{column}`" + (f", `{checkpoint_col}`" if timestamp_mode else "")
        while True:
            where = []
            params = []
            if last_pk is not None:
                where.append(f"`{pk_col}` > %s")
                params.append(last_pk)
            if timestamp_mode and checkpoint_value is not None:
                where.append(f"`{checkpoint_col}` > %s")
                params.append(checkpoint_value)
            where_sql = f" WHERE {' AND '.join(where)}" if where else ""
            params.append(batch_size)
            select_cur.execute(
                f"SELECT {select_cols} FROM `{table}`{where_sql} ORDER BY `{pk_col}` LIMIT %s",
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
