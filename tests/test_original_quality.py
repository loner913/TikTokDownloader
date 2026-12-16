"""Offline tests from account extraction through the actual download task list."""

import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from curl_cffi.requests.exceptions import HTTPError, RequestException

from src.application.main_terminal import TikTok
from src.downloader import Downloader
from src.extract import Extractor
from src.storage.text import BaseTextLogger
from tests.request_fakes import FakeResponse, RecordingAsyncClient, network_fence


def video(key, *, day=10, size=100, candidate="candidate", uri="uri"):
    return {
        "aweme_id": key,
        "create_time": int(datetime(2026, 12, day, 12).timestamp()),
        "video": {
            "play_addr": {"uri": uri},
            "bit_rate": [
                {
                    "FPS": 30,
                    "bit_rate": 1000,
                    "play_addr": {
                        "height": 1920,
                        "width": 1080,
                        "data_size": size,
                        "url_list": [candidate],
                    },
                }
            ],
        },
    }


def original(size=200):
    response = FakeResponse("original")
    response.headers["Content-Range"] = f"bytes 0-0/{size}"
    return response


class OriginalQualityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(network_fence())
        self.wait = self.enterContext(patch("src.tools.retry.wait", new_callable=AsyncMock))
        self.client = RecordingAsyncClient(lambda *_: original())
        self.log = Mock()
        cleaner = SimpleNamespace(
            filter=lambda s: s, clear_spaces=lambda s: s, filter_name=lambda s, *a, **kw: s
        )
        app = self.app = TikTok.__new__(TikTok)
        app.parameter = SimpleNamespace(
            download=True, original_quality=True, storage_format="", folder_mode=False,
            client=self.client, CLEANER=cleaner, date_format="%Y-%m-%d",
            max_retry=5, logger=self.log,
        )
        app.extractor = Extractor(app.parameter)
        app.extractor.preprocessing_data = Mock(return_value=("user", "author", "mark"))
        app.cache = SimpleNamespace(has_cache=AsyncMock(return_value=None), update_cache=AsyncMock())
        app.logger = self.log
        app.console = object()
        self.record = BaseTextLogger()
        self.record.save = AsyncMock()
        app.record = Mock()
        app.record.run.return_value = (Path("data"), {}, Mock(return_value=self.record))

        dl = app.downloader = Downloader.__new__(Downloader)
        dl.log = self.log
        dl.cleaner = cleaner
        dl.download = True
        dl.desc_length = dl.name_length = 100
        dl.split = "-"
        dl.name_format = ["id"]
        dl.folder_mode = dl.music = dl.static_cover = dl.dynamic_cover = False
        dl.storage_folder = Mock(return_value=Path("test-folder"))
        dl.deal_folder_path = lambda root, name, _: (Path("tmp") / name, root / name)
        dl.recorder = SimpleNamespace(has_id=AsyncMock(return_value=False))
        dl.is_exists = Mock(return_value=False)
        dl.general_progress_object = Mock()
        dl.downloader_chart = AsyncMock()
        self.dl = dl

    async def batch(self, items, mode="post", **kwargs):
        return await self.app._batch_process_detail(
            items, mode=mode, earliest=date(2026, 12, 5), latest=date(2026, 12, 12),
            **kwargs,
        )

    def tasks(self):
        return self.dl.downloader_chart.await_args.args[0]

    async def test_expired_future_and_condition_rejected_are_never_probed(self):
        self.client.responder = None
        with patch("src.extract.extractor.condition_filter", return_value=False) as condition:
            await self.batch([video("old", day=1), video("future", day=15), video("excluded")])
        condition.assert_called_once()
        self.assertEqual(self.client.calls, [])
        self.wait.assert_not_awaited()
        self.dl.downloader_chart.assert_not_awaited()

    async def test_repeated_scan_never_probes_316_recorded_videos(self):
        self.client.responder = None
        self.dl.recorder.has_id.return_value = True
        await self.batch([video(str(i)) for i in range(316)])
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.tasks(), [])
        self.assertEqual(len(self.dl.downloader_chart.await_args.args[1].skipped_video), 316)
        self.wait.assert_not_awaited()

    async def test_records_and_files_skip_before_probe_even_without_candidate(self):
        self.client.responder = None
        self.dl.recorder.has_id.side_effect = lambda key: key == "record"
        self.dl.is_exists.side_effect = lambda p: p.name == "file.mp4"
        await self.batch([video("record"), video("file", candidate="")])
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.client.calls, [])
        self.assertEqual(self.dl.downloader_chart.await_args.args[1].skipped_video, {"record", "file"})

    async def test_only_uncached_video_probed_and_url_used_in_actual_task(self):
        self.dl.recorder.has_id.side_effect = lambda key: key == "known"
        self.dl.is_exists.side_effect = lambda p: p.name == "local.mp4"
        await self.batch([
            video("old", day=2), video("known"), video("local"),
            video("fresh", uri="fresh-uri"), video("plain", uri=""),
        ])
        self.assertEqual(len(self.client.calls), 1)
        probe = self.client.calls[0]
        self.assertIn("video_id=fresh-uri&", probe.url)
        self.assertEqual(probe.headers, {"Range": "bytes=0-0"})
        self.assertEqual([(t[4], t[0]) for t in self.tasks()],
                         [("fresh", "original"), ("plain", "candidate")])
        self.assertEqual(self.tasks()[0][2], Path("test-folder/fresh.mp4"))

    async def test_each_candidate_keeps_its_own_size_and_url(self):
        await self.batch([
            video("equal", size=200), video("larger", size=201, candidate="larger"),
            video("smaller", size=199),
        ])
        self.assertEqual([t[0] for t in self.tasks()], ["original", "larger", "original"])
        self.assertEqual(len(self.client.calls), 3)

    async def test_no_bitrate_can_still_use_original(self):
        item = video("missing")
        item["video"]["bit_rate"] = []
        await self.batch([item])
        self.assertEqual(self.tasks()[0][0], "original")

    async def test_empty_url_list_can_still_use_original(self):
        item = video("empty")
        item["video"]["bit_rate"][0]["play_addr"]["url_list"] = []
        await self.batch([item])
        self.assertEqual([task[0] for task in self.tasks()], ["original"])

    async def test_same_id_in_two_rows_keeps_both_candidates_separate(self):
        await self.batch([video("same", size=300, candidate="first"), video("same")])
        self.assertEqual([task[0] for task in self.tasks()], ["first", "original"])

    async def test_connection_retries_exhausted_fall_back_once(self):
        self.client.responder = Mock(side_effect=RequestException("offline"))
        await self.batch([video("retry")])
        self.assertEqual(len(self.client.calls), 6)
        self.assertEqual(self.wait.await_count, 5)
        self.assertEqual([t[0] for t in self.tasks()], ["candidate"])
        messages = [str(c.args[0]) for c in self.log.info.call_args_list]
        self.assertEqual(sum("接口候选地址" in line and "retry" in line for line in messages), 1)

    async def test_retry_can_succeed(self):
        self.client.responder = Mock(side_effect=[RequestException("offline"), original()])
        await self.batch([video("retry")])
        self.wait.assert_awaited_once()
        self.assertEqual([t[0] for t in self.tasks()], ["original"])

    async def test_bad_range_and_http_error_keep_non_retry_behavior(self):
        self.client.responder = Mock(side_effect=[FakeResponse("broken"), HTTPError("offline")])
        await self.batch([video("a"), video("b", candidate="second")])
        self.assertEqual([t[0] for t in self.tasks()], ["candidate", "second"])
        self.wait.assert_not_awaited()

    async def test_missing_both_urls_does_not_queue_or_claim_fallback(self):
        self.client.responder = lambda *_: FakeResponse("broken")
        await self.batch([video("none", candidate="")])
        self.assertEqual(self.tasks(), [])
        self.log.error.assert_called_once()
        self.assertNotIn("接口候选地址", str(self.log.info.call_args_list))

    async def test_disabled_uses_top_candidate_without_request(self):
        self.app.extractor.original_quality = False
        item = video("off")
        lower = video("lower", candidate="low", size=900)["video"]["bit_rate"][0]
        lower["play_addr"]["height"] = 720
        item["video"]["bit_rate"].append(lower)
        await self.batch([item])
        self.assertEqual([t[0] for t in self.tasks()], ["candidate"])
        self.assertEqual(self.client.calls, [])

    async def test_export_preserves_final_url_before_date_filter(self):
        self.app.parameter.storage_format = "csv"
        self.record.field_keys = ["downloads"]
        await self.batch([video("old", day=1)])
        self.record.save.assert_awaited_once_with(["original"])
        self.dl.downloader_chart.assert_not_awaited()

    async def test_no_download_no_probe(self):
        self.app.extractor.download = self.dl.download = False
        await self.batch([video("metadata")])
        self.assertEqual(self.client.calls, [])
        self.dl.downloader_chart.assert_not_awaited()

    async def test_non_post_batch_still_resolves_during_extraction(self):
        for mode in ("favorite", "collection", "mix", "collects"):
            with self.subTest(mode=mode):
                await self.batch([video(mode, day=1)], mode=mode)
        self.assertEqual(len(self.client.calls), 4)
        self.dl.downloader_chart.assert_not_awaited()

    async def test_tiktok_never_uses_douyin_probe(self):
        item = {
            "id": "tik",
            "createTime": int(datetime(2026, 12, 10, 12).timestamp()),
            "video": {"bitrateInfo": [{
                "Bitrate": 1000,
                "PlayAddr": {"Uri": "tik", "DataSize": 500, "Height": 1920,
                             "Width": 1080, "UrlList": ["tiktok-candidate"]},
            }]},
        }
        await self.batch([item], tiktok=True)
        self.assertEqual([t[0] for t in self.tasks()], ["tiktok-candidate"])
        self.assertEqual(self.client.calls, [])

    async def test_filter_input_is_data_only_and_probing_follows_both_checks(self):
        events = []

        def accept(row):
            self.assertNotIn("_resolve_original", row)
            events.append("filter")
            return True

        self.dl.recorder.has_id.side_effect = lambda key: events.append("record")
        self.dl.is_exists.side_effect = lambda path: events.append(path.name)
        self.client.responder = lambda *_: events.append("probe") or original()
        with patch("src.extract.extractor.condition_filter", side_effect=accept):
            await self.batch([video("new")])
        self.assertEqual(events, [
            "filter", "record", "new.mp4", "probe", "new.mp3", "new.jpeg", "new.webp"
        ])
        self.assertEqual([t[0] for t in self.tasks()], ["original"])

    async def test_api_and_detail_still_resolve_immediately(self):
        result = await self.batch([video("api")], api=True)
        detail = await self.app.extractor.run([video("detail")], self.record, type_="detail")
        for row in [*result, *detail]:
            self.assertEqual(row["downloads"], "original")
            self.assertNotIn("_resolve_original", row)
        self.assertEqual(len(self.client.calls), 2)
        self.dl.downloader_chart.assert_not_awaited()

    async def test_images_and_live_photos_keep_their_addresses(self):
        image = dict(video("image"), images=[{"url_list": ["image-url"]}])
        live = dict(video("live"), images=[{"video": video("slide")["video"]}])
        await self.batch([image, live])
        self.assertEqual([t[0] for t in self.tasks()], ["image-url", "candidate"])
        self.assertEqual(self.client.calls, [])
