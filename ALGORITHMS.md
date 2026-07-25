# Algorithm design & requirements document

Scope: only the data-processing algorithms — detection, masking, pagination, incremental
tracking, scheduling. Auth/RBAC algorithms are in `DESIGN_AUTH_AND_LOGGING.md`; the full
product spec is in `PROMPT.md`. Each section states the requirement first, then the
algorithm that satisfies it, then *why that algorithm* over the obvious alternative —
the design reasoning is the point of this doc, not just a restatement of the code.

---

## 1. PHI/PII detection

**Requirement**: given an arbitrary column in an unknown schema, decide whether it likely
holds PHI/PII, which of ~19 categories, and how confident that call is — without any
training data or network call (must work air-gapped).

**Algorithm — two-signal heuristic scoring**

1. **Name signal**: lowercase the column name, test it as a substring against a
   keyword→category table (~78 keywords: `ssn`, `first_name`, `dob`, `mrn`, `diagnosis`,
   `email`, `account_number`, `driver_license`, `vin`, `mac_address`, `credit_card`, …).
   If multiple keywords match, the *longest* one wins (`patient_id` beats a hypothetical
   shorter generic match) — more specific beats more generic.
2. **Value signal**: sample up to `sample_size` (default 50) non-null values, test each
   against a category-specific compiled regex (SSN shape, email shape, E.164-ish phone,
   ICD-10-ish diagnosis code, MRN as alphanumeric-with-at-least-one-digit, IPv4, MAC,
   `https?://`, Luhn-shaped card number, 17-char VIN excluding I/O/Q). Compute
   `match_ratio = matches / samples`.
3. **Confidence composition**:
   - A name match for a date-like category (`DOB`/`CLINICAL_DATE`) is discarded if the
     column's SQL type isn't `DATE`/`DATETIME`/`TIMESTAMP` — the type contradicts the name.
   - Name match present → confidence is `0.85` fixed for date categories (no regex exists
     to confirm a date), else `min(0.98, 0.6 + match_ratio × 0.4)` if the regex confirms
     any samples, else a flat `0.6` (name-only, category has no confirming regex).
   - No name match → try every category's regex against the samples, take the
     best-scoring category; if its ratio ≥ `0.7`, confidence = `min(0.9, 0.5 + ratio × 0.4)`;
     otherwise no finding at all.
4. Binary types (`blob`, `varbinary`, …) are skipped before sampling — no safe way to
   pattern-match or fake-generate replacement bytes.
5. Findings under `confidence_threshold` (default `0.5`) are dropped from results; the
   rest are sorted descending by confidence.

**Why this design, not an ML classifier or pure regex**
- Regex alone is blind to categories with no reliable value shape at all — `NAME`,
  `ADDRESS`, `DIAGNOSIS` (free text) need the name signal to be found at all.
- Name alone over-trusts ambiguous column names and can't catch a well-formed but
  oddly-named column (a credit card number sitting in a column literally called `value`).
  Regex confirmation is what lets that be caught anyway.
- An ML/NER classifier was considered and rejected for this tool specifically: no labeled
  training data in an air-gapped deployment, a heavy new dependency, and — the deciding
  factor — a compliance tool needs an auditor to be able to read *exactly* why a column was
  flagged. A keyword table and a regex are fully inspectable; a trained model's decision
  boundary is not.

**Complexity**: `O(tables × columns × sample_size)` per scan, using one shared DB connection
for the entire scan rather than one per query — on a schema with hundreds of tables, that's
the difference between one connection setup and thousands. Heavy TEXT/BLOB columns are
sampled via `LEFT(column, 500)` at the SQL level so a megabytes-per-row column never
transits fully into Python memory just to check its first few characters.

---

## 2. Deterministic synthetic masking

**Requirement**: replace a real value with one that (a) looks/behaves like real data of that
category, (b) always maps the same way for the same input — so a value repeated across
tables stays joinable after masking — and (c) cannot be reversed back to the original.

**Algorithm — hash-seeded generation**

```
seed = int.from_bytes(sha256(f"{category}:{value}")[:8 bytes], "big")
seed both fake.seed_instance(seed) and random.Random(seed)
dispatch on category → fake.name() / fake.ssn() / fake.email() / … (Faker's own providers)
                     → or a bespoke generator where Faker has none (VIN charset sampler,
                       fixed ICD-10 list indexed by seed % len(list), MAC-or-alnum device id)
if target column is numeric: strip non-digits from the generated value, cast to int
```

**Why hashing category+value, not value alone**: the same literal digits should not
collide into the same fake output just because they happen to match across two unrelated
categories — an account number and an SSN that happen to share digits must not mask
identically by accident.

**Why this is irreversible despite being deterministic** — the part that's easy to get
backwards: "same input → same output" sounds like a two-way mapping, but SHA-256 has no
known preimage attack, and even *given* the masked output, there's no path back to the
seed — the output is drawn from Faker's internal data tables (names lists, address
templates, …), not a reversible encoding of the seed itself. This is categorically
different from format-preserving *encryption*, which is reversible by design if you hold
the key. Determinism (same in → same out) and irreversibility (out ⇏ in) aren't in
tension here; they're independent properties, both satisfied.

**Alternate strategies, same requirement, different tradeoff**:
- `redact` — a constant (`0` / `"REDACTED"`). Trivially satisfies irreversibility, gives up
  "looks like real data" entirely.
- `hash` — truncated `sha256(value).hexdigest()`, keyed on the **value alone**, not
  value+category. Deliberate exception to the rule above: because it doesn't need category
  information to produce a valid one-way identifier, it stays consistent even across a
  category misclassification, at the cost of not looking like real data at all.

