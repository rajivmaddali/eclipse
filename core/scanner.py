import re

from . import db

# --- Column-name heuristics: keyword substring -> PHI category -------------
NAME_KEYWORDS = {
    "ssn": "SSN",
    "social_security": "SSN",
    "socialsecurity": "SSN",
    "first_name": "NAME",
    "last_name": "NAME",
    "middle_name": "NAME",
    "full_name": "NAME",
    "patient_name": "NAME",
    "maiden_name": "NAME",
    "doctor_name": "NAME",
    "physician_name": "NAME",
    "dob": "DOB",
    "date_of_birth": "DOB",
    "birth_date": "DOB",
    "birthdate": "DOB",
    "admission_date": "CLINICAL_DATE",
    "admit_date": "CLINICAL_DATE",
    "discharge_date": "CLINICAL_DATE",
    "death_date": "CLINICAL_DATE",
    "date_of_death": "CLINICAL_DATE",
    "mrn": "MRN",
    "medical_record": "MRN",
    "patient_id": "MRN",
    "chart_number": "MRN",
    "diagnosis": "DIAGNOSIS",
    "icd_code": "DIAGNOSIS",
    "icd10": "DIAGNOSIS",
    "condition": "DIAGNOSIS",
    "email": "EMAIL",
    "e_mail": "EMAIL",
    "phone": "PHONE",
    "mobile": "PHONE",
    "fax": "PHONE",
    "address": "ADDRESS",
    "street": "ADDRESS",
    "zip": "ZIP",
    "postal_code": "ZIP",
    "insurance": "INSURANCE_ID",
    "policy_number": "INSURANCE_ID",
    "health_plan": "INSURANCE_ID",
    "member_id": "INSURANCE_ID",
    "account_number": "ACCOUNT_NUMBER",
    "bank_account": "ACCOUNT_NUMBER",
    "routing_number": "ACCOUNT_NUMBER",
    "iban": "ACCOUNT_NUMBER",
    "license_number": "LICENSE_NUMBER",
    "driver_license": "LICENSE_NUMBER",
    "drivers_license": "LICENSE_NUMBER",
    "dl_number": "LICENSE_NUMBER",
    "certificate_number": "LICENSE_NUMBER",
    "passport": "LICENSE_NUMBER",
    "national_id": "LICENSE_NUMBER",
    "vin": "VEHICLE_ID",
    "vehicle_id": "VEHICLE_ID",
    "license_plate": "VEHICLE_ID",
    "device_id": "DEVICE_ID",
    "serial_number": "DEVICE_ID",
    "imei": "DEVICE_ID",
    "mac_address": "DEVICE_ID",
    "url": "URL",
    "website": "URL",
    "profile_link": "URL",
    "ip_address": "IP_ADDRESS",
    "ip_addr": "IP_ADDRESS",
    "credit_card": "CREDIT_CARD",
    "card_number": "CREDIT_CARD",
    "cc_number": "CREDIT_CARD",
    "fingerprint": "BIOMETRIC",
    "voiceprint": "BIOMETRIC",
    "biometric": "BIOMETRIC",
    "retina_scan": "BIOMETRIC",
    "tax_id": "TAX_ID",
    "ein": "TAX_ID",
    "tin": "TAX_ID",
    "taxpayer_id": "TAX_ID",
    "member_id": "MEMBER_ID",
    "membership_id": "MEMBER_ID",
    "union_id": "MEMBER_ID",
    "plan_member_id": "MEMBER_ID",
    "medicare_id": "MEDICARE_ID",
    "medicare_number": "MEDICARE_ID",
    "hicn": "MEDICARE_ID",
    "mbi": "MEDICARE_ID",
    "npi": "NPI",
    "provider_npi": "NPI",
    "national_provider_id": "NPI",
    "salary": "SALARY",
    "compensation": "SALARY",
    "annual_income": "SALARY",
    "gross_pay": "SALARY",
    "wage": "SALARY",
    "gender": "GENDER",
    "sex": "GENDER",
}

# --- Value-pattern regexes: PHI category -> compiled regex -----------------
VALUE_PATTERNS = {
    "SSN": re.compile(r"^\d{3}-?\d{2}-?\d{4}$"),
    "EMAIL": re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$"),
    "PHONE": re.compile(r"^\+?1?[\s.-]?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}$"),
    "ZIP": re.compile(r"^\d{5}(-\d{4})?$"),
    "DIAGNOSIS": re.compile(r"^[A-TV-Z][0-9]{2}(\.[0-9A-Z]{1,4})?$"),
    "MRN": re.compile(r"^(?=.*\d)[A-Za-z0-9]{5,12}$"),  # must contain a digit -- plain words like "Springfield" shouldn't match
    "IP_ADDRESS": re.compile(r"^(\d{1,3}\.){3}\d{1,3}$"),
    "DEVICE_ID": re.compile(r"^([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$"),  # MAC address shape
    "URL": re.compile(r"^https?://"),
    "CREDIT_CARD": re.compile(r"^\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{1,7}$"),
    "VEHICLE_ID": re.compile(r"^[A-HJ-NPR-Z0-9]{17}$"),  # VIN: 17 chars, no I/O/Q
    "TAX_ID": re.compile(r"^\d{2}-?\d{7}$"),  # EIN shape: 2 digits, 7 digits
    "NPI": re.compile(r"^\d{10}$"),  # shape only -- doesn't validate the real NPI check digit
    "MEDICARE_ID": re.compile(r"^[A-Z0-9]{4}-?[A-Z0-9]{3}-?[A-Z0-9]{4}$"),  # MBI grouping shape
}

