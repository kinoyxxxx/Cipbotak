"""
YouTube OAuth flow via Playwright (v2 - headless-friendly).

Two modes:
  1. --headed  : open browser (need VNC/noVNC to see)
  2. --auto    : print URL, wait for code paste

Usage:
    python3 uploaders/youtube_pw.py --headed
    python3 uploaders/youtube_pw.py --auto
"""
import os
import sys
import json
import asyncio
import argparse
from pathlib import Path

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


async def run_headed():
    """Open browser window (need VNC to see)"""
    from playwright.async_api import async_playwright

    if not CLIENT_SECRETS_FILE.exists():
        print(f"[ERROR] Missing: {CLIENT_SECRETS_FILE}")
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

    print("=" * 60)
    print("  YouTube OAuth - Headed Mode")
    print("=" * 60)
    print(f"\n[*] Opening browser (need VNC/noVNC to interact)...")
    print(f"\nINSTRUCTIONS:")
    print(f"  1. Browser akan terbuka (di VNC kalau pake noVNC)")
    print(f"  2. Login Google, pilih channel")
    print(f"  3. Klik 'Allow'")
    print(f"  4. Browser redirect ke URL dengan 'code=...'")
    print(f"  5. Script auto-detect dan save token\n")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            args=["--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = await browser.new_context()
        page = await context.new_page()

        await page.goto(auth_url)

        # Wait for redirect with code
        print("[*] Waiting for authorization...")
        try:
            await page.wait_for_url(
                lambda url: "code=" in url,
                timeout=300_000,  # 5 minutes
            )
        except Exception as e:
            print(f"[ERROR] Timeout or error: {e}")
            await browser.close()
            sys.exit(1)

        # Extract code
        from urllib.parse import urlparse, parse_qs
        current_url = page.url
        parsed = urlparse(current_url)
        params = parse_qs(parsed.query)
        code = params.get("code", [None])[0]

        if not code:
            print(f"[ERROR] No code in URL: {current_url}")
            await browser.close()
            sys.exit(1)

        print(f"[OK] Code: {code[:30]}...")

        # Exchange
        flow.fetch_token(code=code)
        creds = flow.credentials

        token_data = {
            "token": creds.token,
            "refresh_token": creds.refresh_token,
            "token_uri": creds.token_uri,
            "client_id": creds.client_id,
            "client_secret": creds.client_secret,
            "scopes": list(creds.scopes),
        }

        CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
        with open(TOKEN_FILE, "w") as f:
            json.dump(token_data, f, indent=2)

        print(f"\n[SUCCESS] Token saved: {TOKEN_FILE}")

        await browser.close()


async def run_auto():
    """
    Auto mode: print URL, user opens in local browser,
    pastes back the redirect URL or code.
    """
    if not CLIENT_SECRETS_FILE.exists():
        print(f"[ERROR] Missing: {CLIENT_SECRETS_FILE}")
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

    print("=" * 60)
    print("  YouTube OAuth - Auto Mode")
    print("=" * 60)
    print(f"\n[*] Buka URL ini di browser LOKAL lo (MacBook/HP):")
    print(f"\n{auth_url}\n")
    print(f"[*] Setelah authorize, copy SELURUH kode yang muncul")
    print(f"[*] Atau copy SELURUH URL dari address bar (yang ada 'code=...')\n")

    user_input = input("Paste kode atau URL di sini: ").strip()

    if not user_input:
        print("[ERROR] No input provided")
        sys.exit(1)

    # Detect: is it a URL or just a code?
    from urllib.parse import urlparse, parse_qs

    if user_input.startswith("http"):
        # It's a URL — extract code from query params
        parsed = urlparse(user_input)
        params = parse_qs(parsed.query)
        code = params.get("code", [None])[0]
    else:
        # It's the raw code (from "Out-of-band" flow)
        code = user_input

    if not code:
        print(f"[ERROR] No code found in input")
        sys.exit(1)

    print(f"\n[OK] Code: {code[:30]}...")
    print("[*] Exchanging...")

    flow.fetch_token(code=code)
    creds = flow.credentials

    token_data = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": list(creds.scopes),
    }

    CREDENTIALS_DIR.mkdir(parents=True, exist_ok=True)
    with open(TOKEN_FILE, "w") as f:
        json.dump(token_data, f, indent=2)

    print(f"\n[SUCCESS] Token saved: {TOKEN_FILE}")


def main():
    parser = argparse.ArgumentParser(description="YouTube OAuth")
    parser.add_argument(
        "--headed",
        action="store_true",
        help="Open browser in VPS (need VNC to see)",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Print URL, paste back code",
    )
    args = parser.parse_args()

    if args.headed:
        asyncio.run(run_headed())
    elif args.auto:
        asyncio.run(run_auto())
    else:
        # Default: auto
        asyncio.run(run_auto())


if __name__ == "__main__":
    main()
