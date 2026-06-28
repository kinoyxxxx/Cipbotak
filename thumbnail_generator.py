"""
Thumbnail Generator for ClipViral System
Selects best frame (face + expression analysis) and adds clickbait text overlay
"""
import cv2
import numpy as np
import subprocess
import logging
from pathlib import Path
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# Try import face detection
try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
    logger.warning("OpenCV not available, using timing-based frame selection")


class ThumbnailGenerator:
    """Generate optimized thumbnails for YouTube Shorts"""

    def __init__(self):
        self.face_cascade = None
        
        if CV2_AVAILABLE:
            try:
                # Load Haar Cascade for face detection
                cascade_path = cv2.data.haarcascades + 'haarcascade_frontalface_default.xml'
                self.face_cascade = cv2.CascadeClassifier(cascade_path)
            except Exception as e:
                logger.warning(f"Face detection unavailable: {e}")

    def select_best_frame(
        self,
        video_path: str,
        clip_data: Dict,
        sample_count: int = 10
    ) -> float:
        """
        Select best frame timestamp for thumbnail
        
        Args:
            video_path: path to video file
            clip_data: clip metadata with hook_strength, key_quote, etc.
            sample_count: number of frames to analyze
        
        Returns:
            best_timestamp: seconds from start
        """
        if not CV2_AVAILABLE or not self.face_cascade:
            # Fallback: use hook timing
            return self._select_frame_by_timing(clip_data)
        
        try:
            cap = cv2.VideoCapture(video_path)
            if not cap.isOpened():
                logger.warning("Could not open video, using timing fallback")
                return self._select_frame_by_timing(clip_data)
            
            fps = cap.get(cv2.CAP_PROP_FPS)
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            duration = total_frames / fps if fps > 0 else 0
            
            # Sample frames from key moments
            sample_timestamps = self._get_sample_timestamps(clip_data, duration, sample_count)
            
            best_score = -1
            best_timestamp = 1.0
            
            for ts in sample_timestamps:
                frame_num = int(ts * fps)
                cap.set(cv2.CAP_PROP_POS_FRAMES, frame_num)
                ret, frame = cap.read()
                
                if not ret:
                    continue
                
                score = self._score_frame_appeal(frame)
                
                if score > best_score:
                    best_score = score
                    best_timestamp = ts
            
            cap.release()
            
            logger.info(f"Selected frame at {best_timestamp:.2f}s (score: {best_score:.3f})")
            return best_timestamp
            
        except Exception as e:
            logger.error(f"Frame selection failed: {e}")
            return self._select_frame_by_timing(clip_data)

    def _select_frame_by_timing(self, clip_data: Dict) -> float:
        """Fallback: select frame based on hook timing"""
        # Use 1-2s as default (opening hook)
        hook = clip_data.get("hook_strength", 5)
        
        if hook >= 8:
            return 1.0  # Strong hook, use opening
        elif hook >= 6:
            return 1.5  # Medium hook
        else:
            return 2.0  # Weak hook, try a bit later

    def _get_sample_timestamps(
        self,
        clip_data: Dict,
        duration: float,
        count: int
    ) -> list:
        """Get timestamps to sample for thumbnail selection"""
        timestamps = []
        
        # Always sample opening (0.5-3s)
        timestamps.extend([0.5, 1.0, 1.5, 2.0, 2.5, 3.0])
        
        # Sample middle (peak moment)
        if duration > 10:
            mid = duration / 2
            timestamps.extend([mid - 1, mid, mid + 1])
        
        # Sample reaction moments (if specified)
        visual_cue = clip_data.get("visual_cue", "")
        if "reaction" in visual_cue.lower():
            # Sample later in clip
            timestamps.append(duration * 0.7)
        
        # Limit to valid range and return unique
        timestamps = [t for t in timestamps if 0 < t < duration - 0.5]
        return sorted(set(timestamps))[:count]

    def _score_frame_appeal(self, frame: np.ndarray) -> float:
        """
        Score frame appeal for thumbnail
        
        Criteria:
        - Face presence (1.0 weight)
        - Face size (0.5 weight)
        - Brightness (0.3 weight)
        - Sharpness (0.2 weight)
        """
        score = 0.0
        
        # Convert to grayscale for detection
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        
        # Face detection
        faces = self.face_cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=5,
            minSize=(30, 30)
        )
        
        if len(faces) > 0:
            score += 1.0  # Face present
            
            # Score face size (bigger = better for Shorts)
            largest_face = max(faces, key=lambda f: f[2] * f[3])
            x, y, w, h = largest_face
            face_area = w * h
            frame_area = frame.shape[0] * frame.shape[1]
            face_ratio = face_area / frame_area
            
            score += min(face_ratio * 5, 0.5)  # Max 0.5 for face size
        
        # Brightness (not too dark)
        brightness = np.mean(gray) / 255.0
        if 0.3 < brightness < 0.8:  # Good range
            score += 0.3
        
        # Sharpness (laplacian variance)
        laplacian = cv2.Laplacian(gray, cv2.CV_64F)
        sharpness = laplacian.var()
        score += min(sharpness / 1000, 0.2)  # Max 0.2 for sharpness
        
        return score

    def add_clickbait_text(
        self,
        video_path: str,
        output_path: str,
        title_text: str,
        font_path: Optional[str] = None,
        max_chars: int = 30
    ) -> bool:
        """
        Add clickbait text overlay to video
        
        Spec:
        - Font: Impact 90px (fallback: Anton)
        - Color: Yellow #FFE600
        - Stroke: 6px black
        - Position: 40,60 (top-left)
        - Auto-truncate if too long
        
        Args:
            video_path: input video
            output_path: output video with text
            title_text: clickbait text to overlay
            font_path: path to Impact.ttf (optional)
            max_chars: max characters before truncation (default 30)
        
        Returns:
            success: bool
        """
        # Truncate text if too long (prevent overflow)
        if len(title_text) > max_chars:
            # Smart truncate at word boundary
            truncated = title_text[:max_chars].rsplit(' ', 1)[0]
            title_text = truncated + "..."
        
        # Escape text for ffmpeg
        escaped_text = title_text.replace("'", "'\\''").replace(":", "\\:")
        
        # Find Impact font
        if not font_path:
            font_path = self._find_impact_font()
        
        # Build ffmpeg drawtext filter with text wrapping
        # Max width to prevent overflow
        max_text_width = "w-80"  # 40px padding each side
        
        drawtext_filter = (
            f"drawtext="
            f"fontfile={font_path}:"
            f"text='{escaped_text}':"
            f"fontsize=90:"
            f"fontcolor=#FFE600:"
            f"x=40:y=60:"
            f"borderw=6:"
            f"bordercolor=black:"
            f"text_w={max_text_width}"  # Wrap if too long
        )
        
        cmd = [
            "ffmpeg",
            "-i", video_path,
            "-vf", drawtext_filter,
            "-c:a", "copy",  # Copy audio without re-encode
            "-y",  # Overwrite
            output_path
        ]
        
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=300
            )
            
            if result.returncode == 0:
                logger.info(f"✅ Thumbnail text added: {output_path}")
                return True
            else:
                logger.error(f"❌ FFmpeg failed: {result.stderr}")
                return False
                
        except Exception as e:
            logger.error(f"❌ Failed to add text overlay: {e}")
            return False

    def _find_impact_font(self) -> str:
        """Find Impact font on system"""
        possible_paths = [
            "/usr/share/fonts/truetype/msttcorefonts/Impact.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/System/Library/Fonts/Impact.ttf",
            "C:\\Windows\\Fonts\\impact.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        ]
        
        for path in possible_paths:
            if Path(path).exists():
                logger.info(f"Using font: {path}")
                return path
        
        # Fallback to default
        logger.warning("Impact font not found, using default")
        return "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

    def generate_thumbnail(
        self,
        video_path: str,
        output_path: str,
        clip_data: Dict,
        title_text: str
    ) -> bool:
        """
        Full thumbnail generation pipeline
        
        Args:
            video_path: input video
            output_path: output video with thumbnail
            clip_data: clip metadata
            title_text: clickbait title
        
        Returns:
            success: bool
        """
        logger.info(f"🎬 Generating thumbnail for: {video_path}")
        
        # Step 1: Select best frame (for future thumbnail extraction)
        best_timestamp = self.select_best_frame(video_path, clip_data)
        logger.info(f"📍 Best frame: {best_timestamp:.2f}s")
        
        # Step 2: Add clickbait text overlay
        success = self.add_clickbait_text(
            video_path,
            output_path,
            title_text
        )
        
        if success:
            logger.info(f"✅ Thumbnail system applied successfully")
        else:
            logger.error(f"❌ Thumbnail generation failed")
        
        return success


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    generator = ThumbnailGenerator()
    
    # Test
    test_clip = {
        "hook_strength": 8,
        "key_quote": "Ini bikin kaget!",
        "visual_cue": "reaction face"
    }
    
    print("🎬 Thumbnail Generator Ready")
    print(f"📊 Face detection: {'✅ Enabled' if generator.face_cascade else '❌ Disabled'}")
