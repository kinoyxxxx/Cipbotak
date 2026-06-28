"""
Dashboard API for clip-bot viral system
Provides metrics, insights, and ML predictions via REST endpoints
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Dict, List
import sqlite3
from pathlib import Path
import logging

from db import get_conn, init_db
from ml_model import ViralMLModel
from viral_scorer import ViralScorer

logger = logging.getLogger(__name__)

app = FastAPI(title="Clip-Bot Viral Dashboard", version="1.0.0")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize
init_db()
ml_model = ViralMLModel()
viral_scorer = ViralScorer()

# Try load existing model
try:
    ml_model.load()
except Exception as e:
    logger.warning(f"Could not load ML model: {e}")


# Request models
class PredictRequest(BaseModel):
    hook: float
    duration: float
    title_present: bool
    audience: str = "broad"
    emotion: str = "humor"
    upload_hour: int = 12


class ViralScoreRequest(BaseModel):
    hook: float
    duration: float
    has_title: bool
    audience: str = "broad"
    emotion: str = "humor"
    keyword_virality: float = 0.5


@app.get("/")
def root():
    """API root"""
    return {
        "service": "Clip-Bot Viral Dashboard",
        "version": "1.0.0",
        "endpoints": [
            "/overview",
            "/predict",
            "/viral-score",
            "/top-clips",
            "/bottom-clips",
            "/feature-importance",
            "/stats"
        ]
    }


@app.get("/overview")
def get_overview():
    """Get overall performance metrics"""
    conn = get_conn()
    c = conn.cursor()

    # Total videos
    c.execute("SELECT COUNT(*) FROM video_metrics")
    total = c.fetchone()[0]

    # Avg views
    c.execute("SELECT AVG(views) FROM video_metrics WHERE views > 0")
    avg_views = c.fetchone()[0] or 0

    # Viral rate (>500 views)
    c.execute("SELECT COUNT(*) FROM video_metrics WHERE views > 500")
    viral_count = c.fetchone()[0]

    # Failure rate (<10 views)
    c.execute("SELECT COUNT(*) FROM video_metrics WHERE views < 10 AND views > 0")
    failure_count = c.fetchone()[0]

    conn.close()

    return {
        "total_videos": total,
        "avg_views": round(avg_views, 2),
        "viral_rate": round(viral_count / total, 4) if total > 0 else 0,
        "failure_rate": round(failure_count / total, 4) if total > 0 else 0,
        "viral_count": viral_count,
        "failure_count": failure_count
    }


@app.post("/predict")
def predict_views(request: PredictRequest):
    """Predict views for a clip using ML model"""
    features = {
        "hook": request.hook,
        "duration": request.duration,
        "title_present": request.title_present,
        "audience": request.audience,
        "emotion": request.emotion,
        "upload_hour": request.upload_hour
    }

    try:
        predicted_views = ml_model.predict(features)
        return {
            "predicted_views": predicted_views,
            "model_trained": ml_model.is_trained
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/viral-score")
def calculate_viral_score(request: ViralScoreRequest):
    """Calculate viral potential score"""
    clip_data = {
        "hook": request.hook,
        "duration": request.duration,
        "has_title": request.has_title,
        "audience": request.audience,
        "emotion": request.emotion,
        "keyword_virality": request.keyword_virality
    }

    score = viral_scorer.calculate(clip_data)
    decision = viral_scorer.classify(score)

    return {
        "viral_score": score,
        "decision": decision,
        "breakdown": {
            "hook": viral_scorer.score_hook(request.hook),
            "duration": viral_scorer.score_duration(request.duration),
            "title": viral_scorer.score_title(request.has_title),
            "audience": viral_scorer.score_audience(request.audience),
            "emotion": viral_scorer.score_emotion(request.emotion),
            "keyword": viral_scorer.score_keyword(request.keyword_virality)
        }
    }


@app.get("/top-clips")
def get_top_clips(limit: int = 10):
    """Get top performing clips"""
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
        SELECT video_id, topic, views, viral_score, hook, created_at
        FROM video_metrics
        WHERE views > 0
        ORDER BY views DESC
        LIMIT ?
    """, (limit,))

    rows = c.fetchall()
    conn.close()

    clips = []
    for row in rows:
        clips.append({
            "video_id": row[0],
            "topic": row[1],
            "views": row[2],
            "viral_score": row[3],
            "hook": row[4],
            "created_at": row[5]
        })

    return {"top_clips": clips}


@app.get("/bottom-clips")
def get_bottom_clips(limit: int = 10):
    """Get worst performing clips"""
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
        SELECT video_id, topic, views, viral_score, hook, title_present, audience
        FROM video_metrics
        WHERE views >= 0
        ORDER BY views ASC
        LIMIT ?
    """, (limit,))

    rows = c.fetchall()
    conn.close()

    clips = []
    for row in rows:
        clips.append({
            "video_id": row[0],
            "topic": row[1],
            "views": row[2],
            "viral_score": row[3],
            "hook": row[4],
            "title_present": bool(row[5]),
            "audience": row[6]
        })

    return {"bottom_clips": clips}


@app.get("/feature-importance")
def get_feature_importance():
    """Get ML model feature importance"""
    if not ml_model.is_trained:
        return {
            "trained": False,
            "importance": {}
        }

    importance = ml_model.get_feature_importance()

    return {
        "trained": True,
        "importance": importance
    }


@app.get("/stats")
def get_stats():
    """Get detailed statistics"""
    conn = get_conn()
    c = conn.cursor()

    # Topic performance
    c.execute("""
        SELECT topic, COUNT(*), AVG(views), AVG(viral_score)
        FROM video_metrics
        WHERE views > 0
        GROUP BY topic
        ORDER BY AVG(views) DESC
        LIMIT 10
    """)
    topic_stats = c.fetchall()

    # Emotion performance
    c.execute("""
        SELECT emotion, COUNT(*), AVG(views)
        FROM video_metrics
        WHERE views > 0
        GROUP BY emotion
        ORDER BY AVG(views) DESC
    """)
    emotion_stats = c.fetchall()

    # Audience performance
    c.execute("""
        SELECT audience, COUNT(*), AVG(views)
        FROM video_metrics
        WHERE views > 0
        GROUP BY audience
    """)
    audience_stats = c.fetchall()

    conn.close()

    return {
        "topics": [
            {"topic": t[0], "count": t[1], "avg_views": round(t[2], 2), "avg_score": round(t[3], 3)}
            for t in topic_stats
        ],
        "emotions": [
            {"emotion": e[0], "count": e[1], "avg_views": round(e[2], 2)}
            for e in emotion_stats
        ],
        "audiences": [
            {"audience": a[0], "count": a[1], "avg_views": round(a[2], 2)}
            for a in audience_stats
        ]
    }


@app.post("/train")
def train_model():
    """Trigger ML model training"""
    try:
        success = ml_model.train(min_samples=10)
        if success:
            return {
                "status": "success",
                "message": "Model trained successfully"
            }
        else:
            return {
                "status": "insufficient_data",
                "message": "Not enough data to train model (min 10 samples required)"
            }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
