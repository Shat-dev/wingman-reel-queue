"""One-time sign-in for one YouTube channel. Run on the Mac, once per channel.

    ../jordanPosts/.venv/bin/python yt_auth.py --client client_secret.json --account de

1. Opens Google's sign-in page in your browser. Pick hello@getwingman.app, then pick the
   channel for this language (Google shows a channel chooser for Brand Account channels).
2. Click through "Google hasn't verified this app" (Advanced -> Go to ...). It is your own app.
3. Prints the channel it signed in to, checks it against config.json, and stores the refresh
   token as the repository secret named in config.json ("token_env", e.g. YT_REFRESH_TOKEN_DE)
   with the GitHub CLI. The token is piped to `gh`, never printed or written to disk.
   Add --print to print it instead (then paste it into GitHub yourself).

client_secret.json is the "Desktop app" OAuth client downloaded from Google Cloud. Keep it out
of the repo (.gitignore covers it); the same client is used for every channel. Put its two values
in the repository secrets YT_CLIENT_ID and YT_CLIENT_SECRET (--set-client does that for you).
"""
from __future__ import annotations

import argparse
import json
import secrets
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
REPO = "Shat-dev/wingman-reel-queue"
# Upload, plus read-only to check which channel the token belongs to (channels.list mine=true).
# Deliberately not the full "youtube" scope: the token can't edit or delete anything (Arthur, 2026-11-24).
SCOPE = " ".join([
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
])
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def wait_for_code(state: str) -> tuple[str, str]:
    """Start a one-shot local server, return (code, redirect_uri) when Google redirects back."""
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] != state:
                self.send_response(400); self.end_headers(); return
            result.update(code=q.get("code", [""])[0], error=q.get("error", [""])[0])
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("Signed in. You can close this tab and go back to the terminal.".encode())

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{server.server_port}"
    params = {"client_id": CLIENT["client_id"], "redirect_uri": redirect, "response_type": "code",
              "scope": SCOPE, "access_type": "offline", "prompt": "consent select_account", "state": state}
    url = f"{AUTH_URL}?{urllib.parse.urlencode(params)}"
    print("Opening the Google sign-in page. If it doesn't open, paste this into the browser:\n" + url)
    webbrowser.open(url)
    thread = threading.Thread(target=server.handle_request)
    thread.start()
    thread.join(timeout=600)
    server.server_close()
    if result.get("error") or not result.get("code"):
        sys.exit(f"sign-in did not finish: {result.get('error') or 'timed out'}")
    return result["code"], redirect


def gh_secret(name: str, value: str) -> None:
    r = subprocess.run(["gh", "secret", "set", name, "-R", REPO], input=value, text=True,
                       capture_output=True)
    if r.returncode != 0:
        sys.exit(f"gh secret set {name} failed: {r.stderr.strip()}")
    print(f"stored as repository secret {name} in {REPO}")


def main() -> int:
    global CLIENT
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True, type=Path, help="client_secret.json from Google Cloud")
    ap.add_argument("--account", help="en, de, fr, es or ja (as in config.json youtube.accounts)")
    ap.add_argument("--set-client", action="store_true", help="store YT_CLIENT_ID / YT_CLIENT_SECRET with gh")
    ap.add_argument("--print", action="store_true", help="print the refresh token instead of storing it")
    args = ap.parse_args()

    raw = json.loads(args.client.read_text())
    CLIENT = raw.get("installed") or raw.get("web") or raw
    if args.set_client:
        gh_secret("YT_CLIENT_ID", CLIENT["client_id"])
        gh_secret("YT_CLIENT_SECRET", CLIENT["client_secret"])
    if not args.account:
        return 0

    acct = json.loads((ROOT / "config.json").read_text()).get("youtube", {}).get("accounts", {}).get(args.account)
    if not acct:
        sys.exit(f"no youtube.accounts.{args.account} in config.json")

    code, redirect = wait_for_code(secrets.token_urlsafe(16))
    r = requests.post(TOKEN_URL, timeout=30, data={
        "code": code, "client_id": CLIENT["client_id"], "client_secret": CLIENT["client_secret"],
        "redirect_uri": redirect, "grant_type": "authorization_code"})
    if not r.ok:
        sys.exit(f"token exchange failed: {r.status_code} {r.text[:300]}")
    tok = r.json()
    if "refresh_token" not in tok:
        sys.exit("Google returned no refresh token; remove the app's access at myaccount.google.com/permissions and rerun")

    r = requests.get("https://www.googleapis.com/youtube/v3/channels", timeout=30,
                     params={"part": "snippet", "mine": "true"},
                     headers={"Authorization": f"Bearer {tok['access_token']}"})
    r.raise_for_status()
    chans = r.json().get("items", [])
    if not chans:
        sys.exit("that sign-in has no YouTube channel; rerun and pick the channel, not just the account")
    chan = chans[0]
    print(f"signed in to channel: {chan['snippet']['title']} ({chan['id']})")
    if acct.get("channel_id") and chan["id"] != acct["channel_id"]:
        sys.exit(f"wrong channel: config.json expects {acct['channel_id']} for {args.account!r}. Rerun and pick that one.")

    if args.print:
        print(f"{acct['token_env']}={tok['refresh_token']}")
    else:
        gh_secret(acct["token_env"], tok["refresh_token"])
    return 0


CLIENT: dict = {}

if __name__ == "__main__":
    sys.exit(main())
