"""Upload published skits from queue.json to YouTube Shorts. Runs in GitHub Actions after publish_due.py.

    python publish_youtube.py                    # upload the next waiting skit, if any
    python publish_youtube.py --dry-run          # show what would go up next, upload nothing
    python publish_youtube.py --preview 3        # print the title/description of 3 skits per account
    python publish_youtube.py --test-upload de   # upload one German skit as PRIVATE (delete it by hand in Studio)

Which items go to YouTube (config.json "youtube"):

- "enabled" must be true, and the item's account must have "enabled": true under
  "youtube.accounts" with its refresh token in the environment (the account's "token_env").
- The item's kind must be in "kinds". Skits only (["motion"]): X-style cards and reposts
  go to Facebook only (Arthur, 2026-11-25: "Facebook only"). Every kind went up for a day
  before that (2026-11-24 13:35 UTC to 2026-11-25).
- It must already be live on Instagram or Facebook (status "published" or "fb_failed"), and
  published at or after "start_after" (or carry "yt_backfill": true, set by hand for older
  videos picked to backfill), so switching this on does not dump the whole back
  catalogue onto a new channel at once. Move "start_after" back to backfill on purpose.
- At most "daily_cap" uploads per channel in any 24 hours, and one upload per run. An account can
  set its own "daily_cap" and a "min_gap_hours" between its uploads.
- One upload per animation across all five channels ("skip_repeats", on unless set to false).
  A recolour (-vN, -blue, -black, ...) or another language's dub of a skit that is already
  on any of the channels is skipped: on 2026-11-24/25 first uploads got 500-1,350 views
  and every repeat 0-15, dubs included, and the German channel went to 0 on everything
  after four recolours in a row (Arthur, 2026-11-25: "yes, skip repeats"). An item with
  "yt_repeat_ok": true goes up anyway.
- One animation style per channel (Arthur, 2026-11-26). An account with a "look" in config.json
  ("faced", "hose", "25d", "boldpop") uploads only items rendered in that look: the item carries
  "yt_look" with the same name and "yt_video_url" pointing at that render (queue_motion.py sets
  both when out/<reel>--<look>/reel.mp4 exists). Anything else on that account is skipped, so
  switching a channel on can never put the Instagram stickman on it. Two looks are two
  animations: a repeat is only a repeat inside one look.

Item fields written here: yt_status ("uploading", "published", "failed"), yt_video_id,
yt_url, yt_published_at, yt_error. An item left "uploading" by a run that died is NOT retried
automatically; check the channel, then set yt_status by hand (or delete the key to retry).
A duplicate can be deleted in YouTube Studio (the token itself has no delete permission).

A full quota or the channel's daily upload limit is not the item's fault: the item stays
waiting, the run exits 0, and the next run tries again.

Exit code 1 on any other failure, so GitHub emails the repo owner.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from youtube_meta import youtube_metadata

ROOT = Path(__file__).resolve().parent
QUEUE = ROOT / "queue.json"
CONFIG = json.loads((ROOT / "config.json").read_text())
YT = CONFIG.get("youtube", {})
COMMIT = os.environ.get("QUEUE_COMMIT") == "1"
CLIENT_ID = os.environ.get("YT_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("YT_CLIENT_SECRET", "")

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
# Errors that mean "not now", not "this video is bad".
WAIT_REASONS = {"quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"}


class YouTubeError(RuntimeError):
    def __init__(self, message: str, reason: str = ""):
        super().__init__(message)
        self.reason = reason


def load() -> list[dict]:
    return json.loads(QUEUE.read_text())


def save(item: dict, message: str, unset: tuple[str, ...] = (), expect_yt: str | None = "any", **fields) -> None:
    """Set `fields` (and drop `unset`) on `item`, here and in queue.json, then commit and push.

    Re-reads queue.json and changes only this item, by id, never the list loaded at the start: the upload takes
    minutes, and items other sessions push meanwhile must survive (see publish_due.save, 2026-12-18). If the push
    is refused it moves to the remote tip and applies the change again.

    `expect_yt`: the yt_status the item must still have in the fresh file (None: no yt_status), else this raises
    and writes nothing. The "uploading" save passes None, so a skit another run took is never uploaded twice.
    """
    item.update(fields)
    for k in unset:
        item.pop(k, None)
    for attempt in range(5):
        items = load()
        fresh = next((i for i in items if i.get("id") == item["id"]), None)
        if fresh is None:
            raise RuntimeError(f"{item['id']} is no longer in queue.json; not writing {message!r}")
        if expect_yt != "any" and fresh.get("yt_status") != expect_yt:
            raise RuntimeError(f"{item['id']} has yt_status {fresh.get('yt_status')!r} in queue.json, "
                               f"not {expect_yt!r}; not writing {message!r}")
        fresh.update(fields)
        for k in unset:
            fresh.pop(k, None)
        QUEUE.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n")
        if not COMMIT:
            return
        subprocess.run(["git", "-C", str(ROOT), "add", "queue.json"], check=True)
        subprocess.run(["git", "-C", str(ROOT), "commit", "-q", "-m", message], check=True)
        if subprocess.run(["git", "-C", str(ROOT), "push", "-q"]).returncode == 0:
            return
        time.sleep(2 * (attempt + 1))
        subprocess.run(["git", "-C", str(ROOT), "fetch", "-q"], check=True)
        subprocess.run(["git", "-C", str(ROOT), "reset", "-q", "--keep", "@{u}"], check=True)
    raise RuntimeError("could not push queue.json")


def account_key(item: dict) -> str:
    return item.get("account") or "en"


def yt_account(key: str, need_token: bool = True) -> dict | None:
    """The account's YouTube settings if it may upload now, else None."""
    acct = YT.get("accounts", {}).get(key)
    if not acct or not acct.get("enabled"):
        return None
    if not acct.get("channel_id"):
        # Without it check_channel can't catch a token signed in to the wrong channel.
        print(f"youtube: account {key!r} is enabled but has no channel_id in config.json, skipping it")
        return None
    if need_token and not os.environ.get(acct.get("token_env", "")):
        return None
    return acct


