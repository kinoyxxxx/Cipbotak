#!/usr/bin/env python3
"""
bot.py — Main entry point for clip-bot

Telegram bot interface for auto-clipping workflow.
- User sends /clip <youtube_url>
- Bot processes IMMEDIATELY (no scheduler, no daily limit)
- Bot notifies user when complete

Run: python3 bot.py
"""
import os
import sys
import logging
import asyncio
from pathlib import Path

from telegram import Update, BotCommand, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
)
import uuid as _uuid

import downloader
import queue_manager
import processor
import monitor
import performance_tracker
import notifications
import seo_history
import ai_analyzer
from uploaders import upload_youtube_shorts
from config_loader import load_config, load_env

# ============================================================================
# Logging
# ============================================================================
PROJECT_ROOT = Path(__file__).parent
LOG_DIR = PROJECT_ROOT / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

from logging.handlers import RotatingFileHandler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        RotatingFileHandler(LOG_DIR / "bot.log", maxBytes=10 * 1024 * 1024, backupCount=5),
        logging.StreamHandler(),
    ],
)
logger = logging.getLogger("clip-bot")

# Silence noisy third-party loggers — only show errors
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)
logging.getLogger("telegram.ext").setLevel(logging.WARNING)
logging.getLogger("apscheduler").setLevel(logging.WARNING)
logging.getLogger("faster_whisper").setLevel(logging.WARNING)


# ============================================================================
# Pending uploads store (in-memory) for manual upload via inline buttons
# ============================================================================
_pending_uploads: dict = {}

# Queue processing state
_processing_lock: asyncio.Event = None
_queue_auto_processor_task = None

# Auto-upload timer store: upload_key -> asyncio.Task
_auto_upload_timers: dict = {}

# Processing-message-id store: user_id -> message_id (for editing progress)
_processing_message_ids: dict = {}


def _store_pending(key: str, data: dict):
    _pending_uploads[key] = data


def _get_pending(key: str) -> dict:
    return _pending_uploads.get(key)


def _remove_pending(key: str):
    _pending_uploads.pop(key, None)


async def _process_queue():
    """Process the next job in queue if nothing is currently processing."""
    global _processing_lock
    if _processing_lock is None:
        _processing_lock = asyncio.Event()
        _processing_lock.clear()

    if _processing_lock.is_set():
        return

    _processing_lock.set()
    try:
        while True:
            pending = queue_manager.get_pending_jobs()
            if not pending:
                break
            job = pending[0]
            queue_manager.mark_processing(job["id"])
            url = job["url"]
            chat_id = job["chat_id"]

            logger.info(f"[queue] Processing queued job {job['id']}: {url[:50]}")

            try:
                loop = asyncio.get_running_loop()
                result = await asyncio.wait_for(
                    loop.run_in_executor(None, processor.process_video, url, chat_id, "scheduled", None, False, True),
                    timeout=3600,
                )
                queue_manager.mark_completed(job["id"], result)
            except asyncio.TimeoutError:
                logger.error(f"[queue] Job {job['id']} timed out")
                queue_manager.mark_failed(job["id"], "Processing timed out")
                result = {"status": "failed", "error": "Processing timed out", "url": url}
            except Exception as e:
                logger.error(f"[queue] Job {job['id']} failed: {e}")
                queue_manager.mark_failed(job["id"], str(e))
                result = {"status": "failed", "error": str(e), "url": url}

            # Send result to user
            try:
                await _send_result_to_user(result, job, update=None)
            except Exception as e:
                logger.error(f"[queue] Failed to notify user: {e}")
    finally:
        _processing_lock.clear()


async def _send_result_to_user(result: dict, job: dict = None, update: Update = None):
    """Send processing result to user via either job chat_id or update object.

    Uses the new HTML notifications module with photo support for successful uploads.
    """
    rendered = notifications.render_from_result(result)
    text = rendered.get("text", "")
    photo_path = rendered.get("photo_path")

    if update is None and job:
        try:
            app = _get_app()
            chat_id = job.get("chat_id")
            if not chat_id:
                return
            await notifications.send_notification(
                app.bot,
                chat_id=chat_id,
                text=text,
                photo_path=photo_path,
            )
        except Exception as e:
            logger.error(f"[queue] Failed to send result: {e}")
        return
    if update is None:
        return
    try:
        await notifications.send_notification(
            update.get_bot(),
            chat_id=update.effective_chat.id,
            text=text,
            photo_path=photo_path,
        )
    except Exception as e:
        logger.error(f"[bot] Failed to send result: {e}")


_app_instance = None


def _set_app(app):
    global _app_instance
    _app_instance = app


def _get_app():
    return _app_instance


def progress(stage: str, detail: str = "") -> None:
    """Print a single-line progress marker — easy to scan in terminal."""
    bar = "▰" * 8
    msg = f"{bar} {stage}"
    if detail:
        msg += f" — {detail}"
    print(msg, flush=True)
    logger.info(f"[progress] {stage} | {detail}")


# ============================================================================
# Admin check
# ============================================================================
def is_admin(user_id: int) -> bool:
    """Check if user is in admin chat IDs."""
    env = load_env()
    return user_id in env.get("admin_chat_ids", [])


