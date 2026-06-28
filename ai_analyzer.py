"""
ai_analyzer.py — Generic LLM client + 5 LLM functions

All functions use the same .env-configured LLM provider.
Works with any OpenAI-compatible API (OpenRouter, 0G Router, OpenAI, local, etc.).

CLIPVIRAL INTEGRATION:
- Viral scoring system for clip quality assessment
- 2-clip mandatory system (Clip A: viral, Clip B: stable)
- ML-based view prediction
- Metrics tracking for self-learning
"""
import json
import logging
from typing import Any
from openai import OpenAI
from config_loader import load_env, load_config

# ClipViral imports
try:
    from viral_scorer import ViralScorer
    from clip_selector import ClipSelector, extract_clip_features
    from db import insert_video, init_db
    from ml_model import ViralMLModel
    CLIPVIRAL_ENABLED = True
except ImportError as e:
    logging.warning(f"ClipViral modules not available: {e}")
    CLIPVIRAL_ENABLED = False

logger = logging.getLogger(__name__)

# Initialize ClipViral components
if CLIPVIRAL_ENABLED:
    try:
        init_db()
        _viral_scorer = ViralScorer()
        _clip_selector = ClipSelector()
        _ml_model = ViralMLModel()
        try:
            _ml_model.load()
        except:
            pass
    except Exception as e:
        logger.warning(f"ClipViral initialization failed: {e}")
        CLIPVIRAL_ENABLED = False


def get_llm_client() -> OpenAI:
    """Get OpenAI client configured from .env."""
    env = load_env()
    if not env["llm_base_url"] or not env["llm_api_key"]:
        raise ValueError(
            "LLM_BASE_URL and LLM_API_KEY must be set in .env"
        )
    return OpenAI(
        base_url=env["llm_base_url"],
        api_key=env["llm_api_key"],
    )


