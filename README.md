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

**X-style cards are Facebook-only on every account.** Since 2026-11-22 everywhere but
French; French too since 2026-11-25 (Arthur: "remove them from all the channels
instagrams, they should only go to their facebooks"). Any item whose `kind` is not
`motion` skips Instagram and goes straight to the Page, unless its account is in
`config.json` `card_instagram_accounts` (now `[]`). Skits are unchanged.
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
| `clera` | @clera.health    | Clera.health    | none: items are queued by hand with their own `due_at` |

An item's `account` decides where it posts. English IDs come from the secrets;
every other account's IDs live in `config.json` `accounts`. All accounts use the
same `META_TOKEN` (system user wingman-poster in the app.wingman portfolio; the
German Page and Instagram are owned by the separate "wingman.app.de" portfolio
and shared to app.wingman as a partner, 2026-11-12; the French and Spanish Pages and
Instagram accounts are owned by app.wingman itself, added to the queue 2026-11-16; the
Japanese Page and Instagram account likewise, added 2026-11-18. The Japanese key is the
language, `ja`, although the handle ends in `.jp`).

**Clera** (`account: "clera"`, since 2026-12-08) is a different business portfolio, so it has its own
token: `config.json` `accounts.clera.token_env` names the env var (`CLERA_META_TOKEN`, a repo secret
holding the "Clera Poster" system user token from `Clera Automation/.env`). Any account may set
`token_env`; without it an account uses `META_TOKEN`. Clera also sets `share_to_feed: true` (its reels
stay on the grid, as its own `post.py` always did) and `ig_audio_id: null` (keep the voice-over). If the
secret is missing, a due Clera item is marked `failed` rather than blocking the queue. Clera has no
YouTube entry, so `publish_youtube.py` skips its items.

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
- `cancelled`: pulled by hand before it went out (`cancelled_note` says why). Never published, never retried.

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

## YouTube Shorts (built 2026-11-23, on since 2026-11-24, skits only)

After the Instagram/Facebook step, the workflow runs `publish_youtube.py`, which uploads at
most one video per run to that language's YouTube channel. Skits only (`kinds: ["motion"]`):
X-style cards and reposts go to Facebook only (Arthur, 2026-11-25). Every kind went up for about
a day before that, from 2026-11-24 13:35 UTC. It uploads a video only after it is live on
Instagram or Facebook, public, not made for kids, subscribers not notified.

The title is the caption's first line (cut to 100 characters). The description keeps the
caption minus the `Follow @...` line, "Link in bio" and the keyword block, adds a line telling
viewers to search "Wingman" on the App Store (Shorts descriptions can't hold clickable links),
and ends with three hashtags from the keywords. The full keyword list becomes the video's tags.
`python publish_youtube.py --preview 2` prints what each channel would get.

| account | channel | handle | channel id |
|---------|---------|--------|------------|
| `en` | Wingman | @app.wingman | UChBglvHZWQnvkAjL40TRflg |
| `de` | Wingman Deutsch | @wingman.deutsch | UClalMVlMsW6q5FfVBEHSXjA |
| `fr` | Wingman en français | @wingman.enfrancais | UCKYDKd8VczKMonxurWIOFvQ |
| `es` | Wingman Español | @wingman.espanol | UChjHHgvWU2HcHzqotTG1ReA |
| `ja` | Wingman 日本語 | @wingman.nihongo | UC81_BSm-euuTW6oe8SU-52w |

All channels are Brand Account channels owned by the Google account hello@getwingman.app.
The first French channel (Wingman Français, @wingman.francais, UCSD9_YgEzxuh7bN6rJ0WAlg) was retired on
2026-11-27 after 12 of its 14 uploads got no views; it still exists, nothing uploads to it.
Each channel's profile links hold the App Store link tagged `ct=yt_<account>` and its Instagram.

Settings, `config.json` `youtube`:
- `enabled`: master switch. `start_after`: only skits published on Instagram at or after this
  time go up (set it to the switch-on time so the back catalogue isn't dumped at once; move it
  back on purpose to backfill). `kinds`, `daily_cap` (per channel per 24 h), `category_id`
  (26 = Howto & Style).
- `accounts.<key>`: `enabled`, `channel_id` (the upload refuses a token for a different
  channel), `language`, `token_env` (the secret holding that channel's refresh token).
  Optional: `look` (the channel's own animation style), `daily_cap` (overrides the shared one) and
  `min_gap_hours` (wait that long after the channel's last upload). German and French: 2 a day, 6 h apart.

Backfill: an older item with `"yt_backfill": true` goes up even though it was published before
`start_after` (still skits only, still the daily cap, oldest first, so it goes ahead of new ones).
2026-11-25: the top 10 skits per account by Instagram views (as of that day) were flagged.

**One upload per animation, across all five channels (since 2026-11-25).** A recolour (`-v3`,
`-blue`, `-black`, `-color`) or a dub (`-de`, `-es`, ...) of a skit already on any channel is
skipped. On the first day, first uploads got 500 to 1,350 views and every repeat 0 to 15, dubs
included, and @wingman.deutsch got 0 on everything after four recolours in a row. The first copy
to go up (oldest Instagram post) takes the animation; the rest are skipped. `config.json`
`youtube.skip_repeats: false` turns this off; an item's own `"yt_repeat_ok": true` lets one through.
`--dry-run` lists what is being skipped.

Item fields: `yt_status` (`uploading`, `published`, `failed`), `yt_video_id`, `yt_url`,
`yt_published_at`, `yt_error`. `uploading` left behind by a dead run is never retried; check
the channel, then set `published` (with the id) or delete `yt_status` to retry. A full quota
or the channel's daily upload limit leaves the skit waiting for the next run.

### Switching it on

1. Google Cloud (signed in as hello@getwingman.app): create a project, enable "YouTube Data
   API v3", configure the OAuth consent screen as External with the scopes `youtube.upload`
   and `youtube.readonly` (nothing broader: the token can upload and read, never edit or
   delete), then **Publish app** so its status is "In production" (in "Testing", tokens die
   after 7 days). Create credentials: OAuth client ID, type "Desktop app"; download the JSON.
   **Done 2026-11-24**: project `wingman-youtube-515616`, app "Wingman Reel Uploader" (in
   production, unverified), client "Reel queue uploader", file saved here as
   `client_secret.json` (gitignored), so use `--client client_secret.json` below.
2. On the Mac, once: `../jordanPosts/.venv/bin/python yt_auth.py --client ~/Downloads/client_secret_XXX.json --set-client`
   (stores `YT_CLIENT_ID` / `YT_CLIENT_SECRET` as repository secrets with `gh`).
3. Per channel: `../jordanPosts/.venv/bin/python yt_auth.py --client ~/Downloads/client_secret_XXX.json --account de`.
   In the browser pick hello@getwingman.app, then the channel, then Advanced -> Go to (unsafe)
   on Google's unverified-app warning. The script checks the channel id and stores
   `YT_REFRESH_TOKEN_DE` with `gh`.
4. Prove it: Actions has no button for this, so run locally with the same values,
   `YT_CLIENT_ID=... YT_CLIENT_SECRET=... YT_REFRESH_TOKEN_DE=... python publish_youtube.py --test-upload de`
   (uploads one skit as private; delete it by hand in YouTube Studio, since the token can't
   delete). Or skip and watch the first real run.
5. Set `youtube.enabled: true` and `youtube.start_after` to now, push.

**One animation style per channel (2026-11-27).** `youtube.accounts.<key>.look` names the channel's look: `de` faced
(the old faced stickman with a card header), `fr` hose (rubber hose), `es` 25d, `ja` boldpop; English has none and
keeps the stickman. A channel with a look uploads only items that carry the same `yt_look` and a `yt_video_url`
(the reel rendered with `node render.js <reel> --look <look>`, uploaded by `queue_motion.py` when that render
exists). Everything else on that account is skipped, so enabling a channel cannot put the Instagram stickman on
it. A skit already up in one look does not block the same skit in another channel's look.

Quotas: the project allows 100 uploads a day across all channels; YouTube also has an
unpublished per-channel daily limit. Each upload adds roughly 20 seconds to an Actions run.
