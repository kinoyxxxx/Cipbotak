"""
Database layer for clip-bot viral system
Stores video metrics for ML training
"""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "metrics.db"


def get_conn():
    """Get database connection"""
    return sqlite3.connect(str(DB_PATH))


def init_db():
    """Initialize database schema"""
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
    CREATE TABLE IF NOT EXISTS video_metrics (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id TEXT UNIQUE,
        hook REAL,
        duration REAL,
        title_present INTEGER,
        audience TEXT,
        emotion TEXT,
        topic TEXT,
        upload_hour INTEGER,
        views INTEGER DEFAULT 0,
        likes INTEGER DEFAULT 0,
        comments INTEGER DEFAULT 0,
        viral_score REAL,
        predicted_views INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    c.execute("""
    CREATE INDEX IF NOT EXISTS idx_video_id ON video_metrics(video_id)
    """)

    c.execute("""
    CREATE INDEX IF NOT EXISTS idx_views ON video_metrics(views)
    """)

    conn.commit()
    conn.close()


def insert_video(data):
    """Insert video metrics"""
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
        INSERT OR REPLACE INTO video_metrics (
            video_id, hook, duration, title_present,
            audience, emotion, topic, upload_hour,
            views, likes, comments, viral_score, predicted_views
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        data.get("video_id"),
        data.get("hook", 0),
        data.get("duration", 0),
        data.get("title_present", 0),
        data.get("audience", "broad"),
        data.get("emotion", "humor"),
        data.get("topic", "unknown"),
        data.get("upload_hour", 0),
        data.get("views", 0),
        data.get("likes", 0),
        data.get("comments", 0),
        data.get("viral_score", 0),
        data.get("predicted_views", 0)
    ))

    conn.commit()
    conn.close()


def update_views(video_id, views, likes=0, comments=0):
    """Update video performance metrics"""
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
        UPDATE video_metrics
        SET views = ?, likes = ?, comments = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE video_id = ?
    """, (views, likes, comments, video_id))

    conn.commit()
    conn.close()


def get_all_metrics():
    """Get all video metrics for ML training"""
    conn = get_conn()
    c = conn.cursor()

    c.execute("""
        SELECT hook, duration, title_present, audience, emotion,
               upload_hour, views
        FROM video_metrics
        WHERE views > 0
    """)

    rows = c.fetchall()
    conn.close()

    return rows


if __name__ == "__main__":
    init_db()
    print("Database initialized successfully")
