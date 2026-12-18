"""Publish the next due reel from queue.json. Runs in GitHub Actions.

    python publish_due.py                  # publish the next due item, if any
    python publish_due.py --dry-run        # build the IG container for the next
                                           # queued item (due or not), never publish
    python publish_due.py --dry-run --id <id>

Each item goes one of two ways (set by queue_reels.py when it was queued):

- mode "trial": Instagram trial reel, auto-graduating (SS_PERFORMANCE).
- mode "page":  normal Instagram reel.

Either way, an item with fb_video_url is then posted to the Facebook Page as a
normal reel from that copy, which has the audio mixed in, because Facebook
cannot attach an Instagram sound and has no trial reels. Arthur's call
(2026-10-23): trial cards go to Facebook normally too.

Both Instagram paths attach the sound in config.json (ig_audio_id), unless
the item sets its own ig_audio_id (null: no sound, keep the video's audio).

**Instagram publishes cannot be undone through the API.** So the item is
marked "publishing" and that is committed *before* media_publish is called. If
the run dies after that, the item stays "publishing" and is never retried
automatically: a duplicate post is worse than a missed one. Check the account
and set the status by hand.

Accounts: an item's "account" picks where it goes. Missing or "en" is
@app.wingman, with its IDs from the IG_BUSINESS_ID / FB_PAGE_ID secrets. Any
other key (e.g. "de") is read from config.json "accounts", which holds that
account's Instagram and Facebook Page IDs; Wingman accounts share META_TOKEN (the
wingman-poster system user). An account may set its own "ig_audio_id", its own
"share_to_feed" (default false), and its own "token_env": the name of the env var holding
a token from another business portfolio. Clera (@clera.health, account "clera") posts with
CLERA_META_TOKEN, the "Clera Poster" system user, since 2026-12-08.

One item per run, across all accounts. The workflow runs every 30 minutes and
slots are hours apart, so a backlog drains one post per run rather than in a burst.

X-style cards are Facebook-only (Arthur, 2026-11-22: "make it only post to
facebook, remove it from instagram entirely except for french"); French too
since 2026-11-25 ("remove them from all the channels instagrams, they should
only go to their facebooks"). A card is any item whose kind is not "motion"; it
skips Instagram and goes straight to the Page unless its account is in
config.json "card_instagram_accounts" (now []).
An item can force either way with its own "instagram": true/false.

Exit code 1 on any failure, so GitHub emails the repo owner.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
QUEUE = ROOT / "queue.json"
CONFIG = json.loads((ROOT / "config.json").read_text())
GRAPH = f"https://graph.facebook.com/{CONFIG['graph_version']}"

TOKEN = os.environ.get("META_TOKEN", "")
IG_ID = os.environ.get("IG_BUSINESS_ID", "")
PAGE_ID = os.environ.get("FB_PAGE_ID", "")
COMMIT = os.environ.get("QUEUE_COMMIT") == "1"


class GraphError(RuntimeError):
    pass


def clean(text: str) -> str:
    for name in ("META_TOKEN", *(a.get("token_env") for a in CONFIG.get("accounts", {}).values())):
        tok = os.environ.get(name or "", "")
        if tok:
            text = text.replace(tok, "<token>")
    return text


def graph(method: str, path: str, token: str | None = None, **params):
    params["access_token"] = token or TOKEN
    r = requests.request(method, f"{GRAPH}/{path}", data=params if method == "POST" else None,
                         params=params if method == "GET" else None, timeout=60)
    if not r.ok:
        raise GraphError(f"{method} {path}: {r.status_code} {clean(r.text)[:500]}")
    return r.json()


def load() -> list[dict]:
    return json.loads(QUEUE.read_text())


def save(item: dict, message: str, expect: str | None = None, **fields) -> None:
    """Set `fields` on `item`, here and in queue.json, then commit and push.

    Never writes a list held in memory: other sessions push new items while a run is busy (a container takes
    minutes), and on 2026-12-18 writing the list loaded at the start deleted items pushed meanwhile. So each save
    re-reads queue.json and changes only this item, by id. If the push is refused, it moves to the remote tip and
    applies the change again on top, rather than rebasing a whole-file write.

    `expect`: the status the item must still have in the fresh file, else nothing is written and this raises.
    The "publishing" save passes "queued", so an item another run already took is never published twice.
    """
    item.update(fields)
    for attempt in range(5):
        items = load()
        fresh = next((i for i in items if i.get("id") == item["id"]), None)
        if fresh is None:
            raise RuntimeError(f"{item['id']} is no longer in queue.json; not writing {message!r}")
        if expect is not None and fresh.get("status") != expect:
            raise RuntimeError(f"{item['id']} is {fresh.get('status')!r} in queue.json, not {expect!r}; "
                               f"not writing {message!r}")
        fresh.update(fields)
        QUEUE.write_text(json.dumps(items, indent=2, ensure_ascii=False) + "\n")
        if not COMMIT:
            return
        subprocess.run(["git", "-C", str(ROOT), "add", "queue.json"], check=True)
        subprocess.run(["git", "-C", str(ROOT), "commit", "-q", "-m", message], check=True)
        if subprocess.run(["git", "-C", str(ROOT), "push", "-q"]).returncode == 0:
            return
        # Someone pushed meanwhile (queue_reels.py, another session). Drop our unpushed commit, take theirs, and
        # apply this item's change again on the next pass. --keep only touches files that differ, and refuses
        # rather than overwrite local edits.
        time.sleep(2 * (attempt + 1))
        subprocess.run(["git", "-C", str(ROOT), "fetch", "-q"], check=True)
        subprocess.run(["git", "-C", str(ROOT), "reset", "-q", "--keep", "@{u}"], check=True)
    raise RuntimeError("could not push queue.json")


def due(item: dict, now: datetime) -> bool:
    return datetime.fromisoformat(item["due_at"]) <= now


def account(item: dict) -> dict:
    """Where this item posts: {"key", "label", "ig_id", "page_id", "ig_audio_id", "token", "share_to_feed"}."""
    key = item.get("account") or "en"
    if key == "en":
        return {"key": "en", "label": "@app.wingman", "ig_id": IG_ID, "page_id": PAGE_ID,
                "ig_audio_id": CONFIG["ig_audio_id"], "token": TOKEN, "share_to_feed": False}
    acct = CONFIG.get("accounts", {}).get(key)
    if not acct:
        raise GraphError(f"unknown account {key!r}: add it to config.json \"accounts\"")
    token = TOKEN
    if acct.get("token_env"):
        token = os.environ.get(acct["token_env"], "")
        if not token:
            raise GraphError(f"account {key!r} needs env {acct['token_env']} (a GitHub secret), which is not set")
    return {"key": key, "label": acct.get("label", key), "ig_id": acct["ig_business_id"],
            "page_id": acct.get("fb_page_id", ""), "ig_audio_id": acct.get("ig_audio_id", CONFIG["ig_audio_id"]),
            "token": token, "share_to_feed": bool(acct.get("share_to_feed", False))}


def posts_to_instagram(item: dict) -> bool:
    """Skits (kind "motion") go to Instagram; X-style cards only on the accounts in card_instagram_accounts."""
    if "instagram" in item:
        return bool(item["instagram"])
    if item.get("kind") == "motion":
        return True
    return (item.get("account") or "en") in CONFIG.get("card_instagram_accounts", [])


def publish_facebook_only(pick: dict, acct: dict, dry_run: bool) -> int:
    """A card that skips Instagram. Facebook posts can be deleted, so no "publishing" guard is needed."""
    print(f"{pick['id']}  {acct['label']} Facebook Page only  due {pick['due_at']}")
    if not (pick.get("fb_video_url") and acct["page_id"]):
        err = "facebook-only item has no fb_video_url or the account has no fb_page_id"
        if not dry_run:
            save(pick, f"failed: {pick['id']}", status="failed", error=err)
        print(err)
        return 1
    if dry_run:
        page_token(acct["page_id"], acct["token"])
        print("dry run OK: the token can see the Page; nothing posted")
        return 0
    try:
        fb_video_id = post_facebook(pick, acct["page_id"], acct["token"])
    except (GraphError, requests.RequestException) as e:
        save(pick, f"failed: {pick['id']}", status="failed", error=f"facebook: {e}")
        print(pick["error"])
        return 1
    print(f"  facebook published: {fb_video_id}")
    save(pick, f"published (facebook only): {pick['id']}", fb_video_id=fb_video_id, status="published",
         published_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    return 0


def create_container(item: dict, acct: dict) -> str:
    params = {
        "media_type": "REELS",
        "video_url": item["ig_video_url"],
        "caption": item["caption"],
        # Reels tab only: keep reels off the profile grid (Arthur, 2026-11-23). Clera keeps its
        # grid (its own post.py always shared to feed), via config.json "share_to_feed".
        "share_to_feed": "true" if acct.get("share_to_feed") else "false",
    }
    # An item can opt out of the attached sound (ig_audio_id: null), e.g. a reel
    # with its own voice-over, which the sound would play over.
    audio = item.get("ig_audio_id", acct["ig_audio_id"])
    if audio:
        params["audio_configuration"] = json.dumps({"audio_id": audio})
    if item["mode"] == "trial":
        params["trial_params"] = json.dumps({"graduation_strategy": CONFIG["trial_graduation"]})
    cid = graph("POST", f"{acct['ig_id']}/media", token=acct["token"], **params)["id"]
    print(f"  instagram container {cid}, waiting for processing...")
    for _ in range(100):
        s = graph("GET", cid, token=acct["token"], fields="status_code,status")
        if s.get("status_code") == "FINISHED":
            return cid
        if s.get("status_code") in ("ERROR", "EXPIRED"):
            raise GraphError(f"container {cid}: {s.get('status')}")
        time.sleep(5)
    raise GraphError(f"container {cid} not ready after ~8 minutes")


def page_token(page_id: str, token: str | None = None) -> str:
    for p in graph("GET", "me/accounts", token=token).get("data", []):
        if p.get("id") == page_id:
            return p["access_token"]
    raise GraphError(f"token cannot see Facebook Page {page_id}")


def post_facebook(item: dict, page_id: str, token: str | None = None) -> str:
    tok = page_token(page_id, token)
    start = graph("POST", f"{page_id}/video_reels", token=tok, upload_phase="start")
    r = requests.post(start["upload_url"], timeout=300, headers={
        "Authorization": f"OAuth {tok}", "file_url": item["fb_video_url"]})
    if not r.ok:
        raise GraphError(f"facebook upload: {r.status_code} {r.text[:500]}")
    graph("POST", f"{page_id}/video_reels", token=tok, upload_phase="finish",
          video_id=start["video_id"], video_state="PUBLISHED", description=item["caption"])
    return start["video_id"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--id")
    args = ap.parse_args()

    if not TOKEN:
        print("missing env: META_TOKEN")
        return 1

    if COMMIT and not args.dry_run:
        # Read the queue as it is now, not as it was when this run was triggered. Two triggers seconds apart (the
        # cron-job.org call and a manual one) wait on each other, but the second still checks out the commit from its
        # trigger time, so without this it saw an already-posted item as "queued" and posted it again (2026-11-17,
        # skit-fridge went up twice).
        subprocess.run(["git", "-C", str(ROOT), "pull", "-q", "--rebase"], check=True)
    items = load()
    stuck = [i["id"] for i in items if i["status"] == "publishing"]
    if stuck:
        print(f"warning: left in 'publishing' by a run that died, check Instagram by hand: {', '.join(stuck)}")

    now = datetime.now(timezone.utc)
    # Compare real times, not strings: accounts queue in different UTC offsets.
    queued = sorted((i for i in items if i["status"] == "queued"),
                    key=lambda i: datetime.fromisoformat(i["due_at"]))
    if args.id:
        queued = [i for i in queued if i["id"] == args.id]
    pick = queued[0] if args.dry_run and queued else next((i for i in queued if due(i, now)), None)
    if not pick:
        print("nothing due")
        return 0

    try:
        acct = account(pick)
    except GraphError as e:
        # Mark it failed so one bad item does not block the rest of the queue.
        if not args.dry_run:
            save(pick, f"failed: {pick['id']}", status="failed", error=str(e))
        print(e)
        return 1
    if not posts_to_instagram(pick):
        return publish_facebook_only(pick, acct, args.dry_run)

    missing = [k for k, v in (("IG_BUSINESS_ID", acct["ig_id"]), ("FB_PAGE_ID", acct["page_id"])) if not v]
    if missing and acct["key"] == "en":
        print(f"missing env: {', '.join(missing)}")
        return 1
    if not acct["ig_id"]:
        print(f"account {acct['key']} has no ig_business_id in config.json")
        return 1

    print(f"{pick['id']}  {acct['label']}  mode={pick['mode']}  due {pick['due_at']}")
    try:
        cid = create_container(pick, acct)
    except (GraphError, requests.RequestException) as e:
        if args.dry_run:
            print(f"dry run failed: {e}")
            return 1
        save(pick, f"failed: {pick['id']}", status="failed", error=f"instagram container: {e}")
        print(pick["error"])
        return 1

    if args.dry_run:
        print(f"dry run OK: container {cid} is ready and was NOT published (expires in 24h)")
        return 0

    # Committed and pushed before media_publish, which cannot be undone. Raises (so nothing is published) if the
    # push fails or the item is no longer "queued" on the remote.
    save(pick, f"publishing: {pick['id']}", expect="queued", status="publishing")
    try:
        media_id = graph("POST", f"{acct['ig_id']}/media_publish", token=acct["token"], creation_id=cid)["id"]
    except (GraphError, requests.RequestException) as e:
        # A failed call can still have published; leave it for a human.
        save(pick, f"check: {pick['id']}", error=f"instagram publish call failed, check the account: {e}")
        print(pick["error"])
        return 1
    done = {}
    try:
        done["ig_permalink"] = graph("GET", media_id, token=acct["token"], fields="permalink").get("permalink")
    except GraphError:
        pass
    done.update(ig_media_id=media_id, published_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    print(f"  instagram published: {media_id} {done.get('ig_permalink', '')}")

    if pick.get("fb_video_url") and acct["page_id"]:
        try:
            done["fb_video_id"] = post_facebook(pick, acct["page_id"], acct["token"])
            print(f"  facebook published: {done['fb_video_id']}")
        except (GraphError, requests.RequestException) as e:
            save(pick, f"fb failed: {pick['id']}", **done, status="fb_failed", error=f"facebook: {e}")
            print(pick["error"])
            return 1

    save(pick, f"published: {pick['id']}", **done, status="published")
    return 0


if __name__ == "__main__":
    sys.exit(main())
