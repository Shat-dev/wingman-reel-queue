"""Checks for the YouTube side. No network.

    ../jordanPosts/.venv/bin/python -m unittest test_youtube
"""
from __future__ import annotations

import json
import tempfile
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import publish_youtube as py
from youtube_meta import APP_LINE, TITLE_MAX, hashtag, youtube_metadata

QUEUE = json.loads((Path(__file__).parent / "queue.json").read_text())
SKITS = [i for i in QUEUE if i.get("kind") == "motion"]


class Metadata(unittest.TestCase):
    def test_every_real_skit_caption(self):
        self.assertGreater(len(SKITS), 50)
        for item in SKITS:
            lang = item.get("account") or "en"
            with self.subTest(item=item["id"]):
                meta = youtube_metadata(item["caption"], lang)
                title, desc = meta["title"], meta["description"]
                self.assertTrue(title)
                self.assertLessEqual(len(title), TITLE_MAX)
                self.assertTrue(desc.startswith(title.rstrip("…")))
                for bad in ("@app.wingman", "@wingman.app", "Link in bio", "Link in der Bio", "Lien en bio",
                            "Link en la bio", "リンクはプロフィールから", "Keywords", "Mots-clés",
                            "Palabras clave", "キーワード", "[", "<", ">"):
                    self.assertNotIn(bad, desc + title)
                self.assertIn(APP_LINE[lang], desc)
                self.assertLessEqual(len(desc.encode()), 5000)
                self.assertLessEqual(sum(len(t) + (2 if " " in t else 0) for t in meta["tags"])
                                     + len(meta["tags"]), 500)
                self.assertTrue(desc.rstrip().split("\n")[-1].startswith("#"))

    def test_english_shape(self):
        cap = ("She isn't deciding whether you're impressive.\n\nFollow @app.wingman to learn how.\n\n"
               "Wingman is the app.\n\nPractice this in the Wingman app. Link in Bio.\n\nLink in bio.\n\n"
               "Keywords:\n[dating confidence, how to talk to women, better conversations]")
        meta = youtube_metadata(cap, "en")
        self.assertEqual(meta["title"], "She isn't deciding whether you're impressive.")
        self.assertEqual(meta["description"].split("\n\n"), [
            "She isn't deciding whether you're impressive.", "Wingman is the app.",
            "Practice this in the Wingman app.", APP_LINE["en"],
            "#DatingConfidence #HowToTalkToWomen #BetterConversations"])
        self.assertEqual(meta["tags"], ["dating confidence", "how to talk to women", "better conversations"])

    def test_long_title_cut_on_a_word(self):
        hook = "word " * 40
        title = youtube_metadata(hook + "\n\nKeywords:\n[a]", "en")["title"]
        self.assertLessEqual(len(title), TITLE_MAX)
        self.assertTrue(title.endswith("word…"))

    def test_hashtags(self):
        self.assertEqual(hashtag("Frauen ansprechen"), "#FrauenAnsprechen")
        self.assertEqual(hashtag("cómo hablarle a una mujer"), "#CómoHablarleAUnaMujer")
        self.assertEqual(hashtag("恋愛"), "#恋愛")
        self.assertEqual(hashtag("Mots-clés"), "#MotsClés")


def published(item_id, account, minutes_ago, **extra):
    t = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat(timespec="seconds")
    return {"id": item_id, "card": item_id, "account": account, "kind": "motion", "status": "published",
            "published_at": t, "caption": "Hook\n\nKeywords:\n[a]", "fb_video_url": "x", **extra}


