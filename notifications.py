"""
notifications.py — Telegram notification rendering and sending for clip-bot.

Provides richly-formatted HTML messages for all bot interaction points:
  - Processing (initial / ongoing)
  - Success (upload done)
  - Error
  - Skipped (quality gate)
  - Daily report

Key design principles:
  - All rendering is sync (returns a string or dict). Send logic is async.
  - HTML formatting via <b>, <i>, <code>, <pre> — NOT Markdown, to avoid escaping hell.
  - Auto-detect timezone from server; default to WIB (Asia/Jakarta) for Indonesia.
  - Human-readable errors — never raw tracebacks.
  - Every send is logged with status (success/fail + length + chat_id).
"""
import os
import re
import logging
import html
from pathlib import Path
from datetime import datetime, timezone, timedelta

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).parent

# ============================================================================
# Constants
# ============================================================================
BOT_DISPLAY_NAME = "🎬 CLIP BOT"
HEADER_TOP = "╔══════════════════════╗"
HEADER_BOT_CENTER = f"║   {BOT_DISPLAY_NAME}   ║"
HEADER_BOTTOM = "╚══════════════════════╝"
DIVIDER = "─────────────────────────"

# Server timezone detection. Defaults to WIB (UTC+7) for Indonesian audience.
DEFAULT_TZ_OFFSET_HOURS = 7
DEFAULT_TZ_LABEL = "WIB"


def _detect_timezone() -> tuple:
    """Detect server timezone. Returns (offset_hours, label_string).

    Tries /etc/timezone first, then falls back to localtime symlink, then default.
    Returns the actual detected timezone — does not force WIB.
    """
    label_map = {
        "Asia/Jakarta": ("WIB", 7),
        "Asia/Makassar": ("WITA", 8),
        "Asia/Jayapura": ("WIT", 9),
        "Asia/Shanghai": ("CST", 8),
        "Asia/Singapore": ("SGT", 8),
        "Asia/Kuala_Lumpur": ("MYT", 8),
        "Asia/Tokyo": ("JST", 9),
        "Asia/Seoul": ("KST", 9),
        "Asia/Hong_Kong": ("HKT", 8),
        "Asia/Bangkok": ("ICT", 7),
        "Asia/Manila": ("PHT", 8),
        "UTC": ("UTC", 0),
        "Europe/London": ("BST", 1),
        "Europe/Berlin": ("CET", 1),
        "America/New_York": ("EST", -5),
        "America/Los_Angeles": ("PST", -8),
    }

    try:
        if os.path.exists("/etc/timezone"):
            tz = Path("/etc/timezone").read_text().strip()
            if tz in label_map:
                return label_map[tz][1], label_map[tz][0]
            # Try computing offset from tzname
            import time as _t
            _t.tzset()
            off = -_t.timezone // 3600 if _t.timezone > 0 else -_t.timezone // 3600
            label = tz.split("/")[-1].upper()[:5]
            return off, label
    except Exception:
        pass

    try:
        if os.path.islink("/etc/localtime"):
            target = os.readlink("/etc/localtime")
            for tz, (lbl, off) in label_map.items():
                if tz in target:
                    return off, lbl
    except Exception:
        pass

    return DEFAULT_TZ_OFFSET_HOURS, DEFAULT_TZ_LABEL


_TZ_OFFSET, _TZ_LABEL = _detect_timezone()
WIB = timezone(timedelta(hours=_TZ_OFFSET))


# ============================================================================
# Helpers — formatting utilities
# ============================================================================

def _escape_html(text: str) -> str:
    """Escape HTML special chars for Telegram. Strips Markdown leftovers."""
    if text is None:
        return ""
    text = str(text)
    # Strip common Markdown leftovers from LLM output
    text = text.replace("**", "").replace("__", "")
    # Escape HTML
    return html.escape(text, quote=False)


def _truncate(text: str, limit: int = 60, suffix: str = "...") -> str:
    """Truncate text with ellipsis."""
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - len(suffix)].rstrip() + suffix


def _format_duration_seconds(seconds: float | int) -> str:
    """Format seconds → human readable. 84s → '1m 24s', 3661s → '1j 1m 1d'."""
    try:
        s = int(seconds)
    except (ValueError, TypeError):
        return "?"
    if s < 0:
        return "?"
    if s < 60:
        return f"{s}s"
    if s < 3600:
        m, sec = divmod(s, 60)
        return f"{m}m {sec}s"
    h, rem = divmod(s, 3600)
    m = rem // 60
    if m == 0:
        return f"{h}j"
    return f"{h}j {m}m"