# Recolour endings on card names: -v3 on skits, a colour on B2 and sync reels, "-color" on the
# coloured remakes of the first skits. Language endings mark dubs.
VARIANT_END = re.compile(r"-(v\d+|de|fr|es|ja|color|black|blue|green|purple|teal|coral|cyan|goldnavy|indigo"
                         r"|lime|magenta|mint|orange|pink|rednavy|rose|sky|violet|yellow)$")


def base_card(card: str) -> str:
    """The animation a card shows: "skit-approach-v5-de" and "skit-approach-es" are both "skit-approach"."""
    base = card.split("--")[0]   # "skit-eggs-v4--25d" (a look render queued as its own card) is still skit-eggs
    while True:
        shorter = VARIANT_END.sub("", base)
        if shorter == base:
            return base
        base = shorter


def animation(item: dict) -> str:
    """What YouTube would see as the same animation: the base skit, in one look."""
    look = item.get("yt_look")
    return base_card(item["card"]) + (f"@{look}" if look else "")


def wrong_look(item: dict) -> bool:
    """True when the item's account has its own look and this item is not rendered in it."""
    look = (YT.get("accounts", {}).get(account_key(item)) or {}).get("look")
    return bool(look) and (item.get("yt_look") != look or not item.get("yt_video_url"))


