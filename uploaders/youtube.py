import os
import json
import logging
from pathlib import Path
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CREDS_DIR = PROJECT_ROOT / "credentials"
TOKEN_FILE = CREDS_DIR / "youtube_token.json"
CLIENT_SECRETS_FILE = CREDS_DIR / "youtube_client_secret.json"

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def upload_youtube_shorts(
    video_path: str,
    title: str,
    description: str,
    tags: list = None,
    category_id: str = "24",
    privacy_status: str = "public",
    publish_at: str = None,
) -> dict:
    if not TOKEN_FILE.exists():
        logger.warning("[youtube] Token not found. Run: python3 uploaders/youtube_pw.py --auto")
        return {
            "platform": "youtube",
            "status": "skipped",
            "reason": "token_not_found",
            "video_path": video_path,
        }

    creds = None
    with open(TOKEN_FILE) as f:
        token_data = json.load(f)
    creds = Credentials(
        token=token_data.get("token"),
        refresh_token=token_data.get("refresh_token"),
        token_uri=token_data.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=token_data.get("client_id"),
        client_secret=token_data.get("client_secret"),
        scopes=token_data.get("scopes", SCOPES),
    )

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        with open(TOKEN_FILE, "w") as f:
            token_data["token"] = creds.token
            json.dump(token_data, f, indent=2)

    # Build description with hashtags visible in text for YouTube Shorts classification
    tag_str = " ".join(tags or [])
    short_desc = description[:4800]
    if tag_str and tag_str not in short_desc:
        short_desc = short_desc.rstrip() + "\n\n" + tag_str
    if "#Shorts" not in short_desc and "#shorts" not in short_desc:
        short_desc += " #Shorts"

    try:
        youtube = build("youtube", "v3", credentials=creds)

        body = {
            "snippet": {
                "title": title[:100],
                "description": short_desc[:5000],
                "tags": (tags or [])[:500],
                "categoryId": category_id,
            },
            "status": {
                "privacyStatus": privacy_status,
                "selfDeclaredMadeForKids": False,
            },
        }

        media = MediaFileUpload(video_path, chunksize=-1, resumable=True)

        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
        )

        response = request.execute()
        video_id = response.get("id")

        logger.info(f"[youtube] Uploaded: https://youtu.be/{video_id}")
        return {
            "platform": "youtube",
            "video_id": video_id,
            "url": f"https://youtu.be/{video_id}",
            "status": "uploaded",
        }

    except Exception as e:
        logger.error(f"[youtube] Upload failed: {e}")
        return {
            "platform": "youtube",
            "status": "failed",
            "reason": str(e),
            "video_path": video_path,
        }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    test_video = os.environ.get("TEST_VIDEO", "")
    if test_video:
        result = upload_youtube_shorts(test_video, "Test Upload", "Testing upload")
        print(json.dumps(result, indent=2))
    else:
        print("Set TEST_VIDEO=/path/to/video.mp4 to test")
