"""
config_loader.py — Load and validate config.json + .env
"""
import os
import json
import logging
from pathlib import Path
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Load .env from project root
PROJECT_ROOT = Path(__file__).parent
load_dotenv(PROJECT_ROOT / ".env")


def load_config() -> dict:
    """Load config.json with validation."""
    config_path = PROJECT_ROOT / "config.json"
    if not config_path.exists():
        logger.error(f"config.json not found at {config_path}")
        logger.info("Copy config.example.json to config.json first")
        return {}

    with open(config_path) as f:
        cfg = json.load(f)

    # Strip comment placeholders (keys starting with "===")
    clean = {k: v for k, v in cfg.items() if not k.startswith("===")}
    return clean


def load_env() -> dict:
    """Load .env variables."""
    return {
        "llm_base_url": os.getenv("LLM_BASE_URL", ""),
        "llm_api_key": os.getenv("LLM_API_KEY", ""),
        "llm_model": os.getenv("LLM_MODEL", "default-model"),
        "clip_bot_token": os.getenv("CLIP_BOT_TOKEN", ""),
        "admin_chat_ids": [
            int(x.strip())
            for x in os.getenv("ADMIN_CHAT_IDS", "").split(",")
            if x.strip().lstrip("-").isdigit()
        ],
        "youtube_credentials_path": os.getenv("YOUTUBE_CREDENTIALS_PATH", ""),
        "facebook_page_access_token": os.getenv("FACEBOOK_PAGE_ACCESS_TOKEN", ""),
        "whisper_model": os.getenv("WHISPER_MODEL", "small"),
        "whisper_compute_type": os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
        "whisper_language": os.getenv("WHISPER_LANGUAGE", "") or None,
        "processing_start_hour": int(os.getenv("PROCESSING_START_HOUR", "0")),
        "processing_end_hour": int(os.getenv("PROCESSING_END_HOUR", "6")),
        "max_clips_per_day": int(os.getenv("MAX_CLIPS_PER_DAY", "1")),
        "temp_dir_max_size_mb": int(os.getenv("TEMP_DIR_MAX_SIZE_MB", "5120")),
    }


def get(cfg_key: str, env_key: str = None, default=None):
    """Get config value with .env fallback."""
    cfg = load_config()
    if cfg_key in cfg and cfg[cfg_key] is not None:
        return cfg[cfg_key]
    if env_key:
        env = load_env()
        if env_key in env and env[env_key] != "" and env[env_key] is not None:
            return env[env_key]
    return default


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    cfg = load_config()
    env = load_env()
    print("=== Config ===")
    for k, v in cfg.items():
        if isinstance(v, dict):
            print(f"{k}: <dict with {len(v)} keys>")
        else:
            print(f"{k}: {v}")
    print("\n=== Env (sanitized) ===")
    for k, v in env.items():
        if "key" in k.lower() or "token" in k.lower():
            print(f"{k}: {'***' if v else 'NOT SET'}")
        else:
            print(f"{k}: {v}")
