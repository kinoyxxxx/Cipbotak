"""
Self-learning ML model for predicting viral potential
Uses Gradient Boosting Regressor trained on actual YouTube performance
"""
import numpy as np
from pathlib import Path
import json
import logging

logger = logging.getLogger(__name__)

# Try import sklearn, fallback gracefully
try:
    from sklearn.ensemble import GradientBoostingRegressor
    import joblib
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False
    logger.warning("scikit-learn not available. ML predictions disabled.")

from db import get_all_metrics

MODEL_PATH = Path(__file__).parent / "viral_model.pkl"


class ViralMLModel:
    """ML model for predicting video views"""

    def __init__(self):
        self.model = None
        self.is_trained = False
        
        if SKLEARN_AVAILABLE:
            self.model = GradientBoostingRegressor(
                n_estimators=100,
                learning_rate=0.1,
                max_depth=3,
                random_state=42
            )

    def _encode_features(self, rows):
        """Encode features from database rows"""
        X = []
        y = []

        for row in rows:
            hook, duration, title, audience, emotion, hour, views = row

            # Encode audience
            audience_val = 1.0 if audience == "broad" else 0.0

            # Encode emotion
            emotion_map = {
                "humor": 0.9,
                "shock": 1.0,
                "drama": 0.8,
                "cringe": 0.85,
                "wholesome": 0.7
            }
            emotion_val = emotion_map.get(emotion, 0.6)

            # Normalize hour (0-23 to 0-1)
            hour_val = hour / 23.0 if hour else 0.5

            X.append([
                hook,
                duration,
                float(title),
                audience_val,
                emotion_val,
                hour_val
            ])

            # Log transform views (handle skewed distribution)
            y.append(np.log1p(views))

        return np.array(X), np.array(y)

    def train(self, min_samples=10):
        """Train model from database metrics"""
        if not SKLEARN_AVAILABLE:
            logger.warning("Cannot train: scikit-learn not installed")
            return False

        rows = get_all_metrics()

        if len(rows) < min_samples:
            logger.info(f"Not enough data for training: {len(rows)}/{min_samples}")
            return False

        X, y = self._encode_features(rows)

        logger.info(f"Training model on {len(rows)} samples...")
        self.model.fit(X, y)
        
        # Save model
        joblib.dump(self.model, str(MODEL_PATH))
        self.is_trained = True
        
        logger.info(f"Model trained and saved to {MODEL_PATH}")
        return True

    def load(self):
        """Load trained model from disk"""
        if not SKLEARN_AVAILABLE:
            return False

        if MODEL_PATH.exists():
            self.model = joblib.load(str(MODEL_PATH))
            self.is_trained = True
            logger.info("Model loaded successfully")
            return True
        else:
            logger.warning("No trained model found")
            return False

    def predict(self, features):
        """
        Predict views for a clip
        
        Args:
            features: dict with keys:
                - hook: float (0-10)
                - duration: float (seconds)
                - title_present: bool
                - audience: str
                - emotion: str
                - upload_hour: int (0-23)
        
        Returns:
            predicted_views: int
        """
        if not SKLEARN_AVAILABLE or not self.is_trained:
            # Fallback: simple heuristic
            hook = features.get("hook", 5)
            title = features.get("title_present", False)
            
            base = 50
            hook_mult = (hook / 10) ** 2
            title_mult = 2.0 if title else 0.5
            
            return int(base * hook_mult * title_mult)

        # Encode features
        audience_val = 1.0 if features.get("audience") == "broad" else 0.0
        emotion_map = {"humor": 0.9, "shock": 1.0, "drama": 0.8, "cringe": 0.85}
        emotion_val = emotion_map.get(features.get("emotion", "humor"), 0.6)
        hour_val = features.get("upload_hour", 12) / 23.0

        X = np.array([[
            features.get("hook", 5),
            features.get("duration", 45),
            float(features.get("title_present", False)),
            audience_val,
            emotion_val,
            hour_val
        ]])

        # Predict
        log_views = self.model.predict(X)[0]
        predicted_views = int(np.expm1(log_views))

        return max(0, predicted_views)

    def get_feature_importance(self):
        """Get feature importance scores"""
        if not SKLEARN_AVAILABLE or not self.is_trained:
            return {}

        feature_names = ["hook", "duration", "title", "audience", "emotion", "hour"]
        importances = self.model.feature_importances_

        return dict(zip(feature_names, [round(float(x), 4) for x in importances]))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    model = ViralMLModel()
    
    # Try training
    success = model.train(min_samples=5)
    
    if success:
        # Test prediction
        test_features = {
            "hook": 8,
            "duration": 45,
            "title_present": True,
            "audience": "broad",
            "emotion": "shock",
            "upload_hour": 14
        }
        
        pred = model.predict(test_features)
        print(f"Predicted views: {pred}")
        print(f"Feature importance: {model.get_feature_importance()}")
