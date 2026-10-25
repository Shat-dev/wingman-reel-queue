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

- Times: `config.json` `slots` (New York time). Applies to cards queued after the change.
- Pull a card before it posts: delete its entry from `queue.json` and push.
- Run now: Actions tab, "Publish due reel", Run workflow.
- Secrets: `META_TOKEN`, `IG_BUSINESS_ID`, `FB_PAGE_ID` (Settings, Secrets, Actions).

Instagram posts cannot be deleted through the API. Facebook ones can.
