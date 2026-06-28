# 🧠 LLM Prompts — Clip Bot (Generic, Provider-Agnostic)

All prompts use `LLM_BASE_URL` + `LLM_API_KEY` from .env. OpenAI-compatible.

Common parameters:
- `temperature=0.7` (creative but not hallucinating)
- `max_tokens=2000`
- `response_format={"type": "json_object"}` (where applicable)

---

## Function 1: Quality Gate

**Purpose**: Decide whether video is worth processing (skip low-quality content)

```python
QUALITY_GATE_PROMPT = """
You are a content quality gatekeeper for a YouTube Shorts / Facebook Reels channel focused on ENTERTAINMENT content.

Analyze this video transcript + metadata and decide whether it's WORTH clipping into short-form content.

DECISION CRITERIA:
- Topic: Trending OR evergreen interesting (broad appeal)?
- Originality: Not pure rehash of viral template?
- Viral moments: At least 2-3 identifiable (hooks, punchlines, surprises)?
- Audience: Broad enough for monetization OR clear niche with established following?
- Language: Accessible (English / Indonesian / multilingual OK)
- Length: Enough content for 3-5 clips 30-60 detik each?

REJECT if:
- Pure music video (instrumental, no speech)
- Movie/TV clip (copyright risk tinggi)
- No speech at all (visual only)
- Too niche / specialist (unless established audience)
- Already widely circulated clips (low uniqueness)

OUTPUT JSON only (no explanation):
{
  "decision": "process" | "skip",
  "confidence": 0.0-1.0,
  "reason": "1-sentence explanation",
  "estimated_viral_potential": 1-10,
  "target_audience": "broad" | "niche_young" | "niche_adult" | "niche_tech" | "niche_entertainment",
  "recommended_focus": "humor" | "insight" | "emotion" | "controversy" | "story",
  "estimated_clips_available": 1-5
}

VIDEO META:
{video_meta}

TRANSCRIPT (first 5000 chars):
{transcript_excerpt}
"""
```

---

## Function 2: Clip Selection

**Purpose**: Identify 3-5 best 30-60 detik segments

```python
CLIP_SELECTION_PROMPT = """
You are an expert short-form video editor identifying viral clip candidates for YouTube Shorts / Facebook Reels.

Analyze this timestamped transcript and identify 3-5 BEST segments (30-60 detik each).

SELECTION CRITERIA (score each clip 1-10):

1. HOOK STRENGTH (1-10): First 3 detik grab attention? Surprise, question, bold claim?
2. EMOTIONAL IMPACT (1-10): Laugh, inspiration, shock, controversy, relatable?
3. STANDALONE CLARITY (1-10): Can viewer understand WITHOUT watching full video?
4. MONETIZATION POTENTIAL (1-10): Broad appeal for ad revenue?

PREFER:
- Punchlines, plot twists, revelations, quotable lines
- Strong opening sentence (hook)
- Emotional peak moments
- Surprising/controversial statements
- Visual hooks (describe what visual to show)

AVOID:
- Mid-sentence fragments
- Requires extensive setup/context
- Boring transitional content
- Duplicate themes (don't pick 3 clips about same joke)

OUTPUT JSON only (array of 3-5 clips):
[
  {
    "rank": 1,
    "start_seconds": <float>,
    "end_seconds": <float>,
    "duration_seconds": <float>,
    "hook_strength": 1-10,
    "emotional_impact": 1-10,
    "standalone_clarity": 1-10,
    "monetization_score": 1-10,
    "overall_score": <average of above>,
    "reasoning": "Why this clip works (1-2 sentences)",
    "visual_cue": "What visual to focus on (describe for thumbnail/cover)",
    "key_quote": "Most impactful line from this segment"
  }
]

TRANSCRIPT WITH TIMESTAMPS:
{transcript_with_timestamps}

PREFERRED CLIP COUNT: {target_clips} (3-5 ideal)
"""
```

---

## Function 3: Title + Caption Generation

**Purpose**: Generate platform-optimized titles, captions, hashtags

```python
TITLE_GENERATION_PROMPT = """
You are a viral copywriter for {platform_name}.

Generate TITLE VARIANTS for this short-form clip.

REQUIREMENTS:
- Title length: Max {title_max_chars} characters
- SEO-optimized: Include 1-2 keywords naturally
- Curiosity-driven: But NOT misleading clickbait
- Style: Match trending {platform_name} style
- 2 variants for A/B testing

ALSO GENERATE:
- Caption: 1-2 sentences, max {caption_max_chars} characters
- Hashtags: 3-5 tags (mix trending + niche + content-specific)
- Thumbnail text: 3-5 word overlay (for static thumbnail)

LEARNING FROM HISTORY:
{historical_top_titles}
These performed best. Match this style/tone.

OUTPUT JSON only:
{{
  "title_variants": [
    "Variant A (SEO-focused)",
    "Variant B (curiosity-driven)"
  ],
  "caption": "Engaging 1-2 sentence description",
  "hashtags": ["#trending1", "#niche1", "#content"],
  "thumbnail_text": "Short punchy overlay"
}}

CLIP CONTEXT:
- Topic: {clip_topic}
- Key quote: {clip_quote}
- Hook strength: {hook_strength}/10
- Target audience: {target_audience}

PREVIOUS PERFORMANCE (top 5 videos):
{performance_history}
"""
```