def call_llm(
    prompt: str,
    temperature: float = 0.7,
    max_tokens: int = 1800,
    response_json: bool = True,
    response_array: bool = False,
) -> Any:
    """
    Generic LLM call. Returns parsed JSON (object or array) or raw string.

    response_json:   expects JSON object { ... }
    response_array:  expects JSON array [ ... ] — mutates response_format

    Robust against:
      - Reasoning tokens (multiple think tag variants)
      - Markdown code fences
      - Leading preambles ("Sure, here's...")
      - Truncated output (token limit hit)
      - Embedded quotes inside string values
    """
    env = load_env()
    client = get_llm_client()
    model = env["llm_model"]

    kwargs = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a JSON generator. Output ONLY valid JSON. "
                    "No preamble, no analysis, no markdown, no commentary. "
                    "Skip all thinking — output JSON immediately on first token."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "timeout": 120,  # 2 min instead of default 60s — free tier is slow
    }
    # Disable reasoning for models that support it (DeepSeek, Qwen, Hermes proxy, etc.)
    model_lower = model.lower()
    if ("deepseek" in model_lower) or "qwen" in model_lower or "hermes" in model_lower:
        kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
    if response_json or response_array:
        try_json_object = not any(t in model.lower() for t in ["step", "flash", "free",
            "mixtral", "llama", "mistral", "command-r", "claude", "gemini", "grok",
            "nous", "hermes", "dbrx", "yi", "qwen2", "deepseek-v2", "codestral"])
        if try_json_object:
            kwargs["response_format"] = {"type": "json_object"}

    def _attempt_parse_markdown_list(content: str):
        """Parse markdown-formatted clip list as fallback.
        The free-tier model often emits numbered markdown like:
            1. [0.0s - 8.5s] - "text" - description
            2. [17.2s - 35.1s] - "text" - description
        OR bold-clip format like:
            **Clip 1: title** (~8.5s to 35s)
            - Strong hook: ...
            - hook: 9, emotion: 8, clarity: 7, monetization: 8
        before getting truncated. Extract as fallback.
        """
        import re

        if not content:
            return None
        clips = []

        # Format 1: Numbered list with bracket timestamps
        pattern1 = r"\d+\.\s*\[(\d+\.?\d*)s\s*-\s*(\d+\.?\d*)s\]\s*[-:]?\s*(.+?)(?=\n\d+\.|\n\n|$)"
        for m in re.finditer(pattern1, content, re.DOTALL):
            start_s, end_s, desc = float(m.group(1)), float(m.group(2)), m.group(3)
            quote_match = re.search(r'"([^"]{1,100})"', desc)
            key_quote = quote_match.group(1) if quote_match else desc.strip()[:100]
            reasoning = re.sub(r'"[^"]*"', "", desc).strip(" -")[:200]
            clips.append(_mkclip(len(clips) + 1, start_s, end_s, reasoning, key_quote))

        # Format 2: Bold **Clip N: title** (~start to end) or (start - end)
        if not clips:
            pattern2 = r"\*\*Clip\s+(\d+)[:\s]+([^*]+?)\*\*\s*\(?~?\s*(\d+\.?\d*)s?\s*(?:to|-)\s*(\d+\.?\d*)s?\)?\s*(\d+\.?\d*\s*sec)?\s*\)?"
            for m in re.finditer(pattern2, content, re.DOTALL):
                rank = int(m.group(1))
                title = m.group(2).strip()
                start_s = float(m.group(3))
                end_s = float(m.group(4))
                # Look ahead in content for hook/emotion scores
                after = content[m.end() : m.end() + 500]
                scores = _parse_scores(after)
                # Look for first quote
                quote_match = re.search(r'"([^"]{1,100})"', after)
                key_quote = quote_match.group(1) if quote_match else title[:100]
                clips.append(_mkclip(rank, start_s, end_s, title, key_quote, scores))

        # Format 3: Any line with "(start - end)" or "(~start to end)" timestamps
        if not clips:
            pattern3 = r"(?:^|\n)[^\n]*?\(~?\s*(\d+\.?\d*)s?\s*(?:to|-)\s*(\d+\.?\d*)s?\)?[^\n]*"
            seen = set()
            for m in re.finditer(pattern3, content):
                start_s = float(m.group(1))
                end_s = float(m.group(2))
                key = (start_s, end_s)
                if key in seen or end_s <= start_s:
                    continue
                seen.add(key)
                # Get the surrounding context for description
                ctx = m.group(0).strip()
                quote_match = re.search(r'"([^"]{1,100})"', ctx)
                key_quote = quote_match.group(1) if quote_match else ctx[:100]
                clips.append(_mkclip(len(clips) + 1, start_s, end_s, ctx[:200], key_quote))

        # Format 4: "Clip N: [start - end] = Xs" without bold/parentheses
        if not clips:
            pattern4 = r"(?:^|\n)\s*Clip\s+(\d+)\s*:\s*\[(\d+\.?\d*)\s*-\s*(\d+\.?\d*)\]"
            seen = set()
            for m in re.finditer(pattern4, content):
                rank = int(m.group(1))
                start_s = float(m.group(2))
                end_s = float(m.group(3))
                key = (start_s, end_s)
                if key in seen or end_s <= start_s:
                    continue
                seen.add(key)
                # Look at surrounding 300 chars for description
                ctx_start = max(0, m.start() - 100)
                ctx_end = min(len(content), m.end() + 300)
                ctx = content[ctx_start:ctx_end]
                # Extract quote if any
                quote_match = re.search(r'"([^"]{1,100})"', ctx)
                key_quote = quote_match.group(1) if quote_match else ""
                # Look for scores
                scores = _parse_scores(ctx)
                clips.append(_mkclip(rank, start_s, end_s, ctx[:200], key_quote, scores))

        if clips:
            logger.info(
                f"[llm] Markdown fallback parser recovered {len(clips)} clips"
            )
            return clips
        return None

    def _parse_scores(text):
        """Extract hook/emotion/clarity/monetization scores from text."""
        import re
        scores = {}
        for label in ("hook", "emotion", "clarity", "monetization"):
            pat = rf"{label}\s*[:=]\s*(\d+)"
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                scores[f"{label}_strength" if label == "hook" else f"{label}_impact" if label == "emotion" else f"standalone_{label}" if label == "clarity" else f"{label}_score"] = int(m.group(1))
        return scores

    def _mkclip(rank, start_s, end_s, reasoning, key_quote, scores=None):
        scores = scores or {}
        hook = scores.get("hook_strength", 7)
        emotion = scores.get("emotional_impact", 7)
        clarity = scores.get("standalone_clarity", 7)
        monet = scores.get("monetization_score", 7)
        overall = (hook + emotion + clarity + monet) / 4.0
        return {
            "rank": rank,
            "start_seconds": start_s,
            "end_seconds": end_s,
            "duration_seconds": end_s - start_s,
            "hook_strength": hook,
            "emotional_impact": emotion,
            "standalone_clarity": clarity,
            "monetization_score": monet,
            "overall_score": overall,
            "reasoning": reasoning[:200] if reasoning else "Selected clip",
            "visual_cue": "main subject",
            "key_quote": key_quote[:100] if key_quote else "",
        }

    def _attempt_repair_truncated(content: str, want_array: bool):
        """Try to repair JSON that's been cut off mid-output."""
        import re

        if not content:
            return None
        repaired = content
        # Strategy 1: Find last complete `}` and trim everything after it
        last_close = repaired.rfind("}")
        if last_close != -1:
            candidate = repaired[: last_close + 1]
            if want_array and not candidate.lstrip().startswith("["):
                candidate = "[" + candidate
            if candidate.count("[") > candidate.count("]"):
                candidate = candidate + "]" * (
                    candidate.count("[") - candidate.count("]")
                )
            try:
                parsed = json.loads(candidate)
                logger.info(
                    f"[llm] JSON repair succeeded (strategy 1: trim to last close brace)"
                )
                return parsed
            except json.JSONDecodeError:
                pass

        # Strategy 2: Truncated mid-string — close open string, object, array
        # Look for unterminated string: last `"` before EOL
        # If we have an odd number of unescaped `"`, the last one opened a string
        # that wasn't closed. Close it + close object + close array.
        unescaped_quotes = 0
        i = 0
        while i < len(repaired):
            c = repaired[i]
            if c == "\\" and i + 1 < len(repaired):
                i += 2  # skip escaped char
                continue
            if c == '"':
                unescaped_quotes += 1
            i += 1
        if unescaped_quotes % 2 == 1:
            # Odd number of unescaped quotes = open string at end
            repaired2 = repaired + '"'  # close the string
            # Now close any open object/array
            if want_array:
                repaired2 += "}" * (repaired2.count("{") - repaired2.count("}"))
                repaired2 = "[" + repaired2 if not repaired2.lstrip().startswith("[") else repaired2
                repaired2 += "]" * (repaired2.count("[") - repaired2.count("]"))
            else:
                repaired2 += "}" * (repaired2.count("{") - repaired2.count("}"))
            try:
                parsed = json.loads(repaired2)
                logger.info(
                    f"[llm] JSON repair succeeded (strategy 2: close open string)"
                )
                return parsed
            except json.JSONDecodeError:
                pass

        # Strategy 3: Try progressively shorter substrings (last `},`)
        # Find each `},` and try to parse the prefix up to and including the `}`
        for match in re.finditer(r"\},\s*\{", repaired):
            end = match.start() + 1  # position of the `}` before `,`
            candidate = repaired[:end]
            if want_array and not candidate.lstrip().startswith("["):
                candidate = "[" + candidate
            if candidate.count("[") > candidate.count("]"):
                candidate = candidate + "]" * (
                    candidate.count("[") - candidate.count("]")
                )
            try:
                parsed = json.loads(candidate)
                logger.info(
                    f"[llm] JSON repair succeeded (strategy 3: trim to last complete object)"
                )
                return parsed
            except json.JSONDecodeError:
                continue

        # Strategy 4: Truncated at key-value boundary (after colon, before value)
        # e.g. "emotional_impact":<TRUNCATED> — add a default value then close
        tail = repaired.rstrip()
        if re.search(r':\s*$', tail):
            tail = re.sub(r':\s*$', ': 5', tail)
            tail += "}" * (tail.count("{") - tail.count("}"))
            if want_array:
                if not tail.lstrip().startswith("["):
                    tail = "[" + tail
                tail += "]" * (tail.count("[") - tail.count("]"))
            try:
                parsed = json.loads(tail)
                logger.info(
                    f"[llm] JSON repair succeeded (strategy 4: add default value after colon)"
                )
                return parsed
            except json.JSONDecodeError:
                pass

        # Strategy 5: No complete objects found and expecting array — return empty
        if want_array and "{" in repaired and "}" not in repaired:
            logger.info(
                f"[llm] JSON repair succeeded (strategy 5: empty array fallback)"
            )
            return []
        return None

    try:
        response = client.chat.completions.create(**kwargs)
    except Exception as e:
        err_str = str(e).lower()
        if "response_format" in err_str or "json_object" in err_str or "parameter" in err_str:
            # Retry without json_object — model doesn't support it
            logger.warning(f"[llm] json_object not supported, retrying without it: {e}")
            kwargs.pop("response_format", None)
            response = client.chat.completions.create(**kwargs)
        else:
            raise
    content = response.choices[0].message.content or ""
    finish_reason = getattr(response.choices[0], "finish_reason", None)
    if response_json or response_array:
        logger.debug(
            f"[llm] Raw response ({len(content)} chars, finish={finish_reason}): {content[:500]}"
        )
        # Strip reasoning tags that some models prepend (multiple strategies)
        import re

        for pattern in [
            r"^[\s\S]*?<\/think>\s*",
            r"^<\s*think\s*>[\s\S]*?<\s*\/\s*think\s*>\s*",
            r"^<\|think\|>[\s\S]*?<\|/think\|>\s*",
        ]:
            content_clean = re.sub(
                pattern, "", content, flags=re.IGNORECASE
            ).strip()
            if content_clean and content_clean != content:
                content = content_clean
                break
        content = content.strip()
        if not content and "extra_body" in kwargs:
            logger.warning(f"[llm] Empty response from {model}, retrying without extra_body")
            kwargs.pop("extra_body", None)
            try:
                response = client.chat.completions.create(**kwargs)
                content = response.choices[0].message.content or ""
            except Exception as retry_err:
                logger.error(f"[llm] Retry also failed: {retry_err}")
        if not content:
            logger.error(f"[llm] Empty response from {model}")
            raise ValueError(f"Empty LLM response")
        # Strip markdown code fences
        content = re.sub(r"^```(?:json)?\s*[\r\n]+", "", content)
        content = re.sub(r"\s*```\s*$", "", content)
        content = content.strip()
        # Strip leading preambles
        content = re.sub(
            r"^(?:Sure|Here(?:'s| is)|Below|Based on|Of course)[^\[\{]*?(?=[\[\{])",
            "",
            content,
            flags=re.IGNORECASE | re.DOTALL,
        ).strip()
        # Extract JSON array or object
        parsed = None
        parse_error = None
        if response_array:
            arr_match = re.search(r"\[[\s\S]*\]", content)
            if arr_match:
                try:
                    parsed = json.loads(arr_match.group(0))
                except json.JSONDecodeError as e:
                    parse_error = e
        if parsed is None:
            obj_match = re.search(r"\{[\s\S]*\}", content)
            if obj_match:
                try:
                    parsed = json.loads(obj_match.group(0))
                except json.JSONDecodeError as e:
                    parse_error = e
        if parsed is None:
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError as e:
                parse_error = e
        # If normal parse failed, try to repair truncated JSON
        if parsed is None:
            logger.warning(
                f"[llm] JSON parse failed, attempting truncation repair. "
                f"Reason: {parse_error}. Raw (last 300): ...{content[-300:]}"
            )
            # Retry without json_object if the response has no JSON structure at all
            no_json_structure = "{" not in content and "[" not in content
            if no_json_structure and "response_format" in kwargs:
                logger.warning(
                    "[llm] No JSON structure found, retrying without json_object mode"
                )
                kwargs.pop("response_format", None)
                try:
                    response = client.chat.completions.create(**kwargs)
                    content = response.choices[0].message.content or ""
                    content = content.strip()
                    if content:
                        arr_match = re.search(r"\[[\s\S]*\]", content)
                        if arr_match:
                            try:
                                parsed = json.loads(arr_match.group(0))
                            except json.JSONDecodeError:
                                pass
                        if parsed is None:
                            obj_match = re.search(r"\{[\s\S]*\}", content)
                            if obj_match:
                                try:
                                    parsed = json.loads(obj_match.group(0))
                                except json.JSONDecodeError:
                                    pass
                        if parsed is None:
                            try:
                                parsed = json.loads(content)
                            except json.JSONDecodeError:
                                pass
                except Exception as e:
                    logger.warning(f"[llm] Retry without json_object also failed: {e}")
            if parsed is None:
                parsed = _attempt_repair_truncated(content, response_array)
            if parsed is None and response_array:
                parsed = _attempt_parse_markdown_list(content)
            if parsed is None:
                logger.error(
                    f"[llm] Repair failed. Raw (first 600): {content[:600]}"
                )
                raise ValueError(
                    f"Could not extract valid JSON from LLM response: {parse_error}"
                )
        # Unwrap object wrappers for array responses
        if response_array and isinstance(parsed, dict):
            for key in ("clips", "data", "results", "items", "clips_array"):
                if key in parsed and isinstance(parsed[key], list):
                    return parsed[key]
            if "rank" in parsed and "overall_score" in parsed:
                return [parsed]
            for v in parsed.values():
                if isinstance(v, list):
                    return v
        return parsed
    return content


