"""
processor.py — Main pipeline orchestrator
Combines: download → transcribe → quality gate → clip selection → title gen → process → upload
"""
import os
import logging
import time as time_module
from pathlib import Path
from datetime import datetime, timezone, timedelta

import downloader
import whisper_runner
import ai_analyzer
import video_editor
import seo_history
import notifications
from uploaders import upload_youtube_shorts
import monitor
import performance_tracker
from config_loader import load_config

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).parent


def process_video(url: str, chat_id: int = None, schedule_mode: str = "scheduled", clip_indices: list = None, auto_cleanup: bool = True, process_only: bool = False) -> dict:
    """
    Full pipeline: download → transcribe → quality gate → select → title → cut → upload.

    schedule_mode:
      - "immediate": upload all clips right away (old behavior)
      - "scheduled": use LLM to determine optimal posting schedule, space uploads

    auto_cleanup: if True, delete temp files after processing. Set False when
                  caller (e.g. bot.py) wants to send files to user first.

    process_only: if True, skip upload step — clips are cut+captioned but NOT uploaded.
                  Useful for manual review + upload via Telegram buttons.
    """
    wib = timezone(timedelta(hours=7))
    result = {
        "url": url,
        "started_at": datetime.now(wib).isoformat(),
        "stages": {},
    }

    # ===== PRE-CHECKS =====
    cfg = load_config()

    # Memory check
    min_ram = cfg.get("memory", {}).get("min_available_ram_mb", 800)
    can_proceed, mem_info = monitor.check_memory_available(min_ram)
    result["stages"]["precheck_memory"] = mem_info
    if not can_proceed:
        result["status"] = "aborted"
        result["error"] = f"Insufficient memory: {mem_info['available_mb']:.0f}MB"
        return result

    # Temp dir check
    temp_max = cfg.get("memory", {}).get("temp_dir_max_size_mb", 5120)
    temp_ok, temp_size = monitor.check_temp_dir_size(temp_max)
    result["stages"]["precheck_temp"] = {"size_mb": temp_size, "ok": temp_ok}
    if not temp_ok:
        monitor.cleanup_temp_dir(max_age_minutes=30)

    # ===== STEP 1: Get video info =====
    print(f"\n▰▰▰▰▰▰▰▰ STEP 1/6: Get video info", flush=True)
    logger.info(f"[process] Step 1: Get video info — {url}")
    try:
        video_meta = downloader.get_video_info(url)
        result["video_meta"] = video_meta
        result["stages"]["info"] = "ok"
        title = video_meta.get("title", "(no title)")[:60]
        duration = video_meta.get("duration_seconds", 0)
        print(f"   ✓ Title: {title}", flush=True)
        print(f"   ✓ Duration: {duration}s", flush=True)
    except Exception as e:
        result["status"] = "failed"
        result["error"] = f"Failed to get video info: {e}"
        logger.error(f"[process] {result['error']}")
        return result

    # ===== STEP 2: Download =====
    print(f"\n▰▰▰▰▰▰▰▰ STEP 2/6: Download", flush=True)
    logger.info(f"[process] Step 2: Download")
    try:
        video_path = downloader.download_video(url)
        result["video_path"] = video_path
        result["stages"]["download"] = "ok"

        # Log file quality metrics
        vp = Path(video_path)
        file_size_mb = vp.stat().st_size / (1024 * 1024) if vp.exists() else 0
        print(f"   ✓ File size: {file_size_mb:.1f}MB", flush=True)
        if file_size_mb < 5:
            print(f"   ⚠ File sangat kecil — kemungkinan resolusi rendah. Coba /cookie untuk auth.", flush=True)

        # Fix #6: Reject if source resolution too low BEFORE transcription (saves ~3-7 min of Whisper)
        try:
            from video_editor import get_video_dimensions
            src_w, src_h = get_video_dimensions(video_path)
            gate_cfg = cfg.get("quality_gate", {})
            min_source_height = gate_cfg.get("min_source_height", 360)
            if src_h and src_h < min_source_height:
                msg = (f"Source resolution terlalu rendah ({src_h}p). "
                       f"Minimum required: {min_source_height}p. Upscaling dari {src_h}p → 1080p = blur parah. "
                       f"Fix #1: pastikan cookies YouTube valid untuk dapat stream HD.")
                print(f"   ⛔ {msg}", flush=True)
                logger.warning(f"[process] SKIP: {msg}")
                result["status"] = "skipped"
                result["reason"] = f"source_resolution_too_low:{src_h}p"
                result["stages"]["resolution_check"] = "skipped"
                if auto_cleanup:
                    try:
                        os.remove(video_path)
                    except OSError:
                        pass
                return result
            result["stages"]["resolution_check"] = f"ok_{src_h}p"
            video_meta["resolution_height"] = src_h
            video_meta["width"] = src_w
            print(f"   ✓ Resolution: {src_w}x{src_h}", flush=True)
        except Exception as dim_err:
            logger.debug(f"[process] Could not detect source dimensions: {dim_err}")

        # Memory check after download
        can_proceed, mem_info = monitor.check_memory_available(min_ram)
        result["stages"]["post_download_memory"] = mem_info
        if not can_proceed:
            result["status"] = "aborted"
            result["error"] = f"Memory exhausted after download: {mem_info['available_mb']:.0f}MB"
            return result
    except Exception as e:
        result["status"] = "failed"
        result["error"] = f"Download failed: {e}"
        logger.error(f"[process] {result['error']}")
        return result

    # ===== STEP 3: Transcribe =====
    print(f"\n▰▰▰▰▰▰▰▰ STEP 3/6: Transcribe (Whisper)", flush=True)
    logger.info(f"[process] Step 3: Whisper transcription")
    try:
        segments = whisper_runner.transcribe(video_path)
        transcript_text = whisper_runner.format_transcript_text(segments)
        result["segments_count"] = len(segments)
        result["stages"]["transcribe"] = "ok"
        print(f"   ✓ Got {len(segments)} segments", flush=True)

        # Fix #5: If transcript looks garbled (ASR error), retry with larger model before giving up
        garbled, reason = ai_analyzer.is_garbled_transcript(transcript_text)
        if garbled:
            logger.warning(f"[process] Transcript garbled ({reason}), retrying Whisper with 'small' model")
            print(f"   ⚠ Transcript looks garbled ({reason}), retrying with larger Whisper model...", flush=True)
            try:
                segments = whisper_runner.transcribe(video_path, model="small")
                transcript_text = whisper_runner.format_transcript_text(segments)
                garbled2, reason2 = ai_analyzer.is_garbled_transcript(transcript_text)
                if garbled2:
                    logger.warning(f"[process] Still garbled after small model ({reason2}), trying 'medium'")
                    print(f"   ⚠ Still garbled, last attempt with 'medium' model...", flush=True)
                    segments = whisper_runner.transcribe(video_path, model="medium")
                    transcript_text = whisper_runner.format_transcript_text(segments)
                else:
                    logger.info(f"[process] 'small' model produced usable transcript")
                result["stages"]["transcribe_retry"] = reason
            except Exception as retry_err:
                logger.warning(f"[process] Whisper retry failed: {retry_err} — continuing with original")

        # Memory check after transcription
        can_proceed, mem_info = monitor.check_memory_available(min_ram)
        result["stages"]["post_transcribe_memory"] = mem_info
        if not can_proceed:
            result["status"] = "aborted"
            result["error"] = "Memory exhausted after transcription"
            return result
    except Exception as e:
        result["status"] = "failed"
        result["error"] = f"Transcription failed: {e}"
        logger.error(f"[process] {result['error']}")
        return result

    # ===== STEP 3.5: Translation (Feature 1 — optional, configured under translation.enabled) =====
    tr_cfg = cfg.get("translation", {})
    if tr_cfg.get("enabled", False):
        print(f"\n▰▰▰▰▰▰▰▰ STEP 3.5: Translate → {tr_cfg.get('target_language', 'en')}", flush=True)
        logger.info(f"[process] Step 3.5: Translate to {tr_cfg.get('target_language')}")
        try:
            translated_segments = ai_analyzer.translate_segments(segments, target_language=tr_cfg.get("target_language"))
            if translated_segments and translated_segments[0].get("text") != segments[0].get("text"):
                segments = translated_segments
                transcript_text = whisper_runner.format_transcript_text(segments)
                result["stages"]["translate"] = f"ok→{tr_cfg.get('target_language')}"
                print(f"   ✓ Translated {len(segments)} segments", flush=True)
            else:
                result["stages"]["translate"] = "skipped_already_target_lang"
                print(f"   ⏭ Segments already in target language, no translation needed", flush=True)
        except Exception as tr_err:
            logger.warning(f"[process] Translation failed: {tr_err} — continuing with original")
            result["stages"]["translate"] = f"failed:{tr_err}"
    else:
        result["stages"]["translate"] = "disabled"

    # ===== STEP 4: Quality Gate =====
    print(f"\n▰▰▰▰▰▰▰▰ STEP 4/6: Quality gate (LLM)", flush=True)
    logger.info(f"[process] Step 4: Quality gate")
    gate_result = None
    try:
        gate_result = ai_analyzer.quality_gate(transcript_text, video_meta)
        result["quality_gate"] = gate_result
        result["stages"]["quality_gate"] = gate_result.get("decision")
        decision = gate_result.get("decision", "?")
        confidence = gate_result.get("confidence", 0)
        print(f"   ✓ Decision: {decision} (conf={confidence:.2f})", flush=True)

        if gate_result.get("decision") != "process":
            result["status"] = "skipped"
            result["reason"] = gate_result.get("reason", "Quality gate failed")
            logger.info(f"[process] Skipped: {result['reason']}")
            return result
    except Exception as e:
        logger.warning(f"[process] Quality gate failed: {e} — continuing anyway")
        result["stages"]["quality_gate"] = "error_continue"

    # Ensure gate_result has a value (used later for target_audience)
    if gate_result is None or not isinstance(gate_result, dict):
        gate_result = {"target_audience": "broad", "decision": "process"}

    # ===== STEP 5: Clip Selection =====
    print(f"\n▰▰▰▰▰▰▰▰ STEP 5/6: Clip selection (LLM)", flush=True)
    logger.info(f"[process] Step 5: Clip selection")
    try:
        clips = ai_analyzer.select_clips(segments)
        result["clips_selected"] = len(clips)
        result["clips"] = clips
        result["stages"]["clip_selection"] = f"{len(clips)} clips"
        print(f"   ✓ Selected {len(clips)} clips", flush=True)
        for i, c in enumerate(clips[:3]):
            print(f"     {i+1}. {c.get('start_seconds', 0):.1f}s-{c.get('end_seconds', 0):.1f}s score={c.get('overall_score', 0)}", flush=True)

        if not clips:
            logger.warning(f"[process] No clips selected despite force-min logic — this should not happen")
            result["status"] = "no_clips"
            result["reason"] = "No clips could be extracted"
            return result
    except Exception as e:
        result["status"] = "failed"
        result["error"] = f"Clip selection failed: {e}"
        logger.error(f"[process] {result['error']}")
        return result

    # ===== STEP 6: Process clips (cut + caption) without uploading =====
    max_clips = min(len(clips), 3)

    # If specific clip indices requested, filter to only those
    if clip_indices:
        selected = []
        for idx in clip_indices:
            if 1 <= idx <= max_clips:
                selected.append(clips[idx - 1])
        if selected:
            clips = selected
            max_clips = len(selected)
            logger.info(f"[process] User requested clips {clip_indices}, processing {len(selected)} clips")

    processed_clips = []

    for i, clip in enumerate(clips[:max_clips]):
        print(f"\n▰▰▰▰▰▰▰▰ STEP 6.{i+1}/{max_clips}: Cut + caption clip {i+1}", flush=True)
        logger.info(f"[process] Step 6.{i+1}: Process clip {i+1}/{max_clips}")

        # Generate title for this clip
        try:
            title_data = ai_analyzer.generate_title(
                {
                    "topic": video_meta.get("title", ""),
                    "key_quote": clip.get("key_quote", ""),
                    "hook_strength": clip.get("hook_strength", 5),
                    "target_audience": gate_result.get("target_audience", "broad"),
                },
                platform="youtube_shorts",
            )
        except Exception as e:
            logger.warning(f"[process] Title generation failed: {e}")
            title_data = {
                "title_variants": [video_meta.get("title", "Untitled")[:60]],
                "caption": transcript_text[:200],
                "hashtags": ["#shorts", "#viral"],
                "thumbnail_text": "",
            }

        # Process video (cut + caption + resize + thumbnail)
        try:
            thumb_text = title_data.get("thumbnail_text", "")
            output_path = video_editor.process_clip(
                input_path=video_path,
                start_seconds=clip["start_seconds"],
                end_seconds=clip["end_seconds"],
                segments=segments,
                thumbnail_text=thumb_text,
            )
        except Exception as e:
            logger.error(f"[process] Clip {i+1} processing failed: {e}")
            processed_clips.append({
                "clip": i+1,
                "status": "processing_failed",
                "error": str(e),
                "title_data": title_data,
            })
            continue

        processed_clips.append({
            "clip": i+1,
            "status": "ready",
            "local_path": output_path,
            "title_data": title_data,
            "clip_info": {
                "topic": video_meta.get("title", ""),
                "key_quote": clip.get("key_quote", ""),
                "hook_strength": clip.get("hook_strength", 5),
                "target_audience": gate_result.get("target_audience", "broad"),
                "recommended_focus": gate_result.get("recommended_focus", "entertainment"),
                "duration_seconds": clip.get("duration_seconds", 0),
                "overall_score": clip.get("overall_score", 0),
            },
        })

    ready_clips = [c for c in processed_clips if c["status"] == "ready"]
    if not ready_clips:
        result["uploads"] = processed_clips
        result["status"] = "completed"
        result["completed_at"] = datetime.now(wib).isoformat()
        logger.info(f"[process] No clips ready for upload")
        return result

    # ===== PROCESS-ONLY MODE: skip upload, return ready clips =====
    if process_only:
        result["uploads"] = []
        for clip_data in ready_clips:
            clip_path = Path(clip_data["local_path"])
            file_size_mb = round(clip_path.stat().st_size / (1024 * 1024), 1) if clip_path.exists() else 0
            # Derive thumbnail path (used by notifications module)
            thumb_path = str(clip_path).replace("_final_", "_thumb_").replace(".mp4", ".jpg")
            thumb_path = thumb_path if os.path.exists(thumb_path) else None
            result["uploads"].append({
                "clip": clip_data["clip"],
                "status": "ready_for_upload",
                "local_path": clip_data["local_path"],
                "title": clip_data["title_data"]["title_variants"][0],
                "file_size_mb": file_size_mb,
                "clip_info": clip_data.get("clip_info", {}),
                "title_data": clip_data.get("title_data", {}),
                "thumbnail_path": thumb_path,
            })
        result["status"] = "completed"
        result["process_only"] = True
        result["completed_at"] = datetime.now(wib).isoformat()
        print(f"\n   ✓ {len(ready_clips)} clips ready for manual upload", flush=True)
        logger.info(f"[process] Process-only mode: {len(ready_clips)} clips ready for upload")

        # Skip auto-cleanup in process_only mode (files needed for upload)
        if auto_cleanup:
            result["cleanup"] = "skipped (process_only mode)"
        return result

    # ===== STEP 7: Determine posting schedule =====
    uploads = []
    first_clip_info = ready_clips[0]["clip_info"]

    if schedule_mode == "immediate":
        # Upload all immediately with no delay
        schedule = {
            "strategy": "immediate",
            "first_clip_delay_hours": 0,
            "gap_between_clips_hours": 0,
            "schedule_summary": "All clips uploaded immediately",
            "reasoning": "User requested immediate upload",
        }
        print(f"\n▰▰▰▰▰▰▰▰ STEP 7: Immediate upload mode", flush=True)
    else:
        # Use LLM to determine optimal schedule
        print(f"\n▰▰▰▰▰▰▰▰ STEP 7: Determining optimal posting schedule (LLM)", flush=True)
        logger.info(f"[process] Step 7: Posting strategy (LLM)")
        try:
            wib_now = datetime.now(wib)
            current_time_str = wib_now.strftime("%A %H:%M")
            schedule = ai_analyzer.determine_posting_schedule(
                clip_info=first_clip_info,
                clips_count=len(ready_clips),
                current_time_wib=current_time_str,
            )
        except Exception as e:
            logger.warning(f"[process] Posting strategy failed: {e} — using default spacing")
            ps_cfg = cfg.get("posting_strategy", {})
            default_gap = ps_cfg.get("min_hours_between_same_platform_posts", 4)
            schedule = {
                "strategy": "spread",
                "first_clip_delay_hours": 0,
                "gap_between_clips_hours": default_gap,
                "schedule_summary": f"Upload {len(ready_clips)} clips with {default_gap}h gap",
                "reasoning": "Fallback: LLM unavailable",
            }

    result["schedule"] = schedule
    gap_hours = schedule.get("gap_between_clips_hours", 0)

    # ===== STEP 8: Upload with scheduled delays =====
    print(f"\n▰▰▰▰▰▰▰▰ STEP 8: Upload {len(ready_clips)} clips", flush=True)
    logger.info(f"[process] Step 8: Upload ({schedule.get('strategy', 'unknown')})")

    # Clip 1 always uploads immediately. Remaining clips spaced by gap_hours.
    # Max wait per clip capped at 1h to avoid blocking the bot too long.
    max_wait_seconds = 3600

    for idx, clip_data in enumerate(ready_clips):
        if idx > 0 and gap_hours > 0:
            wait_seconds = min(gap_hours * 3600, max_wait_seconds)
            if wait_seconds > 0:
                print(f"   ⏳ Spacing: waiting {wait_seconds//60}min before clip {clip_data['clip']}...", flush=True)
                logger.info(f"[process] Waiting {wait_seconds//60}min before clip {clip_data['clip']} upload")
                time_module.sleep(wait_seconds)

        # Attach file metadata for downstream (quality checks, etc.)
        clip_path = Path(clip_data["local_path"])
        file_size_mb = round(clip_path.stat().st_size / (1024 * 1024), 1) if clip_path.exists() else 0
        # Derive thumbnail path (used by notifications module)
        thumb_path = str(clip_path).replace("_final_", "_thumb_").replace(".mp4", ".jpg")
        thumb_path = thumb_path if os.path.exists(thumb_path) else None

        # Upload to YouTube
        i = clip_data["clip"] - 1
        try:
            print(f"\n   Uploading clip {clip_data['clip']}...", flush=True)
            upload_result = upload_youtube_shorts(
                video_path=clip_data["local_path"],
                title=clip_data["title_data"]["title_variants"][0],
                description=clip_data["title_data"].get("caption", ""),
                tags=clip_data["title_data"].get("hashtags", []),
            )
            upload_result["clip"] = clip_data["clip"]
            upload_result["title"] = clip_data["title_data"]["title_variants"][0]
            upload_result["local_path"] = clip_data["local_path"]
            upload_result["file_size_mb"] = file_size_mb
            upload_result["clip_info"] = clip_data.get("clip_info", {})
            upload_result["title_data"] = clip_data.get("title_data", {})
            upload_result["thumbnail_path"] = thumb_path
            uploads.append(upload_result)

            # Track performance + SEO history
            performance_tracker.record_upload(upload_result, clip_data.get("clip_info"))
            if upload_result.get("status") == "uploaded":
                seo_history.record_seo(
                    title=upload_result["title"],
                    description=clip_data["title_data"].get("caption", ""),
                    tags=clip_data["title_data"].get("hashtags", []),
                    clip_info=clip_data.get("clip_info", {}),
                )
        except Exception as e:
            logger.error(f"[process] Upload failed for clip {clip_data['clip']}: {e}")
            uploads.append({
                "clip": clip_data["clip"],
                "status": "upload_failed",
                "error": str(e),
                "local_path": clip_data["local_path"],
                "title": clip_data["title_data"]["title_variants"][0],
                "file_size_mb": file_size_mb,
                "clip_info": clip_data.get("clip_info", {}),
                "title_data": clip_data.get("title_data", {}),
                "thumbnail_path": thumb_path,
            })

    result["uploads"] = uploads
    result["status"] = "completed"
    result["completed_at"] = datetime.now(wib).isoformat()
    logger.info(f"[process] DONE: {len(uploads)} uploads for {url[:50]}")

    # ===== AUTO-CLEANUP: Hapus semua temp files setelah upload selesai =====
    if auto_cleanup:
        try:
            cfg = load_config()
            cleanup_enabled = cfg.get("storage", {}).get("cleanup_after_success", True)
            if cleanup_enabled:
                print(f"\n▰▰▰▰▰▰▰▰ CLEANUP: Removing temp files", flush=True)
                cleanup_video_files(video_path, uploads)
                result["cleanup"] = "completed"
            else:
                result["cleanup"] = "skipped"
        except Exception as e:
            logger.warning(f"[process] Cleanup failed: {e}")
            result["cleanup"] = f"error: {e}"
    else:
        result["cleanup"] = "deferred (bot will handle)"

    return result