def _format_duration_long(seconds: float | int) -> str:
    """Longer format: '2j 14m 30d' (Indonesian style with d=detik)."""
    try:
        s = int(seconds)
    except (ValueError, TypeError):
        return "?"
    if s < 0:
        return "?"
    h = s // 3600
    m = (s % 3600) // 60
    sec = s % 60
    if h > 0:
        return f"{h}j {m}m {sec}d"
    if m > 0:
        return f"{m}m {sec}d"
    return f"{sec}d"


def _format_filesize(mb: float | int) -> str:
    """Format MB → '84.3 MB'."""
    try:
        v = float(mb)
    except (ValueError, TypeError):
        return "? MB"
    if v < 1:
        return f"{int(v * 1024)} KB"
    return f"{v:.1f} MB"


def _format_filesize_bytes(num_bytes: int) -> str:
    """Format bytes → '84.3 MB' / '2.4 GB'."""
    try:
        b = float(num_bytes)
    except (ValueError, TypeError):
        return "? MB"
    if b < 1024 * 1024:
        return f"{b / 1024:.0f} KB"
    if b < 1024 * 1024 * 1024:
        return f"{b / (1024 * 1024):.1f} MB"
    return f"{b / (1024 * 1024 * 1024):.2f} GB"


def _format_timestamp(dt: datetime | None = None, tz=None) -> str:
    """Format datetime → '14:32 WIB' (24-hour). If dt None, uses now in WIB."""
    if dt is None:
        dt = datetime.now(WIB)
    if tz is not None:
        dt = dt.astimezone(tz)
    return dt.strftime("%H:%M ") + _TZ_LABEL


def _format_date(dt: datetime | None = None) -> str:
    """Format date → '23 Juni 2026' (Indonesian)."""
    if dt is None:
        dt = datetime.now(WIB)
    months = [
        "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
        "Juli", "Agustus", "September", "Oktober", "November", "Desember",
    ]
    return f"{dt.day} {months[dt.month]} {dt.year}"


def _progress_bar(step: int, total: int, width: int = 10) -> str:
    """Render ASCII progress bar: [██████░░░░]."""
    if total <= 0:
        total = 1
    if step < 0:
        step = 0
    if step > total:
        step = total
    filled = int(round((step / total) * width))
    return "[" + "█" * filled + "░" * (width - filled) + "]"


def _friendly_error(raw: str) -> str:
    """Convert raw exception text → user-friendly Indonesian explanation.

    Maps known patterns to actionable messages instead of dumping tracebacks.
    """
    if not raw:
        return "Terjadi kesalahan yang tidak diketahui."
    low = str(raw).lower()

    # Network / download
    if "sign in to confirm" in low or "confirm your age" in low:
        return ("YouTube meminta verifikasi login/umur. "
                "Export cookies dari browser yang sudah login ke YouTube, "
                "lalu kirim sebagai file ke bot.")
    if "requested format not available" in low or "video is unavailable" in low:
        return "Video tidak tersedia (private/deleted/region-blocked). Coba video lain."
    if "unable to extract" in low or "no video formats found" in low:
        return "Gagal mengekstrak format video. Cookies YouTube mungkin perlu diperbarui."
    if "timed out" in low or "timeout" in low:
        return "Proses terlalu lama (timeout 60 menit). Video mungkin terlalu panjang."
    if "connection" in low or "network" in low:
        return "Koneksi internet bermasalah. Coba lagi beberapa saat."
    if "memory" in low or "ram" in low or "out of memory" in low:
        return "RAM VPS tidak cukup. Tutup aplikasi lain atau kurangi ukuran video."
    if "no space" in low or "disk" in low:
        return "Disk VPS penuh. Hapus temp files dengan /clean."
    if "whisper" in low or "transcrib" in low:
        return "Transkripsi gagal. Coba turunkan model Whisper ke 'tiny' di config.json."
    if "ffmpeg" in low:
        return "Encoding video gagal (ffmpeg error). Source mungkin korup atau tidak didukung."
    if "token" in low or "credentials" in low or "auth" in low:
        return "Token YouTube expired / invalid. Refresh credentials lalu coba lagi."
    if "quota" in low or "rate limit" in low:
        return "Rate limit tercapai. Tunggu beberapa menit lalu coba lagi."
    if "garbled" in low or "no speech" in low or "music" in low:
        return "Transcript video tidak bisa dibaca (auto-generated caption error)."

    # Default: trim raw message to a sane length
    trimmed = str(raw).strip().split("\n")[0][:200]
    return trimmed


