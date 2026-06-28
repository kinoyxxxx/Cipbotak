"""
YouTube OAuth flow via headless Chromium.

Run once to generate youtube_token.json. Token auto-refreshes after.

Usage:
    python3 uploaders/youtube_headless.py
"""
import os
import sys
import json
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

CREDENTIALS_DIR = PROJECT_ROOT / "credentials"
CLIENT_SECRETS_FILE = CREDENTIALS_DIR / "youtube_client_secret.json"
TOKEN_FILE = CREDENTIALS_DIR / "youtube_token.json"

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/youtube.readonly",
]

CHROMIUM_PATHS = [
    "/snap/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/chromium",
    "/usr/bin/google-chrome",
]


def find_chromium():
    """Find Chromium binary on system"""
    for path in CHROMIUM_PATHS:
        if os.path.exists(path):
            return path
    raise FileNotFoundError(
        "Chromium not found. Install: sudo apt install chromium-browser"
    )


def main():
    print("=" * 60)
    print("  YouTube OAuth (Headless Chromium)")
    print("=" * 60)

    if not CLIENT_SECRETS_FILE.exists():
        print(f"\n[ERROR] Client secrets not found: {CLIENT_SECRETS_FILE}")
        print("\nDownload from Google Cloud Console:")
        print("  1. APIs & Services -> Credentials")
        print("  2. Create OAuth 2.0 Client ID (Desktop app)")
        print("  3. Download JSON")
        print(f"  4. Save as: {CLIENT_SECRETS_FILE}")
        sys.exit(1)

    import google_auth_oauthlib.flow

    flow = google_auth_oauthlib.flow.Flow.from_client_secrets_file(
        str(CLIENT_SECRETS_FILE),
        scopes=SCOPES,
        redirect_uri="urn:ietf:wg:oauth:2.0:oob",
    )

    auth_url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )

    chromium_path = find_chromium()
    print(f"\n[*] Using Chromium: {chromium_path}")
    print(f"[*] Opening auth URL in browser...")
    print(f"\n{'='*60}")
    print("  INSTRUCTIONS (in the browser window)")
    print(f"{'='*60}")
    print("  1. Login dengan akun Google lo")
    print("  2. Pilih YouTube channel yang lo mau")
    print("  3. Klik 'Allow' untuk semua permissions")
    print("  4. Browser akan redirect ke URL dengan 'code=...'")
    print("  5. Script akan auto-detect dan save token")
    print(f"{'='*60}\n")

    chrome_options = Options()
    chrome_options.binary_location = chromium_path
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--window-size=1280,800")

    driver = webdriver.Chrome(options=chrome_options)

    try:
        driver.get(auth_url)

        from selenium.webdriver.support.ui import WebDriverWait

        print("[*] Waiting for authorization (max 5 minutes)...")
        WebDriverWait(driver, 300).until(
            lambda d: "code=" in d.current_url
        )

        from urllib.parse import urlparse, parse_qs
        current_url = driver.current_url
        parsed = urlparse(current_url)
        params = parse_qs(parsed.query)
        code = params.get("code", [None])[0]

        if not code:
            print(f"\n[ERROR] No code in URL: {current_url}")
            sys.exit(1)

        print(f"\n[OK] Authorization code: {code[:30]}...")
        print("[*] Exchanging code for tokens...")

        flow.fetch_token(code=code)
        creds = flow.credentials

        token_data = {
            "token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": list(creds.scopes) if isinstance(creds.scopes, (list, set)) else creds.scopes,
        }

        CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
        with open(TOKEN_FILE, "w") as f:
            json.dump(token_data, f, indent=2)

        print(f"\n{'='*60}")
        print(f"  [SUCCESS] Token saved to:")
        print(f"  {TOKEN_FILE}")
        print(f"{'='*60}")
        print(f"\n[INFO] Next steps:")
        print(f"  1. Run bot: cd ~/clip-bot && source venv/bin/activate")
        print(f"  2. Start: python3 bot.py")
        print(f"  3. In Telegram, send: /clip <youtube_url>")

    except Exception as e:
        print(f"\n[ERROR] {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    finally:
        driver.quit()
        print("\n[*] Browser closed")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[*] Interrupted")
        sys.exit(0)
