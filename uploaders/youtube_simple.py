"""
YouTube OAuth - Simple version.

Usage:
    python3 uploaders/youtube_simple.py
"""
import json
import sys
from pathlib import Path
from google_auth_oauthlib.flow import Flow

# Project root directory (parent of uploaders/)
ROOT = Path(__file__).resolve().parent.parent
CREDS = ROOT / "credentials"
SECRETS = CREDS / "youtube_client_secret.json"
TOKEN = CREDS / "youtube_token.json"

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def main():
    print("=" * 60)
    print("  YouTube OAuth (Simple)")
    print("=" * 60)

    flow = Flow.from_client_secrets_file(
        str(SECRETS),
        scopes=SCOPES,
        redirect_uri="http://localhost:8080",
    )

    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )

    print(f"\n[*] Open this URL in your browser:")
    print(f"\n{auth_url}\n")
    print("[*] After authorize, browser redirects to:")
    print("    http://localhost:8080/?code=XXXXX&scope=...")
    print("[*] URL won't load (no server). COPY the URL from address bar.\n")

    redirect_url = input("Paste full redirect URL here: ").strip()

    if not redirect_url:
        print("[ERROR] No URL provided")
        sys.exit(1)

    print(f"\n[*] Got URL, fetching token...")

    try:
        flow.fetch_token(authorization_response=redirect_url)
    except Exception as e:
        print(f"[ERROR] Token fetch failed: {e}")
        print("\nTroubleshooting:")
        print("  1. Make sure URL starts with http://localhost:8080")
        print("  2. Code may have expired - re-authorize if needed")
        print("  3. OAuth client type should be 'Desktop app'")
        sys.exit(1)

    creds = flow.credentials

    token_data = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes),
    }

    CREDS.mkdir(parents=True, exist_ok=True)
    with open(TOKEN, "w") as f:
        json.dump(token_data, f, indent=2)

    print(f"\n{'='*60}")
    print(f"  [SUCCESS] Token saved!")
    print(f"  Path: {TOKEN}")
    print(f"{'='*60}")
    print(f"\nNext steps:")
    print(f"  1. python3 bot.py  # Start the bot")
    print(f"  2. In Telegram: /clip <youtube_url>")


if __name__ == "__main__":
    main()
