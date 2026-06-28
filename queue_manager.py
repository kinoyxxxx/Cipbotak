"""
queue_manager.py — Persistent queue for processing jobs
"""
import json
import logging
import time
from pathlib import Path
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).parent
QUEUE_FILE = PROJECT_ROOT / "queue_data" / "queue.json"


def _ensure_dir():
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)


def _load() -> list:
    _ensure_dir()
    if not QUEUE_FILE.exists():
        return []
    try:
        with open(QUEUE_FILE) as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return []


def _save(queue: list):
    _ensure_dir()
    with open(QUEUE_FILE, "w") as f:
        json.dump(queue, f, indent=2)


def add_job(url: str, chat_id: int, video_meta: dict = None) -> dict:
    """Add a new job to the queue."""
    queue = _load()
    job = {
        "id": f"job_{int(time.time())}_{len(queue)+1}",
        "url": url,
        "chat_id": chat_id,
        "video_meta": video_meta or {},
        "status": "queued",
        "created_at": datetime.now(timezone(timedelta(hours=7))).isoformat(),
        "started_at": None,
        "completed_at": None,
        "result": None,
    }
    queue.append(job)
    _save(queue)
    logger.info(f"[queue] Added job {job['id']}: {url[:50]}")
    return job


def get_pending_jobs() -> list:
    """Get all jobs with status 'queued'."""
    return [j for j in _load() if j.get("status") == "queued"]


def get_job_by_id(job_id: str) -> dict:
    """Get a specific job by ID."""
    for j in _load():
        if j.get("id") == job_id:
            return j
    return None


def update_job(job_id: str, updates: dict):
    """Update job fields."""
    queue = _load()
    for j in queue:
        if j.get("id") == job_id:
            j.update(updates)
            break
    _save(queue)


def mark_processing(job_id: str):
    """Mark job as currently processing."""
    update_job(
        job_id,
        {
            "status": "processing",
            "started_at": datetime.now(timezone(timedelta(hours=7))).isoformat(),
        },
    )


def mark_completed(job_id: str, result: dict):
    """Mark job as completed with result."""
    update_job(
        job_id,
        {
            "status": "completed",
            "completed_at": datetime.now(timezone(timedelta(hours=7))).isoformat(),
            "result": result,
        },
    )


def mark_failed(job_id: str, error: str):
    """Mark job as failed."""
    update_job(
        job_id,
        {
            "status": "failed",
            "completed_at": datetime.now(timezone(timedelta(hours=7))).isoformat(),
            "result": {"error": error},
        },
    )


def get_recent_jobs(limit: int = 10) -> list:
    """Get most recent jobs (any status)."""
    queue = _load()
    return sorted(queue, key=lambda j: j.get("created_at", ""), reverse=True)[:limit]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    import sys
    if len(sys.argv) < 2:
        print("Usage: python3 queue_manager.py [list|add <url>]")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "list":
        for j in get_recent_jobs():
            print(f"{j['id']}: {j['status']} | {j['url'][:50]}")
    elif cmd == "add" and len(sys.argv) > 2:
        job = add_job(sys.argv[2], chat_id=0)
        print(f"Added: {job['id']}")
