"""
Viral Potential Scoring (VPS) system for clip-bot
Calculates viral probability for each clip candidate
"""
from typing import Dict, Any


class ViralScorer:
    """Calculate viral potential score for clips"""

    def __init__(self):
        self.weights = {
            "hook": 0.30,
            "duration": 0.15,
            "title": 0.20,
            "audience": 0.10,
            "emotion": 0.15,
            "keyword": 0.10
        }

    def score_hook(self, hook: float) -> float:
        """Score hook strength (0-10 scale)"""
        if hook <= 3:
            return 0.2
        elif hook <= 6:
            return 0.6
        elif hook <= 8:
            return 0.85
        else:
            return 1.0

    def score_duration(self, duration: float) -> float:
        """Score clip duration (seconds)"""
        if duration < 20:
            return 0.3
        elif duration <= 30:
            return 0.6
        elif duration <= 55:
            return 1.0  # sweet spot
        elif duration <= 70:
            return 0.85
        else:
            return 0.7

    def score_title(self, has_title: bool) -> float:
        """Score title presence"""
        return 1.0 if has_title else 0.3

    def score_audience(self, audience: str) -> float:
        """Score audience type"""
        return 1.0 if audience == "broad" else 0.4

    def score_emotion(self, emotion: str) -> float:
        """Score emotional content type"""
        emotion_map = {
            "shock": 1.0,
            "humor": 0.9,
            "drama": 0.8,
            "cringe": 0.85,
            "wholesome": 0.7
        }
        return emotion_map.get(emotion, 0.6)

    def score_keyword(self, keyword_virality: float) -> float:
        """Score keyword viral potential (0-1)"""
        return keyword_virality

    def calculate(self, clip_data: Dict[str, Any]) -> float:
        """
        Calculate overall viral potential score
        
        Args:
            clip_data: dict with keys:
                - hook: float (0-10)
                - duration: float (seconds)
                - has_title: bool
                - audience: str ("broad" | "niche")
                - emotion: str
                - keyword_virality: float (0-1)
        
        Returns:
            viral_score: float (0-1)
        """
        hook_score = self.score_hook(clip_data.get("hook", 5))
        duration_score = self.score_duration(clip_data.get("duration", 45))
        title_score = self.score_title(clip_data.get("has_title", False))
        audience_score = self.score_audience(clip_data.get("audience", "broad"))
        emotion_score = self.score_emotion(clip_data.get("emotion", "humor"))
        keyword_score = self.score_keyword(clip_data.get("keyword_virality", 0.5))

        viral_score = (
            hook_score * self.weights["hook"] +
            duration_score * self.weights["duration"] +
            title_score * self.weights["title"] +
            audience_score * self.weights["audience"] +
            emotion_score * self.weights["emotion"] +
            keyword_score * self.weights["keyword"]
        )

        return round(viral_score, 4)

    def classify(self, viral_score: float) -> str:
        """
        Classify clip based on viral score
        
        Returns:
            "publish" | "rewrite" | "reject"
        """
        if viral_score >= 0.75:
            return "publish"
        elif viral_score >= 0.55:
            return "rewrite"
        else:
            return "reject"


if __name__ == "__main__":
    # Test
    scorer = ViralScorer()
    
    test_clip = {
        "hook": 8,
        "duration": 45,
        "has_title": True,
        "audience": "broad",
        "emotion": "shock",
        "keyword_virality": 0.8
    }
    
    score = scorer.calculate(test_clip)
    decision = scorer.classify(score)
    
    print(f"Viral Score: {score}")
    print(f"Decision: {decision}")
