"""
video_editor.py — ffmpeg-based video processing
- Cut clips
- Add captions (auto-generated from transcript)
- Smart zoom to 9:16 with face tracking
- Generate clickbait thumbnails
- Transformative edits (compliance with copyright guidelines)
"""
import os
import time as time_module
import random
import logging
import subprocess
import tempfile
from pathlib import Path
import numpy as np
from config_loader import load_config

# ClipViral Thumbnail System
try:
    from thumbnail_generator import ThumbnailGenerator
    from title_engine import TitleEngine
    THUMBNAIL_ENABLED = True
except ImportError as e:
    logging.warning(f"Thumbnail system not available: {e}")
    THUMBNAIL_ENABLED = False

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).parent
TEMP_DIR = PROJECT_ROOT / "temp"


def _run_ffmpeg(args: list) -> bool:
    """Run ffmpeg with args. Returns True if successful."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-y"] + args,
            capture_output=True,
            text=True,
            timeout=900,
        )
        if result.returncode != 0:
            logger.error(f"[ffmpeg] Failed: {result.stderr[-500:]}")
            return False
        return True
    except subprocess.TimeoutExpired:
        logger.error("[ffmpeg] Timeout after 900s")
        return False
    except Exception as e:
        logger.error(f"[ffmpeg] Error: {e}")
        return False


def _run_ffprobe(args: list) -> str:
    """Run ffprobe with args. Returns stdout."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet"] + args,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            logger.error(f"[ffprobe] Failed: {result.stderr[-300:]}")
            return ""
        return result.stdout.strip()
    except Exception as e:
        logger.error(f"[ffprobe] Error: {e}")
        return ""


def get_video_dimensions(input_path: str) -> tuple:
    """Get video width and height using ffprobe."""
    out = _run_ffprobe(["-v", "error", "-select_streams", "v:0",
                        "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", input_path])
    if out:
        parts = out.split(",")
        if len(parts) == 2:
            try:
                return int(parts[0]), int(parts[1])
            except ValueError:
                pass
    return 1920, 1080


def _pick_adaptive_bitrate(src_h: int, target_h: int) -> str:
    """Fix #3: Select bitrate based on source resolution and target output.

    Resolution tiers:
      - 1080p source → 1080p output: 8M (HD sharp)
      - 720p source → 1080p output (upscale 1.5x): 6M
      - 720p source → 720p output (native): 5M
      - 480p source → 720p output (upscale 1.5x): 3.5M
      - default fallback: 5M
    """
    cfg = load_config().get("video_editing", {}).get("video_bitrate", {})
    if isinstance(cfg, str):
        return cfg

    target_is_1080 = target_h >= 1440
    target_is_720 = 1200 <= target_h < 1440

    if src_h >= 1080 and target_is_1080:
        return cfg.get("1080p_from_1080p", "8M")
    if src_h >= 720 and target_is_1080:
        return cfg.get("1080p_from_720p", "6M")
    if src_h >= 720 and target_is_720:
        return cfg.get("720p_native", "5M")
    if src_h >= 480 and target_is_720:
        return cfg.get("720p_from_480p", "3.5M")
    return cfg.get("default", "5M")


def _parse_bitrate_to_bps(bitrate_str: str) -> int:
    """Convert '8M' → 8_000_000, '192k' → 192_000."""
    s = str(bitrate_str).strip().lower()
    if s.endswith("m"):
        return int(float(s[:-1]) * 1_000_000)
    if s.endswith("k"):
        return int(float(s[:-1]) * 1_000)
    return int(float(s))


def _get_available_ram_mb() -> float:
    """Get available RAM in MB."""
    try:
        import psutil
        return psutil.virtual_memory().available / (1024 * 1024)
    except ImportError:
        try:
            with open("/proc/meminfo") as f:
                for line in f:
                    if "MemAvailable" in line:
                        return int(line.split()[1]) / 1024
        except Exception:
            pass
        return 9999  # assume enough if can't check


def _pick_largest_face(faces: np.ndarray) -> tuple:
    """From OpenCV face detections, return (x, y, w, h) of the largest face."""
    if len(faces) == 0:
        return None
    areas = [w * h for (x, y, w, h) in faces]
    return faces[np.argmax(areas)]


