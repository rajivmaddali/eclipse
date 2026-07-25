import hashlib
import random
import re
import string
from datetime import datetime, timezone

from faker import Faker

from . import db
from . import incremental as incr

fake = Faker()

_DIAGNOSIS_CODES = ["R69", "Z00.00", "I10", "E11.9", "J45.909", "M54.5", "F32.9", "K21.9"]
_VIN_CHARS = "ABCDEFGHJKLMNPRSTUVWXYZ0123456789"  # VIN excludes I, O, Q
_GENDER_VALUES = ["Male", "Female", "Non-binary", "Prefer not to say"]


def _seed_from_value(category, value):
    """Deterministic seed from (category, value) -- same input always maps to same output,
    across rows, tables, and process restarts. Needed so a value repeated in two tables
    (e.g. the same SSN in `person` and a `claims` table) masks to the same fake value."""
    digest = hashlib.sha256(f"{category}:{value}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def _random_alnum(length, rng):
    return "".join(rng.choices(string.ascii_uppercase + string.digits, k=length))


def _random_digits(length, rng):
    return "".join(rng.choices(string.digits, k=length))


def _coerce_numeric(value):
    """Force a masked value into something a numeric MySQL column will accept."""
    digits = re.sub(r"[^0-9]", "", str(value))
    return int(digits) if digits else 0


def _redact(value, is_numeric=False):
    return 0 if is_numeric else "REDACTED"


def _hash_value(value, is_numeric=False):
    digest_hex = hashlib.sha256(str(value).encode()).hexdigest()
    if is_numeric:
        return int(digest_hex, 16) % 10**12
    return digest_hex[:16]


def mask_value(category, original_value, is_numeric=False):
    """Return a synthetic replacement for one value, preserving rough shape where useful.
    Deterministic: the same (category, original_value) always yields the same result."""
    if original_value is None:
        return None

    seed = _seed_from_value(category, str(original_value))
    fake.seed_instance(seed)
    rng = random.Random(seed)

    if category == "NAME":
        result = fake.name()
    elif category == "EMAIL":
        result = fake.email()
    elif category == "PHONE":
        result = fake.phone_number()
    elif category == "SSN":
        result = fake.ssn()
    elif category == "ADDRESS":
        result = fake.address().replace("\n", ", ")
    elif category == "ZIP":
        result = fake.zipcode()
    elif category in ("DOB", "CLINICAL_DATE"):
        result = fake.date_of_birth(minimum_age=18, maximum_age=90).isoformat()
    elif category == "MRN":
        result = _random_alnum(len(str(original_value)) or 8, rng)
    elif category == "INSURANCE_ID":
        result = _random_alnum(max(6, len(str(original_value))), rng)
    elif category == "DIAGNOSIS":
        result = _DIAGNOSIS_CODES[seed % len(_DIAGNOSIS_CODES)]
    elif category == "ACCOUNT_NUMBER":
        result = _random_digits(max(8, len(str(original_value))), rng)
    elif category == "LICENSE_NUMBER":
        result = _random_alnum(max(8, len(str(original_value))), rng)
    elif category == "VEHICLE_ID":
        result = "".join(rng.choices(_VIN_CHARS, k=17))
    elif category == "DEVICE_ID":
        result = fake.mac_address() if ":" in str(original_value) else _random_alnum(12, rng)
    elif category == "URL":
        result = fake.url()
    elif category == "IP_ADDRESS":
        result = fake.ipv4()
    elif category == "CREDIT_CARD":
        result = fake.credit_card_number()
    elif category == "TAX_ID":
        result = f"{_random_digits(2, rng)}-{_random_digits(7, rng)}"
    elif category == "MEMBER_ID":
        result = _random_alnum(max(8, len(str(original_value))), rng)
    elif category == "MEDICARE_ID":
        # shape-only stand-in for a CMS Medicare Beneficiary Identifier (MBI); doesn't
        # replicate the real spec's per-position letter/digit and excluded-character rules
        result = f"{_random_alnum(4, rng)}-{_random_alnum(3, rng)}-{_random_alnum(4, rng)}"
    elif category == "NPI":
        result = _random_digits(10, rng)  # shape only -- doesn't compute the real check digit
    elif category == "SALARY":
        result = _random_digits(max(5, len(str(original_value))), rng)
    elif category == "GENDER":
        result = _GENDER_VALUES[seed % len(_GENDER_VALUES)]
    else:
        result = _redact(original_value, is_numeric=False)

    return _coerce_numeric(result) if is_numeric else result


# --- Strategy overrides: category -> alternate strategy name --------------
STRATEGIES = {
    "NAME": ["fake", "redact"],
    "EMAIL": ["fake", "redact"],
    "PHONE": ["fake", "redact"],
    "SSN": ["fake", "redact", "hash"],
    "ADDRESS": ["fake", "redact"],
    "ZIP": ["fake", "redact"],
    "DOB": ["fake", "redact"],
    "CLINICAL_DATE": ["fake", "redact"],
    "MRN": ["fake", "hash"],
    "INSURANCE_ID": ["fake", "hash"],
    "DIAGNOSIS": ["fake", "redact"],
    "ACCOUNT_NUMBER": ["fake", "hash"],
    "LICENSE_NUMBER": ["fake", "redact"],
    "VEHICLE_ID": ["fake", "redact"],
    "DEVICE_ID": ["fake", "redact"],
    "URL": ["fake", "redact"],
    "IP_ADDRESS": ["fake", "redact"],
    "CREDIT_CARD": ["fake", "redact", "hash"],
    "BIOMETRIC": ["redact", "hash"],
    "TAX_ID": ["fake", "hash"],
    "MEMBER_ID": ["fake", "hash"],
    "MEDICARE_ID": ["fake", "hash"],
    "NPI": ["fake", "hash"],
    "SALARY": ["fake", "redact"],
    "GENDER": ["fake", "redact"],
}


def apply_strategy(category, original_value, strategy, is_numeric=False):
    if original_value is None:
        return None
    if strategy == "redact":
        return _redact(original_value, is_numeric=is_numeric)
    if strategy == "hash":
        return _hash_value(original_value, is_numeric=is_numeric)
    return mask_value(category, original_value, is_numeric=is_numeric)  # "fake" or default


# Above this many (estimated) rows, an exact COUNT(*) is too expensive to run just to
# populate a preview label -- fall back to information_schema's approximate count.
ROW_COUNT_ESTIMATE_THRESHOLD = 100_000


def estimate_total(cfg, table, column):
    """(total_rows, is_estimate) -- exact COUNT for small tables, fast information_schema
    estimate for huge ones. Shared by preview and by job setup for the progress bar."""
    estimate = db.estimate_row_count(cfg, table)
    if estimate is not None and estimate > ROW_COUNT_ESTIMATE_THRESHOLD:
        return estimate, True
    return db.count_non_null(cfg, table, column), False


def preview_masking(cfg, table, column, category, strategy, is_numeric=False, limit=5):
    """Dry run: show original -> masked for a handful of rows. No writes."""
    pk_col = db.get_primary_key(cfg, table)
    if not pk_col:
        return {"error": f"Table `{table}` has no single-column primary key; cannot safely mask row-by-row."}

    rows = db.fetch_rows(cfg, table, pk_col, [column], limit=limit)
    total, total_is_estimate = estimate_total(cfg, table, column)

    preview = []
    for pk_val, orig in rows:
        preview.append(
            {
                "pk": str(pk_val),
                "original": str(orig) if orig is not None else None,
                "masked": apply_strategy(category, orig, strategy, is_numeric=is_numeric),
            }
        )
    return {
        "table": table,
        "column": column,
        "total_rows": total,
        "total_is_estimate": total_is_estimate,
        "preview": preview,
    }


def apply_masking(
    cfg, table, column, category, strategy, is_numeric=False, batch_size=None, progress_cb=None,
    checkpoint_col=None, checkpoint_value=None,
):
    """Commit: mask non-null values in the column. Streams in batches so large tables
    don't get loaded into memory at once.

    checkpoint_col/checkpoint_value make this incremental -- see db.apply_masking_stream
    for exactly what they mean. Left as None, this masks the whole column, same as before.

    Returns {"rows_updated", "max_pk", "max_checkpoint_value"} -- the caller uses the
    latter two to advance the incremental checkpoint after a successful run.
    """
    pk_col = db.get_primary_key(cfg, table)
    if not pk_col:
        raise ValueError(f"Table `{table}` has no single-column primary key; cannot safely mask row-by-row.")

    batch_size = batch_size or cfg["mask"]["batch_size"]

    def mask_fn(orig):
        return apply_strategy(category, orig, strategy, is_numeric=is_numeric)

    rows_updated, max_pk, max_checkpoint = db.apply_masking_stream(
        cfg, table, pk_col, column, mask_fn, batch_size=batch_size, progress_cb=progress_cb,
        checkpoint_col=checkpoint_col, checkpoint_value=checkpoint_value,
    )
    return {"rows_updated": rows_updated, "max_pk": max_pk, "max_checkpoint_value": max_checkpoint}


def apply_masking_tracked(
    cfg, conn_id, table, column, category, strategy, is_numeric=False, batch_size=None,
    progress_cb=None, incremental=False,
):
    """apply_masking() plus incremental-checkpoint bookkeeping, so both the interactive
    apply flow and the scheduler can call one function and get "just mask what's new"
    for free. incremental=False is identical to calling apply_masking() directly.

    Looks up the table's configured basis (PK high-water mark or a timestamp column,
    see core/incremental.py), resolves this column's last checkpoint, runs the
    (possibly filtered) masking pass, and persists the new checkpoint on success.
    """
    checkpoint_col = None
    checkpoint_value = None
    if incremental:
        pk_col = db.get_primary_key(cfg, table)
        if not pk_col:
            raise ValueError(f"Table `{table}` has no single-column primary key; cannot safely mask row-by-row.")
        table_cfg = incr.get_table_config(conn_id, table)
        checkpoint_col = pk_col if table_cfg["mode"] == "pk" else table_cfg["timestamp_column"]
        existing = incr.get_checkpoint(conn_id, table, column)
        checkpoint_value = existing["value"] if existing else None

    result = apply_masking(
        cfg, table, column, category, strategy, is_numeric=is_numeric, batch_size=batch_size,
        progress_cb=progress_cb, checkpoint_col=checkpoint_col, checkpoint_value=checkpoint_value,
    )

    if incremental and result["max_checkpoint_value"] is not None:
        incr.set_checkpoint(
            conn_id, table, column, result["max_checkpoint_value"], result["rows_updated"],
            run_at=datetime.now(timezone.utc).isoformat(),
        )

    return result