# ============================================================================
# LLM Function 1: Quality Gate
# ============================================================================

QUALITY_GATE_PROMPT = """You are a content quality gatekeeper for a YouTube Shorts / Facebook Reels channel focused on COMEDY / ENTERTAINMENT content — prioritize videos with jokes, punchlines, and audience reactions.

IMPORTANT: The transcript below was generated by automatic speech recognition (ASR / Whisper) and WILL contain errors, especially for non-English content like Indonesian. Do NOT reject content solely because the transcript looks garbled or nonsensical — ASR errors are expected and normal.

Analyze the VIDEO METADATA (title, description, view count, channel, duration) as the PRIMARY signal. Use the transcript only as a secondary signal to identify topics and viral moments.

DECISION CRITERIA (primary: metadata, secondary: transcript):
- Topic: Trending OR evergreen interesting (broad appeal)?
- Originality: Not pure rehash of viral template?
- Viral moments: At least 2-3 identifiable (hooks, punchlines, surprises)?
- Audience: Broad enough for monetization OR clear niche with established following?
- Language: Accessible (English / Indonesian / multilingual OK)
- Length: Enough content for 3-5 clips 30-60 detik each?
- Does the video have significant view count / engagement? That proves audience interest.

REJECT if:
- Pure music video (instrumental, no speech)
- No speech at all (visual only)
- Too niche / specialist (unless established audience)
- Already widely circulated clips (low uniqueness)
- Completely silent / no audio track

NOTE: "Movie/TV clip" rejection — only reject if the metadata itself explicitly identifies it as a movie/TV show clip (e.g. title contains "episode", "movie", "film", "tv"). If unsure from metadata alone, do NOT assume copyright issues — process it.

OUTPUT JSON only (no explanation):
```json
{{
  "decision": "process" | "skip",
  "confidence": 0.0-1.0,
  "reason": "1-sentence explanation",
  "estimated_viral_potential": 1-10,
  "target_audience": "broad" | "niche_young" | "niche_adult" | "niche_tech" | "niche_entertainment",
  "recommended_focus": "humor" | "comedy" | "insight" | "emotion" | "controversy" | "story",
  "estimated_clips_available": 1-5
}}
```

VIDEO META:
{video_meta}

TRANSCRIPT (first 5000 chars, may contain ASR errors):
{transcript_excerpt}
"""


def is_garbled_transcript(text: str) -> tuple:
    """Detect auto-generated transcripts that are too garbled to extract clips.

    Returns (is_garbled, reason). Reasons:
      - "empty"
      - "too_short"      (<200 chars)
      - "too_few_words"  (<20 words)
      - "repetitive"     (single word >30% of all words)
      - "low_alpha"      (alpha chars <40% of total — symbols/numbers dominant)
    """
    if not text or not text.strip():
        return True, "empty"
    stripped = text.strip()
    if len(stripped) < 200:
        return True, "too_short"
    words = stripped.split()
    if len(words) < 20:
        return True, "too_few_words"

    from collections import Counter
    counter = Counter(w.lower() for w in words)
    top_word, top_count = counter.most_common(1)[0]
    if top_count / len(words) > 0.3:
        return True, f"repetitive:{top_word}({top_count}/{len(words)})"

    alpha = sum(1 for c in stripped if c.isalpha())
    if alpha / max(len(stripped), 1) < 0.4:
        return True, "low_alpha"

    # Check average word length — garbled ASR output tends to have very short words
    words_list = [w for w in words if len(w) > 0]
    if words_list:
        avg_word_len = sum(len(w) for w in words_list) / len(words_list)
        if avg_word_len < 3.5:
            return True, f"low_avg_word_len:{avg_word_len:.1f}"

    return False, "ok"


