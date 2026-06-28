"""
downloader.py — yt-dlp wrapper for video download
"""
import os
import re
import shutil
import logging
import yt_dlp
from pathlib import Path
from config_loader import load_config

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).parent
TEMP_DIR = PROJECT_ROOT / "temp"


def find_js_runtime() -> str:
    """Find available JS runtime for yt-dlp (deno, node, or bun).

    Returns the RUNTIME NAME (e.g. 'node', 'deno', 'bun') not the full path,
    since yt-dlp's js_runtimes dict uses runtime names as keys.
    """
    # Priority order: deno (recommended for EJS), node, bun
    for runtime in ["deno", "node", "bun"]:
        if shutil.which(runtime):
            return runtime
    # Check nvm node path as fallback (returns 'node' since yt-dlp uses PATH)
    nvm_node = Path.home() / ".nvm/versions/node"
    if nvm_node.exists():
        for ver_dir in nvm_node.iterdir():
            node_bin = ver_dir / "bin/node"
            if node_bin.exists():
                return "node"
    return ""


def is_valid_youtube_url(url: str) -> bool:
    """Validate YouTube URL format (supports extra query params, trailing slash, etc)."""
    patterns = [
        r"^https?://(www\.)?youtube\.com/watch\?v=[\w-]+",
        r"^https?://(www\.)?youtu\.be/[\w-]+",
        r"^https?://(www\.)?youtube\.com/shorts/[\w-]+",
        r"^https?://(www\.)?youtube\.com/embed/[\w-]+",
        r"^https?://(www\.)?youtube\.com/v/[\w-]+",
        r"^https?://m\.youtube\.com/watch\?v=[\w-]+",
    ]
    # Strip trailing slash and query params before match
    base = url.split("?")[0].rstrip("/")
    # But we need the full URL for youtu.be with query params
    for p in patterns:
        if re.match(p, url):
            return True
        # Also try with base URL (for patterns that end with video ID)
        if base != url and re.match(p, base):
            return True
    return False


def _build_base_ydl_opts() -> dict:
    """Build base yt-dlp options (cookies + JS runtime) shared by get_video_info and download_video."""
    cfg = load_config().get("download", {})
    opts = {"quiet": True, "no_warnings": True}

    cookies_rel = cfg.get("youtube_cookies_path")
    if cookies_rel:
        cookies_path = PROJECT_ROOT / cookies_rel
        if cookies_path.exists() and _validate_cookies_has_auth(cookies_path):
            opts["cookiefile"] = str(cookies_path)

    js_runtime = find_js_runtime()
    if js_runtime:
        opts["js_runtimes"] = {js_runtime: {}}

    return opts


def get_video_info(url: str) -> dict:
    """Get video metadata without downloading."""
    ydl_opts = _build_base_ydl_opts()
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            return {
                "title": info.get("title", "Unknown"),
                "channel": info.get("uploader", "Unknown"),
                "duration_seconds": info.get("duration", 0),
                "views": info.get("view_count", 0),
                "upload_date": info.get("upload_date", ""),
                "url": url,
                "video_id": info.get("id", ""),
            }
    except Exception as e:
        logger.error(f"[download] Failed to get info: {e}")
        return {"url": url, "title": "Unknown", "error": str(e)}


def _validate_cookies_has_auth(cookies_path: Path) -> bool:
    """Check if cookies file has essential auth cookies (not just auto-generated ones)."""
    try:
        content = cookies_path.read_text()
        required = {"SID", "HSID", "SSID", "APISID", "__Secure-1PSID", "__Secure-3PSID"}
        found = {c for c in required if c in content}
        return len(found) >= 3
    except Exception:
        return False


def _is_download_blocked_by_youtube(error_msg: str) -> bool:
    """Detect if YouTube is blocking download due to missing auth."""
    if not error_msg:
        return False
    blocked_patterns = [
        "sign in to confirm",
        "confirm your age",
        "not a bot",
        "requested format not available",
        "this video is unavailable",
        "private video",
        "age-restricted",
    ]
    return any(p in error_msg.lower() for p in blocked_patterns)


