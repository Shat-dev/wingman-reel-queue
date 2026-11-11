# reel-queue

Posts approved Wingman X-style reels on a schedule. GitHub Actions runs
`publish_due.py` every 30 minutes; it posts at most one item whose `due_at` has
passed, then commits the result back to `queue.json`.

Items are added from the Mac by `Wingman X-style reels/daily/queue_reels.py` after
Arthur approves a batch. Nothing in this repo drafts or decides content.

| mode  | Instagram                               | Facebook Page        |
|-------|-----------------------------------------|----------------------|
| trial | trial reel, auto-graduates (SS_PERFORMANCE) | normal reel, audio mixed in |
| page  | normal reel                             | normal reel, audio mixed in |

Both Instagram paths attach the sound in `config.json` (`ig_audio_id`). An item
with its own `"ig_audio_id": null` posts with no attached sound and keeps the
video's audio (the motion reels, which carry a voice-over); its `fb_video_url`
is then the same file, with nothing mixed in.

## Accounts

| account | Instagram        | Facebook Page   | slots (`config.json`)                  |
|---------|------------------|-----------------|----------------------------------------|
| `en` (or no `account` field) | @app.wingman | Wingman | `slots`, New York time |
| `de`    | @wingman.app.de  | Wingman Deutsch | `accounts.de.slots`, Berlin time       |

An item's `account` decides where it posts. English IDs come from the secrets;
every other account's IDs live in `config.json` `accounts`. All accounts use the
same `META_TOKEN` (system user wingman-poster in the app.wingman portfolio; the
German Page and Instagram are owned by the separate "wingman.app.de" portfolio
and shared to app.wingman as a partner, 2026-11-12).

Queue German cards with `queue_reels.py daily/DAY [slug ...] --account de`.
**@wingman.app.de cannot post trial reels yet** (Instagram's follower minimum,
error 2207081), so German items must be `mode: "page"`, which is what
`queue_reels.py` writes. `queue_motion.py` is English-only (trial mode, English
voice-over).

## Statuses

- `queued`: waiting for its slot.
- `publishing`: the Instagram publish call was made and the run did not finish.
  **Never retried automatically.** Check @app.wingman; if it posted, set
  `published`, otherwise set `queued`.
- `published`: done. `ig_permalink` and `fb_video_id` are filled in.
- `failed`: the Instagram container was refused, so nothing went out. `error` says why.
- `fb_failed`: live on Instagram, the Facebook post failed. `error` says why.

A failed run exits 1 and GitHub emails the repo owner.

## Changing things

- Times: `config.json` `slots` (New York time), `accounts.<key>.slots` per other account. Applies to cards queued after the change.
- Pull a card before it posts: delete its entry from `queue.json` and push.
- Run now: Actions tab, "Publish due reel", Run workflow.
- Secrets: `META_TOKEN`, `IG_BUSINESS_ID`, `FB_PAGE_ID` (Settings, Secrets, Actions).

Instagram posts cannot be deleted through the API. Facebook ones can.