def on_youtube(items: list[dict]) -> dict[str, str]:
    """Animation (base skit in one look) -> id of the item that already took it (uploaded, or mid-upload)."""
    taken = {}
    for i in items:
        if i.get("yt_video_id") or i.get("yt_status") in ("uploading", "published"):
            taken.setdefault(animation(i), i["id"])
    return taken


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def candidates(items: list[dict], ignore_switches: bool = False, need_token: bool = True) -> list[dict]:
    """Skits that are live elsewhere and not yet on YouTube, oldest first."""
    start = parse_time(YT["start_after"]) if YT.get("start_after") else None
    kinds = set(YT.get("kinds", ["motion"]))
    taken = on_youtube(items) if YT.get("skip_repeats", True) and not ignore_switches else {}
    out = []
    for i in items:
        if i.get("yt_status") or i.get("kind") not in kinds:
            continue
        if wrong_look(i):
            continue
        if animation(i) in taken and not i.get("yt_repeat_ok"):
            continue
        if i.get("status") not in ("published", "fb_failed") or not i.get("published_at"):
            continue
        if not ignore_switches and (start and parse_time(i["published_at"]) < start
                                    and not i.get("yt_backfill")):
            continue
        if not ignore_switches and not yt_account(account_key(i), need_token):
            continue
        out.append(i)
    return sorted(out, key=lambda i: parse_time(i["published_at"]))


def upload_times(items: list[dict], key: str) -> list[datetime]:
    """When this account's channel got an upload: the ones on record, and the ones set aside under
    "yt_retired" when a skit was re-queued in a new look, as long as they went to the same channel
    (a retired upload on a channel the account has since left does not count)."""
    channel = (YT.get("accounts", {}).get(key) or {}).get("channel_id")
    times = []
    for i in items:
        if account_key(i) != key:
            continue
        if i.get("yt_published_at"):
            times.append(parse_time(i["yt_published_at"]))
        old = i.get("yt_retired") or []
        for r in old if isinstance(old, list) else [old]:
            if r.get("published_at") and r.get("channel_id") == channel:
                times.append(parse_time(r["published_at"]))
    return times


def uploads_last_day(items: list[dict], key: str, now: datetime) -> int:
    since = now - timedelta(hours=24)
    return sum(1 for t in upload_times(items, key) if t >= since)


def last_upload(items: list[dict], key: str) -> datetime | None:
    times = upload_times(items, key)
    return max(times) if times else None


def pick(items: list[dict], now: datetime, need_token: bool = True) -> dict | None:
    """The oldest waiting item whose channel still has room: under its daily cap and, where the
    account sets "min_gap_hours", that long after the channel's last upload. An account's own
    "daily_cap" overrides the shared one (Arthur, 2026-11-27: German to two a day, spaced, after
    bursts of 9 to 12 a day left most uploads with no views)."""
    for item in candidates(items, need_token=need_token):
        key = account_key(item)
        acct = YT.get("accounts", {}).get(key) or {}
        cap = int(acct.get("daily_cap", YT.get("daily_cap", 6)))
        gap = float(acct.get("min_gap_hours", YT.get("min_gap_hours", 0)) or 0)
        if uploads_last_day(items, key, now) >= cap:
            continue
        last = last_upload(items, key)
        if gap and last and now - last < timedelta(hours=gap):
            continue
        return item
    return None


def repeats_waiting(items: list[dict]) -> list[str]:
    """Items that would go up but for skip_repeats, for the log."""
    if not YT.get("skip_repeats", True):
        return []
    taken = on_youtube(items)
    start = parse_time(YT["start_after"]) if YT.get("start_after") else None
    kinds = set(YT.get("kinds", ["motion"]))
    return [f"{i['id']} (repeats {taken[animation(i)]})" for i in items
            if not i.get("yt_status") and i.get("kind") in kinds and not i.get("yt_repeat_ok")
            and i.get("status") in ("published", "fb_failed") and i.get("published_at")
            and (not start or parse_time(i["published_at"]) >= start or i.get("yt_backfill"))
            and not wrong_look(i) and animation(i) in taken]


def video_body(item: dict, acct: dict, privacy: str) -> dict:
    lang = acct.get("language", account_key(item))
    meta = youtube_metadata(item["caption"], lang)
    return {
        "snippet": {
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta["tags"],
            "categoryId": str(YT.get("category_id", "26")),  # 26 = Howto & Style
            "defaultLanguage": lang,
            "defaultAudioLanguage": lang,
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
            # Stick-figure motion graphics: not realistic footage, so no altered-content label.
            "containsSyntheticMedia": bool(YT.get("contains_synthetic_media", False)),
        },
    }