# ============================================================================
# Command Handlers
# ============================================================================

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Welcome message + available commands."""
    await update.message.reply_text(
        "🎬 <b>Auto-Clipping Bot</b>\n\n"
        "Kirim link YouTube untuk auto-clipping.\n\n"
        "<b>Commands:</b>\n"
        "/clip &lt;url&gt; — Process + manual upload via tombol\n"
        "/clip --now &lt;url&gt; — Process + upload langsung\n"
        "/clip --now --clip=2 &lt;url&gt; — Upload hanya clip #2\n"
        "/clip --clip=1,3 &lt;url&gt; — Process hanya clip 1 &amp; 3\n"
        "/queue — Lihat antrian video\n"
        "/batch &lt;url1&gt; &lt;url2&gt; ... — Process multiple (auto-upload)\n"
        "/report — Laporan harian\n"
        "/status — Status bot &amp; performa\n"
        "/cookie — Update cookies (admin)\n"
        "/clean [age_min] — Hapus temp files (admin)\n\n"
        "💡 <b>Auto-queue:</b> Kirim link saat ada proses → otomatis masuk antrian!\n"
        "💡 <b>Auto-upload:</b> Jika lupa tekan tombol upload, video auto-upload dalam 45 menit\n"
        "💡 <b>HD Quality:</b> Semua video diproses dalam 1080p HD!\n"
        "💡 Ketik / untuk lihat menu command popup!",
        parse_mode="HTML",
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show help."""
    await cmd_start(update, context)


