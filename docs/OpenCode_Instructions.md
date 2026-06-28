# OpenCode Instruction: Comedy Clip Selection Overhaul

## Scope: ONLY modify clip selection logic in these files
- `ai_analyzer.py` — CLIP_SELECTION_PROMPT, QUALITY_GATE_PROMPT, select_clips(), _ensure_clip_fields()
- `config.json` — clip_selection section ONLY
- `processor.py` — clip selection step in process_video() ONLY

## DO NOT TOUCH
- Video editing/resolution/color grading/upscaling/sharpening
- Download, upload (YouTube/Facebook), notifications, titles, captions, hashtags
- Quality gate decision logic (only comedy focus in prompt)
- Whisper transcription
- Performance learning, SEO history
- Memory management, storage, safety

---

## Change 1: CLIP_SELECTION_PROMPT (ai_analyzer.py, line 587)

### Replace the entire prompt (lines 587-636) with:

```python
CLIP_SELECTION_PROMPT = """You are a comedy content curator for Indonesian entertainment — finding the FUNNIEST 30-60 second clips for YouTube Shorts / Facebook Reels.

CRITICAL INSTRUCTION: You MUST find at least 2 clips. Every video has at least 2 funny moments. If unsure, be inclusive.

Analyze each 45-second chunk carefully. Score EVERY chunk using these criteria (1-3 scale):

SCORING CRITERIA (1-3 each):
- punchline_detected: Ada twist/kejutan? ("ternyata", "tapi", plot twist)?
  3 = Strong punchline with setup + payoff
  2 = Subtle joke or mild surprise
  1 = No punchline (just talking)

- setup_quality: Build-up before the punchline good?
  3 = Clear setup → punchline structure
  2 = Some build-up but not tight
  1 = No setup, just random statement

- reaction_present: Ada tawa/reaksi audiens?
  3 = Laughter, "wkwkwk", or clear audience reaction
  2 = Chuckle, smile, or verbal reaction ("ya ampun")
  1 = No reaction

- hook_quality: 3 detik pertama bikin penasaran?
  3 = Question, bold claim, or intriguing statement
  2 = Mild curiosity
  1 = Boring opening

- standalone_ok: Bisa dipotong tanpa konteks?
  3 = Self-contained joke, viewer gets it
  2 = Needs a little context
  1 = Makes no sense alone

EXAMPLES OF GOOD CLIPS (score 3s):
  "temen gue bilang wah ini cocok buat lo... ternyata itu kain pel!"
  → punchline=3 (kejutan), reaction=3 (wkwkwk), hook=3 (setup makes curious)
  → Why: Ada twist jelas + reaksi audiens langsung

  "orang indo kalo ditanya 'udah makan belum?' jawabnya 'belum...' padahal baru abis nasi padang"
  → punchline=3 (plot twist relatable), setup=3 (build-up bagus)
  → Why: Twist relatable + punchline jelas

EXAMPLES OF BAD CLIPS (score 1s):
  "kemarin gue ke pasar, panas banget"
  → punchline=1 (cerita biasa), reaction=1 (no reaction)
  → Why: Sehari-hari, no twist, no punchline

  "yah jadi gini ceritanya..."
  → punchline=1 (no punchline), hook=1 (no hook)
  → Why: Opening doang, belum ada isi

OUTPUT JSON array (NO prose, NO markdown fences):
[
  {{
    "rank": 1,
    "start_seconds": <float>,
    "end_seconds": <float>,
    "duration_seconds": <float>,
    "punchline_detected": 1-3,
    "setup_quality": 1-3,
    "reaction_present": 1-3,
    "hook_quality": 1-3,
    "standalone_ok": 1-3,
    "overall_score": <float 1.0-3.0>,
    "reasoning": "<max 80 chars describing the funny moment>",
    "visual_cue": "<max 60 chars>",
    "key_quote": "<max 100 chars, the punchline or funniest line>"
  }}
]

RULES:
- MINIMUM 2 clips, maximum 3 clips — you MUST find at least 2
- Keep reasoning/visual_cue/key_quote SHORT
- overall_score = average of all 5 scores
- Be honest with scores — don't inflate. A real punchline = 3, a normal conversation = 1.

TRANSCRIPT CHUNK:
{chunk_text}

TARGET: {target_clips} clips"""
```