def _stage_to_label(stage: str) -> str:
    """Map pipeline stage name to Indonesian label."""
    mapping = {
        "precheck": "Pre-check",
        "download": "Download video",
        "transcribe": "Transkrip (Whisper)",
        "translate": "Terjemahan",
        "quality_gate": "Quality gate",
        "clip_selection": "Seleksi clip",
        "render": "Render clip",
        "thumbnail": "Generate thumbnail",
        "upload": "Upload YouTube",
        "cleanup": "Cleanup temp",
    }
    return mapping.get(stage.lower(), stage.replace("_", " ").title())


# ============================================================================
# Header builders
# ============================================================================

def _header(title: str = BOT_DISPLAY_NAME) -> str:
    """Standard message header: ┌── title ──┐."""
    return (
        f"<pre>{HEADER_TOP}\n"
        f"{HEADER_BOT_CENTER}\n"
        f"{HEADER_BOTTOM}</pre>\n\n"
    )


def _status_badge(status: str) -> str:
    """Render a colored status badge line."""
    badges = {
        "processing": ("🟡", "Processing"),
        "uploading": ("🟡", "Uploading"),
        "completed": ("🟢", "Selesai"),
        "success": ("🟢", "Berhasil"),
        "failed": ("🔴", "Gagal"),
        "error": ("🔴", "Error"),
        "skipped": ("⏭️", "Di-skip"),
        "queued": ("📥", "Antrian"),
        "aborted": ("⚠️", "Dibatalkan"),
        "no_clips": ("⚠️", "Tidak ada clip"),
    }
    icon, label = badges.get(status.lower(), ("❓", status.title()))
    return f"📌 <b>STATUS:</b> {icon} <code>{_escape_html(label)}</code>"


# ============================================================================
# Message 1: PROCESSING (sent when /clip received, can be updated as progress)
# ============================================================================

def render_processing_message(
    title: str,
    clip_index: int = 0,
    clip_total: int = 0,
    duration_seconds: float = 0,
    file_size_mb: float = 0,
    output_resolution: str = "1080x1920",
    fps: int = 30,
    queue_position: int = 0,
    started_at: datetime = None,
    eta_seconds: int = 0,
    current_stage: str = "download",
    total_stages: int = 6,
    started_step: int = 1,
) -> str:
    """Render the initial / ongoing processing message.

    Args:
        title: source video title (will be truncated).
        clip_index: 0 if not yet selected, else 1..N.
        clip_total: total clips being processed.
        duration_seconds: source video duration.
        file_size_mb: downloaded source file size.
        output_resolution: target output like "1080x1920".
        fps: target FPS.
        queue_position: 0 = now, >0 = queued position.
        started_at: datetime of processing start.
        eta_seconds: estimated seconds until done (0 = unknown).
        current_stage: current pipeline stage key.
        total_stages: number of pipeline stages (1-indexed display).
        started_step: 1-indexed step number for progress bar.
    """
    if started_at is None:
        started_at = datetime.now(WIB)

    lines = []
    lines.append(_header())
    lines.append(f"{_status_badge('processing')}\n")
    lines.append(DIVIDER)
    lines.append(f"📺 <b>{_escape_html(_truncate(title, 50))}</b>\n")

    if clip_total > 0 and clip_index > 0:
        lines.append(f"🎞 Clip       : <code>{clip_index} / {clip_total}</code>")
    elif clip_total > 0:
        lines.append(f"🎞 Clip Total : <code>{clip_total}</code>")

    if duration_seconds:
        dur_str = _format_duration_long(duration_seconds)
        lines.append(f"⏱ Duration   : <code>{_escape_html(dur_str)}</code>")
    if file_size_mb:
        lines.append(f"📦 File Size  : <code>{_escape_html(_format_filesize(file_size_mb))}</code>")
    lines.append(f"🖥 Resolution : <code>{_escape_html(output_resolution)}</code>")
    lines.append(f"🎯 FPS        : <code>{fps}</code>")

    if queue_position > 0:
        lines.append(f"📋 Queue      : <code>#{queue_position}</code>")

    lines.append(f"📅 Started    : <code>{_format_timestamp(started_at)}</code>")

    if eta_seconds > 0:
        eta_dt = started_at + timedelta(seconds=eta_seconds)
        lines.append(f"🏁 ETA        : <code>~{_format_timestamp(eta_dt)}</code>")

    lines.append(DIVIDER)
    lines.append("")
    lines.append("⚙️ <b>PROGRESS</b>")
    lines.append(
        f"<code>{_progress_bar(started_step, total_stages)}</code> "
        f"<b>Step {started_step}/{total_stages}</b> — {_escape_html(_stage_to_label(current_stage))}"
    )
    lines.append("")
    lines.append(DIVIDER)
    lines.append("💡 <i>Kirim link lain → otomatis masuk antrian</i>")
    lines.append(DIVIDER)
    return "\n".join(lines)