---

## Function 4: Posting Strategy

**Purpose**: Determine optimal posting times per platform

```python
POSTING_STRATEGY_PROMPT = """
You are a social media posting strategist.

Given clips to post + posting history, recommend optimal schedule.

PLATFORM BEHAVIOR:
- YouTube Shorts: Best 14:00-18:00 (afternoon audience). Weekdays > weekend.
- Facebook: Best 19:00-22:00 (evening, relaxed). Mix of weekdays/weekend.

CONSTRAINTS:
- Max {clips_per_day} clips per day
- Min {min_gap_hours} hour gap between posts
- Don't post 00:00-06:00 (low activity)
- Spread across 5 weekdays for {clips_per_week} clips/week
- Today: {today_date} (WIB)

OPTIMIZATION:
- Avoid clustering same platform
- YouTube prefers earlier in week (Mon-Wed)
- Facebook better toward end of week (Thu-Fri)

OUTPUT JSON only:
{{
  "schedule": [
    {{
      "clip_index": 0,
      "platform": "youtube" | "facebook" | "both",
      "datetime": "ISO8601 with WIB timezone (+07:00)",
      "rationale": "Why this time"
    }}
  ],
  "skipped_clips": [3, 4]  // Indices to not post (if too many or low quality)
}}

CLIPS TO SCHEDULE:
{clips_json}

POSTING HISTORY (last 2 weeks):
{posting_history}

CURRENT DATE: {today_date_wib}
"""
```

---

## Function 5: Performance Learning

**Purpose**: Analyze past performance, suggest improvements

```python
PERFORMANCE_LEARN_PROMPT = """
You are a content performance analyst.

Analyze recent video performance data and suggest improvements.

METRICS TO ANALYZE:
- Views per clip (YouTube vs Facebook performance gap?)
- Watch time / retention (if available)
- Engagement (likes, comments, shares)
- Topic performance patterns
- Title style effectiveness
- Caption style effectiveness
- Posting time patterns

OUTPUT JSON only:
{{
  "insights": [
    "Finding 1 with data support",
    "Finding 2 with data support",
    "Finding 3 with data support"
  ],
  "top_performing": {{
    "topics": ["topic1", "topic2"],
    "title_patterns": ["pattern1", "pattern2"],
    "caption_patterns": ["pattern1"],
    "posting_times": ["time1", "time2"]
  }},
  "underperforming": {{
    "topics_to_avoid": ["topic1"],
    "title_patterns_to_avoid": ["pattern1"],
    "caption_patterns_to_avoid": ["pattern1"]
  }},
  "recommendations": {{
    "topic_priority": "What kind of videos to focus on",
    "title_style": "Concrete title formula",
    "caption_style": "Concrete caption formula",
    "posting_schedule": "When to post for max reach"
  }}
}}

PERFORMANCE DATA (last {days} days):
{performance_json}

CURRENT STRATEGY:
{current_strategy_summary}
"""
```

---

## Usage Pattern

```python
from openai import OpenAI
import json

client = OpenAI(
    base_url=os.getenv("LLM_BASE_URL"),
    api_key=os.getenv("LLM_API_KEY")
)

def call_llm(prompt: str, response_format_json: bool = True) -> dict:
    """Generic LLM call — works with any OpenAI-compatible provider"""
    kwargs = {
        "model": os.getenv("LLM_MODEL", "default-model"),
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7,
        "max_tokens": 2000,
    }
    if response_format_json:
        kwargs["response_format"] = {"type": "json_object"}
    
    response = client.chat.completions.create(**kwargs)
    content = response.choices[0].message.content
    
    if response_format_json:
        return json.loads(content)
    return content

# Example: Quality Gate
result = call_llm(QUALITY_GATE_PROMPT.format(
    video_meta=video_meta,
    transcript_excerpt=transcript[:5000]
))
# result = {"decision": "process", "confidence": 0.85, ...}
```

---

## Prompt Iteration Strategy

1. **Week 1-2**: Use prompts as-is, track performance
2. **Week 3**: Analyze which clips performed well, identify patterns
3. **Week 4+**: Add examples to prompts (few-shot learning):
   ```
   CLIP EXAMPLES (high-performing):
   - Input: "AI tools can replace..."
   - Output: {"start": 15.2, "end": 58.7, ...}
   - Result: 250K views

   CLIP EXAMPLES (low-performing):
   - Input: "The weather today is..."
   - Output: {"skip_reason": "no_viral_moment"}
   - Result: 1.2K views
   ```
4. **Monthly**: Major prompt overhaul based on accumulated data

---

## Quality Control

### LLM Output Validation

```python
def validate_clip_selection(result: dict) -> bool:
    """Validate LLM output before using"""
    if not isinstance(result, list):
        return False
    for clip in result:
        if not all(k in clip for k in ["start_seconds", "end_seconds"]):
            return False
        if clip["end_seconds"] - clip["start_seconds"] < 25:
            return False  # Too short
        if clip["end_seconds"] - clip["start_seconds"] > 70:
            return False  # Too long
    return True
```

### Fallback Strategy

If LLM output invalid or hallucinated:
1. Retry once with same prompt
2. If still invalid → fallback to simple algorithm (longest segment with punctuation)
3. Log failure for review

---

**Status**: 📝 PROMPTS COMPLETE — Ready for implementation