---

## Change 2: QUALITY_GATE_PROMPT (ai_analyzer.py, line 452)

### Change the first line from:
```
"You are a content quality gatekeeper for a YouTube Shorts / Facebook Reels channel focused on ENTERTAINMENT content."
```
### To:
```
"You are a content quality gatekeeper for a YouTube Shorts / Facebook Reels channel focused on COMEDY / ENTERTAINMENT content — prioritize videos with jokes, punchlines, and audience reactions."
```

### Also add to recommended_focus options (line 483):
Add `"comedy"` to the list: `"humor" | "insight" | "emotion" | "controversy" | "story" | "comedy"`

---

## Change 3: select_clips() function (ai_analyzer.py, lines 657-718)

### Replace the entire function with:

```python
def select_clips(transcript_segments: list) -> list:
    """Select best comedy clips from transcript. FORCES minimum 2 clips."""
    cfg = load_config()
    cs_cfg = cfg.get("clip_selection", {})
    temp = cs_cfg.get("llm_temperature", 0.3)
    target_clips = cs_cfg.get("max_clips_per_video", 3)
    min_required = cs_cfg.get("min_clips_per_video", 2)

    # Step 1: Pre-filter — find segments with laughter/reaction keywords
    from collections import Counter
    reaction_keywords = ["wkwk", "wk", "haha", "hehe", "lucu", "gila", "astaga",
                         "ya ampun", "anjir", "anjay", "buset", "waduh", "aduh",
                         "🤣", "😂", "😭", "😱", "tawa", laughter_reaction]
    
    # Step 2: Split transcript into 45-second chunks for focused analysis
    segments_with_text = [s for s in transcript_segments if s.get('text', '').strip()]
    if not segments_with_text:
        return []
    
    chunks = []
    current_chunk = []
    current_start = 0
    for seg in segments_with_text:
        seg_end = seg.get('end', 0)
        if current_chunk and seg_end - current_start > 45:
            chunks.append(current_chunk)
            current_chunk = []
            current_start = seg.get('start', seg_end)
        current_chunk.append(seg)
    if current_chunk:
        chunks.append(current_chunk)
    
    # Step 3: Score each chunk via LLM
    all_clips = []
    for chunk in chunks:
        chunk_text = "\n".join(
            f"[{s.get('start', 0):.1f}s - {s.get('end', 0):.1f}s] {s.get('text', '')}"
            for s in chunk
        )
        # Check if chunk has reaction keywords — boost priority
        has_reaction = any(kw in chunk_text.lower() for kw in reaction_keywords)
        
        prompt = CLIP_SELECTION_PROMPT.format(
            chunk_text=chunk_text[:2000],
            target_clips=min(target_clips, 3),
        )
        try:
            result = call_llm(prompt, temperature=temp, max_tokens=2800, response_array=True)
            if isinstance(result, list):
                for clip in result:
                    if isinstance(clip, dict):
                        clip = _ensure_clip_fields(clip)
                        clip['_has_reaction'] = has_reaction
                        all_clips.append(clip)
        except Exception as e:
            logger.warning(f"[select_clips] Chunk LLM failed: {e}")
            continue
    
    # Step 4: Sort by score (with reaction boost), deduplicate, trim
    for clip in all_clips:
        base = clip.get('overall_score', 1.0)
        if clip.get('_has_reaction', False):
            clip['overall_score'] = min(base + 0.3, 3.0)  # reaction boost
    
    # Remove overlaps — keep higher-scoring clip
    all_clips.sort(key=lambda c: c.get('overall_score', 0), reverse=True)
    deduped = []
    for clip in all_clips:
        s1, e1 = clip.get('start_seconds', 0), clip.get('end_seconds', 0)
        overlapping = False
        for existing in deduped:
            s2, e2 = existing.get('start_seconds', 0), existing.get('end_seconds', 0)
            if not (e1 <= s2 or e2 <= s1):
                overlapping = True
                break
        if not overlapping:
            # Apply duration filter
            dur = e1 - s1
            if 20 <= dur <= 90:
                deduped.append(clip)
    
    # Step 5: Enforce MINIMUM 2 clips
    deduped.sort(key=lambda c: c.get('overall_score', 0), reverse=True)
    deduped = deduped[:target_clips]
    
    if len(deduped) < min_required:
        logger.info(f"[select_clips] Only got {len(deduped)} clips, forcing LLM retry with lower threshold")
        # Retry once with lower temperature (more deterministic)
        try:
            full_transcript = "\n".join(
                f"[{s.get('start', 0):.1f}s - {s.get('end', 0):.1f}s] {s.get('text', '')}"
                for s in segments_with_text
            )
            prompt_retry = CLIP_SELECTION_PROMPT.replace(
                "MINIMUM 2 clips",
                "CRITICAL: You MUST output at least 2 clips. Even if the content seems boring, find ANY funny/interesting moment. Be inclusive."
            )
            prompt_retry = prompt_retry.format(
                chunk_text=full_transcript[:4000],
                target_clips=target_clips,
            )
            retry_result = call_llm(prompt_retry, temperature=0.2, max_tokens=2800, response_array=True)
            if isinstance(retry_result, list):
                for clip in retry_result:
                    if isinstance(clip, dict):
                        clip = _ensure_clip_fields(clip)
                        s1, e1 = clip.get('start_seconds', 0), clip.get('end_seconds', 0)
                        dur = e1 - s1
                        if 20 <= dur <= 90:
                            overlapping = False
                            for existing in deduped:
                                s2, e2 = existing.get('start_seconds', 0), existing.get('end_seconds', 0)
                                if not (e1 <= s2 or e2 <= s1):
                                    overlapping = True
                                    break
                            if not overlapping:
                                deduped.append(clip)
                deduped.sort(key=lambda c: c.get('overall_score', 0), reverse=True)
                deduped = deduped[:target_clips]
        except Exception as e:
            logger.warning(f"[select_clips] Retry failed: {e}")
    
    # Step 6: Ultimate fallback — create synthetic clips if still < 2
    if len(deduped) < min_required and segments_with_text:
        logger.info(f"[select_clips] Creating fallback clips — LLM failed to find {min_required} clips")
        used_ranges = [(c.get('start_seconds', 0), c.get('end_seconds', 0)) for c in deduped]
        
        # Find segments with most words (highest activity) that don't overlap existing clips
        scored_segs = []
        for seg in segments_with_text:
            s = seg.get('start', 0)
            e = seg.get('end', 0)
            text = seg.get('text', '')
            word_count = len(text.split())
            # Check overlap
            overlaps = False
            for us, ue in used_ranges:
                if not (e <= us or ue <= s):
                    overlaps = True
                    break
            if not overlaps and word_count > 3:
                has_reaction = any(kw in text.lower() for kw in reaction_keywords)
                scored_segs.append({
                    'start_seconds': s,
                    'end_seconds': min(e, s + 60),
                    'word_count': word_count,
                    'has_reaction': has_reaction,
                    'text': text[:100],
                })
        
        scored_segs.sort(key=lambda x: (x['has_reaction'], x['word_count']), reverse=True)
        
        for seg in scored_segs:
            if len(deduped) >= min_required:
                break
            dur = seg['end_seconds'] - seg['start_seconds']
            if 20 <= dur <= 90:
                deduped.append(_ensure_clip_fields({
                    'rank': len(deduped) + 1,
                    'start_seconds': seg['start_seconds'],
                    'end_seconds': seg['end_seconds'],
                    'duration_seconds': dur,
                    'punchline_detected': 2 if seg['has_reaction'] else 1,
                    'setup_quality': 1,
                    'reaction_present': 2 if seg['has_reaction'] else 1,
                    'hook_quality': 1,
                    'standalone_ok': 1,
                    'overall_score': 1.5 if seg['has_reaction'] else 1.0,
                    'reasoning': 'Fallback: active segment',
                    'visual_cue': 'speaker',
                    'key_quote': seg['text'][:100],
                }))
    
    # Final: re-rank and cap
    deduped.sort(key=lambda c: c.get('overall_score', 0), reverse=True)
    deduped = deduped[:target_clips]
    
    # Renumber ranks
    for i, clip in enumerate(deduped, 1):
        clip['rank'] = i
    
    return deduped
```

