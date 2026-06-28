# 🤖 Auto-Clipping Bot — Implementation Plan

**Status:** ✅ APPROVED 2026-06-21
**Target:** YouTube Shorts + Facebook Pro
**Workflow:** User sends link via Telegram → bot processes → uploads → notifies
**Volume:** 5/week (weekdays)
**Whisper:** Local (faster-whisper, small model)

---

## 🎯 5 Use Cases (Approved)

### 1. Quality Gate (Skip Video Buruk)
- LLM analyzes transcript + topic
- Outputs: "Process" / "Skip" + reason
- Hemat resource + avoid bad uploads

### 2. Clip Selection (Identifikasi Momen Viral)
- LLM identifies 3-5 best segments (30-60 detik)
- Output: start/end timestamps + reasoning + scoring

### 3. Title + Caption Generation
- LLM generates platform-specific titles/captions
- Multiple variants (A/B testing)
- Hashtag optimization
- Standalone clarity check

### 4. Posting Strategy
- LLM suggests optimal posting times
- Platform-specific timing (YouTube vs FB)
- Avoid burst patterns

### 5. Performance Learning
- LLM analyzes past video performance
- Suggests topic/style improvements
- Self-improving over time

---

## 🛠️ Tech Stack

### Core
- **Python 3.10+**
- **Telegram Bot** (python-telegram-bot or similar)
- **yt-dlp** (download)
- **faster-whisper** (local transcription, model: small)
- **ffmpeg** (video processing)
- **LLM Provider**: General (configurable via .env)

### Platform APIs
- **YouTube Data API v3** (OAuth 2.0)
- **Facebook Graph API** (Page Access Token)

### LLM Configuration (.env — generic, provider-agnostic)

```bash
# LLM Provider (any OpenAI-compatible API)
LLM_BASE_URL=https://your-llm-provider.com/v1
LLM_API_KEY=your_api_key_here
LLM_MODEL=your-model-name
```

**User fills these manually.** Bot uses OpenAI-compatible API client, so any provider works:
- OpenRouter
- 0G AI Router
- OpenAI direct
- Local LLM server (vLLM, Ollama)
- Anthropic (via proxy)
- etc.

---

## 📋 LLM Functions (All use same .env config)

### 1. `quality_gate(transcript, video_meta) → {decision, reason}`
```python
prompt = """
You are a content quality gatekeeper for a YouTube Shorts / Facebook Reels channel.

Analyze this video transcript + metadata and decide whether it's WORTH clipping.

DECISION CRITERIA:
- Topic trending or evergreen interesting? (broad appeal)
- Original content (not pure rehash of trending topic)
- Has at least 2-3 "viral moments" potential (hooks, punchlines, emotional beats)
- Not too niche/specialized (unless audience is established)
- Language accessibility (broad audience OR known niche)

OUTPUT (JSON only):
{
  "decision": "process" | "skip",
  "confidence": 0.0-1.0,
  "reason": "Brief explanation",
  "estimated_viral_potential": 1-10,
  "target_audience": "broad" | "niche",
  "recommended_focus": "humor" | "insight" | "emotion" | "controversy"
}

VIDEO META:
{video_meta}

TRANSCRIPT (first 5000 chars):
{transcript_excerpt}
"""
```

### 2. `select_clips(transcript) → [{start, end, ...}]`
```python
prompt = """
You are an expert short-form video editor identifying viral clip candidates.

Analyze this transcript and identify 3-5 BEST segments for YouTube Shorts / Facebook Reels.

SELECTION CRITERIA (per clip):
- 30-60 detik duration (sweet spot)
- HOOK STRENGTH (1-10): First 3 detik grabs attention?
- EMOTIONAL IMPACT (1-10): Surprise, laugh, inspiration, controversy?
- STANDALONE CLARITY (1-10): Can be understood without watching full video?
- MONETIZATION POTENTIAL (1-10): Broad appeal for ad revenue?

PREFER:
- Punchlines, plot twists, revelations
- Quotable moments
- Visual hooks (in description, suggest visual)
- Emotional peaks

AVOID:
- Mid-sentence fragments
- Requires extensive context
- Boring setup

OUTPUT (JSON array):
[{
  "start": <seconds>,
  "end": <seconds>,
  "hook_strength": 1-10,
  "emotional_impact": 1-10,
  "standalone_clarity": 1-10,
  "monetization_score": 1-10,
  "reasoning": "Why this clip works",
  "visual_cue": "What visual to focus on"
}]

TRANSCRIPT WITH TIMESTAMPS:
{transcript_with_timestamps}
"""
```

