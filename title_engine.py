"""
Clickbait Title Engine for viral YouTube Shorts
Generates emotion-driven, curiosity-gap titles optimized for CTR
"""
import random
from typing import List, Dict, Optional


class TitleEngine:
    """Generate viral clickbait titles for clips"""

    # Template categories
    SHOCK_HOOKS = [
        "Dia Bilang Ini… Semua Langsung Diam 😳",
        "Yang Terjadi Setelah Itu Bikin Syok!",
        "Tidak Ada yang Sangka Ini Terjadi… 😱",
        "Detik Ini Semua Orang Langsung Kaget 😳",
        "Begitu Dia Bilang Ini, Semuanya Berhenti",
        "Yang Dia Lakukan Ini Bikin Semua Speechless 💀"
    ]

    CURIOSITY_GAP = [
        "Kenapa Semua Orang Tiba-Tiba Diam?",
        "Yang Terjadi Setelah Ini Tidak Masuk Akal…",
        "Ini Alasannya Semua Jadi Kaget 😱",
        "Detik Berikutnya… Gak Nyangka! 😳",
        "Tunggu Sampai Kamu Lihat Ini…",
        "Siapa Sangka Bakal Kayak Gini? 💀"
    ]

    NAME_DROP_TEMPLATES = [
        "{name} Langsung Speechless 😱",
        "{name} Bikin Semua Orang Kaget!",
        "Reaksi {name} Bikin Geger! 😳",
        "{name} Sampai Gak Percaya Ini Terjadi",
        "Begitu {name} Lihat Ini… 💀",
        "Detik Ini {name} Langsung Diam 😳"
    ]

    EMOTION_TEMPLATES = [
        "Ini Bikin Ketawa Sampai Sakit Perut 😂",
        "Moment Paling Kocak Tahun Ini 💀",
        "Gak Bisa Berhenti Ketawa Liat Ini 😭",
        "Ini Kenapa Bikin Sedih Banget 😢",
        "Moment Haru yang Bikin Nangis 😭",
        "Ini Bikin Merinding Banget… 😰"
    ]

    CONFLICT_TEMPLATES = [
        "Mereka Ribut Gara-Gara Ini 😱",
        "Debat Sengit Sampai Akhirnya…",
        "Pertengkaran Ini Bikin Heboh 💀",
        "Mereka Berantem Karena Hal Ini 😳"
    ]

    def __init__(self):
        self.used_titles = set()

    def generate(
        self,
        mode: str = "shock",
        entity: Optional[str] = None,
        emotion: Optional[str] = None,
        max_length: int = 60,
        avoid_duplicates: bool = True
    ) -> str:
        """
        Generate viral title
        
        Args:
            mode: "shock" | "gap" | "name" | "emotion" | "conflict"
            entity: person/character name for name-drop mode
            emotion: emotion type for emotion mode
            max_length: max characters (default 60 for Shorts)
            avoid_duplicates: prevent generating same title twice
        
        Returns:
            title: str
        """
        title = ""

        if mode == "shock":
            title = random.choice(self.SHOCK_HOOKS)

        elif mode == "gap":
            title = random.choice(self.CURIOSITY_GAP)

        elif mode == "name" and entity:
            template = random.choice(self.NAME_DROP_TEMPLATES)
            title = template.format(name=entity)

        elif mode == "emotion":
            title = random.choice(self.EMOTION_TEMPLATES)

        elif mode == "conflict":
            title = random.choice(self.CONFLICT_TEMPLATES)

        else:
            # Fallback to shock
            title = random.choice(self.SHOCK_HOOKS)

        # Ensure uniqueness
        if avoid_duplicates and title in self.used_titles:
            # Add variation with emoji or suffix
            variations = ["😱", "💀", "😳", "🔥", "⚡"]
            title = title.rstrip("!.…") + " " + random.choice(variations)
            
            # If still duplicate, add number
            if title in self.used_titles:
                title = title + f" #{len(self.used_titles) + 1}"

        self.used_titles.add(title)

        # Truncate if needed
        if len(title) > max_length:
            title = title[:max_length-1] + "…"

        return title

    def generate_multiple(
        self,
        mode: str = "shock",
        entity: Optional[str] = None,
        count: int = 3
    ) -> List[str]:
        """Generate multiple title variants"""
        titles = []
        
        for _ in range(count):
            title = self.generate(mode=mode, entity=entity)
            titles.append(title)

        return titles

    def generate_keywords(
        self,
        entity: Optional[str] = None,
        emotion: str = "viral",
        topic: str = "shorts"
    ) -> List[str]:
        """
        Generate keyword tags (3-layer system)
        
        Returns:
            List of hashtags
        """
        keywords = []

        # Layer 1: Core entity
        if entity:
            keywords.append(f"#{entity.replace(' ', '')}")

        # Layer 2: Emotion tag
        emotion_tags = {
            "humor": ["#lucu", "#funny", "#humor"],
            "shock": ["#viral", "#shocking", "#kaget"],
            "drama": ["#drama", "#sedih", "#emotional"],
            "viral": ["#viral", "#trending", "#fyp"]
        }
        keywords.extend(random.sample(emotion_tags.get(emotion, emotion_tags["viral"]), 2))

        # Layer 3: Platform tag
        platform_tags = ["#shorts", "#youtubeshorts", "#shortsvideo"]
        keywords.append(random.choice(platform_tags))

        return keywords[:5]  # Max 5 tags

    def analyze_title_quality(self, title: str) -> Dict[str, float]:
        """
        Analyze title viral potential
        
        Returns:
            scores: dict with quality metrics
        """
        scores = {
            "has_emoji": 0.0,
            "has_ellipsis": 0.0,
            "has_question": 0.0,
            "length_optimal": 0.0,
            "has_trigger": 0.0
        }

        # Check emoji
        emojis = ["😳", "😱", "💀", "😂", "😭", "🔥"]
        if any(e in title for e in emojis):
            scores["has_emoji"] = 1.0

        # Check ellipsis (curiosity gap)
        if "…" in title or "..." in title:
            scores["has_ellipsis"] = 1.0

        # Check question (engagement trigger)
        if "?" in title:
            scores["has_question"] = 1.0

        # Check length
        if 30 <= len(title) <= 60:
            scores["length_optimal"] = 1.0

        # Check trigger words
        triggers = ["kaget", "syok", "speechless", "diam", "tidak sangka", "bikin", "gak nyangka"]
        if any(t in title.lower() for t in triggers):
            scores["has_trigger"] = 1.0

        scores["overall"] = sum(scores.values()) / 5.0

        return scores


if __name__ == "__main__":
    engine = TitleEngine()

    print("=== SHOCK MODE ===")
    print(engine.generate("shock"))

    print("\n=== GAP MODE ===")
    print(engine.generate("gap"))

    print("\n=== NAME DROP ===")
    print(engine.generate("name", entity="Hesti"))

    print("\n=== KEYWORDS ===")
    print(engine.generate_keywords(entity="Hesti", emotion="shock"))

    print("\n=== TITLE QUALITY ===")
    test_title = "Hesti Langsung Speechless 😱"
    quality = engine.analyze_title_quality(test_title)
    print(f"Title: {test_title}")
    print(f"Quality: {quality}")
