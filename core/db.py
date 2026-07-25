"""
Backend dispatcher. Every caller (core/scanner.py, core/masker.py, app.py) imports this
module and calls `db.list_tables(cfg, ...)` etc without knowing or caring which database
engine `cfg` actually points at -- `cfg["db_type"]` picks the real implementation
(core/db_mysql.py, core/db_oracle.py, core/db_mongo.py), all three of which implement the
exact same function signatures. Add a fourth backend by writing a fifth module with the
same nine functions and registering it in _BACKENDS below; nothing else in the app needs
to change.
"""
from . import db_mongo, db_mysql, db_oracle

_BACKENDS = {
    "mysql": db_mysql,
    "oracle": db_oracle,
    "mongodb": db_mongo,
}


def _backend(cfg):
    db_type = cfg.get("db_type", "mysql")
    if db_type not in _BACKENDS:
        raise ValueError(f"Unknown db_type '{db_type}'.")
    return _BACKENDS[db_type]


def get_connection(cfg):
    return _backend(cfg).get_connection(cfg)


def test_connection(cfg):
    return _backend(cfg).test_connection(cfg)


def list_tables(cfg, conn=None):
    return _backend(cfg).list_tables(cfg, conn=conn)


def list_columns(cfg, table, conn=None):
    return _backend(cfg).list_columns(cfg, table, conn=conn)


def get_primary_key(cfg, table, conn=None):
    return _backend(cfg).get_primary_key(cfg, table, conn=conn)


def sample_values(cfg, table, column, limit=50, max_chars=500, conn=None):
    return _backend(cfg).sample_values(cfg, table, column, limit=limit, max_chars=max_chars, conn=conn)


def fetch_rows(cfg, table, pk_col, columns, limit=None, offset=0, batch_size=None):
    return _backend(cfg).fetch_rows(cfg, table, pk_col, columns, limit=limit, offset=offset, batch_size=batch_size)


def count_non_null(cfg, table, column):
    return _backend(cfg).count_non_null(cfg, table, column)


def estimate_row_count(cfg, table):
    return _backend(cfg).estimate_row_count(cfg, table)


def apply_masking_stream(
    cfg, table, pk_col, column, mask_fn, batch_size=500, progress_cb=None,
    checkpoint_col=None, checkpoint_value=None,
):
    return _backend(cfg).apply_masking_stream(
        cfg, table, pk_col, column, mask_fn, batch_size=batch_size, progress_cb=progress_cb,
        checkpoint_col=checkpoint_col, checkpoint_value=checkpoint_value,
    )
