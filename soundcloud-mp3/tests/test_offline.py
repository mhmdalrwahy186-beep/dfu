"""Offline end-to-end tests: a local HTTP server plays the part of SoundCloud's
media servers; the real yt-dlp + FFmpeg pipeline does the rest.

Run:  python -m unittest discover -s soundcloud-mp3/tests -v
"""

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

import scmp3_core as core  # noqa: E402
from yt_dlp.extractor.soundcloud import SoundcloudIE  # noqa: E402
import yt_dlp  # noqa: E402

FFMPEG_DIR = core.find_ffmpeg_dir()
EXE = ".exe" if os.name == "nt" else ""


def ffprobe(path):
    out = subprocess.run(
        [os.path.join(FFMPEG_DIR, "ffprobe" + EXE), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", path], capture_output=True, text=True, encoding="utf-8")
    return json.loads(out.stdout)


class Handler(http.server.SimpleHTTPRequestHandler):
    hits: dict = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        name = self.path.lstrip("/")
        Handler.hits[name] = Handler.hits.get(name, 0) + 1
        if name == "flaky.m4a" and Handler.hits[name] <= 2:
            self.send_error(503)
            return
        if name == "broken.m4a":
            self.send_error(500)
            return
        super().do_GET()

    do_HEAD = do_GET


class OfflinePipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not FFMPEG_DIR:
            raise unittest.SkipTest("ffmpeg not available")
        cls.media = tempfile.mkdtemp(prefix="scmp3-media-")
        ff = os.path.join(FFMPEG_DIR, "ffmpeg" + EXE)
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                        "-c:a", "aac", "-b:a", "256k", os.path.join(cls.media, "song.m4a")], check=True)
        subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=660:duration=3",
                        "-c:a", "libmp3lame", "-b:a", "128k", os.path.join(cls.media, "orig.mp3")], check=True)
        shutil.copy(os.path.join(cls.media, "song.m4a"), os.path.join(cls.media, "flaky.m4a"))
        from PIL import Image
        Image.new("RGB", (300, 300), (255, 85, 0)).save(os.path.join(cls.media, "art.jpg"))

        handler = lambda *a, **kw: Handler(*a, directory=cls.media, **kw)  # noqa: E731
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}/"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        core.RETRY_DELAYS = (0, 0)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        shutil.rmtree(cls.media, ignore_errors=True)

    def setUp(self):
        self.dest = tempfile.mkdtemp(prefix="scmp3-out-")
        Handler.hits = {}

    def tearDown(self):
        shutil.rmtree(self.dest, ignore_errors=True)

    # A fake SoundCloud: the entries and per-track info yt-dlp would produce.
    def fake_tracks(self):
        def track(tid, title, uploader, fmt_url, ext, *, downloadable=True, preview=False, left=True):
            formats = [{"format_id": ("http_mp3_preview" if preview else "http_aac"), "url": fmt_url,
                        "ext": ext, "vcodec": "none", "acodec": "mp3" if ext == "mp3" else "aac",
                        "protocol": "http"}]
            return {
                "id": tid, "title": title, "uploader": uploader, "extractor": "soundcloud",
                "extractor_key": "Soundcloud", "webpage_url": f"https://soundcloud.com/x/{tid}",
                "thumbnails": [{"id": "t500x500", "url": self.base + "art.jpg"}],
                "formats": formats if (downloadable and left) else [],
                core.PERM_KEY: {"downloadable": downloadable, "has_downloads_left": left},
            }

        return [
            track("1", "أغنية الصباح", "فيروز", self.base + "song.m4a", "m4a"),
            track("2", "Not Allowed", "Some Artist", self.base + "song.m4a", "m4a", downloadable=False),
            track("3", "Go Plus Song", "Big Label", self.base + "song.m4a", "mp3", preview=True),
            track("4", "Already MP3", "DJ Test", self.base + "orig.mp3", "mp3"),
            track("5", "Flaky Server", "Retry Band", self.base + "flaky.m4a", "m4a"),
            track("6", "Always Broken", "Broken Band", self.base + "broken.m4a", "m4a"),
            track("7", "Limit Reached", "Popular DJ", self.base + "song.m4a", "m4a", left=False),
        ]

    def make_downloader(self, events):
        tracks = self.fake_tracks()

        class FakeDownloader(core.Downloader):
            def list_entries(self):
                return "Test Playlist / مختارات", tracks

            def _base_params(self):
                p = super()._base_params()
                p.update({"retries": 0, "fragment_retries": 0})
                return p

        return FakeDownloader("https://soundcloud.com/test/sets/x", self.dest,
                              on_event=lambda kind, **kw: events.append((kind, kw)))

    def test_playlist_pipeline(self):
        events = []
        summary = self.make_downloader(events).run()
        by_index = {r.index: r for r in summary.results}

        self.assertEqual(summary.total, 7)
        self.assertEqual(by_index[1].status, "downloaded")
        self.assertEqual(by_index[2].status, "skipped")
        self.assertIn("not enabled downloads", by_index[2].reason)
        self.assertEqual(by_index[3].status, "skipped")
        self.assertIn("preview", by_index[3].reason)
        self.assertEqual(by_index[4].status, "downloaded")
        self.assertEqual(by_index[5].status, "downloaded", by_index[5].reason)
        self.assertGreaterEqual(Handler.hits.get("flaky.m4a", 0), 3)
        self.assertEqual(by_index[6].status, "failed")
        self.assertEqual(by_index[7].status, "skipped")
        self.assertIn("limit", by_index[7].reason)

        files = sorted(f for f in os.listdir(self.dest))
        self.assertEqual(files, [
            "01 - فيروز - أغنية الصباح.mp3",
            "04 - DJ Test - Already MP3.mp3",
            "05 - Retry Band - Flaky Server.mp3",
        ], "only finished MP3s, no temp folders or leftovers")

        # Converted track: 320 kbps MP3 with tags and artwork
        info = ffprobe(os.path.join(self.dest, files[0]))
        audio = [s for s in info["streams"] if s["codec_type"] == "audio"][0]
        self.assertEqual(audio["codec_name"], "mp3")
        self.assertEqual(int(audio["bit_rate"]), 320000)
        tags = {k.lower(): v for k, v in info["format"]["tags"].items()}
        self.assertEqual(tags["title"], "أغنية الصباح")
        self.assertEqual(tags["artist"], "فيروز")
        self.assertEqual(tags["track"], "1")
        self.assertEqual(tags["album"], "Test Playlist / مختارات")
        self.assertTrue(any(s["codec_type"] == "video" for s in info["streams"]), "artwork embedded")

        # MP3 source is kept as-is (no pointless re-encode to 320)
        info4 = ffprobe(os.path.join(self.dest, files[1]))
        audio4 = [s for s in info4["streams"] if s["codec_type"] == "audio"][0]
        self.assertEqual(int(audio4["bit_rate"]), 128000)
        self.assertEqual({k.lower(): v for k, v in info4["format"]["tags"].items()}["track"], "4")

        kinds = [k for k, _ in events]
        self.assertEqual(kinds[0], "resolving")
        self.assertEqual(kinds[1], "start")
        self.assertEqual(kinds[-1], "done")
        self.assertEqual(kinds.count("result"), 7)

        # Second run: everything already present is skipped, nothing re-downloaded
        Handler.hits = {}
        summary2 = self.make_downloader([]).run()
        statuses = {r.index: r.status for r in summary2.results}
        self.assertEqual(statuses[1], "exists")
        self.assertEqual(statuses[4], "exists")
        self.assertEqual(statuses[5], "exists")
        self.assertNotIn("song.m4a", Handler.hits)

    def test_single_track_not_numbered(self):
        track = self.fake_tracks()[0]

        class One(core.Downloader):
            def list_entries(self):
                return "", [track]

        One("https://soundcloud.com/a/b", self.dest).run()
        self.assertEqual(os.listdir(self.dest), ["فيروز - أغنية الصباح.mp3"])

    def test_cancel(self):
        import threading as th
        ev = th.Event()
        ev.set()
        d = self.make_downloader([])
        d.cancel_event = ev
        with self.assertRaises(core.Cancelled):
            d.run()