def quality_gate(transcript: str, video_meta: dict) -> dict:
    """Decide whether video is worth processing."""
    cfg = load_config()
    gate_cfg = cfg.get("quality_gate", {})
    temp = gate_cfg.get("llm_temperature", 0.3)

    # Fix #6: reject very low-resolution source before LLM call (saves tokens + avoids blurry output)
    min_source_height = gate_cfg.get("min_source_height", 360)
    src_height = video_meta.get("height") or video_meta.get("resolution_height") or 0
    if src_height and src_height < min_source_height:
        return {
            "decision": "skip",
            "reason": (
                f"Source resolution too low ({src_height}p). "
                f"Minimum required: {min_source_height}p. Upscaling dari {src_height}p → 1080p = blur parah."
            ),
            "confidence": 0.0,
            "estimated_viral_potential": 0,
            "target_audience": "broad",
            "recommended_focus": "humor",
            "estimated_clips_available": 0,
        }

    prompt = QUALITY_GATE_PROMPT.format(
        video_meta=json.dumps(video_meta, indent=2),
        transcript_excerpt=transcript[:5000],
    )
    result = call_llm(prompt, temperature=temp)

    # Apply thresholds from config
    min_viral = gate_cfg.get("min_viral_potential", 5)
    min_confidence = gate_cfg.get("min_confidence", 0.6)

    # Override decision if below thresholds
    if (
        result.get("estimated_viral_potential", 0) < min_viral
        or result.get("confidence", 0) < min_confidence
    ):
        result["decision"] = "skip"
        result["reason"] = (
            result.get("reason", "")
            + f" [Below thresholds: viral<{min_viral} or conf<{min_confidence}]"
        )

    return result


# ============================================================================
# LLM Function 2: Clip Selection
# ============================================================================

CLIP_SELECTION_PROMPT = """You are a comedy curator for Indonesian content — find the FUNNIEST 30-60 second clip from this segment.

Score 1-3 on each criteria:
- punchline_detected: Ada twist/kejutan ("ternyata", "tapi", plot twist)?
  3 = Strong punchline with setup + payoff
  2 = Subtle joke or mild surprise
  1 = No punchline (just talking)

- setup_quality: Build-up before punchline?
  3 = Clear setup → punchline
  2 = Some build-up
  1 = No structure

- reaction_present: Ada tawa/reaksi? (wkwk, haha, astaga, dll)
  3 = Laughter, "wkwkwk", clear audience reaction
  2 = Chuckle, mild reaction
  1 = No reaction

- hook_quality: 3 detik pertama bikin penasaran?
  3 = Question, bold claim, intriguing
  2 = Mild curiosity
  1 = Boring opening

- standalone_ok: Bisa dipotong tanpa full konteks?
  3 = Self-contained joke
  2 = Needs little context
  1 = Makes no sense alone

GOOD EXAMPLES (score 3):
  "temen gue bilang ini cocok buat lo... ternyata itu kain pel!"
  → punchline=3 (twist), reaction=3 (wkwkwk), hook=3 (setup)
   Why: Jelas ada twist + reaksi audiens

  "orang indo kalo ditanya 'udah makan?' jawab 'belum...' padahal baru abis nasi padang"
  → punchline=3 (twist relatable), setup=3 (build-up bagus)
   Why: Twist relatable, punchline jelas

BAD EXAMPLES (score 1):
  "kemarin gue ke pasar, panas banget, terus pulang"
  → punchline=1 (cerita biasa), reaction=1 (no reaction)
   Why: Sehari-hari, no twist, no punchline

OUTPUT: Return a JSON array. If this segment has NO funny moment, return [].
If there IS a clip, return [{{single clip object}}].

[{{
  "rank": 1,
  "start_seconds": <float>,
  "end_seconds": <float>,
  "duration_seconds": <float>,
  "punchline_detected": 1-3,
  "setup_quality": 1-3,
  "reaction_present": 1-3,
  "hook_quality": 1-3,
  "standalone_ok": 1-3,
  "overall_score": <1.0-3.0>,
  "reasoning": "<max 80 chars describing the funny moment>",
  "visual_cue": "<max 60 chars>",
  "key_quote": "<max 100 chars, the punchline/funniest line>"
}}]

RULES:
- Return 0 or 1 clip only (for this segment)
- No prose, no markdown fences
- overall_score = average of all 5 scores
- Be honest: real punchline = 3, normal chat = 1

SEGMENT:
{chunk_text}
"""


def _ensure_clip_fields(clip: dict) -> dict:
    """Ensure clip has all required fields for comedy scoring."""
    start = clip.get("start_seconds", 0)
    end = clip.get("end_seconds", 0)
    duration = clip.get("duration_seconds", end - start)

    punchline = clip.get("punchline_detected", 1)
    setup = clip.get("setup_quality", 1)
    reaction = clip.get("reaction_present", 1)
    hook = clip.get("hook_quality", 1)
    standalone = clip.get("standalone_ok", 1)

    # Safety: ensure start < end
    if duration <= 0:
        duration = max(end - start, 30)
        end = start + duration

    clip["start_seconds"] = start
    clip["end_seconds"] = end
    clip["duration_seconds"] = duration
    clip["punchline_detected"] = punchline
    clip["setup_quality"] = setup
    clip["reaction_present"] = reaction
    clip["hook_quality"] = hook
    clip["standalone_ok"] = standalone
    clip["overall_score"] = clip.get("overall_score",
        (punchline + setup + reaction + hook + standalone) / 5.0)
    clip["reasoning"] = clip.get("reasoning", "Comedy segment")
    clip["visual_cue"] = clip.get("visual_cue", "speaker")
    clip["key_quote"] = clip.get("key_quote", "")

    # Backward compat fields for processor.py
    clip["hook_strength"] = max(1, min(10, round(hook * 3.33)))
    clip["emotional_impact"] = max(1, min(10, round(punchline * 3.33)))
    clip["standalone_clarity"] = max(1, min(10, round(standalone * 3.33)))
    clip["monetization_score"] = max(1, min(10, round((punchline + setup + reaction) / 3 * 3.33)))
    return clip