### 3. `generate_titles(clip_info, platform) → [variants]`
```python
prompt = """
You are a viral copywriter for {platform}.

Generate TITLE VARIANTS for this short-form clip:

REQUIREMENTS:
- Max 60 characters (YouTube) / 80 characters (Facebook)
- SEO-optimized (include 1-2 keywords naturally)
- Curiosity-driven but NOT clickbait without substance
- Emotional hook OR surprising insight
- 2 variants for A/B testing

ALSO GENERATE:
- Caption (1-2 sentences, max 150 chars)
- 3-5 hashtags (mix trending + niche)

OUTPUT (JSON):
{{
  "title_variants": ["...", "..."],
  "caption": "...",
  "hashtags": ["#tag1", "#tag2", ...],
  "thumbnail_text": "Short overlay text (3-5 words)"
}}

CLIP INFO:
{clip_context}

PREVIOUS TOP-PERFORMING TITLES (learn style):
{historical_titles}
"""
```

### 4. `posting_strategy(clips, history) → {youtube_time, facebook_time}`
```python
prompt = """
You are a social media posting strategist.

Given these clip candidates + posting history, recommend optimal posting times.

CONSIDERATIONS:
- Audience timezone (assume WIB / UTC+7 unless told otherwise)
- Avoid clustering posts (max 2/day, 4-hour gap minimum)
- YouTube: best 14:00-18:00 (afternoon)
- Facebook: best 19:00-22:00 (evening, more relaxed)
- Don't post during low-activity hours (00:00-06:00)
- Space out across 5 weekdays

OUTPUT (JSON):
{
  "youtube_schedule": [
    {"clip_index": 0, "datetime": "ISO8601"}
  ],
  "facebook_schedule": [
    {"clip_index": 0, "datetime": "ISO8601"}
  ],
  "skip_indices": [1, 3]  // clips not worth uploading
}

CLIPS TO SCHEDULE:
{clips_summary}

HISTORY:
{posting_history}
"""
```

### 5. `performance_learn(performance_data) → {insights, adjustments}`
```python
prompt = """
You are a content performance analyst.

Analyze recent video performance and suggest improvements.

METRICS TO ANALYZE:
- Views per clip (YouTube vs Facebook)
- Watch time / retention (if available)
- Engagement (likes, comments, shares)
- Which topics perform best
- Which title styles work

OUTPUT (JSON):
{
  "insights": ["..."],
  "top_performing_topics": ["..."],
  "title_patterns_that_work": ["..."],
  "adjustments": {
    "prefer_topics": ["..."],
    "avoid_topics": ["..."],
    "title_style_recommendation": "...",
    "caption_style_recommendation": "..."
  }
}

PERFORMANCE DATA:
{performance_json}
"""
```

---

## 💾 Memory Budget (4GB VPS)

```
Total: 4,000 MB
- OS: 400 MB
- Meridian bot: 800 MB (CRITICAL, always running)
- Telegram @golsgbn_bot: 100 MB
- System buffer: 300 MB
- Available: 2,400 MB

Clipping bot usage (peak):
- Whisper small: ~1,500 MB
- ffmpeg: ~300 MB
- yt-dlp: ~200 MB
- LLM calls (cloud): ~50 MB
- Total peak: ~2,050 MB ✅ Safe
```

### Risk Mitigation:
- Schedule off-hours (00:00-06:00 WIB) by default
- Memory monitor + auto-pause if < 800 MB available
- Process 1 clip at a time (queue system)

---

## 🛡️ Risk + Mitigation

