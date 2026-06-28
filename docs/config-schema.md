# 📋 Config Schema — Clip Bot

**File**: `~/clip-bot/config.json`
**Format**: JSON with comments (using `//`)
**Total parameters**: 80+ across 16 sections

---

## Section Reference

| Section | Purpose | Key Params |
|---------|---------|------------|
| `volume` | Posting volume + schedule | clips/week, days, hours |
| `whisper` | Local transcription | model, compute_type, language |
| `download` | yt-dlp settings | quality, max duration, retries |
| `clip_selection` | LLM Function 2 | min/max duration, score thresholds |
| `quality_gate` | LLM Function 1 | viral potential threshold, skip reasons |
| `title_generation` | LLM Function 3 | title styles, A/B testing, platforms |
| `posting_strategy` | LLM Function 4 | optimal hours, weekdays, spacing |
| `performance_learning` | LLM Function 5 | metrics, intervals, prompt iteration |
| `video_editing` | ffmpeg output | resolution, caption style, intro/outro |
| `safety` | Limits + reviews | max segment, manual review count |
| `memory` | Resource management | RAM limits, cleanup, monitoring |
| `storage` | File paths | temp, logs, credentials, queue |
| `llm_provider` | Generic LLM config | env vars, model, providers |
| `telegram` | Bot config | commands, admin, rate limits |
| `youtube` | YouTube upload | category, tags, privacy |
| `facebook` | Facebook upload | page ID, cross-post |
| `logging` | Observability | levels, rotation |
| `error_handling` | Resilience | retries, fallbacks |
| `experiments` | A/B testing | experiments registry |

---

## Most Useful Tweaks (Per User Need)

### "I want more fees/videos"
→ Increase `volume.clips_per_week_target`
→ Increase `volume.clips_per_day_max`
→ Decrease `quality_gate.min_viral_potential` (more permissive)

### "I want better quality clips"
→ Increase `clip_selection.min_overall_score` (e.g., 8.0+)
→ Increase `quality_gate.min_confidence` (e.g., 0.7+)
→ Decrease `clip_selection.max_clips_per_video` (more selective)

### "I want better titles"
→ Enable `title_generation.ab_testing_enabled`
→ Try different `title_style` values
→ Track `performance_learning.title_style_effectiveness`

### "I want to post at different times"
→ Edit `posting_strategy.youtube_optimal_hours_wib`
→ Edit `posting_strategy.facebook_optimal_hours_wib`
→ Set `volume.preferred_posting_hours_wib`

### "I want bigger clips"
→ Increase `clip_selection.max_clip_duration_seconds` (e.g., 90)
→ BUT check YouTube Shorts limit (60s max for Shorts!)

### "I want safer uploads"
→ Enable `safety.manual_review_first_n_videos`
→ Decrease `safety.rate_limit_per_hour`
→ Set `youtube.privacy_status = "unlisted"` for testing

### "I want better captions"
→ Edit `video_editing.caption_style` (font, size, color)
→ Add custom intro/outro via `video_editing.intro_outro`
→ Enable `title_generation.include_emoji_default`

### "I want to use different LLM"
→ Change `.env`:
  - `LLM_BASE_URL=https://new-provider.com/v1`
  - `LLM_API_KEY=new-key`
  - `LLM_MODEL=new-model`
→ No code change needed!

### "I want to optimize performance over time"
→ Enable `performance_learning.enabled`
→ Set `learning_interval_days = 7` (weekly)
→ Run `/learn` command manually anytime
→ Track `performance_learning.metrics_to_track`

---

## Parameter Categories

### 🟢 Safe to tweak anytime (no side effects)
- Volume settings (`clips_per_week_target`, hours, weekdays)
- Posting strategy (hours, weekdays, spacing)
- Telegram commands
- Logging level
- Storage paths
- LLM temperature per function

### 🟡 Tweak carefully (affects output quality)
- Quality gate thresholds (might skip good videos OR accept bad ones)
- Clip selection thresholds (might cut clips too aggressive OR too loose)
- Title generation style
- Whisper model size (affects RAM significantly)

### 🔴 Tweak rarely (affects core behavior)
- Whisper model (large = OOM risk)
- LLM provider (provider-specific issues)
- Video editing codec (compatibility issues)
- Safety limits (copyright risk)

---

## Hidden Parameters (Computed)

These aren't in config but computed:
- `daily_processing_window_minutes` = (PROCESSING_END_HOUR - PROCESSING_START_HOUR) × 60
- `estimated_weekly_uploads` = min(volume.clips_per_week_target, videos_per_week × clips_per_video_avg)
- `monthly_llm_cost_estimate` = (weekly_uploads × llm_calls_per_upload × cost_per_call × 4)

---

## Validation

Run before starting bot:
```bash
python3 -c "
import json
with open('config.json') as f:
    cfg = json.load(f)

# Check critical fields
assert cfg['volume']['clips_per_week_target'] > 0
assert cfg['whisper']['model'] in ['tiny', 'base', 'small', 'medium', 'large-v3']
assert cfg['safety']['min_clip_duration_seconds'] >= 15
print('Config valid!')
"
```

---

## Default Values Philosophy

| Setting | Default | Why |
|---------|---------|-----|
| Whisper model | small | Best RAM/quality balance |
| Compute type | int8 | Lowest RAM |
| Quality gate min_viral_potential | 5 | Balanced (1-10 scale) |
| Clip min duration | 30s | YouTube Shorts sweet spot |
| Clip max duration | 60s | YouTube Shorts limit |
| LLM temp (gate) | 0.3 | Deterministic decisions |
| LLM temp (clips) | 0.7 | Creative variation |
| LLM temp (titles) | 0.8 | Most creative |
| Manual review | 20 | First 20 = learning mode |
| Memory limit | 1500 MB | Safe for 4GB VPS |

---

## File Structure

```
~/clip-bot/
├── config.json              # ← User edits this
├── config.example.json      # Template (this file)
├── .env                     # Secrets (LLM keys, tokens)
├── docs/
│   ├── plan.md              # Master plan
│   ├── prompts.md           # LLM prompts
│   ├── config-schema.md     # This file
│   └── setup-checklist.md   # Implementation steps
└── (code files)
```

---

## Editing Best Practices

1. **Always backup before major changes**:
   ```bash
   cp config.json config.backup.json
   ```

2. **Make incremental changes**:
   - Change 1-2 params at a time
   - Observe effect for 1 week
   - Adjust more if needed

3. **Track what works**:
   - Add notes to config:
     ```json
     "_notes": {
       "2026-06-21": "Changed clip min score from 6 to 7. WR improved."
     }
     ```

4. **Version control**:
   - Track config.json in git
   - Each change = commit with reason

---

**Status**: ✅ CONFIG COMPLETE — 80+ tweakable parameters across 16 sections
