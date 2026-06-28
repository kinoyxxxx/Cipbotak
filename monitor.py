"""
monitor.py — Resource monitoring for clip-bot
Ensures we don't disrupt other bots (Meridian, Hermes, etc.)
"""
import os
import psutil
import logging

logger = logging.getLogger(__name__)


def get_memory_info():
    """Get current memory stats in MB."""
    mem = psutil.virtual_memory()
    return {
        "total_mb": mem.total / 1024 / 1024,
        "used_mb": mem.used / 1024 / 1024,
        "available_mb": mem.available / 1024 / 1024,
        "percent_used": mem.percent,
    }


def check_memory_available(min_mb: int = 800) -> tuple[bool, dict]:
    """
    Check if we have enough memory to proceed safely.
    Returns (can_proceed, info_dict).
    """
    info = get_memory_info()
    can_proceed = info["available_mb"] >= min_mb
    status = "OK" if can_proceed else "LOW"
    logger.info(
        f"[memory] {status}: {info['available_mb']:.0f}MB available "
        f"(need {min_mb}MB, {info['percent_used']:.1f}% used)"
    )
    return can_proceed, info


def get_temp_dir_size_mb(temp_dir: str = None) -> float:
    """Get size of temp directory in MB."""
    if temp_dir is None:
        temp_dir = os.path.join(os.path.dirname(__file__), "temp")
    if not os.path.exists(temp_dir):
        return 0.0
    total = 0
    for dirpath, dirnames, filenames in os.walk(temp_dir):
        for f in filenames:
            fp = os.path.join(dirpath, f)
            if os.path.exists(fp):
                total += os.path.getsize(fp)
    return total / 1024 / 1024


def check_temp_dir_size(max_mb: int = 5120, temp_dir: str = None) -> tuple[bool, float]:
    """Check if temp dir exceeds max size. Returns (ok, current_mb)."""
    current_mb = get_temp_dir_size_mb(temp_dir)
    ok = current_mb < max_mb
    status = "OK" if ok else "EXCEEDED"
    logger.info(f"[temp] {status}: {current_mb:.0f}MB (max {max_mb}MB)")
    return ok, current_mb


def cleanup_temp_dir(temp_dir: str = None, max_age_minutes: int = 60):
    """Delete files older than max_age_minutes."""
    if temp_dir is None:
        temp_dir = os.path.join(os.path.dirname(__file__), "temp")
    if not os.path.exists(temp_dir):
        return 0
    import time
    now = time.time()
    cutoff = now - (max_age_minutes * 60)
    deleted = 0
    for dirpath, dirnames, filenames in os.walk(temp_dir):
        for f in filenames:
            fp = os.path.join(dirpath, f)
            try:
                if os.path.getmtime(fp) < cutoff:
                    os.remove(fp)
                    deleted += 1
            except OSError as e:
                logger.warning(f"[cleanup] Failed to delete {fp}: {e}")
    if deleted > 0:
        logger.info(f"[cleanup] Deleted {deleted} old files from temp dir")
    return deleted


def emergency_pause_check() -> bool:
    """Returns True if we should emergency-pause processing."""
    mem = get_memory_info()
    # If less than 500MB available, emergency pause
    if mem["available_mb"] < 500:
        logger.error(f"[emergency] Memory critically low: {mem['available_mb']:.0f}MB")
        return True
    return False


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    can_proceed, mem = check_memory_available(min_mb=800)
    print(f"Memory: {mem}")
    print(f"Can proceed: {can_proceed}")
    cleanup_temp_dir(max_age_minutes=60)