class PermissionHookTest(unittest.TestCase):
    """The hook on yt-dlp's real SoundCloud parser keeps the `downloadable` flag."""

    def _ie(self):
        ydl = yt_dlp.YoutubeDL({"quiet": True, "logger": core._QuietLogger()})
        ie = SoundcloudIE(ydl)
        ie._CLIENT_ID = "test"
        return ie

    def test_not_downloadable_is_never_resolved(self):
        ie = self._ie()
        calls = []
        ie._download_json = lambda *a, **k: calls.append(a) or {}
        ie._call_api = lambda *a, **k: calls.append(a) or {}
        api = {"id": 42, "title": "Nope", "downloadable": False, "has_downloads_left": True,
               "user": {"username": "artist"}, "media": {"transcodings": [
                   {"url": "https://api-v2.soundcloud.com/media/x", "format": {"protocol": "progressive",
                                                                               "mime_type": "audio/mpeg"}}]}}
        info = ie._extract_info_dict(api)
        self.assertEqual(info["formats"], [])
        self.assertFalse(info[core.PERM_KEY]["downloadable"])
        self.assertEqual(calls, [], "no stream URLs requested for non-downloadable tracks")
        with self.assertRaises(core.SkipTrack):
            core.Downloader.check_permission(info)

    def test_downloadable_keeps_flag(self):
        ie = self._ie()
        ie._download_json = lambda *a, **k: {"url": "https://cf-media.sndcdn.com/abc.mp3"}
        ie._call_api = ie._download_json
        api = {"id": 43, "title": "Yes", "downloadable": True, "has_downloads_left": True,
               "permalink_url": "https://soundcloud.com/a/yes",
               "user": {"username": "artist"}, "media": {"transcodings": [
                   {"url": "https://api-v2.soundcloud.com/media/x/stream/progressive",
                    "preset": "mp3_0_0", "format": {"protocol": "progressive", "mime_type": "audio/mpeg"}}]}}
        info = ie._extract_info_dict(api)
        self.assertTrue(info[core.PERM_KEY]["downloadable"])
        self.assertTrue(info["formats"])
        core.Downloader.check_permission(info)  # does not raise


