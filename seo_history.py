import os
import json
import logging
from pathlib import Path
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).parent
SEO_FILE = PROJECT_ROOT / "seo_history.json"


def _load():
    if not SEO_FILE.exists():
        return []
    try:
        with open(SEO_FILE) as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return []


def _save(data: list):
    SEO_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(SEO_FILE, "w") as f:
        json.dump(data, f, indent=2)


def record_seo(title: str, description: str, tags: list, clip_info: dict = None):
    entries = _load()
    wib = timezone(timedelta(hours=7))
    entry = {
        "title": title,
        "description": description[:200],
        "tags": tags,
        "clip_topic": (clip_info or {}).get("topic", ""),
        "key_quote": (clip_info or {}).get("key_quote", ""),
        "timestamp": datetime.now(wib).isoformat(),
    }
    entries.append(entry)
    _save(entries)
    logger.info(f"[seo] Recorded: {title[:50]}")


def get_recent_titles(limit: int = 20) -> list:
    entries = _load()
    return [e.get("title", "") for e in entries[-limit:] if e.get("title")]


def get_recent_descriptions(limit: int = 20) -> list:
    entries = _load()
    return [e.get("description", "") for e in entries[-limit:] if e.get("description")]


def get_recent_tags(limit: int = 10) -> list:
    entries = _load()
    all_tags = []
    for e in entries[-limit:]:
        all_tags.extend(e.get("tags", []))
    return all_tags


def get_recent_topics(limit: int = 20) -> list:
    entries = _load()
    return [e.get("clip_topic", "") for e in entries[-limit:] if e.get("clip_topic")]


def get_seo_summary_for_llm(limit: int = 10) -> str:
    entries = _load()
    recent = entries[-limit:]
    if not recent:
        return "Belum ada riwayat upload sebelumnya."

    lines = ["RIWAYAT TITLE/DESKRIPSI/TAG YANG SUDAH DIGUNAKAN (HARUS DIHINDARI):"]
    for i, e in enumerate(recent, 1):
        title = e.get("title", "")[:60]
        desc = e.get("description", "")[:80]
        tags = " ".join(e.get("tags", []))
        lines.append(f"{i}. Title: \"{title}\" | Desc: \"{desc}\" | Tags: {tags}")
    return "\n".join(lines)