def select_clips(transcript_segments: list) -> list:
    """Select best comedy clips from transcript. FORCES minimum 2 clips."""
    cfg = load_config()
    cs_cfg = cfg.get("clip_selection", {})
    temp = cs_cfg.get("llm_temperature", 0.3)
    target_clips = cs_cfg.get("max_clips_per_video", 3)
    min_required = cs_cfg.get("min_clips_per_video", 2)
    max_chunks = cs_cfg.get("max_chunks_to_analyze", 15)

    segments = [s for s in transcript_segments if s.get('text', '').strip()]
    if not segments:
        logger.warning("[select_clips] No segments with text")
        return []

    # PRE-FILTER: reaction keywords for boost
    reaction_kw = ["wkwk", "haha", "hehe", "lucu", "gila", "astaga",
                   "ya ampun", "anjir", "anjay", "buset", "waduh",
                   "🤣", "😂", "😭", "😱"]

    # SPLIT into 45-second chunks
    chunks = []
    cur_chunk = []
    cur_start = 0
    for seg in segments:
        seg_end = seg.get('end', 0)
        if cur_chunk and seg_end - cur_start > 45:
            chunks.append(cur_chunk)
            cur_chunk = []
            cur_start = seg.get('start', seg_end)
        cur_chunk.append(seg)
    if cur_chunk:
        chunks.append(cur_chunk)

    # Limit chunks to avoid excessive LLM calls on long videos
    if len(chunks) > max_chunks:
        logger.info(f"[select_clips] Truncating {len(chunks)} chunks to max {max_chunks}")
        # Keep first, last, and highest-reaction chunks
        reaction_scores = []
        for i, chunk in enumerate(chunks):
            txt = ' '.join(s.get('text', '') for s in chunk).lower()
            score = sum(1 for kw in reaction_kw if kw in txt)
            reaction_scores.append((i, score))
        reaction_scores.sort(key=lambda x: x[1], reverse=True)
        keep_indices = {0, len(chunks) - 1}  # always keep first + last
        for idx, _ in reaction_scores[:max_chunks - 2]:
            keep_indices.add(idx)
        chunks = [chunks[i] for i in sorted(keep_indices)[:max_chunks]]

    # SCORE each chunk via LLM (sequential)
    all_clips = []
    for chunk in chunks:
        chunk_text = "\n".join(
            f"[{s.get('start', 0):.1f}s - {s.get('end', 0):.1f}s] {s.get('text', '')}"
            for s in chunk
        )
        has_reaction = any(kw in chunk_text.lower() for kw in reaction_kw)
        prompt = CLIP_SELECTION_PROMPT.format(chunk_text=chunk_text[:2000])
        try:
            result = call_llm(prompt, temperature=temp, max_tokens=800, response_array=True)
            if isinstance(result, list):
                for clip in result:
                    if isinstance(clip, dict):
                        clip = _ensure_clip_fields(clip)
                        clip['_reaction_boost'] = has_reaction
                        all_clips.append(clip)
        except Exception as e:
            logger.warning(f"[select_clips] Chunk failed: {e}")

    # Apply reaction boost (+0.3)
    for c in all_clips:
        if c.get('_reaction_boost'):
            c['overall_score'] = min(c.get('overall_score', 0) + 0.3, 3.0)

    # REMOVE OVERLAPS: keep higher score
    all_clips.sort(key=lambda c: c.get('overall_score', 0), reverse=True)
    deduped = []
    for clip in all_clips:
        s1 = clip.get('start_seconds', 0)
        e1 = clip.get('end_seconds', 0)
        overlap = False
        for exist in deduped:
            s2 = exist.get('start_seconds', 0)
            e2 = exist.get('end_seconds', 0)
            if not (e1 <= s2 or e2 <= s1):
                overlap = True
                break
        if not overlap:
            dur = e1 - s1
            # ponytail: duration range uses config min/max from config.json
            min_dur = cs_cfg.get("min_clip_duration_seconds", 45)
            max_dur = cs_cfg.get("max_clip_duration_seconds", 90)
            if min_dur <= dur <= max_dur:
                deduped.append(clip)

    deduped.sort(key=lambda c: c.get('overall_score', 0), reverse=True)
    deduped = deduped[:target_clips]

    # RETRY if < min_required
    if len(deduped) < min_required:
        logger.info(f"[select_clips] Only {len(deduped)} clips — retrying with full transcript")
        try:
            full = "\n".join(
                f"[{s.get('start', 0):.1f}s - {s.get('end', 0):.1f}s] {s.get('text', '')}"
                for s in segments
            )
            retry_prompt = """You are a comedy curator. CRITICAL: You MUST find at least 2 clips from this video.

{full_transcript}

Output at least 2 clips, up to 3. Even if content seems boring, find ANY funny/interesting moment. Be inclusive.

Use this exact JSON format:
[{{
  "rank": 1,
  "start_seconds": <float>,
  "end_seconds": <float>,
  "duration_seconds": <float>,
  "punchline_detected": 1-3,
  "setup_quality": 1-3,
  "reaction_present": 1-3,
  "hook_quality": 1-3,
  "standalone_ok": 1-3,
  "overall_score": <1.0-3.0>,
  "reasoning": "<max 80 chars>",
  "visual_cue": "<max 60 chars>",
  "key_quote": "<max 100 chars>"
}}]

Output JSON array only — no prose, no markdown.""".format(full_transcript=full[:6000])
            retry = call_llm(retry_prompt, temperature=0.2, max_tokens=2800, response_array=True)
            if isinstance(retry, list):
                for clip in retry:
                    if isinstance(clip, dict):
                        clip = _ensure_clip_fields(clip)
                        s = clip.get('start_seconds', 0)
                        e = clip.get('end_seconds', 0)
                        dur = e - s
                        if 45 <= dur <= 90:
                            ok = True
                            for exist in deduped:
                                if not (e <= exist.get('start_seconds', 0) or exist.get('end_seconds', 0) <= s):
                                    ok = False
                                    break
                            if ok:
                                deduped.append(clip)
                deduped.sort(key=lambda c: c.get('overall_score', 0), reverse=True)
                deduped = deduped[:target_clips]
        except Exception as e:
            logger.warning(f"[select_clips] Retry failed: {e}")

    # FALLBACK synthetic clips if still < min_required
    if len(deduped) < min_required and segments:
        logger.info(f"[select_clips] Creating fallback clips — only got {len(deduped)}")
        used = [(c.get('start_seconds', 0), c.get('end_seconds', 0)) for c in deduped]

        # Merge consecutive segments into 20-90s blocks
        blocks = []
        cur_block_segs = []
        cur_start = None
        for seg in segments:
            s = seg.get('start', 0)
            e = seg.get('end', 0)
            t = seg.get('text', '')

            if cur_start is None:
                cur_start = s
                cur_block_segs = [seg]
            else:
                block_end = cur_block_segs[-1].get('end', 0)
                gap = s - block_end
                if gap > 5 or (e - cur_start) > 90:
                    blocks.append((cur_start, cur_block_segs))
                    cur_start = s
                    cur_block_segs = [seg]
                else:
                    cur_block_segs.append(seg)

            if e - cur_start >= 45:
                blocks.append((cur_start, cur_block_segs))
                cur_start = None
                cur_block_segs = []

        if cur_block_segs and cur_start is not None:
            blocks.append((cur_start, cur_block_segs))

        # Score blocks by reaction keywords + word density
        scored_blocks = []
        for start_s, segs in blocks:
            block_text = ' '.join(s.get('text', '') for s in segs)
            block_end = segs[-1].get('end', 0)
            wc = len(block_text.split())
            olap = any(not (block_end <= us or ue <= start_s) for us, ue in used)
            if not olap and wc > 5:
                has_rx = any(kw in block_text.lower() for kw in reaction_kw)
                scored_blocks.append({
                    'start_seconds': start_s,
                    'end_seconds': block_end,
                    'has_reaction': has_rx,
                    'word_count': wc,
                    'text': block_text[:100],
                })

        scored_blocks.sort(key=lambda x: (x['has_reaction'], x['word_count']), reverse=True)
        for blk in scored_blocks:
            if len(deduped) >= min_required:
                break
            dur = blk['end_seconds'] - blk['start_seconds']
            if 45 <= dur <= 90:
                deduped.append(_ensure_clip_fields({
                    'rank': len(deduped) + 1,
                    'start_seconds': blk['start_seconds'],
                    'end_seconds': blk['end_seconds'],
                    'duration_seconds': dur,
                    'punchline_detected': 2 if blk['has_reaction'] else 1,
                    'setup_quality': 1,
                    'reaction_present': 2 if blk['has_reaction'] else 1,
                    'hook_quality': 1,
                    'standalone_ok': 1,
                    'overall_score': 1.5 if blk['has_reaction'] else 1.0,
                    'reasoning': 'Fallback: active segment',
                    'visual_cue': 'speaker',
                    'key_quote': blk['text'][:100],
                }))

    deduped.sort(key=lambda c: c.get('overall_score', 0), reverse=True)
    deduped = deduped[:target_clips]
    for i, c in enumerate(deduped, 1):
        c['rank'] = i

    logger.info(f"[select_clips] Final: {len(deduped)} clips")
    
    # ========== CLIPVIRAL INTEGRATION ==========
    if CLIPVIRAL_ENABLED and deduped:
        logger.info("[select_clips] Applying viral scoring...")
        
        # Extract features for each clip
        clips_with_features = []
        for clip in deduped:
            features = extract_clip_features(clip)
            clip.update(features)  # Add viral features to clip
            clips_with_features.append(clip)
        
        # Select best 2 clips using viral scorer
        selection_result = _clip_selector.select_clips(
            clips_with_features,
            min_clips=min_required,
            max_clips=target_clips
        )
        
        # Log selection summary
        logger.info(_clip_selector.get_selection_summary(selection_result))
        
        # Prepare final clips with metadata
        final_clips = []
        if selection_result["clip_a"]:
            clip_a = selection_result["clip_a"]
            clip_a["_selection_type"] = "A_viral"
            clip_a["_viral_metadata"] = {
                "viral_score": clip_a.get("viral_score", 0),
                "predicted_views": _ml_model.predict({
                    "hook": clip_a.get("hook", 5),
                    "duration": clip_a.get("duration", 45),
                    "title_present": clip_a.get("has_title", False),
                    "audience": clip_a.get("audience", "broad"),
                    "emotion": clip_a.get("emotion", "humor"),
                    "upload_hour": 12
                }) if _ml_model.is_trained else None
            }
            final_clips.append(clip_a)
        
        if selection_result["clip_b"]:
            clip_b = selection_result["clip_b"]
            clip_b["_selection_type"] = "B_stable"
            clip_b["_viral_metadata"] = {
                "viral_score": clip_b.get("viral_score", 0),
                "predicted_views": _ml_model.predict({
                    "hook": clip_b.get("hook", 5),
                    "duration": clip_b.get("duration", 45),
                    "title_present": clip_b.get("has_title", False),
                    "audience": clip_b.get("audience", "broad"),
                    "emotion": clip_b.get("emotion", "humor"),
                    "upload_hour": 12
                }) if _ml_model.is_trained else None
            }
            final_clips.append(clip_b)
        
        # If viral selection succeeded, use it
        if len(final_clips) >= min_required:
            logger.info(f"[select_clips] Using viral-selected clips: {len(final_clips)}")
            return final_clips
        else:
            logger.warning("[select_clips] Viral selection insufficient, using original")
    
    # ========== END CLIPVIRAL ==========
    
    return deduped


