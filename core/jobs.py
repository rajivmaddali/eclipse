"""
In-memory background job tracking for masking runs. A masking job can take hours on a
huge table, so /api/apply spawns a thread and returns immediately with a job_id instead
of blocking the HTTP request -- the frontend polls GET /api/jobs/<id> for progress.

Single-process, in-memory by design (matches this tool's local single-user trust model,
same as connections.json / LAST_SCAN). Jobs are lost on restart -- fine, they're either
finished or you'd want to re-run them after a restart anyway.
"""
import threading
import time
import uuid

_lock = threading.Lock()
_jobs = {}


def create_job():
    job_id = str(uuid.uuid4())
    with _lock:
        _jobs[job_id] = {
            "id": job_id,
            "status": "running",  # running | done
            "created_at": time.time(),
            "finished_at": None,
            "columns": {},  # "table.column" -> {rows_done, total, status, error, rows_updated}
        }
    return job_id


def init_column(job_id, key, total=None):
    with _lock:
        _jobs[job_id]["columns"][key] = {
            "rows_done": 0,
            "total": total,
            "status": "running",  # running | done | error
            "error": None,
            "rows_updated": None,
        }


def update_column_progress(job_id, key, rows_done):
    with _lock:
        job = _jobs.get(job_id)
        if job and key in job["columns"]:
            job["columns"][key]["rows_done"] = rows_done


def finish_column(job_id, key, rows_updated=None, error=None):
    with _lock:
        col = _jobs[job_id]["columns"][key]
        col["status"] = "error" if error else "done"
        col["error"] = error
        col["rows_updated"] = rows_updated
        if rows_updated is not None:
            col["rows_done"] = rows_updated


def finish_job(job_id):
    with _lock:
        _jobs[job_id]["status"] = "done"
        _jobs[job_id]["finished_at"] = time.time()


def get_job(job_id):
    """Deep-enough copy so a caller iterating/serializing this can't race a concurrent
    mutation from the background thread -- everything is read under the same lock that
    guards writes."""
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return None
        copy = dict(job)
        copy["columns"] = {k: dict(v) for k, v in job["columns"].items()}
        return copy
