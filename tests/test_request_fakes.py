"""请求守卫自检：没被替身拦截的请求必须立即失败，且不产生网络请求。

这里故意使用 curl_cffi 的真实对象，验证守卫拦在两个汇总入口上。
"""

from __future__ import annotations

import unittest

from curl_cffi.requests import AsyncSession, get

from tests.request_fakes import UninterceptedRequest, network_fence


class NetworkFenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_un_intercepted_async_client_request_fails_cleanly(self) -> None:
        with network_fence():
            with self.assertRaises(UninterceptedRequest):
                async with AsyncSession() as client:
                    await client.get("https://v.douyin.com/controlled/")

    def test_un_intercepted_explicit_proxy_request_fails_cleanly(self) -> None:
        with network_fence():
            with self.assertRaises(UninterceptedRequest):
                get(
                    "https://v.douyin.com/controlled/",
                    proxy="http://127.0.0.1:9",
                    timeout=5,
                )


if __name__ == "__main__":
    unittest.main()
