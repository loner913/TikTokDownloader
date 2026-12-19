"""Offline checks for Douyin post pagination and its manager-facing warnings."""

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from curl_cffi.requests.exceptions import HTTPError, Timeout

from src.interface.account import Account
from src.interface.account_tiktok import AccountTikTok
from src.tools import FakeProgress
from tests.request_fakes import FakeResponse, RecordingAsyncClient, network_fence


def page(size, more=False):
    return {
        "status_code": 0,
        "aweme_list": [{"aweme_id": str(i)} for i in range(size)],
        "has_more": int(more),
        "max_cursor": 1700000000000,
    }


class AccountPaginationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(network_fence())
        self.enterContext(patch("src.interface.template.wait", new_callable=AsyncMock))
        self.retry_wait = self.enterContext(
            patch("src.tools.retry.wait", new_callable=AsyncMock)
        )

    def account(self, *replies, tab="post", cursor=0, cls=Account):
        script = iter(replies)

        def respond(method, url, kwargs):
            reply = next(script)
            if isinstance(reply, Exception):
                raise reply
            return FakeResponse(url, reply)

        params = SimpleNamespace(
            headers={},
            logger=Mock(),
            douyin_params=Mock(sign_url=Mock(return_value="offline")),
            console=Mock(),
            max_retry=1,
            max_pages=10,
            timeout=10,
            client=RecordingAsyncClient(respond),
            impersonate="",
            user_agent="offline",
            tiktok_params=Mock(),
            headers_tiktok={},
            client_tiktok=None,
            impersonate_tiktok="",
            user_agent_tiktok="offline",
        )
        account = cls(params, tab=tab, sec_user_id="fixture", cursor=cursor)
        account.progress_object = FakeProgress
        return account

    async def test_empty_tail_keeps_all_posts_without_private_warning(self):
        for sizes in ((18, 1), (18, 18, 18, 18, 16)):
            with self.subTest(sizes=sizes):
                pages = [page(n, more=True) for n in sizes]
                account = self.account(*pages, page(0))
                items, _, _ = await account.run()
                self.assertEqual(items, [x for p in pages for x in p["aweme_list"]])
                self.assertEqual(len(account.client.calls), len(sizes) + 1)
                self.assertTrue(account.finished)
                account.log.warning.assert_not_called()
                account.log.error.assert_not_called()

    async def test_first_empty_page_keeps_original_warning(self):
        account = self.account(page(0))
        items, _, _ = await account.run(error_text="original warning")
        self.assertEqual(items, [])
        account.log.warning.assert_called_once_with("original warning")
        self.assertEqual(len(account.client.calls), 1)

    async def test_explicit_later_cursor_does_not_imply_private(self):
        account = self.account(page(0), cursor=1700000000000)
        self.assertEqual(await account.run(single_page=True), [])
        account.log.warning.assert_not_called()

    async def test_unreliable_empty_responses_are_not_private(self):
        for response in (
            ["malformed"],
            {**page(0), "status_code": 8},
            {**page(0), "status_code": False},
            {**page(0), "has_more": None},
            {**page(0), "need_login": True},
            {**page(0), "verify_data": {"required": 1}},
            {**page(0), "aweme_list": None},
            {**page(0), "aweme_list": {}},
            {"aweme_list": []},
            page(0, more=True),
        ):
            with self.subTest(response=response):
                account = self.account(response)
                await account.run(error_text="private")
                self.assertTrue(account.finished)
                account.log.warning.assert_not_called()
                account.log.error.assert_called_once()
                self.assertEqual(len(account.client.calls), 1)

    async def test_missing_list_preserves_login_diagnostic(self):
        account = self.account({"status_code": 0})
        await account.run(error_text="private")
        account.log.warning.assert_called_once()
        self.assertIn("cookie", account.log.warning.call_args.args[0].lower())
        self.assertNotIn("private", str(account.log.warning.call_args_list))

    async def test_later_error_preserves_earlier_items_and_reports_failure(self):
        account = self.account(page(2, more=True), {**page(0), "status_code": 8})
        items, _, _ = await account.run()
        self.assertEqual(items, page(2)["aweme_list"])
        self.assertTrue(account.finished)
        account.log.error.assert_called_once()
        account.log.warning.assert_not_called()

    async def test_timeout_then_empty_does_not_imply_private(self):
        account = self.account(Timeout("offline"), page(0))
        await account.run(error_text="private")
        self.retry_wait.assert_awaited_once()
        self.assertEqual(len(account.client.calls), 2)
        self.assertNotIn("private", str(account.log.warning.call_args_list))

    async def test_proxy_retry_then_empty_does_not_imply_private(self):
        account = self.account()
        account.proxy = "http://proxy.invalid"
        replies = [HTTPError("offline"), FakeResponse("offline", page(0))]
        with patch("src.interface.template.get", side_effect=replies) as get:
            await account.run(error_text="private")
        self.assertEqual(get.call_count, 2)
        self.assertNotIn("private", str(account.log.warning.call_args_list))

    async def test_exhausted_retry_stops_without_private_warning(self):
        account = self.account(HTTPError("offline"), Timeout("offline"))
        await account.run(error_text="private")
        self.assertEqual(len(account.client.calls), 2)
        self.assertTrue(account.finished)
        self.assertEqual(account.log.error.call_count, 2)
        self.assertNotIn("private", str(account.log.warning.call_args_list))

    async def test_recovered_request_retains_posts(self):
        account = self.account(Timeout("offline"), page(2, more=True), page(0))
        items, _, _ = await account.run(error_text="private")
        self.assertEqual(len(items), 2)
        self.assertEqual(len(account.client.calls), 3)
        self.assertEqual(account._request_attempts, 1)
        self.assertEqual(account.log.warning.call_count, 1)  # retry only
        self.assertNotIn("private", str(account.log.warning.call_args_list))

    async def test_normal_end_and_date_cutoff_do_not_request_extra_pages(self):
        for more in (False, True):
            with self.subTest(more=more):
                account = self.account(page(2, more))
                if more:
                    account.earliest = account.check_earliest("2024/01/01")
                items, _, _ = await account.run()
                self.assertEqual(len(items), 2)
                self.assertEqual(len(account.client.calls), 1)
                account.log.warning.assert_not_called()

    def test_other_lists_keep_their_own_messages(self):
        for account, key in (
            (self.account(tab="favorite"), "aweme_list"),
            (self.account(cls=AccountTikTok), "itemList"),
        ):
            account.response.append({"aweme_id": "fixture"})
            account.check_response({key: []}, key, "original warning")
            account.log.warning.assert_called_once_with("original warning")