# ============================================================================
# Message 2: SUCCESS (upload done or clips ready)
# ============================================================================

def render_success_message(
    title: str,
    uploaded_clips: list,
    processing_time_seconds: float = 0,
    started_at: datetime = None,
    is_process_only: bool = False,
) -> dict:
    """Render success message.

    Args:
        title: source video title.
        uploaded_clips: list of dicts with keys:
            - clip: int (1-indexed)
            - status: "uploaded" | "ready_for_upload" | "upload_failed"
            - title: clip title
            - url: YouTube URL (if uploaded)
            - file_size_mb: float
            - duration_seconds: float
        processing_time_seconds: total processing time.
        started_at: when processing started (for upload timestamp context).
        is_process_only: True if clips ready but not uploaded (manual upload).

    Returns dict with keys:
        - text: HTML message body
        - thumbnail_path: optional local path to best thumbnail for photo send
    """
    if started_at is None:
        started_at = datetime.now(WIB) - timedelta(seconds=processing_time_seconds)

    total_clips = len(uploaded_clips)
    uploaded = [c for c in uploaded_clips if c.get("status") == "uploaded"]
    failed = [c for c in uploaded_clips if c.get("status") == "upload_failed"]
    ready = [c for c in uploaded_clips if c.get("status") == "ready_for_upload"]

    if is_process_only:
        success_label = "Siap Upload Manual"
        status_icon = "🟡"
    elif failed and not uploaded:
        status_icon = "🔴"
        success_label = "Upload Gagal"
    else:
        status_icon = "🟢"
        success_label = "Upload Selesai"

    # Pick the best thumbnail — first successful clip's thumb
    thumb_path = None
    for c in uploaded_clips:
        p = c.get("thumbnail_path")
        if p and os.path.exists(p):
            thumb_path = p
            break

    lines = []
    lines.append(_header())
    lines.append(f"📌 <b>STATUS:</b> {status_icon} <code>{_escape_html(success_label)}</code>!\n")
    lines.append(DIVIDER)
    lines.append(f"📺 <b>{_escape_html(_truncate(title, 50))}</b>\n")

    # Show links per uploaded clip (first 5, then truncate)
    if uploaded:
        for i, c in enumerate(uploaded[:5], 1):
            url = c.get("url", "")
            clip_title = _truncate(c.get("title", ""), 40)
            if url:
                lines.append(f"{i}. <a href=\"{_escape_html(url)}\">{_escape_html(clip_title)}</a>")
            else:
                lines.append(f"{i}. {_escape_html(clip_title)}")
        if len(uploaded) > 5:
            lines.append(f"<i>... +{len(uploaded) - 5} clip lainnya</i>")
    elif ready and is_process_only:
        lines.append(f"📤 <b>{len(ready)} clip siap diupload</b>")
        lines.append(f"<i>Tekan tombol di pesan sebelumnya untuk upload manual.</i>")
    elif failed:
        for c in failed[:3]:
            lines.append(f"❌ {_escape_html(_truncate(c.get('title', ''), 40))}")

    # Clip count summary
    if not is_process_only:
        success_count = len(uploaded)
        fail_count = len(failed)
        lines.append("")
        lines.append(
            f"✅ Sukses : <code>{success_count}/{total_clips}</code> clip"
        )
        if fail_count > 0:
            lines.append(f"❌ Gagal  : <code>{fail_count}</code> clip")

    # File size summary
    total_size = sum(c.get("file_size_mb", 0) for c in uploaded_clips)
    if total_size > 0:
        lines.append(f"📦 Size   : <code>{_escape_html(_format_filesize(total_size))}</code>")

    lines.append("")
    lines.append(f"⏱ Proses : <code>{_escape_html(_format_duration_seconds(processing_time_seconds))}</code>")

    if not is_process_only and uploaded:
        upload_time = datetime.now(WIB)
        lines.append(f"📤 Upload : <code>{_format_timestamp(upload_time)}</code>")
    elif is_process_only:
        lines.append(f"📤 Status : <code>Menunggu konfirmasi upload</code>")

    lines.append(DIVIDER)

    if is_process_only:
        lines.append("📋 <b>Tekan tombol upload di pesan sebelumnya.</b>")
    elif uploaded:
        lines.append("🎉 <b>Video berhasil diupload ke YouTube!</b>")
    elif failed:
        lines.append("⚠️ <b>Sebagian upload gagal — lihat detail di atas.</b>")

    lines.append(DIVIDER)
    return {"text": "\n".join(lines), "thumbnail_path": thumb_path}