def cleanup_video_files(video_path: str, uploads: list) -> dict:
    """Delete downloaded video + processed clip files after upload completes."""
    deleted = []
    errors = []

    # 1. Hapus original video
    try:
        vp = Path(video_path)
        if vp.exists():
            size_mb = vp.stat().st_size / 1024 / 1024
            vp.unlink()
            deleted.append({"file": str(vp), "size_mb": round(size_mb, 2)})
            print(f"   ✓ Deleted source: {vp.name} ({size_mb:.1f}MB)", flush=True)
    except Exception as e:
        errors.append(f"source: {e}")

    # 2. Hapus semua processed clip files
    for upload in uploads:
        local_path = upload.get("local_path")
        if local_path:
            try:
                lp = Path(local_path)
                if lp.exists():
                    size_mb = lp.stat().st_size / 1024 / 1024
                    lp.unlink()
                    deleted.append({"file": str(lp), "size_mb": round(size_mb, 2)})
                    print(f"   ✓ Deleted clip: {lp.name} ({size_mb:.1f}MB)", flush=True)
            except Exception as e:
                errors.append(f"clip {local_path}: {e}")

    # 3. Hapus transcript JSON (kalau ada)
    try:
        transcript_path = Path(video_path).with_suffix(".json")
        if transcript_path.exists():
            transcript_path.unlink()
            deleted.append({"file": str(transcript_path), "size_mb": 0})
            print(f"   ✓ Deleted transcript: {transcript_path.name}", flush=True)
    except Exception:
        pass

    total_mb = sum(d.get("size_mb", 0) for d in deleted)
    print(f"   ✓ Total freed: {total_mb:.1f}MB", flush=True)
    return {"deleted": len(deleted), "errors": len(errors), "freed_mb": round(total_mb, 2)}


