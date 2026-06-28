# 🎬 Clip-Bot — Auto-Clipping for YouTube Shorts + Facebook Pro

Bot Telegram yang otomatis download video YouTube, transcribe dengan Whisper lokal, identifikasi momen viral dengan LLM, lalu upload ke YouTube Shorts + Facebook Pro.

## 🏗️ Arsitektur

```
User: /clip <youtube_url>
    ↓
[Telegram Bot] → Queue job
    ↓
[Scheduled Worker] (00:00-06:00 WIB):
    1. Download (yt-dlp)
    2. Transcribe (Whisper small lokal)
    3. Quality gate (LLM)
    4. Clip selection (LLM)
    5. Title generation (LLM)
    6. Process: cut + caption + resize (ffmpeg)
    7. Upload YouTube Shorts
    8. Upload Facebook Pro
    9. Notify user via Telegram
```

## 📁 File Structure

```
clip-bot/
├── bot.py                # Main entry — Telegram bot
├── processor.py          # Pipeline orchestrator
├── ai_analyzer.py        # LLM calls (5 functions)
├── whisper_runner.py     # Whisper transcription
├── downloader.py         # yt-dlp wrapper
├── video_editor.py       # ffmpeg cut + caption + resize
├── monitor.py            # Memory + disk monitoring
├── queue_manager.py      # Persistent job queue
├── config_loader.py      # Config + .env loader
├── uploaders/
│   ├── __init__.py
│   └── youtube.py        # YouTube uploader (stub)
├── config.json           # Active config
├── config.example.json   # Template
├── .env                  # Secrets (LLM keys, bot token)
├── .env.example          # Template
├── requirements.txt      # Python deps
├── docs/
│   ├── plan.md           # Master plan
│   ├── prompts.md        # LLM prompts
│   ├── config-schema.md  # Config documentation
│   └── setup-checklist.md
├── credentials/          # API credentials
├── queue_data/           # Queue state
├── temp/                 # Temp files (auto-cleanup)
└── logs/                 # Logs
```

## 🚀 Quick Start

### 1. Setup Environment

```bash
cd ~/clip-bot

# Virtual env (kalau belum)
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Install ffmpeg (system level)
sudo apt install -y ffmpeg

# Setup .env
cp .env.example .env
nano .env  # Fill in: LLM_BASE_URL, LLM_API_KEY, CLIP_BOT_TOKEN
```

### 2. Configure

Edit `config.json` (80+ tweakable params):
```bash
nano config.json
```

Key settings:
- `volume.clips_per_week_target`: 5
- `whisper.model`: "small" (RAM: ~1.5GB)
- `quality_gate.min_viral_potential`: 5
- `clip_selection.max_clip_duration_seconds`: 60

### 3. Run Bot

```bash
# Foreground (testing)
python3 bot.py

# Or background with screen
screen -S clip-bot
python3 bot.py
# Detach: Ctrl+A, D
```

### 4. Use via Telegram

```
User → Bot:
/clip https://youtube.com/watch?v=xyz

Bot → User:
✅ Queued! Job ID: job_xxx
📺 Title: ...
⏱ Duration: 12 min

[Later, after processing]
Bot → User:
🔄 Processing Started...
[10-15 min later]
📊 Processing Result
✅ 3 clips selected, processed
1. ✅ [Title](youtube_link)
2. ✅ [Title](youtube_link)
3. ⏭ Skipped: low quality
```

## 🤖 Telegram Commands

### User Commands
- `/start`, `/help` — Welcome + help
- `/clip <url>` — Queue single video
- `/batch <url1> <url2> ...` — Queue multiple (max 5)
- `/status` — Bot status (memory, queue, schedule)
- `/queue` — View pending jobs

### Admin Commands
- `/process_now` — Process queue immediately
- `/memory` — Memory status
- `/cleanup` — Manual cleanup old temp files
- `/health` — Full system health check
- `/admin` — Show admin command list

## 🧠 LLM Functions (Generic, Provider-Agnostic)

Bot uses **5 LLM functions** via OpenAI-compatible API:

1. **Quality Gate** — Skip low-quality content
2. **Clip Selection** — Identify 3-5 viral-worthy segments
3. **Title Generation** — Platform-optimized titles + captions
4. **Posting Strategy** — Optimal posting times
5. **Performance Learning** — Analyze past performance

### Supported Providers
- OpenRouter (`https://openrouter.ai/api/v1`)
- 0G Router (`https://router-api.0g.ai/v1`)
- OpenAI Direct
- Local LLM (Ollama, vLLM)
- Any OpenAI-compatible API

Set di `.env`:
```bash
LLM_BASE_URL=https://your-provider.com/v1
LLM_API_KEY=***
LLM_MODEL=your-model
```

## 💾 Resource Usage (4GB VPS)

| Component | RAM |
|-----------|:---:|
| Telegram bot | ~50 MB |
| Whisper small | ~1.5 GB |
| ffmpeg (processing) | ~300 MB peak |
| yt-dlp | ~200 MB peak |
| LLM calls | ~50 MB |
| **Total peak** | **~2.0 GB** |

**Scheduling**: Off-hours (00:00-06:00 WIB) by default untuk hemat resource.

## 🛡️ Risk Mitigation

| Risk | Mitigation |
|------|------------|
| Whisper OOM | Schedule off-hours + memory monitor + auto-pause |
| Disk fill | Auto-cleanup temp files (max 5GB) |
| Copyright | Transformative edits + max 60s clips |
| Rate limit | 5 clips/week, varied schedule |
| Bad LLM output | Validation + retry + fallback |
| Bot crash | Persistent queue + state recovery |

## 📊 Config (80+ params)

See `docs/config-schema.md` for full reference.

Most useful tweaks:
- `volume.clips_per_week_target` — 5
- `whisper.model` — "small" (balance RAM/quality)
- `quality_gate.min_viral_potential` — 5
- `clip_selection.max_clip_duration_seconds` — 60
- `youtube.privacy_status` — "public" / "unlisted"

## 📚 Documentation

- `docs/plan.md` — Master plan + risk + cost
- `docs/prompts.md` — All LLM prompts + iteration strategy
- `docs/config-schema.md` — Full config documentation
- `docs/setup-checklist.md` — Step-by-step setup

## 💰 Monthly Cost

| Item | Cost |
|------|:----:|
| VPS (existing) | $0 |
| Whisper (local) | $0 |
| LLM (DeepSeek-tier) | $0.20 |
| YouTube API | FREE |
| Facebook API | FREE |
| **TOTAL** | **~$0.20/month** 🎉 |

## 🔄 Roadmap

- [x] Phase 1: Foundation + Whisper
- [x] Phase 2: AI analysis (LLM functions)
- [x] Phase 3: Video processing
- [ ] Phase 4: YouTube upload (needs OAuth setup)
- [ ] Phase 5: Facebook upload (needs API setup)
- [ ] Phase 6: Performance learning loop

## ⚠️ Status

**Codebase: COMPLETE**
**LLM Functions: COMPLETE (5/5)**
**YouTube Upload: STUB (needs OAuth)**
**Facebook Upload: STUB (needs API)**

Bot is **functional for processing** (download → transcribe → select clips → process video) but uploads are **simulated** until YouTube/Facebook credentials are configured.

---

**Last updated**: 2026-06-21
**Version**: 1.0.0