| # | Risk | Severity | Mitigation |
|:-:|------|:--------:|------------|
| 1 | Whisper OOM | 🔴 HIGH | Schedule off-hours + MemoryMax + monitor |
| 2 | Disk fill | 🟡 MED | Auto-cleanup temp files (max 5GB) |
| 3 | Copyright strike | 🔴 HIGH | Transformative edits + max 60s + manual review first 20 |
| 4 | Rate limit / ban | 🟡 MED | Varied schedule (1/day weekday) + no burst |
| 5 | Bad clip selection | 🟡 MED | LLM + manual review first 20 videos |
| 6 | LLM hallucination | 🟡 MED | Validate timing + retry on inconsistency |
| 7 | Bot crash | 🟡 MED | State JSON + retry 3x + resume |
| 8 | Whisper slow | 🟡 MED | faster-whisper + small model + off-hours |

---

## 📂 File Structure

```
~/clip-bot/
├── bot.py                  # Telegram handler
├── processor.py            # Main orchestration
├── ai_analyzer.py          # LLM function calls (generic)
├── whisper_runner.py       # Whisper transcription
├── downloader.py           # yt-dlp wrapper
├── video_editor.py         # ffmpeg cut + caption + resize
├── uploaders/
│   ├── youtube.py          # YouTube Shorts upload
│   └── facebook.py         # Facebook Pro upload
├── performance_tracker.py  # Track metrics + LLM learning
├── scheduler.py            # Cron-style scheduling
├── monitor.py              # Memory + disk + state monitor
├── config.json             # Bot behavior config
├── .env                    # Secrets (user fills manually)
├── credentials/
│   ├── youtube_creds.json
│   └── facebook_token.txt
├── queue/
│   └── pending.json        # Processing queue
├── temp/                   # Auto-cleanup
├── logs/
└── README.md
```

---

## 📋 .env Template

```bash
# === LLM Provider (generic, OpenAI-compatible) ===
# User fills these based on chosen provider
# Examples:
#   OpenRouter: https://openrouter.ai/api/v1
#   0G Router: https://router-api.0g.ai/v1
#   OpenAI:    https://api.openai.com/v1
#   Local:     http://localhost:11434/v1 (Ollama)
LLM_BASE_URL=https://your-provider.com/v1
LLM_API_KEY=your_api_key_here
LLM_MODEL=your-model-name

# === Telegram Bot (separate from @golsgbn_bot) ===
# Get from @BotFather, fill manually
CLIP_BOT_TOKEN=your_telegram_bot_token_here
CLIP_BOT_CHAT_ID=your_chat_id_here

# === YouTube ===
# Get from Google Cloud Console after OAuth setup
YOUTUBE_CREDENTIALS_PATH=/home/user/clip-bot/credentials/youtube_creds.json

# === Facebook Pro ===
# Get from Facebook Developers, long-lived Page Access Token
FACEBOOK_PAGE_ACCESS_TOKEN=your_long_lived_token_here
FACEBOOK_PAGE_ID=your_page_id_here

# === Whisper Config ===
# Model: tiny | base | small | medium | large
WHISPER_MODEL=small
# Compute type: int8 (less RAM) | float16 (faster)
WHISPER_COMPUTE_TYPE=int8

# === Scheduling ===
# Off-hours (00:00-06:00 WIB) for Whisper
PROCESSING_START_HOUR=0
PROCESSING_END_HOUR=6

# === Limits ===
MAX_CLIPS_PER_DAY=1
MAX_CONSECUTIVE_FAILURES=3
TEMP_DIR_MAX_SIZE_MB=5120
```

---

## 📋 config.json Template

