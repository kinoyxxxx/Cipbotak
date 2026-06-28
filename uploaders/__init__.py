"""
uploaders/__init__.py — Uploader registry
"""
from .youtube import upload_youtube_shorts
# from .facebook import upload_facebook_pro  # Enable after Facebook API setup


__all__ = ["upload_youtube_shorts"]
