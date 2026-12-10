"""5.8 请求栈的离线替身，供定制测试共用。

5.8 的请求入口只有两类：
* 异步客户端：``API.client`` / ``Requester.client``，即 curl_cffi 的 ``AsyncSession``；
* 显式代理请求：``src.interface.template`` 和 ``src.link.requester`` 绑定的 curl_cffi 模块级 ``get`` / ``post``。

两类入口最终都汇入 ``Session.request`` 和 ``AsyncSession.request``。``network_fence``
把这两个方法换成立即抛错的守卫，任何没被替身拦截的请求都会干净失败，不发出网络请求。
Cookie、重定向、表单编码由 curl_cffi 负责，替身不模拟这些行为。
"""

from __future__ import annotations

from contextlib import contextmanager
from unittest.mock import patch

from curl_cffi.requests import AsyncSession, Session

__all__ = [
    "FakeResponse",
    "RecordedRequest",
    "RecordingAsyncClient",
    "RecordingProxyRequest",
    "UninterceptedRequest",
    "network_fence",
]


class UninterceptedRequest(AssertionError):
    """请求绕过替身，到达了真实传输层。"""


@contextmanager
def network_fence():
    """让未拦截的请求立即失败；守卫在建立连接之前抛错，不会等待或访问网络。"""

    def refuse(_session, method, url, *_args, **_kwargs):
        raise UninterceptedRequest(f"未拦截的请求: {method} {url}")

    with patch.object(Session, "request", refuse), patch.object(
        AsyncSession, "request", refuse
    ):
        yield


class RecordedRequest:
    def __init__(self, method: str, url: str, kwargs: dict) -> None:
        self.method = method
        self.url = url
        self.kwargs = kwargs

    @property
    def headers(self) -> dict:
        return self.kwargs.get("headers") or {}

    @property
    def data(self):
        return self.kwargs.get("data")


class FakeResponse:
    """curl_cffi ``Response`` 的最小替身，只提供引擎代码会读取的属性。"""

    def __init__(self, url: str, json_data=None, status_code: int = 200) -> None:
        self.url = url
        self.status_code = status_code
        self.headers = {"Content-Type": "application/json"}
        self._json = json_data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise AssertionError(f"替身响应返回了异常状态码 {self.status_code}")

    def json(self):
        return self._json


class RecordingAsyncClient:
    """``AsyncSession`` 替身：记录调用并按脚本返回；没有脚本时任何调用都判为失败。"""

    def __init__(self, responder=None) -> None:
        self.responder = responder
        self.calls: list[RecordedRequest] = []

    async def get(self, url: str, **kwargs):
        return self._handle("GET", url, kwargs)

    async def post(self, url: str, **kwargs):
        return self._handle("POST", url, kwargs)

    def _handle(self, method: str, url: str, kwargs: dict):
        self.calls.append(RecordedRequest(method, url, kwargs))
        if self.responder is None:
            raise AssertionError(f"异步客户端替身收到未预期的请求: {method} {url}")
        return self.responder(method, url, kwargs)


class RecordingProxyRequest:
    """显式代理请求（curl_cffi 模块级 ``get`` / ``post``）的替身。"""

    def __init__(self, responder, method: str = "GET") -> None:
        self.responder = responder
        self.method = method
        self.calls: list[RecordedRequest] = []

    def __call__(self, url: str, **kwargs):
        self.calls.append(RecordedRequest(self.method, url, kwargs))
        return self.responder(url, kwargs)