```json
{
  "volume": {
    "clips_per_week": 5,
    "clips_per_day_max": 1,
    "weekdays_only": true
  },
  "clip_selection": {
    "min_clip_duration_sec": 30,
    "max_clip_duration_sec": 60,
    "min_clips_per_video": 1,
    "max_clips_per_video": 5,
    "min_hook_strength": 6,
    "min_standalone_clarity": 6
  },
  "quality_gate": {
    "min_viral_potential": 5,
    "min_confidence": 0.6,
    "skip_reasons_block": [
      "pure_music",
      "movie_clip",
      "no_speech",
      "language_unsupported"
    ]
  },
  "platforms": {
    "youtube_shorts": {
      "enabled": true,
      "title_max_chars": 60,
      "description_max_chars": 200,
      "category_id": "24"  // Entertainment
    },
    "facebook_pro": {
      "enabled": true,
      "caption_max_chars": 200,
      "post_as_reel": true
    }
  },
  "safety": {
    "transformative_edits_only": true,
    "max_source_segment_sec": 90,
    "min_modified_duration_sec": 10,
    "first_n_videos_manual_review": 20,
    "manual_review_alert_chat_id": "<your_chat_id>"
  },
  "performance": {
    "track_views": true,
    "track_watch_time": true,
    "learning_interval_days": 7,
    "learning_min_samples": 5
  }
}
```

---

## 🔄 Implementation Phases

### Phase 1: Foundation (Day 1-2)
- File structure setup
- `.env` template
- Whisper runner
- Downloader (yt-dlp)
- Basic memory monitoring
- Telegram bot skeleton

### Phase 2: Core AI (Day 3-4)
- `ai_analyzer.py` with all 5 LLM functions
- Quality gate (Function 1)
- Clip selection (Function 2)
- Title/caption generation (Function 3)
- Manual review workflow

### Phase 3: Video Processing (Day 5-6)
- ffmpeg cut + caption
- 9:16 resize
- Schedule system
- Test with 3-5 real videos

### Phase 4: Platform Upload (Day 7-8)
- YouTube OAuth setup + upload
- Facebook API setup + upload
- Posting strategy (Function 4)
- Error handling + retry

### Phase 5: Performance Learning (Day 9-10)
- Metrics tracking
- Performance learning (Function 5)
- Auto-tune loop
- Documentation

### Phase 6: Production (Day 11+)
- First 20 videos: manual review
- After confident: full auto
- Monitor metrics weekly

---

## 📊 Cost Estimate (Monthly)

| Item | Cost |
|------|:----:|
| VPS (existing) | $0 |
| Whisper local | $0 |
| LLM (DeepSeek-tier) | $0.20 |
| YouTube API | FREE |
| Facebook API | FREE |
| Storage | $0 |
| **TOTAL** | **~$0.20/month** 🎉 |

---

## 🎯 Prompt Engineering Notes

### Anti-patterns to avoid:
- ❌ "Pilih clip terbaik" (vague)
- ❌ "Buat caption menarik" (no criteria)

### Better:
- ✅ "Pilih 3-5 segments 30-60 detik dengan viral potential TERTINGGI. Criteria: [list]"
- ✅ "Generate 2 title variants. Style: [reference previous successful titles]"

### Iteration Strategy:
- Start dengan prompt yang udah ditulis
- Track performance per video
- Kalau clip boring/low views → adjust prompt
- Add examples dari successful clips ke prompt over time
- A/B test prompt variations

---

## 📅 Daily Workflow (After Setup)

```
Morning (lo):
  - Kirim 1 link via Telegram: /clip <url>
  - Bot: "Queued, processing tonight"

Night (00:00-06:00, auto):
  - Bot download + transcribe
  - LLM quality gate → if pass
  - LLM clip selection (3-5 candidates)
  - LLM title/caption generation
  - ffmpeg cut + caption + resize
  - Upload to YouTube + Facebook
  - Notify lo via Telegram with links

Afternoon (next day, lo):
  - Check views, engagement
  - Bot tracks performance data
  - Weekly: LLM suggests improvements
```

---

## 🔧 Commands

```
/clip <url>           Process single video
/batch <urls...>      Process multiple
/status               Check queue
/queue                View pending
/skip <job_id>        Skip current job
/settings             View/modify config
/analytics            View performance
/learn                Trigger performance learning
/help                 Show help
```

---

## 📂 Saved Files

- Plan: `~/clip-bot/docs/plan.md` (this file)
- Prompts: `~/clip-bot/docs/prompts.md` (extracted)
- Setup checklist: `~/clip-bot/docs/setup-checklist.md`

---

**Status**: 📝 PLANNING COMPLETE — Ready to implement when user approves
**Next step**: Run pre-flight checks + install dependencies