# ============================================================================
# Message 3: ERROR
# ============================================================================

def render_error_message(
    title: str = "",
    error: str = "",
    stage: str = "process",
    retry_attempt: int = 0,
    retry_max: int = 3,
    recovery_hint: str = "",
    url: str = "",
) -> str:
    """Render error message in standardized format.

    Args:
        title: source video title (can be empty).
        error: raw error string (will be humanized).
        stage: pipeline stage where error happened.
        retry_attempt: current retry attempt (0 = not retrying).
        retry_max: max retries configured.
        recovery_hint: optional manual hint to show user.
        url: source URL (optional, shown in hint).
    """
    friendly = _friendly_error(error)

    if not recovery_hint:
        low = (error or "").lower()
        if "memory" in low or "ram" in low:
            recovery_hint = "Tutup proses lain untuk bebaskan RAM, lalu coba lagi."
        elif "cookie" in low or "sign in" in low or "confirm" in low:
            recovery_hint = "Refresh cookies YouTube lalu kirim ulang link."
        elif "timeout" in low or "timed out" in low:
            recovery_hint = "Coba video yang lebih pendek (&lt;10 menit)."
        elif "whisper" in low or "transcrib" in low:
            recovery_hint = "Turunkan model Whisper ke 'tiny' di config.json."
        elif "ffmpeg" in low:
            recovery_hint = "Source video mungkin korup. Coba download ulang."
        else:
            recovery_hint = "Coba kirim ulang link, atau hubungi admin jika berulang."

    # Compute retry status + matching footer (kept in sync so they never contradict).
    # The pipeline currently does NOT auto-retry (retry_attempt defaults to 0),
    # so when no retry is configured we show an honest "manual action needed" footer.
    if retry_attempt > 0 and retry_attempt < retry_max:
        retry_status = f"🔁 Auto retry <code>{retry_attempt}/{retry_max}</code>"
        footer_action = "🔄 <i>Bot akan coba ulang otomatis</i>"
    elif retry_attempt >= retry_max:
        retry_status = "❌ Auto retry <b>habis</b> — butuh tindakan manual"
        footer_action = "🛠 <b>Tim akan segera menangani...</b>"
    else:
        # No retry configured (default) — user must act manually
        retry_status = "🚫 Auto retry <b>off</b> — perlu tindakan manual"
        footer_action = "👆 <i>Ikuti solusi di atas, lalu kirim ulang link yang sama</i>"

    lines = []
    lines.append(_header())
    lines.append(f"{_status_badge('error')}\n")
    lines.append(DIVIDER)

    if title:
        lines.append(f"📺 <b>{_escape_html(_truncate(title, 50))}</b>\n")

    lines.append(f"❌ Tahap  : <code>{_escape_html(_stage_to_label(stage))}</code>")
    lines.append(f"⚠️ Error  : <i>{_escape_html(friendly)}</i>")
    lines.append(retry_status)
    lines.append(f"💡 Solusi : {_escape_html(recovery_hint)}")
    lines.append(DIVIDER)
    lines.append(footer_action)
    lines.append(DIVIDER)
    return "\n".join(lines)


# ============================================================================
# Message 4: SKIPPED (quality gate)
# ============================================================================