async def cmd_clip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Process a single video.
    /clip <url>                  → schedule mode (LLM-spaced uploads)
    /clip --now <url>            → immediate upload (all clips at once)
    /clip --now --clip=2 <url>   → upload only clip #2 immediately
    /clip --clip=1,3 <url>       → only process clips 1 and 3
    """
    user_id = update.effective_user.id
    args = list(context.args or [])

    if not args:
        await update.message.reply_text(
            "❌ Usage:\n"
            "/clip <youtube_url>                → Process + manual upload via tombol\n"
            "/clip --now <youtube_url>          → Upload langsung (skip tombol)\n"
            "/clip --now --clip=2 <url>         → Upload hanya clip #2\n"
            "/clip --clip=1,3 <url>             → Hanya clip 1 & 3\n"
            "Example: /clip https://youtube.com/watch?v=xyz"
        )
        return

    # Detect flags
    schedule_mode = "scheduled"
    clip_indices = None
    remaining = []

    for a in args:
        if a == "--now":
            schedule_mode = "immediate"
        elif a.startswith("--clip="):
            try:
                parts = a.split("=")[1]
                clip_indices = [int(x.strip()) for x in parts.split(",") if x.strip().isdigit()]
            except (ValueError, IndexError):
                pass
        else:
            remaining.append(a)

    if not remaining:
        await update.message.reply_text("❌ Missing YouTube URL")
        return

    url = remaining[0].strip()

    # Validate URL
    if not downloader.is_valid_youtube_url(url):
        await update.message.reply_text(
            "❌ Invalid YouTube URL.\n"
            "Format: https://youtube.com/watch?v=... or https://youtu.be/..."
        )
        return

    # Get video info for confirmation
    try:
        await update.message.reply_text("⏳ Validating video...")
        info = downloader.get_video_info(url)
        title = info.get("title", "Unknown")[:80]
        duration_min = info.get("duration_seconds", 0) / 60
    except Exception as e:
        await update.message.reply_text(f"❌ Failed to get video info: {e}")
        return

    mode_label = "Immediate" if schedule_mode == "immediate" else "Scheduled (smart spacing)"
    clip_info = ""
    if clip_indices:
        clip_info = f"\n🎬 Clips: {', '.join(str(i) for i in clip_indices)}"
    safe_title = title.replace("_", "\\_").replace("*", "\\*").replace("`", "\\`")

    # Check if already processing — if yes, add to queue
    global _processing_lock
    if _processing_lock is not None and _processing_lock.is_set():
        job = queue_manager.add_job(url, user_id, {"title": title})
        await update.message.reply_text(
            f"⏳ *Sedang ada video yang diproses.*\n\n"
            f"📺 {safe_title}\n\n"
            f"✅ *Video masuk antrian!*\n"
            f"Posisi: #{len(queue_manager.get_pending_jobs())}\n"
            f"Kamu akan dapat notifikasi setelah selesai.\n\n"
            f"📋 Ketik /queue untuk lihat antrian.",
            parse_mode="Markdown",
        )
        logger.info(f"[bot] User {user_id} queued: {url[:60]} (job {job['id']})")
        return

    await update.message.reply_text(
        f"🚀 *Processing* — {mode_label}{clip_info}\n\n"
        f"📺 {safe_title}\n"
        f"⏱ Duration: {duration_min:.1f} min\n\n"
        f"⏳ Estimasi 10-15 menit...\n"
        f"ℹ️ Kirim link lain → otomatis masuk antrian.",
        parse_mode="Markdown",
    )
    logger.info(f"[bot] User {user_id} processing: {url[:60]} [{schedule_mode}]")

    process_only = (schedule_mode != "immediate")

    # Send beautiful processing message + remember message_id for progress updates
    processing_msg_text = notifications.render_processing_message(
        title=title,
        duration_seconds=info.get("duration_seconds", 0),
        output_resolution=load_config().get("video_editing", {}).get("output_resolution", "1080x1920"),
        fps=load_config().get("video_editing", {}).get("fps", 30),
        eta_seconds=900,  # 15 min conservative
        current_stage="download",
        total_stages=6,
        started_step=1,
    )
    try:
        processing_msg = await update.message.reply_text(
            processing_msg_text,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
        _processing_message_ids[user_id] = processing_msg.message_id
    except Exception as e:
        logger.warning(f"[bot] Failed to send processing message: {e}")
        _processing_message_ids[user_id] = None

    # Set processing lock
    if _processing_lock is None:
        _processing_lock = asyncio.Event()
    _processing_lock.set()

    try:
        await process_url(url, user_id, update, context, schedule_mode=schedule_mode, clip_indices=clip_indices, process_only=process_only)
    finally:
        _processing_lock.clear()
        # Check queue for next job
        pending = queue_manager.get_pending_jobs()
        if pending:
            logger.info(f"[queue] {len(pending)} jobs waiting, starting next...")
            asyncio.create_task(_process_queue())


async def process_url(url: str, user_id: int, update: Update, context, schedule_mode: str = "scheduled", clip_indices: list = None, process_only: bool = True):
    """Process URL and reply with result. Clips are sent for preview + manual upload."""
    loop = asyncio.get_running_loop()
    try:
        result = await asyncio.wait_for(
            loop.run_in_executor(None, processor.process_video, url, user_id, schedule_mode, clip_indices, False, process_only),
            timeout=3600,
        )
    except asyncio.TimeoutError:
        logger.error(f"[bot] Process timed out after 60 min: {url[:60]}")
        result = {"status": "failed", "error": "Processing timed out (60 min limit).", "url": url}
    except Exception as e:
        logger.error(f"[bot] Process crashed: {e}")
        result = {"status": "failed", "error": str(e), "url": url}

    # Edit processing message to show completed/finished state (or delete it)
    processing_msg_id = _processing_message_ids.pop(user_id, None)
    chat_id = update.effective_chat.id

    # Reply with rich result message (HTML, with photo if success)
    try:
        rendered = notifications.render_from_result(result)
        await notifications.send_notification(
            update.get_bot(),
            chat_id=chat_id,
            text=rendered.get("text", ""),
            photo_path=rendered.get("photo_path"),
        )
    except Exception as e:
        logger.error(f"[bot] Failed to send result: {e}")

    # Delete the "processing..." status message so chat stays clean
    if processing_msg_id:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=processing_msg_id)
        except Exception as e:
            logger.debug(f"[bot] Could not delete processing message: {e}")

    # Send each clip video + thumbnail to user (both modes)
    for u in result.get("uploads", []):
        local_path = u.get("local_path")
        if not local_path or not Path(local_path).exists():
            continue
        clip_n = u.get("clip", "?")
        title = u.get("title", "")
        file_size = u.get("file_size_mb", 0)
        clip_info = u.get("clip_info", {})
        duration = clip_info.get("duration_seconds", 0)

        desc_lines = [f"🎬 *Clip {clip_n}: {title}*"]
        if file_size:
            desc_lines.append(f"📦 *{file_size}MB* | ⏱ {duration}s")
        caption = "\n".join(desc_lines)
        try:
            await update.message.reply_video(
                video=local_path,
                caption=caption,
                parse_mode="Markdown",
                supports_streaming=True,
                write_timeout=120,
            )
        except Exception as e:
            logger.warning(f"[bot] Failed to send clip {clip_n}: {e}")

        thumb_path = Path(str(local_path).replace("_final_", "_thumb_").replace(".mp4", ".jpg"))
        if thumb_path.exists():
            try:
                await update.message.reply_photo(
                    photo=str(thumb_path),
                    caption=f"🖼️ Thumbnail clip {clip_n}",
                )
            except Exception as e:
                logger.warning(f"[bot] Failed to send thumbnail: {e}")

    # For process_only mode: show upload buttons + auto-upload timer 45 min
    ready_uploads = [u for u in result.get("uploads", []) if u.get("status") == "ready_for_upload"]
    if ready_uploads and result.get("process_only"):
        upload_key = str(_uuid.uuid4())[:8]
        _store_pending(upload_key, {"url": url, "clips": ready_uploads})

        keyboard = []
        for u in ready_uploads:
            clip_n = u.get("clip", "?")
            cb_data = f"upload:{upload_key}:clip:{clip_n}"
            keyboard.append([InlineKeyboardButton(f"📤 Upload Clip {clip_n}", callback_data=cb_data)])

        if len(ready_uploads) > 1:
            keyboard.append([InlineKeyboardButton("📤 Upload All", callback_data=f"upload:{upload_key}:all")])

        await update.message.reply_text(
            "📤 *Pilih aksi upload:*\n"
            "Tekan tombol untuk upload manual ke YouTube.\n"
            "⏰ *Auto-upload dalam 45 menit* jika tidak ada tombol ditekan.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

        # Schedule auto-upload after 45 minutes
        async def _auto_upload(u_key: str, chat_id: int, message_id: int):
            try:
                await asyncio.sleep(2700)  # 45 minutes
                pending = _get_pending(u_key)
                if not pending:
                    return
                logger.info(f"[auto-upload] Timer expired for {u_key}, auto-uploading {len(pending['clips'])} clips")
                for clip_data in pending["clips"]:
                    local_path = clip_data.get("local_path", "")
                    title = clip_data.get("title", "Untitled")
                    clip_i = clip_data.get("clip", "?")
                    if not Path(local_path).exists():
                        continue
                    try:
                        loop = asyncio.get_running_loop()
                        title_data = clip_data.get("title_data", {})
                        description = title_data.get("caption", title)
                        hashtags = title_data.get("hashtags", [])
                        upload_result = await loop.run_in_executor(
                            None,
                            upload_youtube_shorts,
                            local_path,
                            title,
                            description,
                            hashtags,
                        )
                        if upload_result.get("status") == "uploaded":
                            video_url = upload_result.get("url", "")
                            seo_history.record_seo(title, description, hashtags, clip_data.get("clip_info"))
                            await _get_app().bot.send_message(
                                chat_id=chat_id,
                                text=f"✅ *Auto-upload Clip {clip_i} berhasil!*\n📺 [YouTube]({video_url})",
                                parse_mode="Markdown",
                            )
                            performance_tracker.record_upload(upload_result, clip_data.get("clip_info"))
                        else:
                            await _get_app().bot.send_message(
                                chat_id=chat_id,
                                text=f"❌ *Auto-upload Clip {clip_i} gagal*: {upload_result.get('reason', 'Unknown')}",
                                parse_mode="Markdown",
                            )
                    except Exception as e:
                        logger.error(f"[auto-upload] Failed clip {clip_i}: {e}")
                _remove_pending(u_key)
            except asyncio.CancelledError:
                logger.info(f"[auto-upload] Timer cancelled for {u_key}")
            except Exception as e:
                logger.error(f"[auto-upload] Error: {e}")

        chat_id = update.effective_chat.id
        timer_task = asyncio.create_task(_auto_upload(upload_key, chat_id, 0))
        _auto_upload_timers[upload_key] = timer_task

        # Don't clean up — files needed for manual upload
        return

    # Clean up files after sending (immediate mode only)
    sent_paths = []
    for u in result.get("uploads", []):
        local_path = u.get("local_path")
        if local_path and Path(local_path).exists():
            sent_paths.append(local_path)
        thumb_path = str(Path(str(local_path)).with_suffix(".jpg")).replace("_final_", "_thumb_") if local_path else ""
        if thumb_path and Path(thumb_path).exists():
            sent_paths.append(thumb_path)

    if sent_paths:
        deleted_count = 0
        freed_bytes = 0
        for fp in sent_paths:
            try:
                p = Path(fp)
                if p.exists():
                    freed_bytes += p.stat().st_size
                    p.unlink()
                    deleted_count += 1
            except Exception:
                pass
        if deleted_count > 0:
            freed_mb = round(freed_bytes / (1024 * 1024), 1)
            logger.info(f"[bot] Cleaned {deleted_count} sent files ({freed_mb}MB)")


async def cmd_batch(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Process multiple videos sequentially."""
    user_id = update.effective_user.id
    urls = [a.strip() for a in context.args if downloader.is_valid_youtube_url(a.strip())]

    if not urls:
        await update.message.reply_text(
            "❌ Usage: /batch <url1> <url2> ...\n"
            "Provide multiple YouTube URLs separated by space."
        )
        return

    max_batch = 5
    urls = urls[:max_batch]
    await update.message.reply_text(f"🚀 Processing {len(urls)} videos sequentially...")

    for i, url in enumerate(urls, 1):
        await update.message.reply_text(f"\n📹 Video {i}/{len(urls)}: {url[:50]}...")
        await process_url(url, user_id, update, context, process_only=False)