class Picking(unittest.TestCase):
    YT = {"enabled": True, "start_after": "2026-01-01T00:00:00+00:00", "kinds": ["motion"], "daily_cap": 2,
          "accounts": {"en": {"enabled": True, "token_env": "T_EN", "channel_id": "UC_EN"},
                       "de": {"enabled": True, "token_env": "T_DE", "channel_id": "UC_DE"},
                       "fr": {"enabled": False, "token_env": "T_FR", "channel_id": "UC_FR"},
                       "es": {"enabled": True, "token_env": "T_EN", "channel_id": None}}}

    def setUp(self):
        patcher = mock.patch.object(py, "YT", self.YT)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {"T_EN": "x", "T_DE": "x", "T_FR": "x"})
        env.start()
        self.addCleanup(env.stop)

    def test_oldest_first_and_filters(self):
        items = [
            published("new", "en", 10),
            published("old", "en", 100),
            published("card", "en", 200, kind="new"),
            published("queued", "en", 300, status="queued"),
            published("done", "en", 400, yt_status="published"),
            published("french", "fr", 500),
            published("spanish-no-channel-id", "es", 600),
            published("before-start", "en", 0, published_at="2025-12-01T00:00:00+00:00"),
        ]
        self.assertEqual([i["id"] for i in py.candidates(items)], ["old", "new"])

    def test_backfill_flag_skips_start_after_only(self):
        items = [
            published("new", "en", 10),
            published("picked", "en", 0, published_at="2025-12-01T00:00:00+00:00", yt_backfill=True),
            published("not-picked", "en", 0, published_at="2025-12-01T00:00:00+00:00"),
            published("picked-card", "en", 0, published_at="2025-12-01T00:00:00+00:00",
                      kind="new", yt_backfill=True),
            published("picked-done", "en", 0, published_at="2025-12-01T00:00:00+00:00",
                      yt_backfill=True, yt_status="published"),
        ]
        self.assertEqual([i["id"] for i in py.candidates(items)], ["picked", "new"])

    def test_missing_token_skips_account_unless_dry_run(self):
        items = [published("a", "de", 10)]
        with mock.patch.dict(os.environ, {"T_DE": ""}):
            self.assertEqual(py.candidates(items), [])
            self.assertEqual([i["id"] for i in py.candidates(items, need_token=False)], ["a"])

    def test_repeats_of_an_animation_already_up_are_skipped(self):
        items = [
            published("first", "de", 300, card="skit-approach-de", yt_status="published", yt_video_id="V1"),
            published("recolour", "de", 200, card="skit-approach-v5-de"),
            published("dub", "es", 150, card="skit-approach-es"),
            published("colour-dub", "en", 140, card="sync-gym-black", yt_backfill=True),
            published("forced", "en", 120, card="skit-approach-v9", yt_repeat_ok=True),
            published("other", "en", 100, card="skit-bar-v2"),
            published("other-dub", "de", 50, card="skit-bar-de"),
            published("gym", "en", 400, card="sync-gym", yt_status="uploading"),
        ]
        # Two waiting copies of a new animation both stay candidates; the first one up takes it.
        self.assertEqual([i["id"] for i in py.candidates(items)], ["forced", "other", "other-dub"])
        items[5].update(yt_status="published", yt_video_id="V2")
        self.assertEqual([i["id"] for i in py.candidates(items)], ["forced"])
        self.assertEqual(len(py.repeats_waiting(items)), 4)
        with mock.patch.dict(self.YT, {"skip_repeats": False}):
            self.assertEqual(len(py.candidates(items)), 4)

    def test_a_channel_with_a_look_uploads_only_that_look(self):
        accounts = {**self.YT["accounts"], "de": {**self.YT["accounts"]["de"], "look": "faced"}}
        items = [
            published("en-first", "en", 300, card="skit-shirts", yt_status="published", yt_video_id="V1"),
            published("de-stickman", "de", 200, card="skit-shirts-de"),                                    # no look render: never
            published("de-other-look", "de", 190, card="skit-eggs-de", yt_look="hose", yt_video_url="u"),  # another channel's look
            published("de-no-file", "de", 180, card="skit-bar-de", yt_look="faced"),                       # look named, no render
            published("de-faced", "de", 170, card="skit-shirts-de", yt_look="faced", yt_video_url="u"),    # same skit as English, own look
            published("de-faced-again", "de", 160, card="skit-shirts-v2-de", yt_look="faced", yt_video_url="u"),
        ]
        with mock.patch.dict(self.YT, {"accounts": accounts}):
            # the English upload does not block the German look; both German copies wait until one is up
            self.assertEqual([i["id"] for i in py.candidates(items)], ["de-faced", "de-faced-again"])
            items[4].update(yt_status="published", yt_video_id="V2")
            self.assertEqual([i["id"] for i in py.candidates(items)], [])
            self.assertEqual(len(py.repeats_waiting(items)), 1)

    def test_base_card(self):
        for card, base in [("skit-approach-v5-de", "skit-approach"), ("skit-dog2-v6-de-de", "skit-dog2"),
                           ("b2-flirt-2-purple", "b2-flirt-2"), ("sync-gym-black-ja", "sync-gym"),
                           ("skit-with-friends-color-v4-es", "skit-with-friends"),
                           ("sx-flirt-2-isometric", "sx-flirt-2-isometric"), ("b2-make-a-move-2", "b2-make-a-move-2"),
                           ("skit-eggs-v4--25d", "skit-eggs")]:
            self.assertEqual(py.base_card(card), base)

    def test_daily_cap_per_channel(self):
        now = datetime.now(timezone.utc)
        recent = now.isoformat(timespec="seconds")
        items = [
            published("en1", "en", 900, yt_status="published", yt_published_at=recent),
            published("en2", "en", 800, yt_status="published", yt_published_at=recent),
            published("en3", "en", 50),
            published("de1", "de", 10),
        ]
        self.assertEqual(py.pick(items, now)["id"], "de1")
        old = (now - timedelta(hours=25)).isoformat(timespec="seconds")
        items[0]["yt_published_at"] = old
        self.assertEqual(py.pick(items, now)["id"], "en3")


    def test_an_account_can_set_its_own_cap_and_gap(self):
        yt = {**self.YT, "daily_cap": 12, "accounts": {**self.YT["accounts"],
              "de": {**self.YT["accounts"]["de"], "daily_cap": 2, "min_gap_hours": 6}}}
        now = datetime.now(timezone.utc)
        ago = lambda h: (now - timedelta(hours=h)).isoformat(timespec="seconds")
        with mock.patch.object(py, "YT", yt):
            items = [published("de1", "de", 900, yt_status="published", yt_published_at=ago(3)),
                     published("de2", "de", 50), published("en1", "en", 10)]
            self.assertEqual(py.pick(items, now)["id"], "en1")      # German uploaded 3 h ago: too soon
            items[0]["yt_published_at"] = ago(7)
            self.assertEqual(py.pick(items, now)["id"], "de2")      # 7 h ago: its turn
            items.insert(1, published("de0", "de", 800, yt_status="published", yt_published_at=ago(20)))
            self.assertEqual(py.pick(items, now)["id"], "en1")      # two in the last day: capped


    def test_a_retired_upload_counts_only_on_the_same_channel(self):
        yt = {**self.YT, "daily_cap": 1}
        now = datetime.now(timezone.utc)
        recent = (now - timedelta(hours=2)).isoformat(timespec="seconds")
        with mock.patch.object(py, "YT", yt):
            same = published("en1", "en", 900, yt_retired={"published_at": recent, "channel_id": "UC_EN", "video_id": "old"})
            items = [same, published("de1", "de", 10)]
            self.assertEqual(py.pick(items, now)["id"], "de1")      # en1's old upload went to this channel 2 h ago: capped
            same["yt_retired"] = [{"published_at": recent, "channel_id": "UC_GONE", "video_id": "old"}]
            self.assertEqual(py.pick(items, now)["id"], "en1")      # it went to a channel the account has left: free