# ============================================================================
# LLM Function 3: Title + Caption Generation
# ============================================================================

TITLE_GENERATION_PROMPT = """You are a viral copywriter for {platform_name}.

Generate TITLE VARIANTS for this short-form clip.

REQUIREMENTS:
- Title length: Max {title_max_chars} characters
- SEO-optimized: Include 1-2 keywords naturally
- Curiosity-driven: But NOT misleading clickbait
- Style: {title_style}
- 2 variants for A/B testing
- CRITICAL: Title, caption, and hashtags MUST be UNIQUE — do NOT repeat or closely resemble any previously used titles/descriptions/tags shown below

ALSO GENERATE:
- Caption: 1-2 sentences, max {caption_max_chars} characters
- Hashtags: 3-5 tags (mix trending + niche + content-specific)
- Thumbnail text: 3-5 words, CLICKBAIT style — make people curious/shocked/excited to click

OUTPUT JSON only:
{{
  "title_variants": ["Variant A", "Variant B"],
  "caption": "Engaging 1-2 sentence description",
  "hashtags": ["#tag1", "#tag2", "#tag3"],
  "thumbnail_text": "CLICKBAIT 3-5 word overlay that sparks curiosity"
}}

CLIP CONTEXT:
- Topic: {clip_topic}
- Key quote: {clip_quote}
- Hook strength: {hook_strength}/10
- Target audience: {target_audience}

PREVIOUSLY USED TITLES/DESCRIPTIONS/TAGS (DO NOT USE OR CLOSELY RESEMBLE):
{seo_history}
"""