def manual_cleanup_temp(older_than_minutes: int = 0) -> dict:
    """Hapus semua file di temp/ directory (untuk /clean command)."""
    cfg = load_config()
    temp_dir_str = cfg.get("storage", {}).get("temp_dir", "temp")
    temp_dir = Path(temp_dir_str).expanduser()
    if not temp_dir.exists():
        return {"deleted": 0, "errors": 0, "freed_mb": 0}

    deleted = 0
    errors = 0
    freed_bytes = 0

    for fp in temp_dir.rglob("*"):
        if fp.is_file():
            try:
                if older_than_minutes > 0:
                    import time
                    age_min = (time.time() - fp.stat().st_mtime) / 60
                    if age_min < older_than_minutes:
                        continue
                size = fp.stat().st_size
                fp.unlink()
                deleted += 1
                freed_bytes += size
            except Exception:
                errors += 1

    # Remove empty subdirs
    for d in temp_dir.rglob("*"):
        if d.is_dir() and not any(d.iterdir()):
            try:
                d.rmdir()
            except Exception:
                pass

    freed_mb = round(freed_bytes / 1024 / 1024, 2)
    return {"deleted": deleted, "errors": errors, "freed_mb": freed_mb}


def format_result_for_telegram(result: dict) -> str:
    """Format processing result as a richly-formatted Telegram message.

    Backward-compatible wrapper that delegates to notifications module
    (which uses HTML formatting instead of Markdown). Returns plain text
    body suitable for Telegram send_message(text=...).

    For photo-with-caption messages, call notifications.render_from_result()
    directly — it returns {"text": ..., "thumbnail_path": ...}.
    """
    return notifications.render_from_result(result).get("text", "")