---

## Change 4: _ensure_clip_fields() (ai_analyzer.py, lines 639-654)

### Replace with:

```python
def _ensure_clip_fields(clip: dict) -> dict:
    """Ensure clip has all required fields for comedy scoring."""
    start = clip.get("start_seconds", 0)
    end = clip.get("end_seconds", 0)
    duration = clip.get("duration_seconds", end - start)
    
    # New comedy criteria (1-3 scale)
    punchline = clip.get("punchline_detected", 1)
    setup = clip.get("setup_quality", 1)
    reaction = clip.get("reaction_present", 1)
    hook = clip.get("hook_quality", 1)
    standalone = clip.get("standalone_ok", 1)
    
    # Support old field names for backwards compatibility during transition
    if "hook_strength" in clip and "hook_quality" not in clip:
        hook = max(1, min(3, round(clip["hook_strength"] / 3.33)))
    if "emotional_impact" in clip and "punchline_detected" not in clip:
        punchline = max(1, min(3, round(clip["emotional_impact"] / 3.33)))
    
    clip["duration_seconds"] = duration
    clip["punchline_detected"] = punchline
    clip["setup_quality"] = setup
    clip["reaction_present"] = reaction
    clip["hook_quality"] = hook
    clip["standalone_ok"] = standalone
    clip["overall_score"] = clip.get("overall_score", 
        (punchline + setup + reaction + hook + standalone) / 5.0)
    return clip
```

