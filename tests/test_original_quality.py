"""Offline tests from account extraction through the actual download task list."""

import unittest
from asyncio import CancelledError, Semaphore
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from curl_cffi.requests.exceptions import HTTPError, RequestException

from src.application.main_terminal import TikTok
from src.downloader import Downloader
from src.extract import Extractor
from src.storage.text import BaseTextLogger
from src.tools import FakeProgress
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

    async def test_other_batch_modes_keep_legacy_transfer_tasks(self):
        for mode in ("favorite", "collection", "mix", "collects"):
            with self.subTest(mode=mode):
                await self.batch([video(mode)], mode=mode)
                self.assertEqual(self.tasks()[0][4], mode)
                self.assertEqual(len(self.tasks()[0]), 6)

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
        self.assertEqual(len(self.tasks()[0]), 6)
        self.assertEqual(self.client.calls, [])

    async def test_filter_input_is_data_only_and_probing_follows_both_checks(self):
        events = []

        def accept(row):
            self.assertNotIn("_resolve_original", row)
            self.assertNotIn("_video_urls", row)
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
            self.assertNotIn("_video_urls", row)
        self.assertEqual(len(self.client.calls), 2)
        self.dl.downloader_chart.assert_not_awaited()

    async def test_images_and_live_photos_keep_their_addresses(self):
        image = dict(video("image"), images=[{"url_list": ["image-url"]}])
        live = dict(video("live"), images=[{"video": video("slide")["video"]}])
        await self.batch([image, live])
        self.assertEqual([t[0] for t in self.tasks()], ["image-url", "candidate"])
        self.assertTrue(all(len(t) == 6 for t in self.tasks()))
        self.assertEqual(self.client.calls, [])

    async def prepare_transfers(self, items, retries=5):
        """Keep the real task builder, retry decorator, stream writer and recorder calls."""
        root = Path(self.enterContext(TemporaryDirectory()))
        cache = root / "tmp"
        cache.mkdir()
        dl = self.dl
        dl.deal_folder_path = lambda _, name, folder: (cache / name, root / name)
        dl.max_retry, dl.max_size, dl.chunk, dl.truncate = retries, 0, 4096, 80
        dl.headers = {}
        dl.console = Mock()
        dl.client = SimpleNamespace(request=AsyncMock())
        dl.recorder.update_id = AsyncMock()
        dl.recorder.delete_id = AsyncMock()
        await self.batch(items)
        self.work = root
        self.request = dl.client.request

    async def transfer(self, responses):
        self.request.side_effect = responses
        tasks, counts, _ = self.dl.downloader_chart.await_args.args
        await Downloader.downloader_chart(
            self.dl, tasks, counts, FakeProgress(), semaphore=Semaphore(3)
        )
        return [call.args[1] for call in self.request.await_args_list]

    @staticmethod
    def stream(broken=False, *, parts=(b"test",), status=206, mime="video/mp4", length=None):
        async def chunks(_):
            for part in parts:
                yield part
            if broken:
                raise RequestException("stream closed")
        response = FakeResponse("stream", status_code=status)
        if length is None:
            length = sum(map(len, parts))
        response.headers = {"Content-Type": mime, "Content-Length": str(length)}
        if status == 206:
            response.headers["Content-Range"] = f"bytes 0-{length - 1}/{length}"
        response.aiter_content = chunks
        response.quit_now = Mock()
        response.aclose = AsyncMock()
        return response

    def assert_full_requests(self):
        for call in self.request.await_args_list:
            headers = {k.lower(): v for k, v in call.kwargs["headers"].items()}
            self.assertNotIn("range", headers)
            self.assertNotIn("if-range", headers)
            self.assertEqual(headers["accept-encoding"], "identity")

    async def test_original_refresh_once_then_candidate_and_mirror(self):
        item = video("10")
        item["video"]["bit_rate"][0]["play_addr"]["url_list"] = [
            "mirror", "", "mirror", "candidate"
        ]
        fresh = original()
        fresh.url = "fresh"
        self.client.responder = Mock(side_effect=[original(), fresh])
        await self.prepare_transfers([item])
        urls = await self.transfer([
            self.stream(True), self.stream(True), HTTPError("403"),
            RequestException("closed"), self.stream(),
        ])
        self.assertEqual(urls, ["original", "original", "fresh", "candidate", "mirror"])
        self.assertEqual(self.wait.await_count, 4)
        self.assertEqual(len(self.client.calls), 2)
        self.assertEqual((self.work / "10.mp4").read_bytes(), b"test")
        self.dl.recorder.update_id.assert_awaited_once_with("10")
        self.assertIn("回退到接口", str(self.log.info.call_args_list))
        self.assertIn("同一画质", str(self.log.info.call_args_list))

    async def test_repeated_original_address_falls_back_without_extra_transfer(self):
        await self.prepare_transfers([video("11")])
        urls = await self.transfer([HTTPError("400"), HTTPError("400"), self.stream()])
        self.assertEqual(urls, ["original", "original", "candidate"])
        self.assertEqual(len(self.client.calls), 2)
        self.dl.recorder.update_id.assert_awaited_once_with("11")

    async def test_failed_refresh_has_no_independent_retry_loop(self):
        self.client.responder = Mock(side_effect=[original(), RequestException("offline")])
        await self.prepare_transfers([video("12")])
        urls = await self.transfer([RequestException("offline") for _ in range(6)])
        self.assertEqual(urls[:3], ["original", "original", "candidate"])
        self.assertEqual(len(urls), 6)
        self.assertEqual(len(self.client.calls), 2)
        self.assertEqual(self.wait.await_count, 5)
        self.dl.recorder.update_id.assert_not_awaited()
        self.assertFalse((self.work / "12.mp4").exists())

    async def test_existing_partial_is_untouched_even_after_fallback(self):
        await self.prepare_transfers([video("13")])
        partial_file = self.work / "tmp" / "13.mp4"
        partial_file.write_bytes(b"old")
        self.dl.headers = {"range": "bytes=3-", "If-Range": "old"}
        urls = await self.transfer([self.stream(True), self.stream(True), self.stream()])
        self.assertEqual(urls, ["original", "original", "candidate"])
        self.assert_full_requests()
        self.assertEqual(partial_file.read_bytes(), b"old")
        self.assertEqual((self.work / "13.mp4").read_bytes(), b"test")
        self.assertEqual(list(partial_file.parent.iterdir()), [partial_file])
        self.dl.recorder.update_id.assert_awaited_once_with("13")

    async def test_disabled_quality_changes_mirror_only_within_top_bitrate(self):
        self.app.extractor.original_quality = False
        item = video("14")
        rates = item["video"]["bit_rate"]
        rates[0]["play_addr"]["url_list"] = ["mirror", "candidate"]
        lower = video("other", candidate="lower")["video"]["bit_rate"][0]
        lower["bit_rate"] = 1
        rates.append(lower)
        await self.prepare_transfers([item])
        urls = await self.transfer([HTTPError("403"), HTTPError("403"), self.stream()])
        self.assertEqual(urls, ["candidate", "candidate", "mirror"])
        self.assertEqual(self.client.calls, [])

    async def test_one_retry_leaves_room_for_fallback(self):
        await self.prepare_transfers([video("15")], retries=1)
        urls = await self.transfer([RequestException("closed"), self.stream()])
        self.assertEqual(urls, ["original", "candidate"])
        self.assertEqual(len(self.client.calls), 1)

    async def test_zero_retry_does_not_refresh(self):
        await self.prepare_transfers([video("16")], retries=0)
        self.assertEqual(await self.transfer([HTTPError("403")]), ["original"])
        self.assertEqual(len(self.client.calls), 1)
        self.wait.assert_not_awaited()

    async def test_incomplete_rate_keeps_sort_and_bounds_log(self):
        item = video("17", candidate="best", size=300)
        rates = item["video"]["bit_rate"]
        for i in range(28):
            rate = video(str(i), candidate="private-" + "x" * 5000)["video"]["bit_rate"][0]
            rate["bit_rate"] = 100
            rates.insert(0, rate)
        del rates[5]["play_addr"]["data_size"]
        await self.batch([item])
        self.assertEqual(self.tasks()[0][0], "best")
        self.log.error.assert_not_called()
        messages = [str(c.args[0]) for c in self.log.info.call_args_list
                    if "字段不完整" in str(c.args[0])]
        self.assertEqual(len(messages), 1)
        self.assertIn("1/29", messages[0])
        self.assertLess(len(messages[0]), 128)
        self.assertNotIn("private-", messages[0])

    async def test_unknown_size_not_compared_as_zero_and_invalid_urls_ignored(self):
        item = video("18", size=None)
        rates = item["video"]["bit_rate"]
        rates.extend([None, {}, {"play_addr": {"url_list": [None, " "]}}])
        await self.batch([item])
        self.assertEqual(self.tasks()[0][0], "candidate")

    async def test_parallel_tasks_do_not_share_fallback_state(self):
        await self.prepare_transfers([video("19"), video("20", candidate="other")])

        def respond(method, url, **kwargs):
            if url == "original":
                raise HTTPError("403")
            return self.stream()

        urls = await self.transfer(respond)
        self.assertCountEqual(urls, ["original"] * 4 + ["candidate", "other"])
        self.assertEqual(self.dl.recorder.update_id.await_count, 2)

    async def test_partial_appearing_during_refresh_is_isolated(self):
        await self.prepare_transfers([video("21")])
        partial_file = self.work / "tmp" / "21.mp4"

        def refresh(*args):
            partial_file.write_bytes(b"partial")
            result = original()
            result.url = "new-source"
            return result

        self.client.responder = refresh
        urls = await self.transfer([RequestException("closed") for _ in range(2)] + [self.stream()])
        self.assertEqual(urls, ["original", "original", "new-source"])
        self.assert_full_requests()
        self.assertEqual(partial_file.read_bytes(), b"partial")
        self.assertEqual((self.work / "21.mp4").read_bytes(), b"test")
        self.assertEqual(len(self.client.calls), 2)

    async def test_new_original_succeeds_without_quality_fallback(self):
        fresh = original()
        fresh.url = "fresh"
        self.client.responder = Mock(side_effect=[original(), fresh])
        await self.prepare_transfers([video("22")])
        urls = await self.transfer([self.stream(True), self.stream(True), self.stream()])
        self.assertEqual(urls, ["original", "original", "fresh"])
        self.assertNotIn("回退到接口", str(self.log.info.call_args_list))
        self.dl.recorder.update_id.assert_awaited_once_with("22")

    async def test_only_invalid_entries_keep_one_short_failure_after_dedup(self):
        self.app.extractor.original_quality = False
        self.dl.recorder.has_id.side_effect = lambda key: key == "23"
        items = [video("23"), video("24")]
        for item in items:
            item["video"]["bit_rate"] = [None, {"play_addr": {"url_list": []}}]
            item["sensitive"] = "private-" * 20000
        await self.batch(items)
        self.assertEqual(self.tasks(), [])
        self.assertEqual(self.dl.downloader_chart.await_args.args[1].skipped_video, {"23"})
        self.log.error.assert_called_once()
        message = self.log.error.call_args.args[0]
        self.assertIn("视频下载地址解析失败", message)
        self.assertIn("24", message)
        self.assertLess(len(message), 128)
        self.assertNotIn("private-", message)

    async def test_written_candidate_partial_is_not_reused_next_run(self):
        await self.prepare_transfers([video("25")], retries=2)
        # Exercise a real flush before disconnecting, without a 100 MiB fixture.
        self.dl.WRITE_BUFFER_SIZE = 4
        urls = await self.transfer([
            HTTPError("403"), HTTPError("403"), self.stream(True, parts=(b"old!",)),
        ])
        self.assertEqual(urls, ["original", "original", "candidate"])
        self.assert_full_requests()
        self.dl.recorder.update_id.assert_not_awaited()
        self.assertFalse((self.work / "25.mp4").exists())
        self.assertEqual(list((self.work / "tmp").iterdir()), [])
        self.request.reset_mock()
        await self.batch([video("25")])
        self.assertEqual(await self.transfer([self.stream(status=200)]), ["original"])
        self.assert_full_requests()
        self.assertEqual((self.work / "25.mp4").read_bytes(), b"test")
        self.dl.recorder.update_id.assert_awaited_once_with("25")

    async def test_single_candidate_quality_off_restarts_without_resume(self):
        self.app.extractor.original_quality = False
        await self.prepare_transfers([video("26")])
        self.dl.WRITE_BUFFER_SIZE = 4
        old = self.work / "tmp" / "26.mp4"
        old.write_bytes(b"legacy")
        urls = await self.transfer([
            self.stream(True, parts=(b"part",)), self.stream(mime="application/octet-stream"),
        ])
        self.assertEqual(urls, ["candidate", "candidate"])
        self.assertEqual(self.client.calls, [])
        self.assert_full_requests()
        self.assertEqual((self.work / "26.mp4").read_bytes(), b"test")
        self.assertEqual(old.read_bytes(), b"legacy")
        self.assertEqual(list(old.parent.iterdir()), [old])

    async def test_416_uses_existing_budget_and_never_deletes_legacy_cache(self):
        await self.prepare_transfers([video("27")])
        old = self.work / "tmp" / "27.mp4"
        old.write_bytes(b"legacy")
        responses = [self.stream(status=416) for _ in range(6)]
        urls = await self.transfer(responses)
        self.assertEqual(urls, ["original"] * 2 + ["candidate"] * 4)
        self.assertEqual(self.wait.await_count, 5)
        self.assertEqual(len(self.client.calls), 2)
        self.assert_full_requests()
        self.assertEqual(old.read_bytes(), b"legacy")
        self.dl.recorder.update_id.assert_not_awaited()
        self.assertFalse((self.work / "27.mp4").exists())
        for response in responses:
            response.aclose.assert_awaited()

    async def test_reject_error_pages_even_with_binary_mime_or_split_prefix(self):
        await self.prepare_transfers([video("28")])
        self.dl.WRITE_BUFFER_SIZE = 2
        replies = [
            self.stream(status=200, mime="text/html; charset=utf-8"),
            self.stream(status=200, mime="application/json"),
            self.stream(status=200, parts=(b"  ", b"<ht", b"ml>")),
            self.stream(parts=(b"\xef", b"\xbb\xbf \n", b'{"error":1}'), mime="application/octet-stream"),
            self.stream(parts=(b"\t", b"[1]")),
            self.stream(status=200, parts=()),
        ]
        self.assertEqual(len(await self.transfer(replies)), 6)
        self.dl.recorder.update_id.assert_not_awaited()
        self.assertFalse((self.work / "28.mp4").exists())
        self.assertEqual(list((self.work / "tmp").iterdir()), [])
        self.assertEqual(self.dl.downloader_chart.await_args.args[1].downloaded_video, set())
        for response in replies:
            response.aclose.assert_awaited()

    async def test_partial_intervals_truncation_and_overflow_do_not_publish(self):
        await self.prepare_transfers([video("29")])
        replies = [self.stream() for _ in range(4)]
        replies[0].headers.pop("Content-Range")
        replies[1].headers["Content-Range"] = "bytes 4-7/8"
        replies[2].headers["Content-Range"] = "bytes 0-3/8"
        replies[3].headers["Content-Range"] = "bytes 0-7/8"
        replies.extend([self.stream(status=200, length=8), self.stream(status=200, length=2)])
        await self.transfer(replies)
        self.assertEqual(self.wait.await_count, 5)
        self.dl.recorder.update_id.assert_not_awaited()
        self.assertFalse((self.work / "29.mp4").exists())
        self.assertEqual(list((self.work / "tmp").iterdir()), [])

    async def test_bad_content_then_full_range_fallback_succeeds_once(self):
        await self.prepare_transfers([video("30")])
        valid = self.stream(parts=(b"\x00\x00", b"\x00\x18ftyp"), mime="video/mp4; charset=binary")
        valid.headers.pop("Content-Length")
        urls = await self.transfer([
            self.stream(status=200, parts=(b"<html>",)), self.stream(status=416), valid,
        ])
        self.assertEqual(urls, ["original", "original", "candidate"])
        self.assertEqual((self.work / "30.mp4").read_bytes(), b"\x00\x00\x00\x18ftyp")
        self.dl.recorder.update_id.assert_awaited_once_with("30")
        self.assertEqual(self.dl.downloader_chart.await_args.args[1].downloaded_video, {"30"})

    async def test_cancel_after_writing_discards_only_current_attempt(self):
        await self.prepare_transfers([video("31")])
        self.dl.WRITE_BUFFER_SIZE = 4
        folder = self.work / "tmp"
        old = folder / "31.mp4"
        old.write_bytes(b"history")
        response = self.stream()

        async def cancel(_):
            yield b"data"
            self.assertEqual(len(list(folder.glob("video-*/video.part"))), 1)
            raise CancelledError

        response.aiter_content = cancel
        with self.assertRaises(CancelledError):
            await self.transfer([response])
        self.assertEqual(list(folder.iterdir()), [old])
        self.assertEqual(old.read_bytes(), b"history")
        response.aclose.assert_awaited()
        self.dl.recorder.update_id.assert_not_awaited()

    async def test_export_still_resumes_existing_file(self):
        self.app.parameter.storage_format = "csv"
        self.record.field_keys = ["downloads"]
        await self.prepare_transfers([video("32")])
        self.assertEqual(len(self.tasks()[0]), 6)
        old = self.work / "tmp" / "32.mp4"
        old.write_bytes(b"old")
        response = self.stream()
        response.headers["Content-Range"] = "bytes 3-6/7"
        await self.transfer([response])
        self.assertEqual(self.request.await_args.kwargs["headers"]["Range"], "bytes=3-")
        self.assertEqual((self.work / "32.mp4").read_bytes(), b"oldtest")
        self.assertFalse(old.exists())