def generate_title(clip_info: dict, platform: str = "youtube_shorts") -> dict:
    """Generate platform-optimized title, caption, hashtags — always unique."""
    cfg = load_config()
    title_cfg = cfg.get("title_generation", {})
    platform_cfg = title_cfg.get("platforms", {}).get(platform, {})

    temp = title_cfg.get("llm_temperature", 0.8)
    style = platform_cfg.get("title_style", "curiosity_driven")

    try:
        from seo_history import get_seo_summary_for_llm
        seo_history = get_seo_summary_for_llm(limit=15)
    except Exception:
        seo_history = "Belum ada riwayat."

    prompt = TITLE_GENERATION_PROMPT.format(
        platform_name=platform.replace("_", " ").title(),
        title_max_chars=platform_cfg.get("title_max_chars", 60),
        caption_max_chars=platform_cfg.get("caption_max_chars", 200),
        title_style=style,
        clip_topic=clip_info.get("topic", ""),
        clip_quote=clip_info.get("key_quote", ""),
        hook_strength=clip_info.get("hook_strength", 5),
        target_audience=clip_info.get("target_audience", "broad"),
        seo_history=seo_history,
    )
    
    try:
        result = call_llm(prompt, temperature=temp)
        # Validate and add fallback if title generation failed
        if not result or not isinstance(result, dict):
            raise ValueError("Invalid LLM response")
        
        # Ensure title_variants is never empty
        if not result.get("title_variants"):
            topic = clip_info.get("topic", "")
            key_quote = clip_info.get("key_quote", "")
            if key_quote and len(key_quote) > 5:
                # Generate from key quote
                result["title_variants"] = [f"{key_quote[:50]}..."]
            elif topic:
                # Fallback to video title
                result["title_variants"] = [topic[:60]]
            else:
                result["title_variants"] = ["Viral Moment"]
        
        # Ensure other required fields exist
        result.setdefault("caption", clip_info.get("key_quote", "")[:200] or "Watch this viral moment!")
        result.setdefault("hashtags", ["#shorts", "#viral", "#trending"])
        result.setdefault("thumbnail_text", "")
        
        return result
    except Exception as e:
        logger.warning(f"[generate_title] LLM failed: {e}, using fallback")
        # Ultimate fallback: generate from clip info
        topic = clip_info.get("topic", "")
        key_quote = clip_info.get("key_quote", "")
        focus = clip_info.get("recommended_focus", "entertainment")
        
        if key_quote and len(key_quote) > 5:
            title = f"{key_quote[:50]}..." if len(key_quote) > 50 else key_quote
        elif topic:
            title = topic[:60]
        else:
            title = "Viral Shorts"
        
        return {
            "title_variants": [title],
            "caption": f"Watch this {focus} moment! #shorts #viral",
            "hashtags": ["#shorts", "#viral", "#trending"],
            "thumbnail_text": title[:30] if len(title) > 30 else title,
        }


# ============================================================================
# LLM Function 4: Posting Strategy — optimal upload schedule
# ============================================================================

POSTING_STRATEGY_PROMPT = """You are a YouTube Shorts posting strategist. Determine the optimal upload schedule for short-form clips.

CONTEXT:
- Platform: YouTube Shorts
- Region: Indonesia (WIB timezone)
- Content topic: {clip_topic}
- Target audience: {target_audience}
- Recommended focus: {recommended_focus}
- Current time (WIB): {current_time_wib}
- Optimal posting hours (WIB): {optimal_hours}
- Best weekdays: {best_weekdays}
- Today is: {today_weekday}

DECIDE for each clip in the batch:
1. Should the first clip go out NOW, or wait for the next optimal hour?
2. What gap between clips (minimum {min_gap_hours} hours)?
3. Is today a good posting day?

OUTPUT JSON only:
{{
  "strategy": "spread" | "batch_today" | "delay_to_tomorrow",
  "first_clip_delay_hours": <int 0-24, 0=immediate>,
  "gap_between_clips_hours": <int, min {min_gap_hours}>,
  "schedule_summary": "1-2 sentence plan",
  "reasoning": "brief explanation why this timing"
}}

CLIPS IN BATCH: {clips_count}
"""


def determine_posting_schedule(clip_info: dict, clips_count: int, current_time_wib: str = None) -> dict:
    """LLM determines optimal posting schedule for a batch of clips."""
    cfg = load_config()
    ps_cfg = cfg.get("posting_strategy", {})
    temp = ps_cfg.get("llm_temperature", 0.3)

    if current_time_wib is None:
        from datetime import datetime, timezone, timedelta
        wib = timezone(timedelta(hours=7))
        current_time_wib = datetime.now(wib).strftime("%A %H:%M")

    today_weekday = current_time_wib.split(" ")[0] if " " in current_time_wib else "Monday"

    prompt = POSTING_STRATEGY_PROMPT.format(
        clip_topic=clip_info.get("topic", "general"),
        target_audience=clip_info.get("target_audience", "broad"),
        recommended_focus=clip_info.get("recommended_focus", "entertainment"),
        current_time_wib=current_time_wib,
        optimal_hours=ps_cfg.get("youtube_optimal_hours_wib", [14, 15, 16, 17, 18, 19, 20]),
        best_weekdays=ps_cfg.get("youtube_best_weekdays", ["Monday", "Tuesday", "Wednesday"]),
        today_weekday=today_weekday,
        min_gap_hours=ps_cfg.get("min_hours_between_same_platform_posts", 4),
        clips_count=clips_count,
    )
    try:
        result = call_llm(prompt, temperature=temp)
        return result
    except Exception as e:
        logger.warning(f"[llm] Posting strategy failed: {e} — using defaults")
        return {
            "strategy": "spread",
            "first_clip_delay_hours": 0,
            "gap_between_clips_hours": ps_cfg.get("min_hours_between_same_platform_posts", 4),
            "schedule_summary": f"Upload {clips_count} clips with {ps_cfg.get('min_hours_between_same_platform_posts', 4)}h gap",
            "reasoning": "Fallback: LLM unavailable",
        }


# ============================================================================
# LLM Function 5: Performance Learning — analyze + optimize
# ============================================================================

PERFORMANCE_LEARNING_PROMPT = """You are a content performance analyst. Analyze historical upload data and provide actionable recommendations to improve video performance.

HISTORICAL DATA (recent uploads):
{performance_data}

ANALYZE THESE PATTERNS:
{topics_to_learn}

OUTPUT JSON only:
{{
  "findings": "1-2 sentence overall insight",
  "recommendations": ["recommendation 1", "recommendation 2", "recommendation 3"],
  "best_posting_hours": <list of int hours WIB that perform best>,
  "title_advice": "specific title optimization tip",
  "clip_duration_recommendation": "optimal duration range",
  "audience_insight": "what target_audience works best",
  "hashtag_advice": "hashtag strategy tip"
}}
"""


def analyze_performance(performance_data: list, topics_to_learn: list = None) -> dict:
    """Analyze historical performance data and return optimization recommendations."""
    cfg = load_config()
    pl_cfg = cfg.get("performance_learning", {})
    temp = pl_cfg.get("llm_temperature", 0.2)

    if topics_to_learn is None:
        topics_to_learn = pl_cfg.get("what_to_learn", [
            "topic_performance_patterns",
            "title_style_effectiveness",
            "caption_style_effectiveness",
            "posting_time_effectiveness",
            "clip_duration_optimal",
        ])

    # Format performance data for LLM (limit to recent entries)
    formatted = json.dumps(performance_data[-20:], indent=2, default=str)

    prompt = PERFORMANCE_LEARNING_PROMPT.format(
        performance_data=formatted[:6000],
        topics_to_learn="\n".join(f"- {t}" for t in topics_to_learn),
    )
    try:
        result = call_llm(prompt, temperature=temp)
        return result
    except Exception as e:
        logger.warning(f"[llm] Performance analysis failed: {e}")
        return {
            "findings": "Analysis unavailable",
            "recommendations": [],
            "best_posting_hours": cfg.get("posting_strategy", {}).get("youtube_optimal_hours_wib", [14, 15, 16, 17, 18, 19, 20]),
            "title_advice": "",
            "clip_duration_recommendation": "",
            "audience_insight": "",
            "hashtag_advice": "",
        }