def access_token(acct: dict) -> str:
    r = requests.post(TOKEN_URL, timeout=30, data={
        "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        "refresh_token": os.environ[acct["token_env"]], "grant_type": "refresh_token"})
    if not r.ok:
        # invalid_grant: the token was revoked, or the consent screen is still in "Testing" (7-day tokens).
        raise YouTubeError(f"token refresh for {acct['token_env']}: {r.status_code} {r.text[:300]}")
    return r.json()["access_token"]


def error_reason(r: requests.Response) -> str:
    try:
        errs = r.json().get("error", {}).get("errors", [])
        return errs[0].get("reason", "") if errs else ""
    except ValueError:
        return ""


def check_channel(token: str, acct: dict) -> None:
    """Refuse to upload if the token belongs to a different channel than config.json says."""
    want = acct.get("channel_id")
    if not want:
        return
    r = requests.get(CHANNELS_URL, params={"part": "id", "mine": "true"},
                     headers={"Authorization": f"Bearer {token}"}, timeout=30)
    if not r.ok:
        raise YouTubeError(f"channels.list: {r.status_code} {r.text[:300]}", error_reason(r))
    got = [c["id"] for c in r.json().get("items", [])]
    if want not in got:
        raise YouTubeError(f"{acct['token_env']} belongs to channel {got}, config.json says {want}")


def download(url: str, dest: Path) -> int:
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with dest.open("wb") as fh:
            for chunk in r.iter_content(1 << 20):
                fh.write(chunk)
    return dest.stat().st_size


def upload(token: str, body: dict, path: Path) -> dict:
    size = path.stat().st_size
    r = requests.post(
        UPLOAD_URL, timeout=60,
        params={"uploadType": "resumable", "part": "snippet,status", "notifySubscribers": "false"},
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8",
                 "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
        data=json.dumps(body))
    if not r.ok:
        raise YouTubeError(f"upload start: {r.status_code} {r.text[:500]}", error_reason(r))
    session = r.headers["Location"]
    with path.open("rb") as fh:
        r = requests.put(session, data=fh, timeout=600,
                         headers={"Authorization": f"Bearer {token}", "Content-Type": "video/mp4",
                                  "Content-Length": str(size)})
    if not r.ok:
        raise YouTubeError(f"upload: {r.status_code} {r.text[:500]}", error_reason(r))
    return r.json()


def video_url(item: dict) -> str:
    # The Facebook copy is the one with sound; for skits it is the same file as the Instagram one.
    return item.get("yt_video_url") or item.get("fb_video_url") or item["ig_video_url"]


def run_upload(item: dict, dry_run: bool) -> int:
    key = account_key(item)
    acct = yt_account(key, need_token=not dry_run)
    body = video_body(item, acct, "public")
    print(f"{item['id']}  YouTube {acct.get('label', key)}  published on Instagram {item['published_at']}")
    print(f"  title: {body['snippet']['title']}")
    if dry_run:
        print("dry run: nothing uploaded")
        return 0

    try:
        token = access_token(acct)
        check_channel(token, acct)
    except (YouTubeError, requests.RequestException) as e:
        print(f"YouTube sign-in failed, nothing uploaded: {e}")
        return 1

    save(item, f"youtube uploading: {item['id']}", expect_yt=None, yt_status="uploading")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reel.mp4"
            size = download(video_url(item), path)
            print(f"  uploading {size / 1024 / 1024:.1f}MB...")
            video = upload(token, body, path)
    except YouTubeError as e:
        if e.reason in WAIT_REASONS:
            save(item, f"youtube waiting ({e.reason}): {item['id']}", unset=("yt_status",))
            print(f"YouTube says not now ({e.reason}); the skit stays waiting for a later run.")
            return 0
        save(item, f"youtube failed: {item['id']}", yt_status="failed", yt_error=str(e)[:500])
        print(item["yt_error"])
        return 1
    except requests.RequestException as e:
        # The upload may or may not have landed; leave "uploading" for a human, like Instagram's "publishing".
        save(item, f"youtube check: {item['id']}", yt_error=f"connection failed mid-upload, check the channel: {e}"[:500])
        print(item["yt_error"])
        return 1

    save(item, f"youtube published: {item['id']}", unset=("yt_error",), yt_status="published",
         yt_video_id=video["id"], yt_url=f"https://www.youtube.com/shorts/{video['id']}",
         yt_published_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    print(f"  youtube published: {item['yt_url']}")
    return 0


def test_upload(key: str, item_id: str | None) -> int:
    """Upload one skit as private. Proves the token, channel and file path.

    The token has no delete permission (upload + read-only scopes), so the private video stays on
    the channel: delete it by hand in YouTube Studio.
    """
    acct = YT.get("accounts", {}).get(key)
    if not acct:
        print(f"no youtube.accounts.{key} in config.json")
        return 1
    if not os.environ.get(acct.get("token_env", "")):
        print(f"set {acct.get('token_env')} for account {key!r} first")
        return 1
    items = load()
    pool = [i for i in candidates(items, ignore_switches=True) if account_key(i) == key]
    if item_id:
        pool = [i for i in items if i["id"] == item_id]
    if not pool:
        print(f"no published skit for account {key!r} to test with")
        return 1
    item = pool[-1]
    body = video_body(item, acct, "private")
    token = access_token(acct)
    check_channel(token, acct)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "reel.mp4"
        download(video_url(item), path)
        video = upload(token, body, path)
    print(f"test upload OK: private video {video['id']} on {acct.get('label', key)}: {body['snippet']['title']}")
    print(f"  it is private; delete it in YouTube Studio: https://studio.youtube.com/video/{video['id']}/edit")
    return 0


def preview(per_account: int) -> int:
    items = load()
    shown: dict[str, int] = {}
    for item in reversed(candidates(items, ignore_switches=True)):
        key = account_key(item)
        if shown.get(key, 0) >= per_account:
            continue
        shown[key] = shown.get(key, 0) + 1
        acct = YT.get("accounts", {}).get(key, {"language": key})
        body = video_body(item, acct, "public")["snippet"]
        print(f"===== {key}  {item['id']}")
        print(f"TITLE: {body['title']}\n")
        print(body["description"])
        print(f"\nTAGS: {', '.join(body['tags'])}\n")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--preview", type=int, metavar="N")
    ap.add_argument("--test-upload", metavar="ACCOUNT")
    ap.add_argument("--id", help="with --test-upload: the queue item to use")
    args = ap.parse_args()

    if args.preview:
        return preview(args.preview)
    if not (CLIENT_ID and CLIENT_SECRET) and not args.dry_run:
        print("youtube: YT_CLIENT_ID / YT_CLIENT_SECRET not set, skipping")
        return 0
    if args.test_upload:
        return test_upload(args.test_upload, args.id)
    if not YT.get("enabled"):
        print("youtube: switched off in config.json")
        return 0

    if COMMIT and not args.dry_run:
        subprocess.run(["git", "-C", str(ROOT), "pull", "-q", "--rebase"], check=True)
    items = load()
    stuck = [i["id"] for i in items if i.get("yt_status") == "uploading"]
    if stuck:
        print(f"warning: left 'uploading' by a run that died, check YouTube by hand: {', '.join(stuck)}")
    skipped = repeats_waiting(items)
    if skipped:
        print(f"youtube: {len(skipped)} skipped as repeats of an animation already up"
              + (f": {', '.join(skipped)}" if args.dry_run else ""))
    item = pick(items, datetime.now(timezone.utc), need_token=not args.dry_run)
    if not item:
        print("youtube: nothing waiting")
        return 0
    return run_upload(item, args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
