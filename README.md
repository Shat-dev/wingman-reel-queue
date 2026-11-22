# reel-queue

Posts approved Wingman X-style reels on a schedule. A cron-job.org job starts the
"Publish due reel" workflow at :02 and :32 every hour; it runs `publish_due.py`,
which posts at most one item whose `due_at` has passed, then commits the result
back to `queue.json`. So an item goes out within ~5 minutes of its slot.

Items are added from the Mac by `Wingman X-style reels/daily/queue_reels.py` after
Arthur approves a batch. Nothing in this repo drafts or decides content.

| mode  | Instagram                               | Facebook Page        |
|-------|-----------------------------------------|----------------------|
| trial | trial reel, auto-graduates (SS_PERFORMANCE) | normal reel, audio mixed in |
| page  | normal reel                             | normal reel, audio mixed in |

**X-style cards are Facebook-only since 2026-11-22**, except French (Arthur: "make it
only post to facebook, remove it from instagram entirely except for french"). Any item
whose `kind` is not `motion` skips Instagram and goes straight to the Page, unless its
account is in `config.json` `card_instagram_accounts` (`["fr"]`). Skits are unchanged.
An item can override with its own `"instagram": true` or `false`. A Facebook-only item
goes `queued` to `published` (or `failed`) with no `publishing` step, since Facebook
posts can be deleted.

Both Instagram paths attach the sound in `config.json` (`ig_audio_id`). An item
with its own `"ig_audio_id": null` posts with no attached sound and keeps the
video's audio (the motion reels, which carry a voice-over); its `fb_video_url`
is then the same file, with nothing mixed in.

## Accounts

| account | Instagram        | Facebook Page   | slots (`config.json`)                  |
|---------|------------------|-----------------|----------------------------------------|
| `en` (or no `account` field) | @app.wingman | Wingman | `slots`, New York time |
| `de`    | @wingman.app.de  | Wingman Deutsch | `accounts.de.slots`, Berlin time       |
| `fr`    | @wingman.app.fr  | Wingman Français | `accounts.fr.slots`, Paris time       |
| `es`    | @wingman.app.es  | Wingman Español | `accounts.es.slots`, Mexico City time  |
| `ja`    | @wingman.app.jp  | Wingman 日本語 | `accounts.ja.slots`, Tokyo time        |

An item's `account` decides where it posts. English IDs come from the secrets;
every other account's IDs live in `config.json` `accounts`. All accounts use the
same `META_TOKEN` (system user wingman-poster in the app.wingman portfolio; the
German Page and Instagram are owned by the separate "wingman.app.de" portfolio
and shared to app.wingman as a partner, 2026-11-12; the French and Spanish Pages and
Instagram accounts are owned by app.wingman itself, added to the queue 2026-11-16; the
Japanese Page and Instagram account likewise, added 2026-11-18. The Japanese key is the
language, `ja`, although the handle ends in `.jp`).

Queue German cards with `queue_reels.py daily/DAY [slug ...] --account de`, and German
skits with `queue_motion.py <reel>-de ... --reel --account de`. French and Spanish work
the same way with `--account fr` / `--account es` / `--account ja` and reel folders ending
in `-fr` / `-es` / `-ja`.
**@wingman.app.de, @wingman.app.fr, @wingman.app.es and @wingman.app.jp cannot post trial reels yet**
(Instagram's follower minimum, error 2207081), so their items must be `mode: "page"`,
which is what both scripts write for them.

Motion reels (skits) have their own slots, 5 a day per account since 2026-11-16:
`motion_slots` (New York) and `accounts.<key>.motion_slots` (Berlin, Paris, Mexico
City). They are staggered so no two accounts fall due in the same run. Mexico has no
summer time, so from March to October three Spanish slots land on an English one and
that reel goes out one run (30 minutes) later.

French, Spanish and Japanese post 5 a day since 2026-11-21 (Arthur: "we want at least
5-10 a day on each account"; 2 a day before that). Cards and skits share one list per
account, alternating as queued:

- `accounts.fr` Paris 08:30, 12:00, 18:30, 20:00, 22:00 (07:30, 11:00, 17:30, 19:00, 21:00 UTC)
- `accounts.es` Mexico City 07:30, 13:30, 17:00, 20:30, 22:00 (13:30, 19:30, 23:00, 02:30, 04:00 UTC; 13:30 is 20:30 in Madrid)
- `accounts.ja` Tokyo 07:30, 12:00, 18:00, 21:00, 22:00 (22:30, 03:00, 09:00, 12:00, 13:00 UTC)

All picked so no two accounts fall due in the same run in winter time. At 5 a day each
account burns through its queue in 4 to 5 days, so the daily batches have to keep up.

## Statuses

- `queued`: waiting for its slot.
- `publishing`: the Instagram publish call was made and the run did not finish.
  **Never retried automatically.** Check @app.wingman; if it posted, set
  `published`, otherwise set `queued`.
- `published`: done. `ig_permalink` and `fb_video_id` are filled in.
- `failed`: the Instagram container was refused, so nothing went out. `error` says why.
- `fb_failed`: live on Instagram, the Facebook post failed. `error` says why.

A failed run exits 1 and GitHub emails the repo owner.

## The trigger

GitHub's own `schedule` is best-effort and, for this repo, fired only 3–7 times a
day instead of 48 (median gap 5 h, Oct–Nov 2026), so posts went out hours late.
The workflow is therefore started from outside:

- **cron-job.org** (Arthur's free account), job "wingman reel-queue publish":
  `POST https://api.github.com/repos/Shat-dev/wingman-reel-queue/actions/workflows/publish.yml/dispatches`,
  body `{"ref":"main"}`, headers `Accept: application/vnd.github+json`,
  `Authorization: Bearer <token>`, `X-GitHub-Api-Version: 2022-11-28`.
  Runs at minutes 2 and 32 of every hour. GitHub answers `204` on success.
  cron-job.org emails Arthur if it fails.
- **Token**: fine-grained personal access token "reel-queue cron-job.org", only this
  repository, permission Actions: read and write (nothing else). It expires; when it
  does, make a new one with the same settings and paste it into the job's Authorization
  header. The current one (2026-11-13) has no expiry.
- **A 404 from GitHub means the call carried no usable token**, not a wrong URL: GitHub
  hides a private repo from a request it can't authorise. On 2026-11-12 the job was found
  saved as a plain GET with no headers or body, so every call 404'd, cron-job.org disabled
  the job by itself after 26 failures, and reels went out 6 to 10 hours late on GitHub's
  backstop alone. Fixed 2026-11-13: POST, body `{"ref":"main"}`, headers Accept,
  X-GitHub-Api-Version, Content-Type and Authorization. If cron-job.org emails about
  failures, check the job's Advanced tab before touching the token.
- **Backstop**: the workflow's own `schedule` (`17 * * * *`) still runs whenever
  GitHub gets to it.

Each run bills at least one Actions minute: ~1,500 of the 2,000 free minutes a
month for this private repo. Do not tighten the cron-job.org interval below 30
minutes without checking Actions usage first.

Pause publishing: disable the cron-job.org job **and** the workflow (Actions tab,
"Publish due reel", "...", Disable workflow). The concurrency group means two
triggers never publish at the same time; they run one after the other.

## Changing things

- Times: `config.json` `slots` (New York time), `accounts.<key>.slots` per other account. Applies to cards queued after the change.
- Pull a card before it posts: delete its entry from `queue.json` and push.
- Run now: Actions tab, "Publish due reel", Run workflow.
- Secrets: `META_TOKEN`, `IG_BUSINESS_ID`, `FB_PAGE_ID` (Settings, Secrets, Actions).

Instagram posts cannot be deleted through the API. Facebook ones can.
