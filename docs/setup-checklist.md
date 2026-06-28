# 🔧 Setup Checklist — Auto-Clipping Bot

## Phase 0: Pre-flight Check (RUN FIRST)

Run these commands, paste output ke gw:

```bash
# Memory available
free -m

# Disk space
df -h /

# CPU cores
nproc

# Python version
python3 --version

# Existing bot processes (to avoid conflict)
ps aux | grep -E "node|python" | grep -v grep
```

---

## Phase 1: Install Dependencies

```bash
# Update system
sudo apt update && sudo apt upgrade -y

# Install system deps
sudo apt install -y ffmpeg python3-pip python3-venv git

# Create project folder
mkdir -p ~/clip-bot/{uploaders,credentials,queue,temp,logs,docs}
cd ~/clip-bot

# Create virtual environment (recommended)
python3 -m venv venv
source venv/bin/activate

# Install Python packages
pip install --upgrade pip
pip install faster-whisper yt-dlp python-telegram-bot openai requests python-dotenv schedule
```

---

## Phase 2: Verify Whisper

```bash
# Test faster-whisper loads (will download model on first run)
python3 -c "
from faster_whisper import WhisperModel
print('Loading Whisper small...')
model = WhisperModel('small', device='cpu', compute_type='int8')
print('Whisper small loaded OK')
"
# Expected: ~1.5GB RAM, model downloaded
```

---

## Phase 3: Verify yt-dlp + ffmpeg

```bash
yt-dlp --version
# Expected: 2024.xx.xx or newer

ffmpeg -version | head -1
# Expected: ffmpeg version 4.x or 6.x
```

---

## Phase 4: Setup .env (Manual — User Fills)

```bash
cd ~/clip-bot
cp .env.example .env  # Will create example later
nano .env
```

Fill in:
```bash
# LLM Provider (any OpenAI-compatible)
LLM_BASE_URL=https://your-provider.com/v1
LLM_API_KEY=your_key_here
LLM_MODEL=your-preferred-model

# Telegram Bot
CLIP_BOT_TOKEN=get_from_botfather

# YouTube (after OAuth setup)
YOUTUBE_CREDENTIALS_PATH=/home/user/clip-bot/credentials/youtube_creds.json

# Facebook Pro (after API setup)
FACEBOOK_PAGE_ACCESS_TOKEN=your_long_lived_token

# Whisper
WHISPER_MODEL=small
WHISPER_COMPUTE_TYPE=int8

# Scheduling
PROCESSING_START_HOUR=0
PROCESSING_END_HOUR=6
MAX_CLIPS_PER_DAY=1
MAX_CONSECUTIVE_FAILURES=3
TEMP_DIR_MAX_SIZE_MB=5120
```

---

## Phase 5: Platform API Setup

### YouTube Data API v3

```
1. Buka https://console.cloud.google.com/
2. Create project (e.g., "clip-bot-uploader")
3. Enable "YouTube Data API v3"
4. Configure OAuth consent screen
   - User type: External
   - Add scopes: youtube.upload, youtube.readonly
5. Create OAuth 2.0 Client ID (Desktop app)
6. Download JSON → save as credentials/youtube_creds.json
7. First upload: run script → browser opens → login → grant access → token saved
```

### Facebook Graph API

```
1. Buka https://developers.facebook.com/
2. Create app (Business type)
3. Add product "Pages"
4. In Settings → Basic: Add "Page Public Content Access"
5. Get User Access Token (via Graph API Explorer)
6. Exchange for Long-lived Token:
   GET https://graph.facebook.com/v18.0/oauth/access_token?
       grant_type=fb_exchange_token&
       client_id={app-id}&
       client_secret={app-secret}&
       fb_exchange_token={short-lived-token}
7. Get Page Access Token:
   GET https://graph.facebook.com/v18.0/me/accounts?access_token={long-lived}
8. Save Page Access Token to .env
```

**Time estimate**: 1-2 days for full setup + first auth flow.

---

## Phase 6: Test End-to-End (Manual)

```bash
cd ~/clip-bot
source venv/bin/activate

# Quick test with sample URL
python3 processor.py --test "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
```

Expected output:
```
✅ Downloaded video (3.5 MB)
🎤 Transcribing... (45 sec)
✅ Got transcript (234 segments)
🧠 Quality gate: PROCESS (confidence 0.82)
🎬 Clip selection: 3 clips found
📝 Title generation: 2 variants
🎥 Video processing... (cuts + captions)
✅ Uploading to YouTube...
✅ Uploading to Facebook...
📊 All done! Links:
  YouTube: https://youtube.com/shorts/abc
  Facebook: https://facebook.com/reel/xyz
```

---

## Phase 7: Schedule + Monitor

```bash
# Run bot as daemon (or screen)
cd ~/clip-bot
screen -S clip-bot
source venv/bin/activate
python3 bot.py

# Detach: Ctrl+A, D
```

Monitor commands:
```bash
# Check bot status
tail -f ~/clip-bot/logs/bot.log

# Check memory usage
ps aux | grep "python.*bot.py" | grep -v grep

# Check temp folder size
du -sh ~/clip-bot/temp/

# Manual trigger from Telegram: /clip <url>
```

---

## Rollback Plan

If anything breaks:
```bash
# Stop bot
screen -S clip-bot -X quit

# Backup current state
tar czf ~/clip-bot-backup-$(date +%Y%m%d).tar.gz ~/clip-bot/

# Rollback if needed
rm -rf ~/clip-bot
tar xzf ~/clip-bot-backup-*.tar.gz -C ~/
```

---

## Quick Reference

| Task | Command |
|------|---------|
| Start bot | `screen -S clip-bot && cd ~/clip-bot && source venv/bin/activate && python3 bot.py` |
| Stop bot | `screen -S clip-bot -X quit` |
| Check logs | `tail -f ~/clip-bot/logs/bot.log` |
| Manual trigger | Telegram: `/clip <url>` |
| Edit .env | `nano ~/clip-bot/.env` |
| Edit prompts | `nano ~/clip-bot/docs/prompts.md` |
| Update plan | `nano ~/clip-bot/docs/plan.md` |

---

## Status Tracking

- [ ] Phase 0: Pre-flight check
- [ ] Phase 1: Dependencies installed
- [ ] Phase 2: Whisper verified
- [ ] Phase 3: yt-dlp + ffmpeg verified
- [ ] Phase 4: .env configured
- [ ] Phase 5a: YouTube API setup
- [ ] Phase 5b: Facebook API setup
- [ ] Phase 6: End-to-end test
- [ ] Phase 7: Schedule + monitor
- [ ] Phase 8: First 20 videos (manual review)
- [ ] Phase 9: Full auto mode

---

**Status**: 📋 CHECKLIST READY — Run Phase 0 first
