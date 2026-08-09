# SPDX-License-Identifier: GPL-3.0-only
import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from media_detector import url_kind
from models import DownloadRecord, MediaCandidate, SniffResult
from video_catcher import _effective_profile_dir, _run_browser_sniff, download_one
from ytdlp_downloader import download_ytdlp


class BrowserFallbackTests(unittest.TestCase):
    def _args(self, **overrides):
        values = dict(
            cookies_file="",
            browser_cookies="",
            max_video_mb=100,
            timeout=60,
            quality="1080",
            playlist=False,
            subtitles=False,
            sub_langs="zh.*,en.*",
            embed_thumbnail=False,
            download_archive="",
            min_score=35,
            no_sniff=False,
            sniff_seconds=1,
            headed=False,
            browser="chromium",
            profile_dir="",
            no_managed_browser=False,
            no_auto_headed_retry=False,
            no_impersonation_retry=False,
        )
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_managed_profile_is_default(self):
        path = _effective_profile_dir(self._args())
        self.assertIn(".video-catcher", path)
        self.assertTrue(path.endswith("profiles/chromium") or path.endswith("profiles\\chromium"))

    def test_headless_sniff_retries_headed_without_user_prompt(self):
        args = self._args()
        first = SniffResult("https://example.com", "https://example.com", [], note="headless none")
        candidate = MediaCandidate(
            "https://cdn.example/video.mp4",
            "browser-response",
            kind="direct",
            content_type="video/mp4",
            score=70,
        )
        second = SniffResult(
            "https://example.com", "https://example.com", [candidate], note="headed found"
        )
        with patch("video_catcher.sniff_browser", side_effect=[first, second]) as sniff:
            result = _run_browser_sniff("https://example.com", args)
        self.assertEqual(len(result.candidates), 1)
        self.assertFalse(sniff.call_args_list[0].kwargs["headed"])
        self.assertTrue(sniff.call_args_list[1].kwargs["headed"])
        self.assertTrue(sniff.call_args_list[1].kwargs["block_service_workers"])

    def test_douyin_cookie_dpapi_failure_drops_main_browser_and_reaches_managed_sniff(self):
        args = self._args(browser_cookies="chrome")
        failed_cookie = DownloadRecord(
            source_url="https://www.douyin.com/video/123",
            strategy="yt-dlp",
            note="ERROR: Failed to decrypt with DPAPI",
        )
        failed_retry = DownloadRecord(
            source_url="https://www.douyin.com/video/123",
            strategy="yt-dlp",
            note="Fresh cookies are needed",
        )
        candidate = MediaCandidate(
            "https://v26-web.douyinvod.com/video/tos/cn/tos-cn-ve-15/video.mp4",
            "browser-response",
            kind="direct",
            content_type="video/mp4",
            score=80,
        )
        sniff_result = SniffResult(
            "https://www.douyin.com/video/123",
            "https://www.douyin.com/video/123",
            [candidate],
            cookies=[],
            note="managed browser found 1",
        )
        success = DownloadRecord(
            source_url="https://www.douyin.com/video/123",
            strategy="sniffed-direct-http",
            status="ok",
            files=["fake.mp4"],
        )
        with patch("video_catcher.download_ytdlp", side_effect=[failed_cookie, failed_retry]) as ytdlp, patch(
            "video_catcher._temporary_browser_cookie_export", return_value=(None, "Failed to decrypt with DPAPI")
        ), patch("video_catcher.resolve_static", return_value=([], "none")), patch(
            "video_catcher._run_browser_sniff", return_value=sniff_result
        ) as sniff, patch("video_catcher._try_candidates", side_effect=[None, success]), patch(
            "video_catcher._verify_record", side_effect=lambda record: record
        ):
            record, notes = download_one(
                "https://www.douyin.com/video/123", Path(tempfile.mkdtemp()), args
            )
        self.assertEqual(record.status, "ok")
        self.assertEqual(ytdlp.call_args_list[1].kwargs["browser_cookies"], "")
        self.assertEqual(ytdlp.call_args_list[1].kwargs["impersonate"], "chrome")
        sniff.assert_called_once()
        self.assertTrue(any("isolated managed-browser" in note for note in notes))

    def test_extensionless_platform_media_urls_are_classified(self):
        self.assertEqual(
            url_kind("https://rr1---sn.googlevideo.com/videoplayback?mime=video%2Fmp4&foo=1"),
            "direct",
        )
        self.assertEqual(
            url_kind("https://rr1---sn.googlevideo.com/videoplayback?mime=audio%2Fmp4&foo=1"),
            "audio",
        )
        self.assertEqual(
            url_kind("https://v26-web.douyinvod.com/video/tos/cn/tos-cn-ve-15/abc"),
            "direct",
        )

    def test_ytdlp_disk_check_reserves_configured_ceiling(self):
        args = []
        fake = __import__("subprocess").CompletedProcess(args=[], returncode=1, stdout="", stderr="failed")
        with tempfile.TemporaryDirectory() as tmp, patch(
            "ytdlp_downloader._base_cmd", return_value=["yt-dlp"]
        ), patch("ytdlp_downloader.disk_has_room", return_value=False) as disk:
            record = download_ytdlp("https://example.com/watch", Path(tmp), max_video_mb=321)
        self.assertEqual(record.status, "failed")
        self.assertEqual(disk.call_args.args[1], 321 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
