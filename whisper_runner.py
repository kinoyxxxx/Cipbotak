"""
whisper_runner.py — Local Whisper transcription using faster-whisper
"""
import os
import logging
from config_loader import load_env, load_config

logger = logging.getLogger(__name__)

# Lazy load (model downloaded on first use)
_model = None
_model_name = None
_model_compute = None


def _get_whisper_config() -> dict:
    """Get whisper config from config.json with env fallback."""
    env = load_env()
    cfg = load_config().get("whisper", {})
    return {
        "model": cfg.get("model", env.get("whisper_model", "small")),
        "compute_type": cfg.get("compute_type", env.get("whisper_compute_type", "int8")),
        "language": cfg.get("language") or env.get("whisper_language") or None,
        "beam_size": cfg.get("beam_size", 5),
        "vad_filter": cfg.get("vad_filter", True),
        "min_speech_duration_ms": cfg.get("min_speech_duration_ms", 250),
        "max_speech_duration_s": cfg.get("max_speech_duration_s", 30),
    }


def get_model(model_name: str = None, compute_type: str = None):
    """Lazy-load Whisper model (saves RAM if not used).

    Fix #5: Accept model_name override so processor can retry with larger model
    on garbled transcripts. Caches per (model_name, compute_type) tuple.
    """
    global _model, _model_name, _model_compute
    wcfg = _get_whisper_config()
    if model_name is None:
        model_name = wcfg["model"]
    if compute_type is None:
        compute_type = wcfg["compute_type"]

    if _model is None or _model_name != model_name or _model_compute != compute_type:
        from faster_whisper import WhisperModel
        logger.info(
            f"[whisper] Loading model: {model_name} (compute={compute_type})"
        )
        _model = WhisperModel(
            model_name,
            device="cpu",
            compute_type=compute_type,
        )
        _model_name = model_name
        _model_compute = compute_type
        logger.info("[whisper] Model loaded")
    return _model


def transcribe(audio_path: str, model: str = None, language: str = None) -> list:
    """
    Transcribe audio/video file.

    Fix #5: Accept optional model override for retry on garbled transcripts.
            Accept optional language override (e.g. 'id' to force Indonesian).

    Returns list of segments: [{"start": float, "end": float, "text": str}]
    """
    if not os.path.exists(audio_path):
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    wcfg = _get_whisper_config()
    model_name = model or wcfg["model"]
    whisper_model = get_model(model_name)
    use_language = language if language is not None else wcfg["language"]

    logger.info(
        f"[whisper] Transcribing: {audio_path} "
        f"(model={model_name}, lang={use_language or 'auto'})"
    )
    segments, info = whisper_model.transcribe(
        audio_path,
        language=use_language,
        beam_size=wcfg["beam_size"],
        vad_filter=wcfg["vad_filter"],
        vad_parameters={"min_silence_duration_ms": wcfg["min_speech_duration_ms"]},
    )

    result = []
    for seg in segments:
        result.append(
            {
                "start": seg.start,
                "end": seg.end,
                "text": seg.text.strip(),
            }
        )

    logger.info(
        f"[whisper] Done: {len(result)} segments, "
        f"language={info.language}, prob={info.language_probability:.2f}"
    )
    return result


def format_transcript_text(segments: list) -> str:
    """Format segments as plain text (no timestamps)."""
    return " ".join(seg["text"] for seg in segments)


def format_transcript_with_timestamps(segments: list) -> str:
    """Format segments with timestamps."""
    return "\n".join(
        f"[{seg['start']:.1f}s - {seg['end']:.1f}s] {seg['text']}"
        for seg in segments
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    import sys
    if len(sys.argv) < 2:
        print("Usage: python3 whisper_runner.py <audio_or_video_file>")
        sys.exit(1)

    audio_file = sys.argv[1]
    segments = transcribe(audio_file)
    print(f"\n=== Transcript ({len(segments)} segments) ===")
    print(format_transcript_with_timestamps(segments))