class HelpersTest(unittest.TestCase):
    def test_urls(self):
        ok = ["https://soundcloud.com/a/sets/b", "soundcloud.com/a/b", "https://m.soundcloud.com/a/b",
              "https://on.soundcloud.com/AbCd", " https://soundcloud.com/a/b?si=1 "]
        bad = ["https://youtube.com/watch?v=1", "", "hello", "https://soundcloud.com.evil.com/x"]
        for u in ok:
            self.assertTrue(core.is_soundcloud_url(u), u)
        for u in bad:
            self.assertFalse(core.is_soundcloud_url(u), u)

    def test_clean_filenames(self):
        self.assertEqual(core.Downloader.clean('AC/DC: "Live"?'), "AC_DC - 'Live'")
        self.assertEqual(core.Downloader.clean("عمرو دياب - تملي معاك"), "عمرو دياب - تملي معاك")
        self.assertEqual(core.Downloader.clean("..."), "Untitled")

    def test_stem(self):
        d = core.Downloader("https://soundcloud.com/a/b", tempfile.gettempdir())
        self.assertEqual(d.file_stem(3, 120, {"title": "Song", "uploader": "Band"}, True), "003 - Band - Song")
        self.assertEqual(d.file_stem(3, 9, {"title": "Band - Song", "uploader": "Band"}, True), "03 - Band - Song")

    def test_reasons(self):
        self.assertEqual(core.reason_for_error(Exception("This video is DRM protected"))[0], True)
        self.assertEqual(core.reason_for_error(Exception("HTTP Error 503"))[0], False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
