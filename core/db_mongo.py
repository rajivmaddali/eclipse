"""
MongoDB backend. cfg["mongo"] = {host, port, user, password, database, auth_source}.
auth_source defaults to "database" but can be set separately (e.g. Atlas-style setups
where credentials are defined in "admin" but the target database is something else).

MongoDB has no fixed schema, so "columns" don't really exist -- list_columns() below
approximates them by sampling documents from a collection and inferring each field's type
from whatever value it holds, best-effort. If different documents in the same collection
store different types under the same field name (legal in Mongo, rare in practice), only
the first-seen type wins; this doesn't attempt full heterogeneous-schema inference.
Nested sub-documents and arrays are reported as type_class "other" and not descended into
-- only top-level fields are scanned.

"_id" is always the primary key: every MongoDB document has one, it's unique and indexed
by default, so unlike the SQL backends, every collection here is always maskable -- there's
no equivalent of "table with no single-column primary key."

NOTE: not live-tested against a real MongoDB instance in this environment (none was
available) -- verify against your actual MongoDB deployment before relying on this.
"""
from datetime import datetime

import pymongo
from bson import ObjectId
from bson.decimal128 import Decimal128


def _infer_type_class(value):
    if isinstance(value, bool):
        return "other"  # before int check -- bool is a subclass of int in Python
    if isinstance(value, int):
        return "int"
    if isinstance(value, (float, Decimal128)):
        return "decimal"
    if isinstance(value, datetime):
        return "datetime"
    if isinstance(value, (str, ObjectId)):
        return "string"
    if isinstance(value, bytes):
        return "binary"
    return "other"  # dict, list, or anything else -- not descended into


def get_connection(cfg):
    m = cfg["mongo"]
    kwargs = {"serverSelectionTimeoutMS": 10000}
    if m.get("user"):
        kwargs["username"] = m["user"]
        kwargs["password"] = m["password"]
        kwargs["authSource"] = m.get("auth_source") or m["database"]
    return pymongo.MongoClient(host=m["host"], port=int(m["port"]), **kwargs)


def _borrow(cfg, conn):
    if conn is not None:
        return conn, False
    return get_connection(cfg), True


def _collection(client, cfg, table):
    return client[cfg["mongo"]["database"]][table]


def test_connection(cfg):
    client = get_connection(cfg)
    try:
        client.admin.command("ping")  # MongoClient() itself is lazy -- force a round trip
    finally:
        client.close()


def list_tables(cfg, conn=None):
    c, should_close = _borrow(cfg, conn)
    try:
        return sorted(c[cfg["mongo"]["database"]].list_collection_names())
    finally:
        if should_close:
            c.close()


def list_columns(cfg, table, conn=None):
    """Sample up to 100 documents, union their top-level field names, infer a type_class
    per field from the first non-null value seen. `data_type` (for display) is just the
    inferred type_class itself -- there's no separate "native type name" to show for a
    schema-less store the way SQL has "varchar" vs "VARCHAR2"."""
    c, should_close = _borrow(cfg, conn)
    try:
        coll = _collection(c, cfg, table)
        field_types = {}
        for doc in coll.find().limit(100):
            for key, value in doc.items():
                if key not in field_types and value is not None:
                    field_types[key] = _infer_type_class(value)
        return [{"name": name, "data_type": type_class, "type_class": type_class} for name, type_class in field_types.items()]
    finally:
        if should_close:
            c.close()


def get_primary_key(cfg, table, conn=None):
    return "_id"


def sample_values(cfg, table, column, limit=50, max_chars=500, conn=None):
    c, should_close = _borrow(cfg, conn)
    try:
        coll = _collection(c, cfg, table)
        cursor = coll.find({column: {"$ne": None}}, {column: 1, "_id": 0}).limit(limit)
        values = []
        for doc in cursor:
            v = doc.get(column)
            if v is not None:
                values.append(str(v)[:max_chars])
        return values
    finally:
        if should_close:
            c.close()


def fetch_rows(cfg, table, pk_col, columns, limit=None, offset=0, batch_size=None):
    """Fetch _id + given fields. Used for the preview flow (small limit, no batching)."""
    client = get_connection(cfg)
    try:
        coll = _collection(client, cfg, table)
        projection = {c: 1 for c in columns}
        cursor = coll.find({}, projection)
        if offset:
            cursor = cursor.skip(offset)
        if limit:
            cursor = cursor.limit(limit)
        return [tuple([doc.get("_id")] + [doc.get(c) for c in columns]) for doc in cursor]
    finally:
        client.close()


def count_non_null(cfg, table, column):
    client = get_connection(cfg)
    try:
        return _collection(client, cfg, table).count_documents({column: {"$ne": None}})
    finally:
        client.close()


def estimate_row_count(cfg, table):
    """Approximate count via collStats -- metadata-maintained, cheap regardless of
    collection size, same role as MySQL's information_schema estimate."""
    client = get_connection(cfg)
    try:
        stats = client[cfg["mongo"]["database"]].command("collStats", table)
        return int(stats["count"]) if "count" in stats else None
    except Exception:
        return None
    finally:
        client.close()


def apply_masking_stream(
    cfg, table, pk_col, column, mask_fn, batch_size=500, progress_cb=None,
    checkpoint_col=None, checkpoint_value=None,
):
    """Same keyset-pagination shape as the SQL backends, on _id instead of an integer PK --
    ObjectIds sort ascending by creation time, so `_id > last_seen_id` is just as valid a
    cursor as a numeric primary key. checkpoint_col/checkpoint_value drive incremental
    masking identically (see db_mysql.py for the full rationale)."""
    client = get_connection(cfg)
    coll = _collection(client, cfg, table)
    total = 0
    max_pk_seen = checkpoint_value if checkpoint_col == pk_col else None
    max_checkpoint_seen = checkpoint_value
    timestamp_mode = checkpoint_col is not None and checkpoint_col != pk_col
    try:
        last_pk = checkpoint_value if checkpoint_col == pk_col else None
        while True:
            query = {}
            if last_pk is not None:
                query["_id"] = {"$gt": last_pk}
            if timestamp_mode and checkpoint_value is not None:
                query[checkpoint_col] = {"$gt": checkpoint_value}

            projection = {"_id": 1, column: 1}
            if timestamp_mode:
                projection[checkpoint_col] = 1

            docs = list(coll.find(query, projection).sort("_id", 1).limit(batch_size))
            if not docs:
                break

            last_pk = docs[-1]["_id"]
            max_pk_seen = last_pk
            if timestamp_mode:
                seen_ts = [d[checkpoint_col] for d in docs if d.get(checkpoint_col) is not None]
                if seen_ts:
                    newest = max(seen_ts)
                    max_checkpoint_seen = newest if max_checkpoint_seen is None else max(max_checkpoint_seen, newest)

            ops = [
                pymongo.UpdateOne({"_id": d["_id"]}, {"$set": {column: mask_fn(d[column])}})
                for d in docs
                if d.get(column) is not None
            ]
            if ops:
                result = coll.bulk_write(ops, ordered=False)
                total += result.modified_count
                if progress_cb:
                    progress_cb(total)

            if len(docs) < batch_size:
                break

        if checkpoint_col == pk_col:
            max_checkpoint_seen = max_pk_seen
        return total, max_pk_seen, max_checkpoint_seen
    finally:
        client.close()