def render_skipped_message(
    title: str = "",
    reason: str = "",
    quality_gate: dict = None,
    url: str = "",
) -> str:
    """Render skip message for quality-gate rejections.

    Args:
        title: video title (can be empty if not yet fetched).
        reason: human-readable reason.
        quality_gate: full gate result dict (viral, confidence, etc).
    """
    qg = quality_gate or {}

    lines = []
    lines.append(_header())
    lines.append(f"{_status_badge('skipped')}\n")
    lines.append(DIVIDER)

    if title:
        lines.append(f"📺 <b>{_escape_html(_truncate(title, 50))}</b>\n")

    viral = qg.get("estimated_viral_potential", "?")
    conf = qg.get("confidence", "?")
    target = qg.get("target_audience", "?")
    focus = qg.get("recommended_focus", "?")

    lines.append(f"⏭ Skip   : <i>{_escape_html(reason or 'Tidak memenuhi quality threshold')}</i>\n")

    lines.append("<b>📊 Quality Gate Scores:</b>")
    lines.append(f"  • Viral potential : <code>{viral}/10</code>")
    lines.append(f"  • Confidence      : <code>{conf if conf == '?' else f'{float(conf):.2f}'}</code>")
    lines.append(f"  • Target audience : <code>{_escape_html(str(target))}</code>")
    lines.append(f"  • Recommended     : <code>{_escape_html(str(focus))}</code>")
    lines.append(DIVIDER)

    lines.append("💡 <i>Coba video lain yang lebih viral / menarik</i>")
    lines.append(DIVIDER)
    return "\n".join(lines)


# ============================================================================
# Message 5: DAILY REPORT
# ============================================================================

def render_daily_report(
    records: list,
    report_date: datetime = None,
    tz_offset_hours: int = None,
) -> str:
    """Render daily summary report.

    Args:
        records: list of performance record dicts (from metrics.jsonl).
                 Each should have at minimum: timestamp, status, title, url.
        report_date: date to report on (default = today in WIB).
        tz_offset_hours: override timezone for grouping.

    Returns: HTML message body.
    """
    if report_date is None:
        report_date = datetime.now(WIB)

    # Filter records to today (in WIB)
    tz_offset = tz_offset_hours if tz_offset_hours is not None else _TZ_OFFSET
    tz = timezone(timedelta(hours=tz_offset))

    def _parse_ts(ts_str: str) -> datetime | None:
        try:
            if ts_str.endswith("Z"):
                ts_str = ts_str[:-1] + "+00:00"
            dt = datetime.fromisoformat(ts_str)
            return dt.astimezone(tz)
        except Exception:
            return None

    today_records = []
    for r in records:
        dt = _parse_ts(r.get("timestamp", ""))
        if dt and dt.date() == report_date.date():
            today_records.append(r)

    successful = [r for r in today_records if r.get("status") == "uploaded"]
    failed = [r for r in today_records if r.get("status") in ("failed", "upload_failed")]

    total_success = len(successful)
    total_failed = len(failed)
    total = total_success + total_failed

    # Total duration (sum of clip durations uploaded today)
    total_dur = sum(r.get("duration_seconds", 0) or 0 for r in successful)

    # Average clip duration (what we actually have data for).
    # Note: "processing time" per clip isn't in performance metrics yet —
    # it would require a separate timing field. Shows "N/A" until then.
    avg_clip_dur = "N/A"
    if total_success > 0:
        avg_clip_dur = f"{_format_duration_seconds(total_dur / total_success)}"

    # Busiest hour — group by hour
    hour_buckets: dict[int, int] = {}
    for r in today_records:
        dt = _parse_ts(r.get("timestamp", ""))
        if dt:
            hour_buckets[dt.hour] = hour_buckets.get(dt.hour, 0) + 1
    busiest_hour = "?"
    if hour_buckets:
        bh = max(hour_buckets.items(), key=lambda kv: kv[1])
        busiest_hour = f"{bh[0]:02d}.00 {_TZ_LABEL}"

    # Header
    lines = []
    lines.append(_header(f"📊 LAPORAN HARIAN"))
    lines.append(f"📅 <b>{_format_date(report_date)}</b>\n")
    lines.append(DIVIDER)

    if total == 0:
        lines.append("📭 <i>Belum ada video diproses hari ini.</i>")
        lines.append(DIVIDER)
        lines.append("🤖 <i>Clip Bot — Daily Report</i>")
        lines.append(DIVIDER)
        return "\n".join(lines)

    lines.append(f"✅ Berhasil    : <b><code>{total_success} video</code></b>")
    lines.append(f"❌ Gagal       : <b><code>{total_failed} video</code></b>")
    lines.append(f"⏱ Total Durasi : <code>{_format_duration_long(total_dur)}</code>")
    lines.append(f"⚡ Rata-rata    : <code>{_escape_html(avg_clip_dur)}</code> /clip")
    lines.append(f"🕐 Jam Tersibuk: <code>{_escape_html(busiest_hour)}</code>")
    lines.append(DIVIDER)

    # Upload list
    if successful:
        lines.append(f"📋 <b>DAFTAR UPLOAD HARI INI ({len(successful)}):</b>")
        for i, r in enumerate(successful[:15], 1):
            title = _truncate(r.get("title", ""), 45)
            url = r.get("url", "")
            clip_n = r.get("clip_number", "?")
            if url:
                lines.append(f"{i}. <a href=\"{_escape_html(url)}\">{_escape_html(title)}</a> <code>[#{clip_n}]</code>")
            else:
                lines.append(f"{i}. {_escape_html(title)} <code>[#{clip_n}]</code>")
        if len(successful) > 15:
            lines.append(f"<i>... +{len(successful) - 15} clip lainnya</i>")
        lines.append(DIVIDER)

    # Failures (briefly)
    if failed:
        lines.append(f"⚠️ <b>GAGAL ({len(failed)}):</b>")
        for r in failed[:5]:
            title = _truncate(r.get("title", "?"), 40)
            err = _friendly_error(str(r.get("error", "")))[:60]
            lines.append(f"• {_escape_html(title)} — <i>{_escape_html(err)}</i>")
        if len(failed) > 5:
            lines.append(f"<i>... +{len(failed) - 5} gagal lainnya</i>")
        lines.append(DIVIDER)

    lines.append("🤖 <i>Clip Bot — Daily Report</i>")
    lines.append(DIVIDER)
    return "\n".join(lines)