**Known, accepted limitation**: a few categories (MRN, insurance ID, account number,
license number) preserve the original value's *length* (`_random_alnum(len(str(value)))`)
— a deliberate shape-preservation tradeoff so masked test data still satisfies downstream
length constraints, but it does leak that one bit of metadata about the original.

---

## 3. Keyset pagination (streaming apply)

**Requirement**: update up to hundreds of millions of rows in one column without loading
the table into memory, and without later batches getting progressively more expensive as
the table grows.

**Algorithm**

```
last_pk = None                      # or a checkpoint value, for incremental resume
loop:
    where = "pk > last_pk"  if last_pk is not None  else  ""
    rows  = SELECT pk, col FROM table {where} ORDER BY pk LIMIT batch_size
    if rows is empty: stop
    last_pk = max(pk for pk, _ in rows)
    UPDATE table SET col = mask_fn(col) WHERE pk = ?   -- executemany, one commit per batch
    if len(rows) < batch_size: stop
```

**Why not `LIMIT batch_size OFFSET n`**: OFFSET forces MySQL to scan and discard every row
before the offset, on *every* batch — total work is `O(n²/batch_size)` across a full run.
At a few thousand rows that's invisible; at hundreds of millions it's unusable. Keyset
pagination's `WHERE pk > last_pk` is a direct index seek on the primary key (always
indexed), so each batch costs `O(batch_size)` regardless of how far into the table the run
already is — total work `O(n)`. This is the single most load-bearing performance decision
in the system.

**Precondition**: requires a single-column primary key, both as the pagination cursor and
as the unique target of the per-row `UPDATE ... WHERE pk = ?`. Tables without one are
excluded from masking entirely — an ambiguous target for a per-row write is treated as
unsafe, not worked around.

---

## 4. Row-count estimation

**Requirement**: show a rows-total denominator for the progress bar without paying for a
full `COUNT(*)` scan on a huge table just to populate a label.

**Algorithm**: if `information_schema.TABLES.TABLE_ROWS` (a maintained estimate, metadata
only, no scan) exceeds a threshold (100,000), use it as-is and mark it approximate in the
UI (`~1,204,003 (approx.)`); otherwise run an exact `COUNT(*) WHERE col IS NOT NULL` — cheap
at that size, and exactness is worth it below the threshold.

---

## 5. Incremental checkpointing

**Requirement**: on a repeat masking run, touch only rows that are new or changed since
last time, not the whole table again.

**Algorithm — two selectable bases, configured per table, checkpoint tracked per column**

- **Primary-key high-water mark** (default, zero-config): checkpoint = highest PK already
  masked for that column. The next run's keyset pagination (§3) simply *starts* from that
  checkpoint instead of the top of the table — same mechanism, non-null starting point.
  Catches new rows only; a row updated in place after being masked once will not be
  re-masked under this basis.
- **Timestamp column** (opt-in, needs a real `updated_at`-style column): pagination still
  walks the full PK range from the top (required for stable keyset paging), but every batch
  adds `WHERE ts_col > checkpoint`, and the max `ts_col` value seen is tracked to compute the
  new checkpoint at the end. Catches new rows *and* in-place updates, at the cost of
  scanning the full PK range each run instead of seeking directly to new rows.
- The **basis** (which of the two, and which timestamp column) is a per-table setting; the
  **checkpoint value** is tracked per (table, column) — two columns on the same table can
  start incremental tracking at different times and drift apart in how far each has gotten.

**Why two bases instead of picking the theoretically-better one**: PK-based is always
available (every maskable table already has a PK, by the §3 precondition) but structurally
can't see in-place updates. Timestamp-based closes that gap but only where the schema
happens to maintain a trustworthy timestamp column — not guaranteed. Rather than force
every table onto whichever is "more correct" in principle, the zero-config path ships
immediately and the more complete path is available wherever the schema actually supports
it.

---

## 6. Scheduling

**Requirement**: fire an unattended scan-then-mask run on a cadence, and survive a process
restart without losing the schedule.

**Algorithm**: schedule definitions (connection, cadence, incremental on/off) persist to a
JSON store. On process start, every stored schedule is re-registered with APScheduler's
`BackgroundScheduler` *before* the scheduler starts — the JSON file is the actual source of
truth; APScheduler itself holds no persistence here, it's rehydrated fresh from the file
every boot, which is what makes a schedule survive a restart. A firing runs the identical
scan → for-each-maskable-finding → mask sequence a person would trigger manually, unattended,
using each column's first/default strategy (no human in the loop to pick a strategy
per column on an unattended run).

---

## Summary

| # | Requirement | Algorithm | Complexity |
|---|---|---|---|
| 1 | Detect PHI in an unknown schema, no training data | Keyword name-match + regex value-match, composed into a confidence score | O(tables × columns × sample_size) |
| 2 | Synthetic, consistent, irreversible replacement | SHA-256(category+value) seeds Faker/PRNG | O(1) per value |
| 3 | Mask huge tables without OOM or quadratic cost | Keyset pagination (`WHERE pk > last_pk`), not OFFSET | O(n) total, O(batch) per page |
| 4 | Cheap progress-bar denominator | `information_schema` estimate above a size threshold, exact `COUNT(*)` below it | O(1) or O(n), size-gated |
| 5 | Re-run masking without redoing the whole table | Per-table PK or timestamp checkpoint, tracked per column | O(new rows) instead of O(n) |
| 6 | Unattended, restart-safe scheduling | JSON-persisted schedule defs, re-registered with APScheduler on boot | O(schedules) at startup |
