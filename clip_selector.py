"""
Clip Selector: 2-clip system for optimal viral strategy
Selects Clip A (viral candidate) and Clip B (stable candidate)
"""
from typing import List, Dict, Tuple, Optional
from viral_scorer import ViralScorer
import logging

logger = logging.getLogger(__name__)


class ClipSelector:
    """Select best 2 clips from candidates using viral scoring"""

    def __init__(self):
        self.scorer = ViralScorer()

    def select_clips(
        self,
        clips: List[Dict],
        min_clips: int = 2,
        max_clips: int = 2
    ) -> Dict[str, any]:
        """
        Select clips using viral potential scoring
        
        Args:
            clips: list of clip dicts with features:
                - hook (float)
                - duration (float)
                - has_title (bool)
                - audience (str)
                - emotion (str)
                - keyword_virality (float)
                - [other clip metadata]
            min_clips: minimum clips to return (default 2)
            max_clips: maximum clips to return (default 2)
        
        Returns:
            dict with:
                - clip_a: high viral potential (or None)
                - clip_b: stable candidate (or None)
                - all_scored: list of (clip, score) tuples
                - rejected_count: int
        """
        if not clips:
            logger.warning("No clips provided to selector")
            return {
                "clip_a": None,
                "clip_b": None,
                "all_scored": [],
                "rejected_count": 0
            }

        # Score all clips
        scored_clips = []
        
        for clip in clips:
            # Calculate viral score
            viral_score = self.scorer.calculate(clip)
            decision = self.scorer.classify(viral_score)
            
            scored_clips.append({
                "clip": clip,
                "viral_score": viral_score,
                "decision": decision
            })

        # Sort by viral score (descending)
        scored_clips.sort(key=lambda x: x["viral_score"], reverse=True)

        # Filter publishable clips (score >= 0.55)
        publishable = [sc for sc in scored_clips if sc["viral_score"] >= 0.55]
        rejected_count = len(scored_clips) - len(publishable)

        # Select Clip A and Clip B
        clip_a = None
        clip_b = None

        if len(publishable) >= 1:
            clip_a = publishable[0]["clip"]
            clip_a["viral_score"] = publishable[0]["viral_score"]
            clip_a["clip_type"] = "A_viral"

        if len(publishable) >= 2:
            clip_b = publishable[1]["clip"]
            clip_b["viral_score"] = publishable[1]["viral_score"]
            clip_b["clip_type"] = "B_stable"

        # If we don't have 2 clips, try to salvage from rejected
        if clip_a and not clip_b and rejected_count > 0:
            # Take best rejected clip as Clip B
            best_rejected = scored_clips[-min(rejected_count, 3):][0]
            if best_rejected["viral_score"] >= 0.4:  # Lower threshold for B
                clip_b = best_rejected["clip"]
                clip_b["viral_score"] = best_rejected["viral_score"]
                clip_b["clip_type"] = "B_stable"
                logger.info(f"Salvaged Clip B with score {clip_b['viral_score']}")

        # Enforce min_clips requirement
        selected_count = sum([clip_a is not None, clip_b is not None])
        
        if selected_count < min_clips:
            logger.warning(
                f"Only {selected_count} clips met quality threshold "
                f"(min required: {min_clips})"
            )

        return {
            "clip_a": clip_a,
            "clip_b": clip_b,
            "all_scored": scored_clips,
            "rejected_count": rejected_count,
            "selected_count": selected_count
        }

    def get_selection_summary(self, result: Dict) -> str:
        """Generate human-readable summary of selection"""
        lines = []
        
        if result["clip_a"]:
            lines.append(
                f"✅ Clip A (viral): score {result['clip_a']['viral_score']:.3f}"
            )
        else:
            lines.append("❌ Clip A: no candidate")

        if result["clip_b"]:
            lines.append(
                f"✅ Clip B (stable): score {result['clip_b']['viral_score']:.3f}"
            )
        else:
            lines.append("❌ Clip B: no candidate")

        lines.append(f"🗑️ Rejected: {result['rejected_count']} clips")

        return "\n".join(lines)


def extract_clip_features(clip_data: Dict) -> Dict:
    """
    Extract features needed for viral scoring from clip metadata
    
    Args:
        clip_data: raw clip dict from ai_analyzer
    
    Returns:
        features dict for viral scorer
    """
    # Map existing clip fields to viral scorer expected format
    duration = clip_data.get("end_seconds", 0) - clip_data.get("start_seconds", 0)
    
    features = {
        "hook": clip_data.get("hook_strength", 5),
        "duration": duration,
        "has_title": bool(clip_data.get("title") or clip_data.get("key_quote")),
        "audience": clip_data.get("target_audience", "broad"),
        "emotion": clip_data.get("recommended_focus", "humor"),
        "keyword_virality": clip_data.get("overall_score", 5) / 10.0  # normalize
    }

    return features


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    # Test with sample clips
    test_clips = [
        {
            "hook_strength": 8,
            "start_seconds": 10,
            "end_seconds": 55,
            "key_quote": "Ini bikin kaget!",
            "target_audience": "broad",
            "recommended_focus": "shock",
            "overall_score": 8
        },
        {
            "hook_strength": 6,
            "start_seconds": 20,
            "end_seconds": 50,
            "key_quote": "Lucu banget!",
            "target_audience": "broad",
            "recommended_focus": "humor",
            "overall_score": 6
        },
        {
            "hook_strength": 3,
            "start_seconds": 5,
            "end_seconds": 25,
            "key_quote": "",
            "target_audience": "niche",
            "recommended_focus": "drama",
            "overall_score": 3
        }
    ]
    
    # Extract features
    clips_with_features = []
    for clip in test_clips:
        features = extract_clip_features(clip)
        clip.update(features)
        clips_with_features.append(clip)
    
    # Select
    selector = ClipSelector()
    result = selector.select_clips(clips_with_features)
    
    print(selector.get_selection_summary(result))