def detect_face_center(input_path: str, start_seconds: float, end_seconds: float) -> tuple:
    """
    Detect face positions in the clip segment using OpenCV.
    Skips if RAM < 1GB to avoid OOM on weak VPS.
    Returns (center_x_ratio, center_y_ratio) normalized 0-1, or None if no faces found.
    """
    cfg = load_config().get("video_editing", {}).get("smart_crop", {})
    if not cfg.get("enabled", True):
        return None
    method = cfg.get("method", "face_detection")
    if method == "center":
        return None

    # Skip face detection on low-RAM systems (OpenCV + frame extraction is heavy)
    avail_ram = _get_available_ram_mb()
    if avail_ram < 1000:
        logger.info(f"[smart_crop] Skipping face detection — only {avail_ram:.0f}MB RAM available (need 1000MB)")
        return None

    interval = cfg.get("analyze_frame_interval", 2.0)

    try:
        import cv2
    except ImportError:
        logger.warning("[smart_crop] OpenCV not installed, fallback to center crop")
        return None

    face_cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    if not os.path.exists(face_cascade_path):
        logger.warning("[smart_crop] Haar cascade not found, fallback to center crop")
        return None

    try:
        face_cascade = cv2.CascadeClassifier(face_cascade_path)
    except Exception:
        return None

    duration = end_seconds - start_seconds
    if duration <= 0:
        return None

    num_samples = max(1, min(20, int(duration / interval)))
    sample_times = [start_seconds + (i * duration / max(1, num_samples - 1)) for i in range(num_samples)]

    all_centers = []
    all_weights = []
    orig_w, orig_h = None, None

    for t in sample_times:
        tmp = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
        tmp_path = tmp.name
        tmp.close()

        ok = _run_ffmpeg([
            "-ss", str(t),
            "-i", input_path,
            "-vframes", "1",
            "-q:v", "2",
            tmp_path,
        ])
        if not ok:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            continue

        try:
            frame = cv2.imread(tmp_path)
            if frame is None:
                continue
            if orig_w is None:
                orig_h, orig_w = frame.shape[:2]

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

            # Use adaptive min size: at least 5% of frame width, minimum 40px
            min_face = max(40, orig_w // 20, orig_h // 20)
            faces = face_cascade.detectMultiScale(
                gray, scaleFactor=1.1, minNeighbors=5, minSize=(min_face, min_face)
            )

            if len(faces) > 0:
                # Pick the LARGEST face (closest/most prominent), avoid small background faces
                best = _pick_largest_face(faces)
                if best is not None:
                    fx, fy, fw, fh = best
                    cx = (fx + fw / 2) / orig_w
                    cy = (fy + fh / 2) / orig_h
                    face_area_ratio = (fw * fh) / (orig_w * orig_h)
                    all_centers.append((cx, cy))
                    all_weights.append(face_area_ratio)
        except Exception as e:
            logger.debug(f"[smart_crop] Frame analysis error at {t}s: {e}")
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    if not all_centers:
        logger.info("[smart_crop] No faces detected, using center crop")
        return None

    # Weighted average: larger faces get more influence
    weights = np.array(all_weights)
    weights = weights / weights.sum()
    avg_cx = np.average([c[0] for c in all_centers], weights=weights)
    avg_cy = np.average([c[1] for c in all_centers], weights=weights)

    logger.info(f"[smart_crop] Detected face center at ({avg_cx:.2f}, {avg_cy:.2f}) from {len(all_centers)} samples (weighted)")
    return (avg_cx, avg_cy)


def cut_clip(
    input_path: str,
    start_seconds: float,
    end_seconds: float,
    output_path: str = None,
) -> str:
    """Cut a segment from video. Returns output path."""
    if output_path is None:
        video_id = Path(input_path).stem
        output_path = str(TEMP_DIR / f"{video_id}_cut_{int(start_seconds)}_{int(end_seconds)}.mp4")

    cfg = load_config().get("video_editing", {})
    enc_cfg = cfg.get("encoding", {})
    crf = enc_cfg.get("crf", 17)
    preset = enc_cfg.get("preset", "medium")

    # Fix #3: adaptive bitrate — for cut (no resize), use source resolution as proxy
    src_w, src_h = get_video_dimensions(input_path)
    video_bitrate = _pick_adaptive_bitrate(src_h, src_h)
    video_bitrate_bps = _parse_bitrate_to_bps(video_bitrate)
    maxrate_str = f"{int(video_bitrate_bps * 1.5 / 1_000_000)}M"
    bufsize_str = f"{int(video_bitrate_bps * 2 / 1_000_000)}M"

    args = [
        "-i", input_path,
        "-ss", str(start_seconds),
        "-to", str(end_seconds),
        "-c:v", "libx264",
        "-preset", preset,
        "-crf", str(crf),
        "-b:v", video_bitrate,
        "-maxrate", maxrate_str,
        "-bufsize", bufsize_str,
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        output_path,
    ]
    if _run_ffmpeg(args):
        return output_path
    raise RuntimeError(f"Failed to cut clip: {input_path}")


def generate_srt(segments: list, start_offset: float = 0, end_limit: float = None, max_words: int = 4) -> str:
    """Generate SRT subtitle file from segments (within clip time range)."""
    if not segments:
        return ""
    srt_lines = []
    srt_idx = 1

    for seg in segments:
        seg_start = seg.get("start", 0)
        seg_end = seg.get("end", 0)
        text = seg.get("text", "").strip()

        if end_limit is not None:
            if seg_start >= end_limit:
                break
        if seg_end <= start_offset:
            continue
        if seg_start >= (end_limit or float("inf")):
            continue

        clip_start = max(0, seg_start - start_offset)
        clip_end = min(
            seg_end - start_offset,
            (end_limit or seg_end) - start_offset,
        )

        def fmt_ts(t):
            h = int(t // 3600)
            m = int((t % 3600) // 60)
            s = int(t % 60)
            ms = int((t - int(t)) * 1000)
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

        words = text.split()
        chunks = []
        current = []
        for word in words:
            current.append(word)
            if len(current) >= max_words:
                chunks.append(" ".join(current))
                current = []
        if current:
            chunks.append(" ".join(current))

        for idx, chunk in enumerate(chunks):
            chunk_duration = clip_end - clip_start
            chunk_start = clip_start
            chunk_end = clip_end
            if len(chunks) > 1:
                chunk_dur = chunk_duration / len(chunks)
                chunk_start = clip_start + (idx * chunk_dur)
                chunk_end = clip_start + ((idx + 1) * chunk_dur)

            srt_lines.append(f"{srt_idx}")
            srt_lines.append(f"{fmt_ts(chunk_start)} --> {fmt_ts(chunk_end)}")
            srt_lines.append(chunk)
            srt_lines.append("")
            srt_idx += 1

    return "\n".join(srt_lines)


# ============================================================================
# Feature 1: Subtitle Style Presets
# ============================================================================
# Each preset is a self-contained dict with the ASS `force_style` parameters
# understood by libass (FFmpeg's `subtitles` filter with `force_style=`).
#
# Why these specific values:
#   - BorderStyle=3 (no opaque box, only outline) keeps the Short looking clean.
#   - Outline=3, Shadow=2 gives a strong halo without bleeding into adjacent lines.
#   - Bold ensures readability at small sizes on mobile (most Shorts viewed on phone).
#   - Alignment=2 centers text horizontally; MarginV pushes it up from the bottom edge.
#
# Tuning guide:
#   - Want chunkier text? Bump FontSize 4-8 points.
#   - Want more contrast? Increase Outline to 4-5 (costs readability at edges).
#   - Want more "pop"? Set BorderStyle=4 (opaque box) and PrimaryColour to yellow.
# ============================================================================

SUBTITLE_PRESETS = {
    "modern_bold": {
        # White text, thick black outline + subtle drop shadow.
        # Best for: general entertainment, talking heads, podcasts.
        # CLIPVIRAL ENHANCED: Thicker outline for better readability
        "description": "White text with thick black outline + soft shadow. Universal default.",
        "primary": "&H00FFFFFF",
        "outline": "&H00000000",
        "back": "&H80000000",
        "border_style": 3,       # 3 = outline only (no box)
        "outline_width": 8,      # Increased from 4 to 8 for better contrast
        "shadow_depth": 3,       # Increased from 2 to 3 for depth
        "bold": -1,              # -1 = True in libass
        "italic": 0,
        "alignment": 2,          # 2 = bottom center
    },
    "gradient": {
        # Two-tone gradient — simulated via two overlaid subtitles with different
        # colors (top line uses gradient_top_color, bottom uses gradient_bottom_color).
        # Best for: motivational content, music, hooks.
        # NOTE: actual gradient render needs drawtext, but this preset uses the
        # primary colour set to gradient_top_color; the consumer can chain drawtext
        # if a true vertical gradient is needed.
        "description": "Two-tone gradient (yellow → orange) with bold outline.",
        "primary": "&H0000D7FF",   # BGR for #FFD700 (yellow)
        "outline": "&H00000000",
        "back": "&H80000000",
        "border_style": 3,
        "outline_width": 4,
        "shadow_depth": 1,
        "bold": -1,
        "italic": 0,
        "alignment": 2,
        "_gradient_top": "&H0000D7FF",    # BGR for #FFD700 (yellow)
        "_gradient_bottom": "&H00356BFF", # BGR for #FF6B35 (orange)
    },
    "outline_classic": {
        # Crisp 3px black outline, no shadow. Maximum readability on busy backgrounds.
        # Best for: news, instructional content, dense captions.
        "description": "Crisp 3px black outline, no shadow. Maximum readability.",
        "primary": "&H00FFFFFF",
        "outline": "&H00000000",
        "back": "&H00000000",
        "border_style": 3,
        "outline_width": 3,
        "shadow_depth": 0,
        "bold": -1,
        "italic": 0,
        "alignment": 2,
    },
    "neon": {
        # Glow effect: text in neon color, strong shadow in same hue creates halo.
        # Best for: gaming, tech, music videos.
        "description": "Cyan glow text. Strong colored shadow creates halo effect.",
        "primary": "&H00FFFFFF",
        "outline": "&H00FFFF00",   # BGR cyan
        "back": "&H00FFFF00",
        "border_style": 3,
        "outline_width": 5,
        "shadow_depth": 4,
        "bold": -1,
        "italic": 0,
        "alignment": 2,
    },
    "karaoke": {
        # Base style for karaoke; actual word-by-word highlight requires drawtext
        # (see _render_karaoke_subtitles). This is the static fallback.
        "description": "Static yellow text (word-highlight requires drawtext; falls back to this).",
        "primary": "&H0000D7FF",   # BGR for #FFD700 (yellow)
        "outline": "&H00000000",
        "back": "&H80000000",
        "border_style": 3,
        "outline_width": 3,
        "shadow_depth": 1,
        "bold": -1,
        "italic": 0,
        "alignment": 2,
    },
}


def _hex_to_ass_color(hex_color: str) -> str:
    """Convert '#RRGGBB' or '#RRGGBB@A' to ASS '&H00BBGGRR' color string.

    ASS uses BGR ordering (NOT RGB) and &HAABBGGRR for alpha+color.
    Alpha 00 = opaque (NOT transparent as in CSS).
    """
    hex_color = str(hex_color).strip()
    if "@" in hex_color:
        hex_color, alpha = hex_color.split("@", 1)
        try:
            alpha_pct = float(alpha)
            alpha_int = int(round(alpha_pct * 255)) & 0xFF
        except ValueError:
            alpha_int = 0
    else:
        alpha_int = 0

    hex_color = hex_color.lstrip("#")
    if len(hex_color) != 6:
        return "&H00FFFFFF"  # fallback to white opaque
    try:
        r = int(hex_color[0:2], 16)
        g = int(hex_color[2:4], 16)
        b = int(hex_color[4:6], 16)
    except ValueError:
        return "&H00FFFFFF"
    return f"&H{alpha_int:02X}{b:02X}{g:02X}{r:02X}"


def _resolve_adaptive_font_size(cfg_subtitle_style: dict, output_h: int) -> int:
    """Calculate font size scaled to output resolution (Feature 1: font_size_adaptive).

    Uses output_h / 40 as base (e.g. 1920/40=48pt) clamped to [min, max].
    """
    base_size = int(cfg_subtitle_style.get("font_size", 48))
    if not cfg_subtitle_style.get("font_size_adaptive", True):
        return base_size
    fs_min = int(cfg_subtitle_style.get("font_size_min", 28))
    fs_max = int(cfg_subtitle_style.get("font_size_max", 72))
    # Reference resolution: 1920px (Shorts). Scale linearly.
    scaled = int(round(base_size * (output_h / 1920)))
    return max(fs_min, min(fs_max, scaled))


def _build_subtitle_force_style(sub_style_cfg: dict, font_name: str, output_h: int) -> str:
    """Build ASS `force_style=` parameter string from preset config.

    Honors the active preset from `sub_style_cfg['preset']` and applies
    per-field overrides from the same dict.
    """
    preset_name = sub_style_cfg.get("preset", "modern_bold")
    preset = SUBTITLE_PRESETS.get(preset_name, SUBTITLE_PRESETS["modern_bold"])

    font_size = _resolve_adaptive_font_size(sub_style_cfg, output_h)

    # Color overrides: user-supplied primary/outline colors win over preset defaults.
    primary_color = _hex_to_ass_color(
        sub_style_cfg.get("primary_color", "")
    ) if sub_style_cfg.get("primary_color") else preset["primary"]
    if preset_name == "gradient" and sub_style_cfg.get("gradient_top_color"):
        primary_color = _hex_to_ass_color(sub_style_cfg["gradient_top_color"])
    if preset_name == "neon" and sub_style_cfg.get("neon_glow_color"):
        # For neon, the outline IS the glow color.
        glow = _hex_to_ass_color(sub_style_cfg["neon_glow_color"])
        primary_color = "&H00FFFFFF"
        outline_color = glow
        back_color = glow
    else:
        outline_color = _hex_to_ass_color(
            sub_style_cfg.get("outline_color", "")
        ) if sub_style_cfg.get("outline_color") else preset["outline"]
        back_color = preset["back"]

    outline_w = int(sub_style_cfg.get("outline_width", preset["outline_width"]))
    shadow_d = int(preset["shadow_depth"] if sub_style_cfg.get("shadow_enabled", True) else 0)
    bold = -1 if (sub_style_cfg.get("bold", preset["bold"] == -1)) else 0
    italic = -1 if sub_style_cfg.get("italic", False) else preset["italic"]

    # Position mapping
    position = sub_style_cfg.get("position", "bottom")
    alignment = {"bottom": 2, "top": 8, "middle": 5}.get(position, 2)
    margin_v = int(sub_style_cfg.get("margin_v", 80))

    style = (
        f"FontName={font_name},"
        f"FontSize={font_size},"
        f"PrimaryColour={primary_color},"
        f"OutlineColour={outline_color},"
        f"BackColour={back_color},"
        f"BorderStyle={preset['border_style']},"
        f"Outline={outline_w},"
        f"Shadow={shadow_d},"
        f"Bold={bold},"
        f"Italic={italic},"
        f"Alignment={alignment},"
        f"MarginV={margin_v}"
    )

    # libass needs colons and commas escaped
    return style.replace("\\", "\\\\").replace(":", "\\:").replace(",", "\\,")


def _apply_text_transform(text: str, transform: str) -> str:
    """Apply uppercase/lowercase transform to subtitle text (Feature 1: text_transform)."""
    transform = (transform or "none").lower()
    if transform == "uppercase":
        return text.upper()
    if transform == "lowercase":
        return text.lower()
    return text


# ============================================================================
# Feature 2: Transition Effects Between Clips
# ============================================================================
# Transition types implemented:
#   - "fade"       → xfade=fade (cross-dissolve between two clips)
#   - "fadeblack"  → xfade=fadeblack (fade through black)
#   - "fadewhite"  → xfade=fadewhite (fade through white)
#   - "slideleft"  → xfade=slideleft (next clip slides in from right)
#   - "slideright" → xfade=slideright (next clip slides in from left)
#   - "slideup"    → xfade=slideup (next clip slides in from bottom)
#   - "slidedown"  → xfade=slidedown (next clip slides in from top)
#   - "wipeleft"   → xfade=wipeleft (hard wipe from right)
#   - "wiperight"  → xfade=wiperight (hard wipe from left)
#   - "zoompunch"  → custom: scale up + crop (not xfade) — high-energy punch
#   - "glitch"     → custom: RGB shift + noise (not xfade) — tech/edgy feel
#   - "none"       → hard cut (no transition)
#
# Audio handling:
#   - For xfade types: also use acrossfade for audio (smooth audio dip).
#   - For custom types (zoom/glitch): audio hard cut (short transitions preserve speech).
# ============================================================================

# Valid FFmpeg xfade transition names (must match exactly for the filter).
VALID_XFADE_TYPES = {
    "fade", "fadeblack", "fadewhite", "wipeleft", "wiperight", "wipeup",
    "wipedown", "slideleft", "slideright", "slideup", "slidedown",
    "circlecrop", "rectcrop", "distance", "fadegrays", "wipetl", "wipetr",
    "wipebl", "wipebr", "smoothleft", "smoothright", "smoothup", "smoothdown",
    "hlslice", "hrslice", "vuslice", "vdslice", "pixelize", "radial",
    "hblur", "wipet", "wipeb", "fadeblack", "fadewhite",
}


def _get_transition_config() -> dict:
    """Read transitions config block from config.json (Feature 2)."""
    cfg = load_config().get("video_editing", {}).get("transitions", {})
    return {
        "enabled": cfg.get("enabled", False),
        "type": cfg.get("type", "fade"),
        "duration_seconds": float(cfg.get("duration_seconds", 0.6)),
        "zoom_punch_scale": float(cfg.get("zoom_punch_scale", 1.15)),
        "glitch_intensity": float(cfg.get("glitch_intensity", 0.3)),
        "audio_crossfade": cfg.get("audio_crossfade", True),
    }


def _build_xfade_filter(num_clips: int, transition_type: str, duration: float) -> tuple:
    """Build the chain of `xfade` filters to join N clips into 1.

    Returns (filter_complex_str, total_output_duration_seconds).

    The xfade filter consumes 2 inputs → 1 output. To join N clips, we need N-1
    chained xfade operations. Each subsequent xfade takes the previous result
    and the next clip as inputs.
    """
    if num_clips < 2:
        raise ValueError("Need at least 2 clips for transition")

    if transition_type not in VALID_XFADE_TYPES:
        logger.warning(
            f"[transition] '{transition_type}' not a valid xfade type — falling back to 'fade'"
        )
        transition_type = "fade"

    # Use simple approach: chain xfade one at a time, offset = (i+1) * duration
    # because each new clip starts where the previous transition ended.
    filter_parts = []
    last_label = "[0:v]"
    offset = duration  # first transition starts at end of first clip minus duration

    for i in range(1, num_clips):
        out_label = f"[v{i}]" if i < num_clips - 1 else "[vout]"
        filter_parts.append(
            f"{last_label}[{i}:v]xfade=transition={transition_type}:"
            f"duration={duration}:offset={offset}{out_label}"
        )
        last_label = out_label
        # Each subsequent clip's transition starts at (prev_offset + clip_dur - duration)
        # but since we don't know clip_dur statically, use accumulating offset:
        offset += duration  # approximate — actual timing uses PTS

    return ";".join(filter_parts), last_label


def _build_audio_crossfade_filter(num_clips: int, duration: float) -> str:
    """Build acrossfade chain for smooth audio transitions."""
    if num_clips < 2:
        return ""
    parts = []
    last_label = "[0:a]"
    for i in range(1, num_clips):
        out_label = f"[a{i}]" if i < num_clips - 1 else "[aout]"
        parts.append(f"{last_label}[{i}:a]acrossfade=d={duration}:c1=tri:c2=tri{out_label}")
        last_label = out_label
    return ";".join(parts)


def _build_zoom_punch_filter(duration: float, scale: float) -> str:
    """Build custom zoom-punch filter (Feature 2: 'zoompunch' transition).

    Applied to the END of each clip: scale up by `scale` over `duration` seconds
    using zoompan + crop, then hard cut to next clip. Use as input filter
    BEFORE the concat.
    """
    # Frames at 30fps over the transition duration
    n_frames = max(1, int(round(duration * 30)))
    return (
        f"scale=iw*{scale}:ih*{scale}:flags=lanczos,"
        f"crop=iw/{scale}:ih/{scale}:(iw-iw/{scale})/2:(ih-ih/{scale})/2,"
        f"zoompan=z='min(zoom+0.0015*{scale},1.0)':d={n_frames}:s=1080x1920:fps=30,"
        f"crop=1080:1920:0:0"
    )


def _build_glitch_filter(duration: float, intensity: float) -> str:
    """Build custom glitch filter (Feature 2: 'glitch' transition).

    RGB channel shift + noise overlay. Intensity 0.1 = subtle, 0.5 = heavy.
    """
    shift = max(2, int(round(20 * intensity)))  # pixel shift amount
    noise_strength = int(round(30 * intensity))
    return (
        f"rgbashift=rx={shift}:ry=0:gx=-{shift}:gy=0:bx=0:by=0,"
        f"noise=alls={noise_strength}:allf=t+u"
    )


def concat_clips_with_transition(
    clip_paths: list,
    output_path: str,
    transition_type: str = None,
    duration_seconds: float = None,
    audio_crossfade: bool = None,
) -> str:
    """Concatenate multiple clips with a configurable transition between them.

    Args:
        clip_paths: list of MP4 paths (must be same resolution/codec for clean join).
        output_path: destination MP4 path.
        transition_type: one of the types listed at top of this section.
                        If None, reads from config "transitions.type".
        duration_seconds: transition length per join. If None, reads from config.
        audio_crossfade: True = smooth audio dip, False = hard cut. None = config.

    Returns:
        output_path on success.

    Raises:
        FileNotFoundError if any clip is missing.
        RuntimeError if ffmpeg fails.
    """
    if not clip_paths or len(clip_paths) < 1:
        raise ValueError("concat_clips_with_transition requires at least 1 clip")
    if len(clip_paths) == 1:
        # Single clip — just copy.
        import shutil
        shutil.copy2(clip_paths[0], output_path)
        logger.info(f"[transition] Single clip, no transition: {output_path}")
        return output_path

    cfg = _get_transition_config()
    tr_type = transition_type or cfg["type"]
    tr_dur = float(duration_seconds if duration_seconds is not None else cfg["duration_seconds"])
    do_audio_xfade = audio_crossfade if audio_crossfade is not None else cfg["audio_crossfade"]

    # Verify all inputs exist
    for p in clip_paths:
        if not os.path.exists(p):
            raise FileNotFoundError(f"Clip not found: {p}")

    logger.info(
        f"[transition] Joining {len(clip_paths)} clips: "
        f"type={tr_type}, duration={tr_dur}s, audio_xfade={do_audio_xfade}"
    )

    if tr_type == "none" or tr_dur <= 0:
        # Plain concat — fastest path, no transition.
        # Use concat demuxer (requires identical codec/resolution).
        # Write the list file in PROJECT_ROOT so relative paths in the list resolve
        # correctly regardless of cwd (avoids the "temp/temp/..." double-prefix bug).
        list_file = PROJECT_ROOT / f"_concat_list_{int(time_module.time())}.txt"
        with open(list_file, "w") as f:
            for p in clip_paths:
                # Use absolute path to avoid cwd-relative resolution issues
                f.write(f"file '{os.path.abspath(p)}'\n")
        args = [
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c", "copy",
            "-movflags", "+faststart",
            output_path,
        ]
        try:
            ok = _run_ffmpeg(args)
        finally:
            try:
                os.remove(list_file)
            except OSError:
                pass
        if ok:
            return output_path
        raise RuntimeError(f"Concat (no transition) failed for {output_path}")

    # Build filter_complex based on transition type.
    inputs = []
    for p in clip_paths:
        inputs.extend(["-i", p])

    if tr_type in ("zoompunch", "glitch"):
        # Custom transition: apply per-clip filter that creates the transition
        # effect over the last `tr_dur` seconds, then concat.
        scale = cfg["zoom_punch_scale"] if tr_type == "zoompunch" else 1.0
        intensity = cfg["glitch_intensity"] if tr_type == "glitch" else 0.0

        vf_per_input = []
        for i in range(len(clip_paths)):
            if tr_type == "zoompunch":
                tr_filter = _build_zoom_punch_filter(tr_dur, scale)
            else:
                tr_filter = _build_glitch_filter(tr_dur, intensity)
            vf_per_input.append(f"[{i}:v]{tr_filter}[v{i}]")

        # Concat all normalized streams
        concat_inputs = "".join(f"[v{i}]" for i in range(len(clip_paths)))
        vf_chain = ";".join(vf_per_input) + f";{concat_inputs}concat=n={len(clip_paths)}:v=1:a=0[outv]"

        # Audio: just concat (hard cut — short transitions preserve speech)
        af_chain = f"{concat_inputs.replace('v', 'a')}concat=n={len(clip_paths)}:v=0:a=1[outa]" if False else None
        af_inputs = "".join(f"[{i}:a]" for i in range(len(clip_paths)))
        af_chain = f"{af_inputs}concat=n={len(clip_paths)}:v=0:a=1[outa]"

        fc = vf_chain + ";" + af_chain
        args = inputs + [
            "-filter_complex", fc,
            "-map", "[outv]", "-map", "[outa]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            output_path,
        ]
    else:
        # Standard xfade transition.
        xfade_chain, last_v = _build_xfade_filter(len(clip_paths), tr_type, tr_dur)
        if do_audio_xfade:
            audio_chain = _build_audio_crossfade_filter(len(clip_paths), tr_dur)
            fc = f"{xfade_chain};{audio_chain}"
            args = inputs + [
                "-filter_complex", fc,
                "-map", last_v, "-map", "[aout]",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                output_path,
            ]
        else:
            # Video xfade, audio hard concat
            audio_inputs = "".join(f"[{i}:a]" for i in range(len(clip_paths)))
            audio_concat = f"{audio_inputs}concat=n={len(clip_paths)}:v=0:a=1[aout]"
            fc = f"{xfade_chain};{audio_concat}"
            args = inputs + [
                "-filter_complex", fc,
                "-map", last_v, "-map", "[aout]",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                output_path,
            ]

    if _run_ffmpeg(args):
        size_mb = os.path.getsize(output_path) / 1024 / 1024
        logger.info(f"[transition] ✓ Joined → {output_path} ({size_mb:.1f}MB)")
        return output_path
    raise RuntimeError(f"Transition join failed for {output_path}")


def add_captions_and_resize(
    input_path: str,
    segments: list,
    start_seconds: float,
    end_seconds: float,
    output_path: str = None,
    add_captions: bool = True,
    thumbnail_text: str = "",
) -> str:
    """Smart crop to 9:16 with optional captions + face tracking. Returns output path."""
    if output_path is None:
        video_id = Path(input_path).stem
        output_path = str(TEMP_DIR / f"{video_id}_final_{int(start_seconds)}_{int(end_seconds)}.mp4")

    cfg = load_config().get("video_editing", {})
    enc_cfg = cfg.get("encoding", {})
    crf = enc_cfg.get("crf", 17)
    preset = enc_cfg.get("preset", "medium")
    cap_cfg = cfg.get("caption_style", {})
    # Feature 1: subtitle_style overrides basic caption_style when enabled.
    sub_style_cfg = cfg.get("subtitle_style", {})
    use_subtitle_style = sub_style_cfg.get("enabled", True)
    output_res = cfg.get("output_resolution", "1080x1920")
    video_codec = cfg.get("video_codec", "libx264")
    audio_codec = cfg.get("audio_codec", "aac")
    audio_bitrate = cfg.get("audio_bitrate", "192k")
    fps = cfg.get("fps", 30)
    max_upscale = cfg.get("max_upscale_factor", 1.5)
    upscale_strategy = cfg.get("upscale_strategy", "two_stage")

    # Detect face center for smart crop
    face_center = detect_face_center(input_path, start_seconds, end_seconds)

    # Resolve font settings — subtitle_style wins if enabled, else fall back to legacy caption_style.
    if use_subtitle_style:
        font_name = sub_style_cfg.get("font", "Liberation Sans Bold")
        max_words = sub_style_cfg.get("max_words_per_line", 4)
    else:
        font_name = cap_cfg.get("font", "Liberation Sans")
        max_words = cap_cfg.get("max_words_per_line", 4)

    color_grading = cfg.get("color_grading", {})
    cg_enabled = color_grading.get("enabled", False)
    cg_contrast = color_grading.get("contrast", 1.05)
    cg_brightness = color_grading.get("brightness", 0.02)
    cg_saturation = color_grading.get("saturation", 1.15)
    cg_gamma = color_grading.get("gamma", 1.0)

    sharpening = cfg.get("sharpening", {})
    sh_enabled = sharpening.get("enabled", False)
    sh_luma = sharpening.get("luma_amount", 0.8)
    sh_luma_radius = sharpening.get("luma_radius", 3)
    sh_chroma = sharpening.get("chroma_amount", 0.0)

    # Generate SRT with configurable word count
    srt_path = None
    srt_escaped = ""
    style_escaped = ""
    need_sub_filter = False
    if add_captions:
        # Respect config: check caption_style.enabled and subtitle_style.enabled
        cap_enabled = cap_cfg.get("enabled", False)
        sub_enabled = sub_style_cfg.get("enabled", False)
        if not cap_enabled and not sub_enabled:
            add_captions = False
    if add_captions:
        # Feature 1: apply text transform (uppercase/lowercase/none) to translated or original text
        text_transform = sub_style_cfg.get("text_transform", "none") if use_subtitle_style else "none"
        if text_transform != "none" and segments:
            segments = [
                {**seg, "text": _apply_text_transform(seg.get("text", ""), text_transform)}
                for seg in segments
            ]

        srt_content = generate_srt(segments, start_offset=start_seconds, end_limit=end_seconds, max_words=max_words)
        srt_path = str(TEMP_DIR / f"{Path(input_path).stem}_subs.srt")
        with open(srt_path, "w") as f:
            f.write(srt_content)

        # Feature 1: build ASS force_style from preset (new) or legacy caption_style (back-compat).
        if use_subtitle_style:
            # Compute output_h first; needed for adaptive font sizing.
            output_w_tmp, output_h_tmp = [int(x) for x in output_res.split("x")]
            style_escaped = _build_subtitle_force_style(sub_style_cfg, font_name, output_h_tmp)
        else:
            # Legacy path — preserve existing behavior for users not on subtitle_style.
            font_size = cap_cfg.get("font_size", 36)
            bg_color = cap_cfg.get("background_color", "black@0.25")
            position = cap_cfg.get("position", "bottom")
            if position == "top":
                margin_v = "120"
            else:
                margin_v = "60"
            if "@" in bg_color:
                color_name, alpha_pct = bg_color.split("@")
                shadow_alpha = f"{int(float(alpha_pct) * 255):02X}"
            else:
                color_name = bg_color
                shadow_alpha = "00"
            color_map = {"black": "000000", "white": "FFFFFF", "red": "0000FF",
                         "green": "00FF00", "blue": "FF0000", "yellow": "00FFFF"}
            color_hex = color_map.get(color_name.lower(), "000000")
            style = (
                f"FontName={font_name},FontSize={font_size},"
                f"PrimaryColour=&H00FFFFFF,"
                f"OutlineColour=&H00000000,"
                f"BackColour=&H{shadow_alpha}{color_hex},"
                f"BorderStyle=3,Outline=1,Shadow=1,"
                f"MarginV={margin_v},Alignment=2"
            )
            style_escaped = style.replace("\\", "\\\\").replace(":", "\\:").replace(",", "\\,")

        srt_escaped = str(srt_path).replace("\\", "\\\\").replace(":", "\\:").replace(",", "\\,")
        need_sub_filter = True

    # Smart crop to 9:16 — centered on detected face if available
    output_w, output_h = [int(x) for x in output_res.split("x")]

    orig_w, orig_h = get_video_dimensions(input_path)
    target_aspect = 9 / 16

    if face_center:
        face_cx, face_cy = face_center

        if orig_w / orig_h > target_aspect:
            crop_h = orig_h
            crop_w = int(orig_h * target_aspect)
        else:
            crop_w = orig_w
            crop_h = int(orig_w / target_aspect)

        crop_x = max(0, min(orig_w - crop_w, int(face_cx * orig_w - crop_w / 2)))
        crop_y = max(0, min(orig_h - crop_h, int(face_cy * orig_h - crop_h / 2)))
    else:
        if orig_w / orig_h > target_aspect:
            crop_h = orig_h
            crop_w = int(orig_h * target_aspect)
        else:
            crop_w = orig_w
            crop_h = int(orig_w / target_aspect)
        crop_x = (orig_w - crop_w) // 2
        crop_y = (orig_h - crop_h) // 2

    # Ensure crop dimensions are even (codec requirement for yuv420p)
    if crop_w % 2 != 0:
        crop_w -= 1
    if crop_h % 2 != 0:
        crop_h -= 1
    crop_x = min(crop_x, orig_w - crop_w)
    crop_y = min(crop_y, orig_h - crop_h)

    # Anti-copyright: micro crop jitter (imperceptible pixel shift)
    ac_cfg = cfg.get("anti_copyright", {})
    ac_enabled = ac_cfg.get("enabled", True)
    if ac_enabled:
        jitter_cfg = ac_cfg.get("crop_micro_jitter", {})
        if jitter_cfg.get("enabled", True):
            max_jitter = jitter_cfg.get("max_jitter_pixels", 5)
            jitter_x = random.randint(-max_jitter, max_jitter)
            jitter_y = random.randint(-max_jitter, max_jitter)
            crop_x = max(0, min(orig_w - crop_w, crop_x + jitter_x))
            crop_y = max(0, min(orig_h - crop_h, crop_y + jitter_y))

    logger.info(f"[smart_crop] Crop region: {crop_w}x{crop_h}+{crop_x}+{crop_y}")

    # Fix #2: Adaptive output resolution — cap upscale only for low-res sources (<720p)
    crop_h_after = crop_h  # height after crop, before scale
    MIN_SOURCE_FOR_FULL = 720
    if crop_h_after >= MIN_SOURCE_FOR_FULL:
        actual_h = output_h
        actual_w = output_w
        need_pad = False
    elif crop_h_after * max_upscale < output_h:
        # Need to cap. Compute actual scale height, then pad to full target with black.
        actual_h = int(crop_h_after * max_upscale)
        actual_h = actual_h - (actual_h % 2)
        actual_w = int(actual_h * 9 / 16)
        actual_w = actual_w - (actual_w % 2)
        need_pad = True
        logger.warning(
            f"[adaptive_res] Source crop {crop_h_after}p → target {actual_h}p "
            f"(cap upscale {max_upscale}x), padded ke {output_w}x{output_h}"
        )
    else:
        actual_h = output_h
        actual_w = output_w
        need_pad = False

    # Fix #3: Pick bitrate based on source height vs target
    video_bitrate = _pick_adaptive_bitrate(crop_h_after, actual_h)
    video_bitrate_bps = _parse_bitrate_to_bps(video_bitrate)
    maxrate_str = f"{int(video_bitrate_bps * 1.5 / 1_000_000)}M"
    bufsize_str = f"{int(video_bitrate_bps * 2 / 1_000_000)}M"

    # Fix #4: Build scale chain — two_stage if upscale > 2x, else single lanczos
    vf_parts = [f"crop={crop_w}:{crop_h}:{crop_x}:{crop_y}"]

    # Scale to actual resolution (capped), then pad if needed
    scale_ratio = output_h / crop_h_after if crop_h_after else 1.0
    if upscale_strategy == "two_stage" and scale_ratio > 2.0:
        mid_h = int(crop_h_after * 2)
        mid_h = mid_h - (mid_h % 2)
        vf_parts.append(f"scale=-2:{mid_h}:flags=neighbor")
    vf_parts.append(f"scale={actual_w}:{actual_h}:flags=lanczos")
    if need_pad:
        pad_x = (output_w - actual_w) // 2
        pad_y = (output_h - actual_h) // 2
        vf_parts.append(f"pad={output_w}:{output_h}:{pad_x}:{pad_y}:black")

    if need_sub_filter:
        vf_parts.append(f"subtitles={srt_escaped}:force_style={style_escaped}")

    # Color grading via eq filter
    if cg_enabled:
        vf_parts.append(
            f"eq=contrast={cg_contrast}:brightness={cg_brightness}:"
            f"saturation={cg_saturation}:gamma={cg_gamma}"
        )

    # Sharpening via unsharp filter
    if sh_enabled:
        vf_parts.append(
            f"unsharp={sh_luma_radius}:{sh_luma_radius}:{sh_luma}:"
            f"3:3:{sh_chroma}"
        )

    # Title card overlay (drawtext) at 0-0.1s — replaces separate JPG thumbnail
    if thumbnail_text:
        font_path = _ensure_anton_font()
        if font_path:
            safe_text = (thumbnail_text
                         .replace("\\", "\\\\")
                         .replace("'", "\\'")
                         .replace(":", "\\:")
                         .replace("%", "\\%"))
            vf_parts.append(
                f"drawtext=text='{safe_text}':"
                f"fontfile={font_path}:"
                f"fontsize=90:"
                f"fontcolor=#FFE600:"
                f"bordercolor=black:"
                f"borderw=6:"
                f"x=40:y=60:"
                f"box=0:"
                f"enable='between(t,0,0.10)'"
            )

    vf = ",".join(vf_parts)

    # Anti-copyright: speed change (imperceptible audio/video fingerprint shift)
    speed = 1.0
    if ac_enabled:
        sc_cfg = ac_cfg.get("speed_change", {})
        if sc_cfg.get("enabled", True):
            min_speed = sc_cfg.get("min_speed", 1.005)
            max_speed = sc_cfg.get("max_speed", 1.02)
            speed = random.uniform(min_speed, max_speed)
            speed = round(speed, 3)

    # Anti-copyright: audio EQ params
    eq_af = ""
    if ac_enabled:
        eq_cfg = ac_cfg.get("audio_equalizer", {})
        if eq_cfg.get("enabled", True):
            hp = eq_cfg.get("highpass_freq", 20)
            lp = eq_cfg.get("lowpass_freq", 16000)
            eq_af = f"highpass=f={hp},lowpass=f={lp}"

    if speed != 1.0:
        af_filters = f"atempo={speed}"
        if eq_af:
            af_filters = f"{af_filters},{eq_af}"
        vf_speed = f"{vf},setpts=PTS/{speed}"
        args = [
            "-i", input_path,
            "-filter_complex", f"{vf_speed}[v];{af_filters}[a]",
            "-map", "[v]",
            "-map", "[a]",
            "-r", str(fps),
            "-c:v", video_codec,
            "-preset", preset,
            "-crf", str(crf),
            "-b:v", video_bitrate,
            "-maxrate", maxrate_str,
            "-bufsize", bufsize_str,
            "-c:a", audio_codec,
            "-b:a", audio_bitrate,
            "-movflags", "+faststart",
            "-ss", str(start_seconds),
            "-to", str(end_seconds),
            output_path,
        ]
    else:
        args = [
            "-i", input_path,
            "-vf", vf,
            "-r", str(fps),
            "-c:v", video_codec,
            "-preset", preset,
            "-crf", str(crf),
            "-b:v", video_bitrate,
            "-maxrate", maxrate_str,
            "-bufsize", bufsize_str,
            "-c:a", audio_codec,
            "-b:a", audio_bitrate,
            "-movflags", "+faststart",
            "-ss", str(start_seconds),
            "-to", str(end_seconds),
            output_path,
        ]
        if eq_af:
            args.insert(-1, "-af")
            args.insert(-1, eq_af)

    if _run_ffmpeg(args):
        # Fix #6: Post-encode logging + upscale warning (warn on CONTENT upscale, not output/pad ratio)
        try:
            out_w_log, out_h_log = get_video_dimensions(output_path)
            content_scale = actual_h / crop_h_after if crop_h_after else 0
            size_mb = os.path.getsize(output_path) / 1024 / 1024
            pad_note = f"padded to {output_w}x{output_h}" if (actual_w, actual_h) != (output_w, output_h) else "no padding"
            logger.info(
                f"[encode] ✓ {Path(output_path).name} | "
                f"{orig_w}x{orig_h}→{out_w_log}x{out_h_log} "
                f"(content upscale {content_scale:.2f}x, {pad_note}) | "
                f"{size_mb:.1f}MB | CRF{crf} | {preset} | {video_bitrate}"
            )
            if content_scale > 1.8:
                logger.warning(
                    f"[encode] ⚠️ Content upscale {content_scale:.2f}x — "
                    f"source rendah, output mungkin blur. "
                    f"Saran: tolak di quality_gate atau turunkan target resolusi."
                )
        except Exception as log_err:
            logger.debug(f"[encode] post-encode log failed: {log_err}")

        if srt_path:
            try:
                os.remove(srt_path)
            except OSError:
                pass
        return output_path
    raise RuntimeError(f"Failed to process clip: {input_path}")


def _ensure_anton_font() -> str:
    """Ensure Anton font exists locally; download via urllib if missing."""
    project_font_dir = PROJECT_ROOT / "fonts"
    project_font_dir.mkdir(parents=True, exist_ok=True)
    font_path = project_font_dir / "Anton-Regular.ttf"
    if font_path.exists():
        return str(font_path)

    url = "https://github.com/google/fonts/raw/main/ofl/anton/Anton-Regular.ttf"
    try:
        import urllib.request
        logger.info(f"[thumbnail] Downloading Anton font from {url}")
        urllib.request.urlretrieve(url, str(font_path))
        if font_path.exists():
            return str(font_path)
    except Exception as e:
        logger.warning(f"[thumbnail] Failed to download Anton font: {e}")
    return ""


def generate_thumbnail(
    input_path: str = None,
    start_seconds: float = 0.0,
    end_seconds: float = 0.0,
    thumbnail_text: str = "",
    output_path: str = None,
    image_path: str = None,
) -> str:
    """
    Generate YouTube Shorts thumbnail 1080x1920 portrait.
    - Smart crop with face detection, face positioned center to lower-center
    - Subtle cinematic color grading (contrast 1.15, brightness 1.05, color 1.2)
    - Warm tone shift (+8 R, +3 G, -8 B per channel)
    - Soft vignette (max 35% opacity, 70% radius)
    - Light unsharp mask sharpening
    - Text: Anton font, YELLOW (#FFD700) with 4px black stroke, TOP of frame
    - Quality: JPG quality=95, LANCZOS resize, no forced upscale
    """
    if not thumbnail_text:
        thumbnail_text = "SHOCKING MOMENT"

    cfg = load_config().get("video_editing", {}).get("thumbnail", {})
    if not cfg.get("enabled", True):
        return ""

    target_w, target_h = 1080, 1920

    # ── Determine source image (direct --image OR extract from video) ──
    tmp_path = None
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageFilter
        import cv2

        if image_path:
            if not os.path.exists(image_path):
                raise FileNotFoundError(f"--image not found: {image_path}")
            tmp_path = image_path
        else:
            if not input_path or not os.path.exists(input_path):
                raise FileNotFoundError(f"input video not found: {input_path}")
            mid_time = (start_seconds + end_seconds) / 2 if end_seconds > start_seconds else 0
            tmp_frame = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False)
            tmp_path = tmp_frame.name
            tmp_frame.close()
            ok = _run_ffmpeg([
                "-ss", str(mid_time),
                "-i", input_path,
                "-vframes", "1",
                "-q:v", "2",
                tmp_path,
            ])
            if not ok:
                raise RuntimeError("Failed to extract frame")

        img = Image.open(tmp_path)
        orig_w, orig_h = img.size

        # ── FACE DETECTION (OpenCV Haar cascade) ──
        face_cx, face_cy = None, None
        face_xywh = None
        try:
            face_frame = cv2.imread(tmp_path)
            if face_frame is not None:
                gray = cv2.cvtColor(face_frame, cv2.COLOR_BGR2GRAY)
                cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
                if os.path.exists(cascade_path):
                    cascade = cv2.CascadeClassifier(cascade_path)
                    min_face = max(40, orig_w // 20, orig_h // 20)
                    faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(min_face, min_face))
                    if len(faces) > 0:
                        idx = np.argmax([w * h for (x, y, w, h) in faces])
                        fx, fy, fw, fh = faces[idx]
                        face_cx = (fx + fw / 2) / orig_w
                        face_cy = (fy + fh / 2) / orig_h
                        face_xywh = (int(fx), int(fy), int(fw), int(fh))
                        logger.info(f"[thumbnail] Face at ({face_cx:.2f}, {face_cy:.2f})")
        except Exception as e:
            logger.debug(f"[thumbnail] Face detection: {e}")

        # ── SMART CROP to 9:16 portrait ──
        portrait_aspect = 9 / 16
        if orig_w / orig_h > portrait_aspect:
            crop_h = orig_h
            crop_w = int(orig_h * portrait_aspect)
        else:
            crop_w = orig_w
            crop_h = int(orig_w / portrait_aspect)

        if face_cx is not None:
            crop_x = max(0, min(orig_w - crop_w, int(face_cx * orig_w - crop_w / 2)))
            # Position face center-to-lower-center; leave ~20% top for title text
            crop_y = max(0, min(orig_h - crop_h, int(face_cy * orig_h - crop_h * 0.50)))
        else:
            crop_x = (orig_w - crop_w) // 2
            crop_y = int((orig_h - crop_h) * 0.30)

        img = img.crop((crop_x, crop_y, crop_x + crop_w, crop_y + crop_h))

        # ── RESIZE: only downscale; never upscale small inputs ──
        cropped_w, cropped_h = img.size
        scale = min(target_w / cropped_w, target_h / cropped_h)
        if scale < 1.0:
            new_w = int(cropped_w * scale)
            new_h = int(cropped_h * scale)
            img = img.resize((new_w, new_h), Image.LANCZOS)
            # Center-pad to exact target size (black bars)
            canvas = Image.new("RGB", (target_w, target_h), (0, 0, 0))
            canvas.paste(img, ((target_w - new_w) // 2, (target_h - new_h) // 2))
            img = canvas
        else:
            img = img.resize((target_w, target_h), Image.LANCZOS)

        # ── SUBTLE CINEMATIC COLOR GRADING ──
        img = img.convert("RGB")
        img = ImageEnhance.Contrast(img).enhance(1.15)
        img = ImageEnhance.Brightness(img).enhance(1.05)
        img = ImageEnhance.Color(img).enhance(1.20)

        # Warm tone shift via numpy per channel
        arr = np.array(img, dtype=np.int16)
        arr[..., 0] = np.clip(arr[..., 0] + 8, 0, 255)
        arr[..., 1] = np.clip(arr[..., 1] + 3, 0, 255)
        arr[..., 2] = np.clip(arr[..., 2] - 8, 0, 255)
        img = Image.fromarray(arr.astype(np.uint8), "RGB")

        # ── SOFT VIGNETTE (max 35% opacity, 70% radius) ──
        vw, vh = target_w, target_h
        # Build radial mask: 1.0 at center → 0.0 at 70% radius
        yy, xx = np.mgrid[0:vh, 0:vw].astype(np.float32)
        cx, cy = vw / 2.0, vh / 2.0
        max_r = np.sqrt((vw * 0.5) ** 2 + (vh * 0.5) ** 2)
        vignette_radius = max_r * 0.70
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        # Smooth falloff from radius outward
        mask = np.clip(1.0 - (dist - vignette_radius) / (max_r - vignette_radius + 1e-6), 0.0, 1.0)
        # Apply small gaussian blur via PIL for softness
        mask_img = Image.fromarray((mask * 255).astype(np.uint8), "L").filter(
            ImageFilter.GaussianBlur(radius=target_w // 30)
        )
        mask_arr = np.array(mask_img, dtype=np.float32) / 255.0
        # Where mask == 1 → no darkening; where mask == 0 → max 35% black overlay
        darken = (1.0 - mask_arr) * 0.35
        img_arr = np.array(img, dtype=np.float32)
        img_arr = img_arr * (1.0 - darken[..., None])
        img = Image.fromarray(np.clip(img_arr, 0, 255).astype(np.uint8), "RGB")

        # ── LIGHT SHARPENING ──
        img = img.filter(ImageFilter.UnsharpMask(radius=1, percent=110, threshold=3))

        # ── DRAW TEXT AT TOP ──
        draw = ImageDraw.Draw(img)

        # Load Anton font (auto-download if missing)
        font_size = 100
        font = None
        anton_path = _ensure_anton_font()
        font_candidates = [
            anton_path,
            str(PROJECT_ROOT / "fonts" / "Anton-Regular.ttf"),
            str(PROJECT_ROOT / "fonts" / "BebasNeue-Regular.ttf"),
            "/usr/share/fonts/truetype/Anton-Regular.ttf",
            "/usr/share/fonts/truetype/BebasNeue-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        for font_path in font_candidates:
            if font_path and os.path.exists(font_path):
                try:
                    font = ImageFont.truetype(font_path, font_size)
                    break
                except Exception:
                    continue
        if font is None:
            font = ImageFont.load_default()

        # Wrap text to max 2 lines, ALL CAPS
        text = thumbnail_text.upper()
        padding = 50
        max_text_w = target_w - padding * 2

        def measure(line: str, fnt) -> int:
            try:
                return draw.textbbox((0, 0), line, font=fnt)[2]
            except Exception:
                return int(len(line) * font_size * 0.6)

        words = text.split()
        lines = []
        current_line = ""
        for word in words:
            test_line = (current_line + " " + word).strip()
            if measure(test_line, font) > max_text_w and current_line:
                lines.append(current_line)
                current_line = word
            else:
                current_line = test_line
        if current_line:
            lines.append(current_line)
        lines = lines[:2]

        # Auto-scale font down until 2 lines fit within max_text_w
        while lines and font_size > 30:
            if all(measure(line, font) <= max_text_w for line in lines):
                break
            font_size -= 2
            for font_path in font_candidates:
                if font_path and os.path.exists(font_path):
                    try:
                        font = ImageFont.truetype(font_path, font_size)
                        break
                    except Exception:
                        continue

        # Position: y = 6% from top, centered, line spacing 1.15x font size
        try:
            font.getmetrics()  # validate font metrics available
        except Exception:
            pass
        line_height = int(font_size * 1.15)
        text_y_start = int(target_h * 0.06)

        yellow = (255, 215, 0)
        stroke_width = 4

        for i, line in enumerate(lines):
            lw = measure(line, font)
            x = (target_w - lw) // 2
            y = text_y_start + i * line_height

            # Black stroke (drawn via outline offset for crisp 4px outline)
            for ox in range(-stroke_width, stroke_width + 1):
                for oy in range(-stroke_width, stroke_width + 1):
                    if ox * ox + oy * oy <= stroke_width * stroke_width:
                        draw.text((x + ox, y + oy), line, font=font, fill=(0, 0, 0))
            draw.text((x, y), line, font=font, fill=yellow)

        # ── SAVE (JPG quality=95) ──
        if output_path is None:
            if image_path:
                stem = Path(image_path).stem
                output_path = str(TEMP_DIR / f"{stem}_thumb.jpg")
            elif input_path:
                video_id = Path(input_path).stem
                output_path = str(TEMP_DIR / f"{video_id}_thumb_{int(start_seconds)}_{int(end_seconds)}.jpg")
            else:
                output_path = "thumbnail_output.jpg"

        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, "JPEG", quality=95)

        # Clean up temp frame if we extracted one
        if image_path is None and tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

        size_kb = os.path.getsize(output_path) / 1024
        final_size = Image.open(output_path).size
        print(f"[thumbnail] Output resolution: {final_size[0]}x{final_size[1]}")
        print(f"[thumbnail] Output file size: {size_kb:.0f} KB")
        if face_xywh is not None:
            fx, fy, fw, fh = face_xywh
            print(f"[thumbnail] Face detected at: x={fx}, y={fy}, w={fw}, h={fh} (center: {face_cx:.2f}, {face_cy:.2f})")
        else:
            print("[thumbnail] No face detected")
        logger.info(f"[thumbnail] Generated 9:16 portrait: {output_path} ({size_kb:.0f}KB)")
        return output_path

    except ImportError as e:
        logger.warning(f"[thumbnail] Pillow/OpenCV import failed: {e}")
    except Exception as e:
        logger.warning(f"[thumbnail] Pillow approach failed: {e}")
        import traceback
        logger.debug(traceback.format_exc())
        # Clean up temp on failure
        if image_path is None and tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    # Fallback: ffmpeg portrait thumbnail
    safe_text = thumbnail_text.replace("'", "\\'").replace(":", "\\:").replace("%", "\\%")
    safe_text = safe_text.replace("\n", "\\n").upper()

    ok = _run_ffmpeg([
        "-ss", str(mid_time),
        "-i", input_path,
        "-vframes", "1",
        "-vf", (
            "crop=ih*9/16:ih,"
            "scale=1080:1920:flags=lanczos,"
            f"drawtext=text='{safe_text}':"
            f"fontcolor=yellow:fontsize=80:"
            f"x=(w-text_w)/2:y=h*0.06:"
            f"fontfile=/usr/share/fonts/truetype/Anton-Regular.ttf:"
            f"borderw=4:bordercolor=black:"
            f"box=0"
        ),
        "-q:v", "2",
        output_path,
    ])
    if ok:
        return output_path
    return ""


def process_clip(
    input_path: str,
    start_seconds: float,
    end_seconds: float,
    segments: list,
    output_path: str = None,
    thumbnail_text: str = "",
    add_captions: bool = True,
    clip_data: dict = None,
) -> str:
    """
    Full processing pipeline: smart crop + optional captions + title overlay.
    
    CLIPVIRAL INTEGRATION:
    - Applies thumbnail text overlay (clickbait title)
    - Uses smart frame selection for best thumbnail
    """
    # Step 1: Normal video processing
    result = add_captions_and_resize(
        input_path=input_path,
        segments=segments,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        output_path=output_path,
        add_captions=add_captions,
        thumbnail_text=thumbnail_text,
    )
    
    # Step 2: Apply ClipViral thumbnail system (if enabled and title provided)
    if THUMBNAIL_ENABLED and result and thumbnail_text:
        try:
            logger.info("[process_clip] Applying ClipViral thumbnail system...")
            
            # Initialize generators
            thumb_gen = ThumbnailGenerator()
            
            # Generate thumbnail-optimized version
            temp_output = result + ".thumb_temp.mp4"
            
            # Use clip_data if provided, else empty dict
            clip_metadata = clip_data or {}
            
            success = thumb_gen.add_clickbait_text(
                video_path=result,
                output_path=temp_output,
                title_text=thumbnail_text
            )
            
            if success and Path(temp_output).exists():
                # Replace original with thumbnail version
                Path(result).unlink()
                Path(temp_output).rename(result)
                logger.info("[process_clip] ✅ Thumbnail text overlay applied")
            else:
                logger.warning("[process_clip] Thumbnail overlay failed, using original")
                
        except Exception as e:
            logger.warning(f"[process_clip] Thumbnail system error: {e}")

    return result


if __name__ == "__main__":
    import argparse
    import sys

    logging.basicConfig(level=logging.INFO)

    parser = argparse.ArgumentParser(
        description="Generate a 1080x1920 YouTube Shorts thumbnail from an image (or video frame)."
    )
    parser.add_argument("--image", required=True, help="Path to source image (JPG/PNG screenshot from video)")
    parser.add_argument("--title", default="SHOCKING MOMENT", help="Thumbnail title text (max 40 chars)")
    parser.add_argument("--output", default="thumbnail_output.jpg", help="Output JPG filename")
    args = parser.parse_args()

    if len(args.title) > 40:
        print(f"Warning: title truncated to 40 chars (was {len(args.title)})")
        args.title = args.title[:40]

    out = generate_thumbnail(
        thumbnail_text=args.title,
        output_path=args.output,
        image_path=args.image,
    )
    if out:
        print(f"Output: {out}")
    else:
        print("Failed to generate thumbnail", file=sys.stderr)
        sys.exit(1)
