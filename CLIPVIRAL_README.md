# 🚀 ClipViral System - Documentation

## Overview

ClipViral is an AI-powered viral prediction system integrated into clip-bot. It automatically scores clips for viral potential, selects the best 2 clips per video, and learns from real YouTube performance data.

---

## 🎯 Key Features

### 1. Viral Potential Scoring (VPS)
- Multi-factor scoring: hook, duration, title, audience, emotion, keywords
- Score range: 0-1
- Decision thresholds:
  - ≥ 0.75: publish
  - 0.55-0.74: rewrite/regenerate
  - < 0.55: reject

### 2. 2-Clip Selection System
- **Clip A (viral)**: highest viral potential (high risk, high reward)
- **Clip B (stable)**: consistent performer (safe baseline)
- Ensures minimum 2 clips per video

### 3. Self-Learning ML Model
- Gradient Boosting Regressor
- Predicts views before upload
- Auto-retrains every 6 hours from real YouTube metrics
- Feature importance tracking

### 4. Dashboard API
- Real-time metrics
- Prediction endpoints
- Performance analytics
- Top/bottom clips tracking

---

## 📁 New Files Added

```
clip-bot/
├── db.py                  # Database layer (SQLite)
├── viral_scorer.py        # Viral potential scoring engine
├── ml_model.py            # Self-learning ML model
├── clip_selector.py       # 2-clip selection system
├── title_engine.py        # Clickbait title generator
├── api.py                 # Dashboard REST API
├── train_loop.py          # Auto-training loop
└── metrics.db             # SQLite database (auto-created)
```

---

## 🔧 Installation

```bash
cd ~/clip-bot

# Install new dependencies
pip install scikit-learn numpy joblib fastapi uvicorn pydantic

# Or use requirements.txt
pip install -r requirements.txt

# Initialize database
python3 db.py
```

---

## 🚀 Usage

### Running the Bot (with ClipViral)

ClipViral is **automatically enabled** when you run the bot normally:

```bash
cd ~/clip-bot
python3 bot.py
```

The system will:
1. Score all clip candidates
2. Select best 2 clips (A + B)
3. Add viral metadata
4. Log predictions

### Dashboard API

Start the dashboard server:

```bash
cd ~/clip-bot
python3 api.py
```

Access at: `http://localhost:8000`

**Endpoints:**
- `GET /overview` - Overall metrics
- `POST /predict` - Predict views for features
- `POST /viral-score` - Calculate viral score
- `GET /top-clips` - Top 10 performers
- `GET /bottom-clips` - Bottom 10 performers
- `GET /stats` - Detailed statistics
- `POST /train` - Trigger manual training

### Auto-Training Loop

Run continuous ML training:

```bash
cd ~/clip-bot
python3 train_loop.py
```

This retrains the model every 6 hours using latest YouTube metrics.

---

## 📊 How It Works

### Clip Processing Flow

```
URL Input
   ↓
Existing clip generation (ai_analyzer.py)
   ↓
Extract features (hook, duration, etc.)
   ↓
Calculate Viral Score (VPS)
   ↓
Select Clip A (viral) + Clip B (stable)
   ↓
Add ML prediction metadata
   ↓
Return 2 clips for upload
   ↓
After 24h: collect YouTube metrics
   ↓
Retrain ML model
   ↓
System improves automatically
```

---

## 🧠 Viral Scoring Formula

```python
VPS = hook(30%) + duration(15%) + title(20%) + 
      audience(10%) + emotion(15%) + keyword(10%)
```

### Factor Breakdown

**Hook Strength (0-10)**
- ≤3: 0.2
- 4-6: 0.6
- 7-8: 0.85
- 9-10: 1.0

**Duration (seconds)**
- <20s: 0.3
- 20-30s: 0.6
- 30-55s: 1.0 ✅ (sweet spot)
- >70s: 0.7

**Title Presence**
- Has title: 1.0
- No title: 0.3

**Audience**
- Broad: 1.0
- Niche: 0.4

**Emotion**
- Shock: 1.0
- Humor: 0.9
- Drama: 0.8

---

## 📈 Monitoring Performance

### Check Metrics

```python
from db import get_conn

conn = get_conn()
c = conn.cursor()
c.execute("SELECT COUNT(*), AVG(views) FROM video_metrics")
print(c.fetchone())
```

### View Dashboard

```bash
curl http://localhost:8000/overview
```

Example response:
```json
{
  "total_videos": 52,
  "avg_views": 284.5,
  "viral_rate": 0.15,
  "failure_rate": 0.32
}
```

---

## 🔥 Expected Impact

Based on your current data (52 videos):

| Metric | Before | After (Expected) |
|--------|--------|------------------|
| Upload volume | 100% | 50-70% (selective) |
| Avg views | 284 | 500+ |
| Viral rate (>500 views) | 15% | 25-35% |
| Failure rate (<10 views) | 32% | <15% |

---

## 🐛 Troubleshooting

### ClipViral not loading

Check logs:
```bash
cd ~/clip-bot
python3 -c "from viral_scorer import ViralScorer; print('OK')"
```

### ML model not training

Minimum 10 videos with views required:
```bash
python3 -c "from db import get_all_metrics; print(len(get_all_metrics()))"
```

### Dashboard not starting

Check FastAPI:
```bash
pip install fastapi uvicorn
python3 api.py
```

---

## 🎛️ Configuration

### Adjust Viral Scoring Weights

Edit `viral_scorer.py`:

```python
self.weights = {
    "hook": 0.30,      # Increase for hook-focused selection
    "duration": 0.15,
    "title": 0.20,     # Increase for title-focused selection
    "audience": 0.10,
    "emotion": 0.15,
    "keyword": 0.10
}
```

### Change Training Interval

Edit `train_loop.py`:

```python
train_loop(interval_hours=12)  # Default: 6 hours
```

---

## 📚 API Examples

### Predict Views

```bash
curl -X POST http://localhost:8000/predict \
  -H "Content-Type: application/json" \
  -d '{
    "hook": 8,
    "duration": 45,
    "title_present": true,
    "audience": "broad",
    "emotion": "shock",
    "upload_hour": 14
  }'
```

### Calculate Viral Score

```bash
curl -X POST http://localhost:8000/viral-score \
  -H "Content-Type: application/json" \
  -d '{
    "hook": 7,
    "duration": 50,
    "has_title": true,
    "audience": "broad",
    "emotion": "humor",
    "keyword_virality": 0.8
  }'
```

---

## 🚀 Next Steps

1. ✅ System is integrated - run `python3 bot.py` normally
2. ✅ Dashboard available - start with `python3 api.py`
3. ✅ Auto-training ready - run `python3 train_loop.py` in screen
4. After 10+ videos uploaded, ML predictions will activate
5. Monitor `/overview` endpoint for performance trends

---

## 📞 Support

For issues or questions about ClipViral system, check:
- `ai_analyzer.py` - Integration point
- Logs when running bot
- Dashboard API at `http://localhost:8000`

---

**ClipViral v1.0** - Self-Learning Viral Prediction System