def download_video(url: str, output_dir: str = None) -> str:
    """
    Download video from URL. Returns path to downloaded file.

    Raises:
        ValueError: Invalid URL
        RuntimeError: Download blocked/cookie-related (with helpful message)
        Exception: Other download failures
    """
    if not is_valid_youtube_url(url):
        raise ValueError(f"Invalid YouTube URL: {url}")

    if output_dir is None:
        output_dir = str(TEMP_DIR)

    os.makedirs(output_dir, exist_ok=True)

    cfg = load_config().get("download", {})
    quality = cfg.get("preferred_quality", "bestvideo[height<=1080]+bestaudio/best[height<=1080]")
    user_agent = cfg.get("user_agent")
    max_video_minutes = cfg.get("max_video_duration_minutes", 60)

    max_seconds = max_video_minutes * 60
    player_clients = cfg.get("player_client_priority", ["web_safari", "ios", "tv_embedded", "android", "web"])
    ydl_opts = {
        "format": quality,
        "outtmpl": os.path.join(output_dir, "%(id)s.%(ext)s"),
        "match_filter": lambda info: (
            None if info.get("duration", 0) < max_seconds
            else f"Video too long (>{max_video_minutes} min)"
        ),
        "retries": cfg.get("retry_attempts", 3),
        "sleep_interval": cfg.get("retry_delay_seconds", 5),
        "extractor_args": {
            "youtube": {
                "skip": ["translated_subs"],
                "player_client": player_clients,
            }
        },
        "format_sort": ["res:1080", "fps:30", "vcodec:h264", "acodec:aac", "ext:mp4:m4a", "br"],
        "merge_output_format": "mp4",
        "postprocessors": [{
            "key": "FFmpegVideoConvertor",
            "preferedformat": "mp4",
        }],
    }
    if cfg.get("force_ipv4", False):
        ydl_opts["source_address"] = "0.0.0.0"

    # Use shared cookies + JS runtime from base options
    base_opts = _build_base_ydl_opts()
    if "cookiefile" in base_opts:
        ydl_opts["cookiefile"] = base_opts["cookiefile"]
        logger.info(f"[download] Using cookies: {base_opts['cookiefile']}")
    if "js_runtimes" in base_opts:
        ydl_opts["js_runtimes"] = base_opts["js_runtimes"]

    # Optional: custom user agent
    if user_agent:
        ydl_opts["user_agent"] = user_agent

    logger.info(f"[download] Starting: {url}")
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            video_id = info.get("id", "unknown")
            ext = info.get("ext", "mp4")
            filepath = os.path.join(output_dir, f"{video_id}.{ext}")

            if os.path.exists(filepath):
                size_mb = os.path.getsize(filepath) / 1024 / 1024
                logger.info(f"[download] OK: {filepath} ({size_mb:.1f}MB)")
                return filepath

            for f in os.listdir(output_dir):
                if f.startswith(video_id + "."):
                    filepath = os.path.join(output_dir, f)
                    logger.info(f"[download] OK: {filepath}")
                    return filepath

            raise FileNotFoundError(f"Downloaded file not found for {video_id}")
    except Exception as e:
        error_msg = str(e)
        if _is_download_blocked_by_youtube(error_msg):
            hint = (
                "YouTube blocked the download — likely missing or expired login session.\n\n"
                "Cara fix:\n"
                "1. Buka YouTube di browser, PASTIKAN SUDAH LOGIN\n"
                "2. Export cookies pake ekstensi 'Get cookies.txt LOCALLY'\n"
                "3. Upload file .txt ke bot ini (auto-detect) atau kirim /cookie\n\n"
                "Atau coba video publik lain yang tidak butuh age verification."
            )
            raise RuntimeError(hint)
        raise


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    import sys

    if len(sys.argv) < 2:
        print("Usage: python3 downloader.py <youtube_url>")
        sys.exit(1)

    url = sys.argv[1]
    info = get_video_info(url)
    print("\n=== Video Info ===")
    for k, v in info.items():
        print(f"  {k}: {v}")

    print("\n=== Downloading ===")
    path = download_video(url)
    print(f"\nDownloaded: {path}")
