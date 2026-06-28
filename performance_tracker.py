"""
performance_tracker.py — Track upload performance and provide learning insights.

Appends metrics to a JSONL file after each upload.
Supports LLM-based analysis (Function 5) to optimize future uploads.
"""
import json
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).parent
METRICS_FILE = PROJECT_ROOT / "metrics.jsonl"


def record_upload(upload_result: dict, clip_info: dict = None):
    """Append a performance record after each upload attempt."""
    wib = timezone(timedelta(hours=7))
    record = {
        "timestamp": datetime.now(wib).isoformat(),
        "video_id": upload_result.get("video_id", ""),
        "url": upload_result.get("url", ""),
        "status": upload_result.get("status", "unknown"),
        "title": upload_result.get("title", "")[:100],
        "clip_number": upload_result.get("clip", 0),
        "platform": upload_result.get("platform", "youtube"),
    }
    if clip_info:
        record["target_audience"] = clip_info.get("target_audience", "")
        record["recommended_focus"] = clip_info.get("recommended_focus", "")
        record["hook_strength"] = clip_info.get("hook_strength", 0)
        record["duration_seconds"] = clip_info.get("duration_seconds", 0)

    METRICS_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(METRICS_FILE, "a") as f:
            f.write(json.dumps(record) + "\n")
        logger.debug(f"[perf] Recorded upload: {upload_result.get('video_id', 'N/A')}")
    except Exception as e:
        logger.warning(f"[perf] Failed to record upload: {e}")


def get_recent_uploads(limit: int = 50) -> list:
    """Read recent upload records from metrics file."""
    if not METRICS_FILE.exists():
        return []
    records = []
    try:
        with open(METRICS_FILE) as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        records.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except Exception as e:
        logger.warning(f"[perf] Failed to read metrics: {e}")
        return []
    return records[-limit:]


def get_statistics() -> dict:
    """Aggregate basic statistics from all recorded uploads."""
    records = get_recent_uploads(limit=500)
    if not records:
        return {"total_uploads": 0, "success_rate": 0, "recent_count": 0}

    successful = [r for r in records if r.get("status") == "uploaded"]
    failed = [r for r in records if r.get("status") in ("failed", "upload_failed")]
    recent = records[-20:]

    return {
        "total_uploads": len(records),
        "successful": len(successful),
        "failed": len(failed),
        "success_rate": round(len(successful) / len(records) * 100, 1) if records else 0,
        "recent_count": len(recent),
        "last_upload_time": records[-1].get("timestamp", "") if records else "",
    }


def get_performance_for_llm(limit: int = 20) -> list:
    """Get performance data formatted for LLM analysis."""
    records = get_recent_uploads(limit=limit)
    # Strip verbose fields, keep what matters for learning
    simplified = []
    for r in records:
        simplified.append({
            k: v for k, v in r.items()
            if k in ("timestamp", "status", "title", "target_audience",
                     "recommended_focus", "hook_strength", "duration_seconds",
                     "clip_number", "platform")
        })
    return simplified


def update_config_from_learning(learning_result: dict):
    """Optionally update config.json with LLM recommendations."""
    cfg_path = PROJECT_ROOT / "config.json"
    try:
        with open(cfg_path) as f:
            cfg = json.load(f)
    except Exception:
        logger.warning("[perf] Cannot read config.json for update")
        return

    updated = False
    best_hours = learning_result.get("best_posting_hours")
    if best_hours and isinstance(best_hours, list):
        if "posting_strategy" not in cfg:
            cfg["posting_strategy"] = {}
        old_hours = cfg["posting_strategy"].get("youtube_optimal_hours_wib", [])
        if old_hours != best_hours:
            cfg["posting_strategy"]["youtube_optimal_hours_wib"] = best_hours
            cfg["posting_strategy"][
                "llm_updated_at"
            ] = datetime.now(timezone(timedelta(hours=7))).isoformat()
            cfg["posting_strategy"]["llm_reason"] = learning_result.get("findings", "")
            updated = True
            logger.info(f"[perf] Updated optimal hours to {best_hours} based on LLM learning")

    dur_rec = learning_result.get("clip_duration_recommendation", "")
    if dur_rec and "clip_selection" in cfg:
        cfg["clip_selection"]["learning_recommendation"] = dur_rec
        updated = True

    if updated:
        try:
            with open(cfg_path, "w") as f:
                json.dump(cfg, f, indent=2)
            logger.info("[perf] Config updated from performance learning")
        except Exception as e:
            logger.warning(f"[perf] Failed to save config update: {e}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    stats = get_statistics()
    print("=== Performance Statistics ===")
    for k, v in stats.items():
        print(f"{k}: {v}")

    recent = get_performance_for_llm(limit=5)
    if recent:
        print(f"\n=== Recent Uploads ({len(recent)}) ===")
        for r in recent:
            print(f"  {r.get('timestamp', '?')[:16]} | {r.get('status', '?')} | {r.get('title', '')[:40]}")
    else:
        print("\nNo upload records yet.")