class Upload(unittest.TestCase):
    """run_upload's bookkeeping, with the network faked."""

    def setUp(self):
        for target, value in (("YT", Picking.YT), ("COMMIT", False)):
            p = mock.patch.object(py, target, value)
            p.start()
            self.addCleanup(p.stop)
        env = mock.patch.dict(os.environ, {"T_EN": "x"})
        env.start()
        self.addCleanup(env.stop)
        # The real save(), against a temp queue.json, so the by-id merge is exercised too.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.queue = Path(tmp.name) / "queue.json"
        p = mock.patch.object(py, "QUEUE", self.queue)
        p.start()
        self.addCleanup(p.stop)
        self.saved = []
        real_save = py.save

        def recording_save(item, msg, *a, **kw):
            real_save(item, msg, *a, **kw)
            self.saved.append(msg)
        p = mock.patch.object(py, "save", recording_save)
        p.start()
        self.addCleanup(p.stop)
        for name in ("access_token", "check_channel"):
            p = mock.patch.object(py, name, return_value="tok")
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(py, "download", return_value=1024)
        p.start()
        self.addCleanup(p.stop)

    def run_one(self, item):
        self.queue.write_text(json.dumps([item]))
        return py.run_upload(item, False)

    def on_disk(self, item_id):
        return next(i for i in json.loads(self.queue.read_text()) if i["id"] == item_id)

    def test_success(self):
        item = published("a", "en", 10)
        with mock.patch.object(py, "upload", return_value={"id": "VID"}):
            self.assertEqual(self.run_one(item), 0)
        self.assertEqual(item["yt_status"], "published")
        self.assertEqual(item["yt_url"], "https://www.youtube.com/shorts/VID")
        self.assertEqual(self.saved, ["youtube uploading: a", "youtube published: a"])

    def test_quota_leaves_item_waiting(self):
        item = published("a", "en", 10)
        err = py.YouTubeError("full", "uploadLimitExceeded")
        with mock.patch.object(py, "upload", side_effect=err):
            self.assertEqual(self.run_one(item), 0)
        self.assertNotIn("yt_status", item)

    def test_rejected_video_fails(self):
        item = published("a", "en", 10)
        with mock.patch.object(py, "upload", side_effect=py.YouTubeError("bad", "invalidTitle")):
            self.assertEqual(self.run_one(item), 1)
        self.assertEqual(item["yt_status"], "failed")

    def test_connection_drop_stays_uploading(self):
        item = published("a", "en", 10)
        with mock.patch.object(py, "upload", side_effect=py.requests.ConnectionError("reset")):
            self.assertEqual(self.run_one(item), 1)
        self.assertEqual(item["yt_status"], "uploading")

    def test_items_pushed_mid_upload_survive(self):
        """2026-12-18: a save wrote the list loaded at the start and deleted items queued meanwhile."""
        item = published("a", "en", 10)
        other = published("b", "de", 5)

        def upload_while_someone_queues(*a, **kw):
            items = json.loads(self.queue.read_text())
            items.append(other)
            self.queue.write_text(json.dumps(items))
            return {"id": "VID"}
        with mock.patch.object(py, "upload", side_effect=upload_while_someone_queues):
            self.assertEqual(self.run_one(item), 0)
        self.assertEqual(self.on_disk("a")["yt_status"], "published")
        self.assertEqual(self.on_disk("b"), other)

    def test_skit_taken_by_another_run_is_not_uploaded(self):
        item = published("a", "en", 10)
        self.queue.write_text(json.dumps([dict(item, yt_status="uploading")]))
        upload = mock.Mock()
        with mock.patch.object(py, "upload", upload), self.assertRaises(RuntimeError):
            py.run_upload(item, False)
        upload.assert_not_called()

    def test_sign_in_failure_touches_nothing(self):
        item = published("a", "en", 10)
        with mock.patch.object(py, "access_token", side_effect=py.YouTubeError("invalid_grant")):
            self.assertEqual(self.run_one(item), 1)
        self.assertNotIn("yt_status", item)
        self.assertEqual(self.saved, [])


if __name__ == "__main__":
    unittest.main()