# ============================================================================
# Sender helper — async, with logging
# ============================================================================

async def send_notification(
    bot,
    chat_id: int,
    text: str,
    photo_path: str = None,
    disable_web_page_preview: bool = True,
    reply_markup=None,
    parse_mode: str = "HTML",
) -> bool:
    """Send a notification message (text or photo with caption).

    Args:
        bot: telegram.Bot instance.
        chat_id: target chat ID.
        text: HTML-formatted message body.
        photo_path: optional path to a JPEG/PNG to send as photo.
        disable_web_page_preview: True hides link previews (default).
        reply_markup: optional InlineKeyboardMarkup.
        parse_mode: Telegram parse mode (default HTML).

    Returns: True if sent successfully, False otherwise.
    """
    try:
        if photo_path and os.path.exists(photo_path):
            with open(photo_path, "rb") as f:
                await bot.send_photo(
                    chat_id=chat_id,
                    photo=f,
                    caption=text[:1024] if len(text) > 1024 else text,
                    parse_mode=parse_mode,
                    reply_markup=reply_markup,
                )
            logger.info(
                f"[notify] ✓ sent photo to {chat_id} "
                f"(caption={len(text)}c, photo={Path(photo_path).name})"
            )
        else:
            # Split long messages (Telegram limit 4096 chars)
            if len(text) > 4000:
                chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)]
                for chunk in chunks:
                    await bot.send_message(
                        chat_id=chat_id,
                        text=chunk,
                        parse_mode=parse_mode,
                        disable_web_page_preview=disable_web_page_preview,
                        reply_markup=reply_markup,
                    )
                logger.info(
                    f"[notify] ✓ sent {len(chunks)} message chunks to {chat_id} "
                    f"(total={len(text)}c)"
                )
            else:
                await bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    parse_mode=parse_mode,
                    disable_web_page_preview=disable_web_page_preview,
                    reply_markup=reply_markup,
                )
                logger.info(f"[notify] ✓ sent text to {chat_id} ({len(text)}c)")
        return True
    except Exception as e:
        logger.error(f"[notify] ✗ FAILED to send to {chat_id}: {e}")
        # Try fallback to plain text if HTML failed
        try:
            await bot.send_message(
                chat_id=chat_id,
                text=_strip_html(text)[:4000],
                disable_web_page_preview=disable_web_page_preview,
            )
            logger.warning(f"[notify] ✓ sent as plain text to {chat_id} (HTML fallback)")
            return True
        except Exception as e2:
            logger.error(f"[notify] ✗ plain-text fallback also failed: {e2}")
            return False


def _strip_html(text: str) -> str:
    """Strip HTML tags for plain-text fallback."""
    return re.sub(r"<[^>]+>", "", text)


async def edit_notification(
    bot,
    chat_id: int,
    message_id: int,
    text: str,
    parse_mode: str = "HTML",
    reply_markup=None,
) -> bool:
    """Edit an existing message (used to update progress)."""
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text[:4000],
            parse_mode=parse_mode,
            reply_markup=reply_markup,
        )
        return True
    except Exception as e:
        logger.warning(f"[notify] ✗ edit failed: {e}")
        return False


# ============================================================================
# Convenience: build result-based message from processor result dict
# ============================================================================