# ============================================================================
# LLM Function 6: Translation (Feature 1 — Subtitle Overlay)
# ============================================================================

TRANSLATE_PROMPT = """You are a professional subtitle translator for short-form video (YouTube Shorts, TikTok, Reels).

Translate the following transcript segments from {source_lang} to {target_lang}.

STRICT RULES:
1. Output MUST be a JSON array, one element per input segment (preserve order, same length).
2. Each element: {{"id": <int>, "text": "<translated text>"}}
3. Match the tone and register of the original (casual stays casual, formal stays formal).
4. Keep idioms culturally equivalent — don't translate word-for-word if it sounds unnatural.
5. Preserve meaning. NEVER add commentary, NEVER omit content, NEVER summarize.
6. Keep text CONCISE — subtitle-friendly. Aim for similar word count to original (not necessarily 1:1).
7. Proper nouns (names, brands) stay in original language unless commonly translated.
8. If a segment is already in {target_lang}, return it unchanged.
9. NEVER include timestamps in output text — only the translated dialogue.

{fmt_instructions}
INPUT SEGMENTS (JSON):
{segments_json}
"""


def _format_translate_prompt(target_lang: str, source_lang: str, segments: list,
                              context_aware: bool, max_chars: int) -> str:
    """Build the LLM prompt for translating a batch of segments."""
    fmt_instructions = (
        f"FORMAT: Each output text MUST be ≤{max_chars} characters (subtitle line limit). "
        f"Split long translations into multiple short lines using \\n if needed (max 2 lines)."
    )
    if context_aware:
        fmt_instructions += (
            " Use surrounding segments as context for natural flow and pronoun resolution."
        )
    else:
        fmt_instructions += " Translate each segment independently (no surrounding context)."

    minimal = [
        {"id": i, "text": seg.get("text", "")}
        for i, seg in enumerate(segments)
    ]
    return TRANSLATE_PROMPT.format(
        source_lang=source_lang if source_lang != "auto" else "auto-detected",
        target_lang=target_lang,
        segments_json=json.dumps(minimal, ensure_ascii=False, indent=2),
        fmt_instructions=fmt_instructions,
    )


def translate_segments(segments: list, target_language: str = None,
                       source_language: str = None) -> list:
    """Translate Whisper segments to a target language using the LLM.

    Args:
        segments: list of {"start": float, "end": float, "text": str} from Whisper.
        target_language: ISO code (e.g. "en", "id"). Falls back to config "translation.target_language".
        source_language: ISO code or "auto". Falls back to config "translation.source_language".

    Returns:
        New list of segments with "text" replaced by translated text (timing preserved).
        Returns input unchanged on failure (configurable via "fallback_on_error").

    Notes:
        - Uses batched LLM calls (config "translation.batch_size") to limit token usage.
        - Preserves original start/end timing by default (config "translation.preserve_timing").
        - Idempotent: calling twice with same target is safe (LLM will return unchanged).
    """
    if not segments:
        return segments

    cfg = load_config()
    tr_cfg = cfg.get("translation", {})
    if not tr_cfg.get("enabled", False):
        logger.info("[translate] Translation disabled in config — returning original segments")
        return segments

    target_lang = target_language or tr_cfg.get("target_language", "en")
    source_lang = source_language or tr_cfg.get("source_language", "auto")
    batch_size = max(1, int(tr_cfg.get("batch_size", 10)))
    context_aware = tr_cfg.get("context_aware", True)
    max_chars = int(tr_cfg.get("max_chars_per_segment", 60))
    preserve_timing = tr_cfg.get("preserve_timing", True)
    temp = tr_cfg.get("llm_temperature", 0.3)
    fallback = tr_cfg.get("fallback_on_error", "use_original")

    logger.info(
        f"[translate] {len(segments)} segments → {target_lang} "
        f"(source={source_lang}, batch={batch_size}, context={context_aware})"
    )

    translated = list(segments)  # copy — mutate text in-place

    for batch_start in range(0, len(segments), batch_size):
        batch = segments[batch_start:batch_start + batch_size]
        try:
            prompt = _format_translate_prompt(
                target_lang=target_lang,
                source_lang=source_lang,
                segments=batch,
                context_aware=context_aware,
                max_chars=max_chars,
            )
            result = call_llm(prompt, temperature=temp, response_array=True)
            if not isinstance(result, list):
                raise ValueError(f"Expected JSON array, got {type(result).__name__}")

            id_to_text = {}
            for item in result:
                if not isinstance(item, dict):
                    continue
                idx = item.get("id")
                txt = item.get("text", "").strip()
                if idx is not None and txt:
                    id_to_text[int(idx)] = txt

            for i, seg in enumerate(batch):
                global_idx = batch_start + i
                if i in id_to_text:
                    new_text = id_to_text[i]
                    if preserve_timing:
                        translated[global_idx] = {**seg, "text": new_text}
                    else:
                        # Re-distribute duration proportionally to text length
                        orig_len = max(len(seg.get("text", "")), 1)
                        new_len = max(len(new_text), 1)
                        ratio = new_len / orig_len
                        new_dur = (seg["end"] - seg["start"]) * ratio
                        translated[global_idx] = {
                            **seg,
                            "start": seg["start"],
                            "end": seg["start"] + new_dur,
                            "text": new_text,
                        }
            logger.info(
                f"[translate] Batch {batch_start}-{batch_start + len(batch)} OK "
                f"({len(id_to_text)}/{len(batch)} segments translated)"
            )
        except Exception as e:
            logger.warning(f"[translate] Batch {batch_start} failed: {e}")
            if fallback == "abort":
                logger.error("[translate] Aborting translation (fallback=abort)")
                return segments
            elif fallback == "skip_translation":
                logger.info("[translate] Skipping remaining batches")
                break
            # else: use_original — keep originals for this batch (already in `translated`)

    return translated


# ============================================================================
# CLI Test
# ============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    # Test quality gate with sample
    sample_transcript = """
    Today we're going to talk about AI tools that can replace your job.
    Did you know that 60% of jobs could be automated by AI in the next 5 years?
    Let me show you 10 tools that are already doing this.
    The first one is GitHub Copilot, which can write code for you automatically.
    """

    sample_meta = {
        "title": "AI Tools 2026",
        "duration_seconds": 600,
        "channel": "TechNews",
        "views": 50000,
    }

    try:
        result = quality_gate(sample_transcript, sample_meta)
        print("=== Quality Gate Result ===")
        print(json.dumps(result, indent=2))
    except Exception as e:
        logger.error(f"Test failed: {e}")
        logger.info("Make sure .env is configured with LLM_BASE_URL + LLM_API_KEY")
