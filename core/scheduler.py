"""
In-process scheduler for unattended masking runs. Uses APScheduler's BackgroundScheduler,
which runs inside the Flask process on its own thread -- schedules only fire while
`python3 app.py` is up; there's no separate service. schedules.json persists the
schedule definitions (same local-JSON-file model as connections.json) so they survive
a restart; start() re-registers every enabled schedule with APScheduler at boot.

A scheduled run: scan the connection fresh, then mask every maskable finding using its
first (default) masking strategy -- there's no user in the loop to pick strategies per
column for an unattended run, so this always uses whatever core.masker.STRATEGIES lists
first for that finding's category. If you need a specific strategy on a schedule,
mask that column manually once first so you know it's set up the way you want, then
let the schedule keep it topped up incrementally.
"""
import os
import threading
import uuid
from datetime import datetime, timezone

from apscheduler.jobstores.base import JobLookupError
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from config import load_config
from . import audit, connections, masker, scanner

STORE_PATH = os.path.join(os.path.dirname(__file__), "..", "schedules.json")
_settings = load_config(os.path.join(os.path.dirname(__file__), "..", "config.yaml"))
_scheduler = BackgroundScheduler()


def _load():
    if not os.path.exists(STORE_PATH):
        return {"schedules": []}
    import json
    with open(STORE_PATH) as f:
        return json.load(f)


def _save(data):
    import json
    with open(STORE_PATH, "w") as f:
        json.dump(data, f, indent=2)


def list_schedules():
    return _load()["schedules"]


def get_schedule(schedule_id):
    for s in list_schedules():
        if s["id"] == schedule_id:
            return s
    return None


def _trigger_for(sched):
    freq = sched["frequency"]
    minute = sched.get("minute", 0)
    if freq == "hourly":
        return CronTrigger(minute=minute)
    if freq == "weekly":
        return CronTrigger(day_of_week=sched.get("day_of_week", "mon"), hour=sched.get("hour", 2), minute=minute)
    return CronTrigger(hour=sched.get("hour", 2), minute=minute)  # daily


def _register(sched):
    try:
        _scheduler.remove_job(sched["id"])
    except JobLookupError:
        pass
    if sched.get("enabled"):
        _scheduler.add_job(
            _execute, trigger=_trigger_for(sched), id=sched["id"], args=[sched["id"]],
            replace_existing=True, misfire_grace_time=3600,
        )


def start():
    for sched in list_schedules():
        _register(sched)
    if not _scheduler.running:
        _scheduler.start()


def add_schedule(connection_id, name, frequency, hour=2, minute=0, day_of_week="mon", incremental=False, enabled=True):
    sched = {
        "id": str(uuid.uuid4()),
        "connection_id": connection_id,
        "name": name,
        "frequency": frequency,  # "hourly" | "daily" | "weekly"
        "hour": hour,
        "minute": minute,
        "day_of_week": day_of_week,
        "incremental": incremental,
        "enabled": enabled,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "last_run_at": None,
        "last_run_status": None,
        "last_run_summary": None,
    }
    data = _load()
    data["schedules"].append(sched)
    _save(data)
    _register(sched)
    return sched


def update_schedule(schedule_id, **fields):
    data = _load()
    sched = next((s for s in data["schedules"] if s["id"] == schedule_id), None)
    if not sched:
        raise ValueError("Schedule not found.")
    for key, value in fields.items():
        if value is not None:
            sched[key] = value
    _save(data)
    _register(sched)
    return sched


def delete_schedule(schedule_id):
    data = _load()
    data["schedules"] = [s for s in data["schedules"] if s["id"] != schedule_id]
    _save(data)
    try:
        _scheduler.remove_job(schedule_id)
    except JobLookupError:
        pass


def run_now(schedule_id):
    """Fire a schedule immediately, off the request thread, same as a real firing."""
    threading.Thread(target=_execute, args=(schedule_id,), daemon=True).start()


def _record_result(schedule_id, status, summary):
    data = _load()
    sched = next((s for s in data["schedules"] if s["id"] == schedule_id), None)
    if not sched:
        return
    sched["last_run_at"] = datetime.now(timezone.utc).isoformat()
    sched["last_run_status"] = status
    sched["last_run_summary"] = summary
    _save(data)


def _execute(schedule_id):
    sched = get_schedule(schedule_id)
    if not sched:
        return

    conn = connections.get_connection(sched["connection_id"])
    if not conn:
        _record_result(schedule_id, "error", "Connection not found.")
        return

    try:
        cfg = {
            "mysql": connections.resolve_credentials(conn["id"]),
            "scan": _settings["scan"],
            "mask": _settings["mask"],
        }
    except Exception as e:
        msg = f"Could not resolve credentials: {e}"
        _record_result(schedule_id, "error", msg)
        audit.log("schedule_run_failed", username="scheduler", connection=conn["name"], schedule=sched["name"], error=msg)
        return

    try:
        findings = scanner.scan_database(cfg)
    except Exception as e:
        msg = f"Scan failed: {e}"
        _record_result(schedule_id, "error", msg)
        audit.log("schedule_scan_failed", username="scheduler", connection=conn["name"], schedule=sched["name"], error=msg)
        return

    audit.log(
        "schedule_scan", username="scheduler", connection=conn["name"],
        schedule=sched["name"], findings=len(findings),
    )

    masked_cols, total_rows, errors = 0, 0, []
    for f in findings:
        if not f.get("maskable", True):
            continue
        strategy = masker.STRATEGIES.get(f["category"], ["fake", "redact"])[0]
        key = f"{f['table']}.{f['column']}"
        try:
            result = masker.apply_masking_tracked(
                cfg, conn["id"], f["table"], f["column"], f["category"], strategy,
                is_numeric=f.get("is_numeric", False), incremental=sched.get("incremental", False),
            )
            masked_cols += 1
            total_rows += result["rows_updated"]
            audit.log(
                "schedule_apply_column_done", username="scheduler", connection=conn["name"],
                schedule=sched["name"], column=key, rows_updated=result["rows_updated"],
                incremental=sched.get("incremental", False),
            )
        except Exception as e:
            errors.append(f"{key}: {e}")
            audit.log(
                "schedule_apply_column_failed", username="scheduler", connection=conn["name"],
                schedule=sched["name"], column=key, error=str(e),
            )

    status = "error" if errors else "ok"
    summary = f"{masked_cols} column(s), {total_rows} row(s) masked"
    if errors:
        summary += f"; {len(errors)} error(s)"
    _record_result(schedule_id, status, summary)