async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show bot status + performance stats."""
    cfg = load_config()
    min_ram = cfg.get("memory", {}).get("min_available_ram_mb", 800)
    can_process, mem = monitor.check_memory_available(min_ram)
    mem_text = f"{mem['available_mb']:.0f}MB / {mem['total_mb']:.0f}MB"
    status_icon = "✅" if can_process else "⚠️"

    perf_stats = performance_tracker.get_statistics()
    perf_line = ""
    if perf_stats.get("total_uploads", 0) > 0:
        perf_line = (
            f"\n📈 *Performance*\n"
            f"Total uploads: {perf_stats['total_uploads']}\n"
            f"Success rate: {perf_stats['success_rate']}%"
        )

    msg = (
        "📊 *Bot Status*\n\n"
        f"{status_icon} Memory: {mem_text}\n"
        f"⚡ Mode: Process + manual upload (via tombol)\n"
        f"📺 /clip <url> — Process + tombol upload\n"
        f"📺 /clip --now <url> — Upload langsung\n"
        f"{perf_line}"
    )

    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_help_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Admin commands."""
    user_id = update.effective_user.id
    if not is_admin(user_id):
        await update.message.reply_text("❌ Admin only.")
        return

    msg = (
        "🔧 *Admin Commands*\n\n"
        "/memory — Memory status\n"
        "/health — Full health check\n"
        "/learn — Performance analysis & recommendations"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_learn(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Analyze upload performance and give recommendations (admin)."""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Admin only.")
        return

    await update.message.reply_text("⏳ Analyzing performance data...")

    try:
        stats = performance_tracker.get_statistics()
        if stats.get("total_uploads", 0) < 3:
            await update.message.reply_text(
                f"📉 Not enough data yet ({stats['total_uploads']} uploads). "
                f"Need at least 3 for analysis."
            )
            return

        perf_data = performance_tracker.get_performance_for_llm(limit=20)
        learning = ai_analyzer.analyze_performance(perf_data)

        lines = ["📈 *Performance Analysis*"]
        lines.append(f"Total uploads: {stats['total_uploads']}")
        lines.append(f"Success rate: {stats['success_rate']}%")
        lines.append("")
        lines.append(f"*Findings:* {learning.get('findings', 'N/A')}")

        recs = learning.get("recommendations", [])
        if recs:
            lines.append("")
            lines.append("*Recommendations:*")
            for r in recs:
                lines.append(f"• {r}")

        best_hours = learning.get("best_posting_hours")
        if best_hours:
            lines.append("")
            lines.append(f"*Best hours (WIB):* {', '.join(str(h) for h in best_hours)}:00")

        title_advice = learning.get("title_advice", "")
        if title_advice:
            lines.append(f"*Title tip:* {title_advice}")

        dur_rec = learning.get("clip_duration_recommendation", "")
        if dur_rec:
            lines.append(f"*Duration:* {dur_rec}")

        msg = "\n".join(lines)
        await update.message.reply_text(msg, parse_mode="Markdown")

        # Optionally auto-update config
        pl_cfg = load_config().get("performance_learning", {})
        if pl_cfg.get("auto_update_prompts", False):
            performance_tracker.update_config_from_learning(learning)
            await update.message.reply_text("⚙️ Config auto-updated from learnings.")
    except Exception as e:
        logger.error(f"[bot] Learn command failed: {e}")
        await update.message.reply_text(f"❌ Analysis failed: {e}")


async def cmd_memory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Memory status (admin)."""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Admin only.")
        return

    _, mem = monitor.check_memory_available(min_mb=100)
    temp_mb = monitor.get_temp_dir_size_mb()

    msg = (
        "🧠 *Memory Status*\n\n"
        f"Total: {mem['total_mb']:.0f}MB\n"
        f"Used: {mem['used_mb']:.0f}MB ({mem['percent_used']:.1f}%)\n"
        f"Available: {mem['available_mb']:.0f}MB\n\n"
        f"📁 Temp dir: {temp_mb:.0f}MB"
    )
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_queue(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show current queue status."""
    pending = queue_manager.get_pending_jobs()
    recent = queue_manager.get_recent_jobs(limit=5)

    lines = ["📋 *Queue Status*\n"]
    if not pending:
        lines.append("✅ Tidak ada antrian aktif.")
    else:
        lines.append(f"📥 *Antrian:* {len(pending)} video menunggu\n")
        for i, job in enumerate(pending, 1):
            title = job.get("video_meta", {}).get("title", job.get("url", "?")[:40])
            lines.append(f"{i}. `{title[:50]}...`")

    if recent:
        lines.append(f"\n📜 *Riwayat:*")
        for j in recent[:3]:
            status_icon = {"completed": "✅", "failed": "❌", "processing": "⏳", "queued": "📥"}.get(j.get("status", ""), "❓")
            url_short = j.get("url", "")[:40]
            lines.append(f"{status_icon} `{url_short}...` → {j.get('status', '?')}")

    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show daily report — manual trigger."""
    user_id = update.effective_user.id
    # Optional date argument: /report 2026-06-22 (defaults to today)
    target_date = None
    if context.args:
        from datetime import datetime as _dt
        try:
            target_date = _dt.fromisoformat(context.args[0])
        except Exception:
            await update.message.reply_text("❌ Format tanggal: <code>YYYY-MM-DD</code>", parse_mode="HTML")
            return

    records = performance_tracker.get_recent_uploads(limit=500)
    text = notifications.render_daily_report(records, report_date=target_date)
    await notifications.send_notification(
        update.get_bot(),
        chat_id=update.effective_chat.id,
        text=text,
    )
    logger.info(f"[bot] User {user_id} requested daily report")


async def _daily_report_scheduler(app):
    """Background task: send daily report at 23:59 to admin chat IDs."""
    from datetime import datetime as _dt
    last_sent_date = None
    logger.info("[scheduler] Daily report scheduler started")
    while True:
        try:
            now = _dt.now(notifications.WIB)
            # Send at 23:59 — only once per day
            if now.hour == 23 and now.minute == 59 and now.date() != last_sent_date:
                env = load_env()
                admin_ids = env.get("admin_chat_ids", [])
                if not admin_ids:
                    logger.warning("[scheduler] No admin chat IDs configured for daily report")
                else:
                    records = performance_tracker.get_recent_uploads(limit=500)
                    text = notifications.render_daily_report(records)
                    for admin_id in admin_ids:
                        try:
                            await notifications.send_notification(
                                app.bot,
                                chat_id=admin_id,
                                text=text,
                            )
                            logger.info(f"[scheduler] Daily report sent to {admin_id}")
                        except Exception as e:
                            logger.error(f"[scheduler] Failed to send daily report to {admin_id}: {e}")
                    last_sent_date = now.date()
        except Exception as e:
            logger.error(f"[scheduler] Daily report error: {e}")
        # Check every minute
        await asyncio.sleep(60)


async def cmd_health(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Full health check."""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Admin only.")
        return

    checks = []

    # Memory
    can, mem = monitor.check_memory_available(min_mb=800)
    checks.append(f"{'✅' if can else '❌'} Memory: {mem['available_mb']:.0f}MB available")

    # Disk
    import shutil
    disk = shutil.disk_usage("/")
    disk_free_gb = disk.free / 1024 / 1024 / 1024
    checks.append(f"{'✅' if disk_free_gb > 1 else '❌'} Disk: {disk_free_gb:.1f}GB free")

    # Whisper — verify module is installed without importing it (faster)
    import importlib.util
    if importlib.util.find_spec("faster_whisper") is not None:
        checks.append("✅ Whisper: importable")
    else:
        checks.append("❌ Whisper: not installed")

    # LLM env
    env = load_env()
    if env["llm_base_url"] and env["llm_api_key"]:
        checks.append("✅ LLM: configured")
    else:
        checks.append("❌ LLM: missing LLM_BASE_URL or LLM_API_KEY")

    # Telegram bot token
    if env["clip_bot_token"]:
        checks.append("✅ Telegram: configured")
    else:
        checks.append("❌ Telegram: missing CLIP_BOT_TOKEN")

    # YouTube cookies (optional) — also validate auth
    cookies_path = PROJECT_ROOT / "credentials" / "youtube_cookies.txt"
    if cookies_path.exists():
        if downloader._validate_cookies_has_auth(cookies_path):
            checks.append("✅ YouTube cookies: present + valid auth")
        else:
            checks.append("⚠️ YouTube cookies: present but MISSING auth session")
    else:
        checks.append("⚠️ YouTube cookies: missing (downloads may fail)")

    msg = "🏥 *Health Check*\n\n" + "\n".join(checks)
    await update.message.reply_text(msg, parse_mode="Markdown")


async def cmd_cookie(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Receive new YouTube cookies via file upload, text paste, or plain text message."""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Admin only.")
        return

    cookies_path = PROJECT_ROOT / "credentials" / "youtube_cookies.txt"

    def _looks_like_cookies(content: str) -> bool:
        """Detect Netscape cookie format."""
        if not content or len(content) < 50:
            return False
        return ("youtube.com" in content or ".youtube.com" in content) and (
            "TRUE" in content or "FALSE" in content
        )

    def _validate_cookies(content: str) -> tuple[bool, str]:
        """Basic validation: check critical cookies present.
        Accepts BOTH tab-separated and whitespace-separated Netscape format.
        Format: domain flag path secure expiry name value
        First 6 fields are space-or-tab separated; value can contain anything."""
        import re

        # Check critical cookie strings exist anywhere in content (loose check)
        loose_required = ["SID", "__Secure-1PSID", "__Secure-3PSID", "HSID", "SSID", "APISID"]
        loose_missing = [c for c in loose_required if c not in content]
        if len(loose_missing) >= 4:
            return False, f"Missing critical cookies: {', '.join(loose_missing[:5])}"

        # Parse cookie lines — Netscape format has 7 fields: domain flag path
        # secure expiry name value. First 6 are no-space tokens; value is rest.
        cookie_re = re.compile(
            r"^(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(.*?)\s*$"
        )
        cookie_lines = []
        names_found = set()
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            m = cookie_re.match(stripped)
            if m:
                domain, flag, path, secure, expiry, name, value = m.groups()
                cookie_lines.append(stripped)
                names_found.add(name)
        if len(cookie_lines) < 5:
            return False, f"Only {len(cookie_lines)} cookie lines (expected 15+)"
        # Check critical cookies present by NAME (column 5 in Netscape format)
        missing_names = [
            c for c in ["SID", "HSID", "SSID", "APISID"] if c not in names_found
        ]
        if missing_names:
            return (
                True,
                f"{len(cookie_lines)} cookies, missing: {', '.join(missing_names)}",
            )
        return True, f"{len(cookie_lines)} cookies, {len(content)} chars"

    async def _save_and_confirm(content: str, source: str):
        """Save cookies and send rich confirmation."""
        try:
            cookies_path.parent.mkdir(parents=True, exist_ok=True)
            cookies_path.write_text(content)

            size_kb = cookies_path.stat().st_size / 1024
            valid, info = _validate_cookies(content)
            status_icon = "✅" if valid else "⚠️"
            await update.message.reply_text(
                f"{status_icon} *Cookies updated!* ({source})\n\n"
                f"Path: `{cookies_path}`\n"
                f"Size: {size_kb:.1f}KB\n"
                f"Validation: {info}\n"
                f"Saved: just now\n\n"
                f"{'Now YouTube downloads will use these cookies.' if valid else '⚠️ Cookies may not work — check format.'}",
                parse_mode="Markdown",
            )
        except Exception as e:
            await update.message.reply_text(f"❌ Save failed: {e}")

    # Case 1: User uploaded cookies as document (validate BEFORE overwrite!)
    if update.message.document:
        doc = update.message.document
        if not doc.file_name.endswith(".txt"):
            await update.message.reply_text(
                "❌ File harus .txt (Netscape cookies format)\n"
                f"Got: `{doc.file_name}`"
            )
            return
        try:
            status_msg = await update.message.reply_text("⏳ Downloading cookies file...")
            file = await context.bot.get_file(doc.file_id)
            # Download to temp path first for validation
            import tempfile
            tmp_fd, tmp_path = tempfile.mkstemp(suffix=".txt")
            os.close(tmp_fd)
            await file.download_to_drive(tmp_path)
            content = Path(tmp_path).read_text()
            os.unlink(tmp_path)
            await status_msg.delete()
            # Validate before overwriting
            valid, info = _validate_cookies(content)
            if not valid:
                await update.message.reply_text(
                    f"❌ Cookies invalid, NOT saved.\nValidation: {info}\n\n"
                    f"Pastikan kamu login ke YouTube dan export cookies dengan "
                    f"ekstensi 'Get cookies.txt LOCALLY'."
                )
                return
            await _save_and_confirm(content, f"file: {doc.file_name}")
        except Exception as e:
            await update.message.reply_text(f"❌ Download failed: {e}")
        return

    # Case 2: Command + text in same message (/cookie <cookies>)
    text = update.message.text or ""
    # Strip /cookie command if present
    if text.startswith("/cookie"):
        text = text[len("/cookie") :].strip()
    if text and _looks_like_cookies(text):
        await _save_and_confirm(text, "pasted text")
        return

    # Case 3: Just /cookie command, show current status + how-to
    import time

    if cookies_path.exists():
        size_kb = cookies_path.stat().st_size / 1024
        mtime = cookies_path.stat().st_mtime
        age_hours = (time.time() - mtime) / 3600
        try:
            content = cookies_path.read_text()
            valid, info = _validate_cookies(content)
            status_icon = "✅" if valid else "⚠️"
        except Exception:
            status_icon = "⚠️"
            info = "could not read file"
        status = (
            f"🍪 *YouTube Cookies Status*\n\n"
            f"{status_icon} Path: `{cookies_path}`\n"
            f"Size: {size_kb:.1f}KB\n"
            f"Age: {age_hours:.1f} hours\n"
            f"Validation: {info}\n\n"
            f"*Cara update:*\n"
            f"• Upload file .txt sebagai document\n"
            f"• Paste cookies text (auto-detect, no /cookie needed)\n"
            f"• Kirim `/cookie` lalu paste di pesan yang sama"
        )
    else:
        status = (
            f"🍪 *YouTube Cookies Status*\n\n"
            f"❌ No cookies file found\n\n"
            f"*Cara set:*\n"
            f"• Upload file `cookies.txt` sebagai document\n"
            f"• Paste cookies text langsung di chat (auto-detect)\n"
            f"• Manual: `nano ~/clip-bot/credentials/youtube_cookies.txt`"
        )
    await update.message.reply_text(status, parse_mode="Markdown")


async def cmd_clean(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Hapus temp files. /clean (all) or /clean <minutes> (only files older than N minutes)."""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Admin only.")
        return

    args = context.args
    if args and args[0] in ["all", "now", "0"]:
        older_than = 0
        scope = "ALL temp files"
    elif args and args[0].isdigit():
        older_than = int(args[0])
        scope = f"files older than {older_than} minutes"
    else:
        older_than = 0
        scope = "ALL temp files"

    try:
        result = processor.manual_cleanup_temp(older_than_minutes=older_than)
        await update.message.reply_text(
            f"🧹 *Cleanup Complete*\n\n"
            f"Scope: {scope}\n"
            f"Deleted: {result['deleted']} files\n"
            f"Freed: {result['freed_mb']}MB\n"
            f"Errors: {result['errors']}",
            parse_mode="Markdown",
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Cleanup failed: {e}")


async def cmd_upload_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle upload button presses from inline keyboard."""
    query = update.callback_query
    await query.answer()

    if not query.data or not query.data.startswith("upload:"):
        return

    parts = query.data.split(":")
    if len(parts) < 3:
        return

    _, upload_key, action = parts[:3]
    clip_n = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else None

    pending = _get_pending(upload_key)
    if not pending:
        await query.edit_message_text("⏳ Upload data sudah kadaluarsa. Proses ulang videonya.")
        return

    clips = pending.get("clips", [])

    # Cancel auto-upload timer if user pressed a button
    if upload_key in _auto_upload_timers:
        _auto_upload_timers[upload_key].cancel()
        del _auto_upload_timers[upload_key]
        logger.info(f"[bot] Auto-upload timer cancelled for {upload_key} (user pressed button)")

    if action == "all":
        target_clips = clips
    else:
        target_clips = [c for c in clips if c.get("clip") == clip_n]

    if not target_clips:
        await query.edit_message_text("❌ Clip tidak ditemukan.")
        return

    await query.edit_message_text(f"⏳ Mengupload {len(target_clips)} clip...")

    for clip_data in target_clips:
        local_path = clip_data.get("local_path", "")
        title = clip_data.get("title", "Untitled")
        clip_i = clip_data.get("clip", "?")

        if not Path(local_path).exists():
            await update.effective_message.reply_text(f"❌ Clip {clip_i}: file tidak ditemukan.")
            continue

        try:
            loop = asyncio.get_running_loop()
            title_data = clip_data.get("title_data", {})
            description = title_data.get("caption", title)
            hashtags = title_data.get("hashtags", [])
            upload_result = await loop.run_in_executor(
                None,
                upload_youtube_shorts,
                local_path,
                title,
                description,
                hashtags,
            )
            if upload_result.get("status") == "uploaded":
                video_url = upload_result.get("url", "")
                await update.effective_message.reply_text(
                    f"✅ *Clip {clip_i} uploaded!*\n📺 [YouTube]({video_url})",
                    parse_mode="Markdown",
                )
                performance_tracker.record_upload(upload_result, clip_data.get("clip_info"))
                seo_history.record_seo(title, description, hashtags, clip_data.get("clip_info"))
            else:
                err = upload_result.get("reason", "Unknown")
                await update.effective_message.reply_text(f"❌ *Clip {clip_i}* upload gagal: {err}", parse_mode="Markdown")
        except Exception as e:
            logger.error(f"[bot] Upload callback failed for clip {clip_i}: {e}")
            await update.effective_message.reply_text(f"❌ Clip {clip_i}: {e}")

    if action == "all":
        _remove_pending(upload_key)
    else:
        pending["clips"] = [c for c in clips if c.get("clip") != clip_n]
        if pending["clips"]:
            keyboard = []
            for u in pending["clips"]:
                c_n = u.get("clip", "?")
                cb_data = f"upload:{upload_key}:clip:{c_n}"
                keyboard.append([InlineKeyboardButton(f"📤 Upload Clip {c_n}", callback_data=cb_data)])
            if len(pending["clips"]) > 1:
                keyboard.append([InlineKeyboardButton("📤 Upload All", callback_data=f"upload:{upload_key}:all")])
            await update.effective_message.reply_text(
                "📤 *Sisa clip yang bisa diupload:*\nTekan tombol untuk upload manual ke YouTube.",
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard),
            )
        else:
            _remove_pending(upload_key)


async def handle_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """If user sends a URL directly, treat as /clip command.
    If user pastes cookies text, treat as /cookie command.
    """
    text = (update.message.text or "").strip()
    if not text:
        return

    # Detect cookies paste (Netscape format with youtube.com + tab-separated fields)
    if (
        "youtube.com" in text or ".youtube.com" in text
    ) and ("TRUE" in text or "FALSE" in text) and len(text) > 100 and "\t" in text:
        await cmd_cookie(update, context)
        return

    # Otherwise treat as YouTube URL
    if downloader.is_valid_youtube_url(text):
        context.args = [text]
        await cmd_clip(update, context)
    else:
        # Plain text that doesn't match URL or cookies — give hint
        await update.message.reply_text(
            "ℹ️ Bot ini nerima:\n"
            "• YouTube URL → langsung process\n"
            "• File .txt atau paste cookies → update YouTube cookies\n"
            "• Commands: /start /help /clip /cookie /clean /status /learn\n"
            "• /clip --now <url> → Upload all immediately (skip schedule)"
        )


# ============================================================================
# Main
# ============================================================================

def main():
    env = load_env()
    if not env["clip_bot_token"]:
        logger.error("CLIP_BOT_TOKEN not set in .env")
        logger.info("Copy .env.example to .env and fill in CLIP_BOT_TOKEN")
        sys.exit(1)

    # === Conflict guard: detect & prevent duplicate instances ===
    import fcntl

    lock_path = PROJECT_ROOT / ".bot.lock"
    try:
        lock_fd = open(lock_path, "w")
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock_fd.write(f"{os.getpid()}\n")
        lock_fd.flush()
        logger.info(f"🔒 Acquired bot lock: {lock_path} (PID {os.getpid()})")
    except (IOError, OSError):
        # Lock held by another process — refuse to start
        try:
            existing_pid = lock_path.read_text().strip()
        except Exception:
            existing_pid = "unknown"
        logger.error(
            f"❌ Another bot instance is running (PID {existing_pid}). "
            f"Refusing to start duplicate to avoid Conflict errors."
        )
        logger.error(f"   Lock file: {lock_path}")
        logger.error(f"   To force-restart, run: rm {lock_path}")
        sys.exit(1)

    logger.info("=" * 60)
    logger.info("🎬 Clip-Bot Starting...")
    logger.info(f"Memory: {monitor.get_memory_info()['available_mb']:.0f}MB available")
    logger.info("Mode: Process-on-demand (no scheduler, no daily limit)")
    logger.info("=" * 60)

    # Build application
    async def _post_shutdown(app):
        try:
            lock_fd.close()
            lock_path.unlink(missing_ok=True)
            logger.info(f"🔓 Released bot lock: {lock_path}")
        except Exception as e:
            logger.warning(f"Could not release lock: {e}")

    # Bot command definitions for popup menu (when user types "/")
    bot_commands = [
        BotCommand("start", "Welcome & available commands"),
        BotCommand("clip", "Process YouTube URL (use --now for immediate)"),
        BotCommand("batch", "Process multiple videos (up to 5)"),
        BotCommand("queue", "Check waiting queue status"),
        BotCommand("status", "Check bot status & performance"),
        BotCommand("report", "Show daily processing report"),
        BotCommand("help", "Show this help"),
        BotCommand("cookie", "Update YouTube cookies (admin)"),
        BotCommand("clean", "Hapus temporary files (admin)"),
        BotCommand("memory", "Memory usage stats (admin)"),
        BotCommand("health", "Full system health check (admin)"),
        BotCommand("learn", "Performance analysis & recommendations (admin)"),
        BotCommand("admin", "Show admin commands (admin)"),
    ]


    async def _post_init(app):
        try:
            await app.bot.set_my_commands(bot_commands)
            logger.info("✅ Bot commands registered for popup menu")
        except Exception as e:
            logger.warning(f"Failed to set bot commands: {e}")
        # Start daily report scheduler
        try:
            app.create_task(_daily_report_scheduler(app))
            logger.info("📅 Daily report scheduler started")
        except Exception as e:
            logger.warning(f"Failed to start daily report scheduler: {e}")

    app = (
        Application.builder()
        .token(env["clip_bot_token"])
        .post_init(_post_init)
        .post_shutdown(_post_shutdown)
        .build()
    )
    _set_app(app)

    # Register command handlers
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("clip", cmd_clip))
    app.add_handler(CommandHandler("batch", cmd_batch))
    app.add_handler(CommandHandler("queue", cmd_queue))
    app.add_handler(CommandHandler("cookie", cmd_cookie))
    app.add_handler(CommandHandler("clean", cmd_clean))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("report", cmd_report))
    app.add_handler(CommandHandler("admin", cmd_help_admin))
    app.add_handler(CommandHandler("memory", cmd_memory))
    app.add_handler(CommandHandler("health", cmd_health))
    app.add_handler(CommandHandler("learn", cmd_learn))

    # Catch URLs sent as plain text (also handles plain-text cookies)
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_url))

    # Handle inline keyboard callbacks for manual upload
    app.add_handler(CallbackQueryHandler(cmd_upload_callback, pattern=r"^upload:"))

    # Register shutdown handler to release lock (via builder)
    # Note: post_shutdown handler is set via ApplicationBuilder below

    logger.info("✅ Bot ready. Press Ctrl+C to stop.")

    from telegram.error import Conflict as TelegramConflict
    import asyncio

    async def _run_polling_with_retry():
        await app.initialize()
        await app.start()
        max_retries = 20
        retry_delay = 10
        for attempt in range(max_retries):
            try:
                await app.updater.start_polling()
                logger.info("[bot] Polling started successfully")
                # Keep running until stopped
                while True:
                    await asyncio.sleep(60)
            except TelegramConflict as e:
                logger.warning(f"[bot] Conflict error (attempt {attempt+1}/{max_retries}): {e}. "
                              f"Retrying in {retry_delay}s...")
                await asyncio.sleep(retry_delay)
                continue
            except asyncio.CancelledError:
                logger.info("[bot] Polling cancelled")
                break
            except Exception as e:
                logger.error(f"[bot] Polling error: {e}")
                raise
        logger.warning(f"[bot] Stopped after {max_retries} retries")
        await app.updater.stop()
        await app.stop()
        await app.shutdown()

    try:
        asyncio.run(_run_polling_with_retry())
    except KeyboardInterrupt:
        logger.info("[bot] Stopped by user (Ctrl+C)")

    # Belt-and-suspenders: also release lock on any exit path
    try:
        lock_fd.close()
        lock_path.unlink(missing_ok=True)
    except Exception:
        pass


if __name__ == "__main__":
    main()
