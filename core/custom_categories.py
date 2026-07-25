"""
User-defined PHI/PII categories, for labels the built-in keyword/regex set in
core/scanner.py doesn't know about (org-specific fields like a union member ID variant,
a proprietary account type, etc).

Deliberately manual-classification-only: a custom category never participates in
automatic scanning (no keywords or regex get registered for it, so the scanner can't
guess it exists) and only ever supports the "redact"/"hash" masking strategies, never
"fake" -- there's no way to generate a realistic-looking synthetic value for an arbitrary
user-supplied label without knowing its shape, so this doesn't pretend to.
"""
import json
import os
import re

STORE_PATH = os.path.join(os.path.dirname(__file__), "..", "custom_categories.json")

_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,39}$")


def _load():
    if not os.path.exists(STORE_PATH):
        return {"categories": []}
    with open(STORE_PATH) as f:
        return json.load(f)


def _save(data):
    with open(STORE_PATH, "w") as f:
        json.dump(data, f, indent=2)


def list_names():
    return [c["name"] for c in _load()["categories"]]


def add(name, created_by=None):
    normalized = name.strip().upper().replace(" ", "_").replace("-", "_")
    if not _NAME_RE.match(normalized):
        raise ValueError(
            "Category name must be 2-40 characters, start with a letter, and contain only "
            "letters, digits, and underscores."
        )
    data = _load()
    if normalized in [c["name"] for c in data["categories"]]:
        raise ValueError(f"Custom category '{normalized}' already exists.")
    data["categories"].append({"name": normalized, "created_by": created_by})
    _save(data)
    return normalized


def remove(name):
    data = _load()
    data["categories"] = [c for c in data["categories"] if c["name"] != name]
    _save(data)