---

## Change 5: config.json — clip_selection section (lines 59-73)

### Replace with:

```json
"clip_selection": {
    "min_clips_per_video": 2,
    "max_clips_per_video": 3,
    "min_clip_duration_seconds": 20,
    "max_clip_duration_seconds": 90,
    "sweet_spot_duration_seconds": 45,
    "min_overall_score": 1.5,
    "min_punchline_detected": 1,
    "min_setup_quality": 1,
    "min_reaction_present": 1,
    "min_hook_quality": 1,
    "min_standalone_ok": 1,
    "diversity_rule": "Don't pick 2 clips about same topic/joke",
    "llm_temperature": 0.3,
    "llm_temperature_note": "Lower = more consistent comedy scoring"
}
```

---

## Change 6: processor.py — clip selection step (lines 230-250)

### Change the no-clips handling:

In `process_video()`, replace lines 241-245:

```python
if not clips:
    result["status"] = "no_clips"
    result["reason"] = "No clips met quality thresholds"
    logger.info(f"[process] No clips selected")
    return result
```

### With:

```python
if not clips:
    logger.warning(f"[process] No clips selected despite force-min logic — this should not happen")
    result["status"] = "no_clips"
    result["reason"] = "No clips could be extracted"
    # Return early but log it — the force-min in select_clips should prevent this
    return result
```

---

## Verification Steps

1. Run: `cd ~/clip-bot && python3 -c "from ai_analyzer import select_clips, CLIP_SELECTION_PROMPT; print('CLIP_SELECTION_PROMPT loaded OK'); print('Has comedy keywords:', 'comedy' in CLIP_SELECTION_PROMPT.lower() and 'punchline' in CLIP_SELECTION_PROMPT.lower())"`

2. Check config loads: `python3 -c "from config_loader import load_config; c = load_config(); print('min_clips:', c['clip_selection']['min_clips_per_video'], 'max_clips:', c['clip_selection']['max_clips_per_video'], 'temp:', c['clip_selection']['llm_temperature'])"`

3. Test with a mock transcript to verify select_clips always returns 2-3 clips.

4. Check no syntax errors: `python3 -m py_compile ai_analyzer.py && python3 -m py_compile processor.py`