def render_from_result(result: dict) -> dict:
    """Auto-detect result status and return appropriate renderer output.

    Returns dict with: {
        'text': <html message body>,
        'photo_path': <optional path>,
        'parse_mode': 'HTML',
    }
    """
    status = (result.get("status") or "unknown").lower()
    title = (result.get("video_meta") or {}).get("title", "") or "Unknown"

    if status == "completed":
        is_process_only = bool(result.get("process_only"))
        # Compute processing time
        try:
            started = datetime.fromisoformat(result.get("started_at", ""))
            completed = datetime.fromisoformat(result.get("completed_at", ""))
            proc_secs = max(0, (completed - started).total_seconds())
        except Exception:
            proc_secs = 0
        return render_success_message(
            title=title,
            uploaded_clips=result.get("uploads", []),
            processing_time_seconds=proc_secs,
            is_process_only=is_process_only,
        )

    if status in ("failed", "aborted"):
        err = result.get("error", "Unknown error")
        stage = "process"
        # Best-guess stage from stages dict
        stages = result.get("stages", {})
        if "download" in stages and stages["download"] != "ok":
            stage = "download"
        elif "transcribe" in stages and stages["transcribe"] != "ok":
            stage = "transcribe"
        elif "clip_selection" in stages and stages["clip_selection"] == "0 clips":
            stage = "clip_selection"
        elif "translate" in stages and str(stages.get("translate", "")).startswith("failed"):
            stage = "translate"
        else:
            for sk in ("render", "upload", "thumbnail"):
                if any(sk in str(s) for s in stages.values()):
                    stage = sk
                    break
        return {
            "text": render_error_message(
                title=title,
                error=err,
                stage=stage,
                url=result.get("url", ""),
            ),
            "photo_path": None,
            "parse_mode": "HTML",
        }

    if status == "skipped":
        return {
            "text": render_skipped_message(
                title=title,
                reason=result.get("reason", "Tidak memenuhi threshold"),
                quality_gate=result.get("quality_gate", {}),
                url=result.get("url", ""),
            ),
            "photo_path": None,
            "parse_mode": "HTML",
        }

    if status == "no_clips":
        return {
            "text": render_error_message(
                title=title,
                error="No clips met quality thresholds",
                stage="clip_selection",
                recovery_hint="Coba video lain yang lebih menarik atau dengan speech jelas.",
                url=result.get("url", ""),
            ),
            "photo_path": None,
            "parse_mode": "HTML",
        }

    # Default: processing
    return {
        "text": render_processing_message(title=title),
        "photo_path": None,
        "parse_mode": "HTML",
    }


if __name__ == "__main__":
    # Quick visual test (renders to stdout)
    print(render_processing_message(
        title="Ririn Dwi Ariyanti Digodain Oleh Rizky Billar! Kaget Parah",
        clip_index=4, clip_total=4,
        duration_seconds=642, file_size_mb=84.3,
        current_stage="render", started_step=2,
    ))
    print("\n" + "=" * 60 + "\n")
    print(render_success_message(
        title="Ririn Dwi Ariyanti Digodain",
        uploaded_clips=[
            {"clip": 1, "status": "uploaded", "title": "Test Clip 1",
             "url": "https://youtube.com/shorts/abc123", "file_size_mb": 22.1},
            {"clip": 2, "status": "uploaded", "title": "Test Clip 2",
             "url": "https://youtube.com/shorts/def456", "file_size_mb": 18.7},
        ],
        processing_time_seconds=804,
    )["text"])
    print("\n" + "=" * 60 + "\n")
    print(render_error_message(
        title="Some Video Title",
        error="HTTP Error 403: Sign in to confirm you're not a bot",
        stage="download",
        retry_attempt=1, retry_max=3,
    ))
    print("\n" + "=" * 60 + "\n")
    print(render_skipped_message(
        title="Some Video",
        reason="Transcript is garbled (auto-generated error)",
        quality_gate={"estimated_viral_potential": 2, "confidence": 0.85,
                      "target_audience": "broad", "recommended_focus": "humor"},
    ))
    print("\n" + "=" * 60 + "\n")
    # Daily report needs records
    print(render_daily_report([
        {"timestamp": datetime.now(WIB).isoformat(), "status": "uploaded",
         "title": "Test 1", "url": "https://youtube.com/shorts/aaa",
         "clip_number": 1, "duration_seconds": 45},
        {"timestamp": datetime.now(WIB).isoformat(), "status": "uploaded",
         "title": "Test 2", "url": "https://youtube.com/shorts/bbb",
         "clip_number": 1, "duration_seconds": 38},
    ]))