# Every backend module (core/db_mysql.py, db_oracle.py, db_mongo.py) normalizes its own
# native type names ("varchar"/"VARCHAR2"/python str, "int"/"NUMBER"/python int, ...) into
# this one common vocabulary before returning column metadata -- so detection logic here
# never needs to know which backend a column came from.
DATE_TYPES = {"date", "datetime"}
NUMERIC_TYPES = {"int", "decimal"}
# True binary types -- no safe way to pattern-match or fake-generate replacement bytes.
# Skipped entirely (not even sampled) rather than silently mis-detected or mis-masked.
BINARY_TYPES = {"binary"}

# Categories with no realistic synthetic replacement -- redact/hash only, no "fake" option.
NO_FAKE_CATEGORIES = {"BIOMETRIC"}


def _name_signal(column_name):
    lname = column_name.lower()
    # longest keyword match wins (more specific keyword > generic one)
    best = None
    for kw, category in NAME_KEYWORDS.items():
        if kw in lname:
            if best is None or len(kw) > len(best[0]):
                best = (kw, category)
    return best[1] if best else None


def _value_signal(category, samples):
    pattern = VALUE_PATTERNS.get(category)
    if not pattern or not samples:
        return 0.0
    str_samples = [str(v) for v in samples if v is not None]
    if not str_samples:
        return 0.0
    matches = sum(1 for v in str_samples if pattern.match(v.strip()))
    return matches / len(str_samples)


def scan_column(cfg, table, col, conn=None):
    """`col["data_type"]` is the backend's native type string (kept as-is for display --
    "varchar", "VARCHAR2", "string", whatever the source actually calls it). Every backend
    also sets `col["type_class"]`, normalized to a common vocabulary (int/decimal/date/
    datetime/string/binary/other) -- that's what all classification logic below reads, so
    detection never needs to know which backend a column came from."""
    column_name = col["name"]
    data_type = col["data_type"]
    type_class = col.get("type_class", "other")

    if type_class in BINARY_TYPES:
        return {
            "table": table,
            "column": column_name,
            "data_type": data_type,
            "category": None,
            "confidence": 0.0,
            "sample_preview": [],
            "is_numeric": False,
        }

    name_category = _name_signal(column_name)

    # date-like categories need a real date/datetime column behind the name match
    if name_category in ("DOB", "CLINICAL_DATE") and type_class not in DATE_TYPES:
        name_category = None

    samples = db.sample_values(cfg, table, column_name, limit=cfg["scan"]["sample_size"], conn=conn)

    if name_category:
        match_ratio = _value_signal(name_category, samples)
        if name_category in ("DOB", "CLINICAL_DATE"):
            confidence = 0.85  # trust name+type combo, no regex to confirm dates
        elif match_ratio > 0:
            confidence = min(0.98, 0.6 + match_ratio * 0.4)
        else:
            confidence = 0.6  # name says PHI, no regex for this category or no match
        category = name_category
    else:
        # no name signal -- try to detect purely from value patterns
        best_category, best_ratio = None, 0.0
        for cat, pattern in VALUE_PATTERNS.items():
            ratio = _value_signal(cat, samples)
            if ratio > best_ratio:
                best_category, best_ratio = cat, ratio
        if best_ratio >= 0.7:
            category, confidence = best_category, min(0.9, 0.5 + best_ratio * 0.4)
        else:
            category, confidence = None, 0.0

    sample_preview = [str(s) for s in samples[:3]]

    return {
        "table": table,
        "column": column_name,
        "data_type": data_type,
        "category": category,
        "confidence": round(confidence, 2),
        "sample_preview": sample_preview,
        "is_numeric": type_class in NUMERIC_TYPES,
    }


def scan_database(cfg, progress_cb=None):
    """Scan every table/column, return findings with category != None sorted by confidence desc.

    Uses a single MySQL connection for the whole scan instead of one per query --
    on a wide schema (hundreds of tables) that's the difference between one connect
    and thousands of them. See core/db.py's _borrow() for how that's threaded through."""
    findings = []
    conn = db.get_connection(cfg)
    try:
        tables = db.list_tables(cfg, conn=conn)
        for t in tables:
            pk_col = db.get_primary_key(cfg, t, conn=conn)
            cols = db.list_columns(cfg, t, conn=conn)
            for c in cols:
                try:
                    result = scan_column(cfg, t, c, conn=conn)
                except Exception as e:
                    result = {
                        "table": t,
                        "column": c["name"],
                        "data_type": c["data_type"],
                        "category": None,
                        "confidence": 0.0,
                        "sample_preview": [],
                        "is_numeric": False,
                        "error": str(e),
                    }
                result["maskable"] = pk_col is not None
                result["pk_column"] = pk_col
                if not pk_col:
                    result["unmaskable_reason"] = "Table has no single-column primary key -- cannot safely target individual rows."
                if progress_cb:
                    progress_cb(result)
                if result["category"]:
                    findings.append(result)
    finally:
        conn.close()

    threshold = cfg["scan"]["confidence_threshold"]
    findings = [f for f in findings if f["confidence"] >= threshold]
    findings.sort(key=lambda f: f["confidence"], reverse=True)
    return findings
