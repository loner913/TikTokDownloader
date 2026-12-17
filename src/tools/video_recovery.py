"""Whole-file retries for Douyin account posts only."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from re import fullmatch


class InvalidVideoResponse(ValueError):
    """A bounded diagnostic safe to include in the existing download log."""


def whole_video_content(status: int, headers: Mapping[str, str]) -> tuple[int, str]:
    """Reject partial, ambiguous or non-video responses before writing a file."""
    if status not in (200, 206):
        raise InvalidVideoResponse(f"HTTP {status}")
    mime = headers.get("Content-Type", "").partition(";")[0].strip().lower()
    if mime and not (
        mime.startswith("video/")
        or mime in {"application/octet-stream", "binary/octet-stream", "application/mp4"}
    ):
        raise InvalidVideoResponse("响应类型不符合视频下载要求")
    if headers.get("Content-Encoding", "identity").strip().lower() != "identity":
        raise InvalidVideoResponse("编码后的响应无法直接核对长度")
    raw = headers.get("Content-Length")
    if raw is not None and not fullmatch(r"[0-9]{1,20}", str(raw).strip()):
        raise InvalidVideoResponse("响应长度无效")
    length = int(raw) if raw is not None else None
    interval = headers.get("Content-Range")
    if status == 206 or interval is not None:
        match = fullmatch(
            r"bytes 0-([0-9]{1,20})/([0-9]{1,20})", (interval or "").strip().lower()
        )
        if not match:
            raise InvalidVideoResponse("视频响应区间无效")
        end, total = map(int, match.groups())
        if end + 1 != total or (length is not None and length != total):
            raise InvalidVideoResponse("视频响应区间不完整")
        length = total
    if not length:
        raise InvalidVideoResponse("缺少有效的视频长度")
    return length, mime


def check_video_prefix(prefix: bytes) -> None:
    # A CDN can return an error document labelled as MP4 or generic binary.
    # Do not assume every valid video starts with a particular MP4 box.
    start = prefix.lstrip().removeprefix(b"\xef\xbb\xbf").lstrip()
    if not start or start.startswith((b"<", b"{", b"[")):
        raise InvalidVideoResponse("视频内容为空或疑似错误页面")


@dataclass(slots=True)
class VideoRecovery:
    # All candidates belong to one bitrate entry. No URLs from other works/tiers.
    current: str
    candidates: tuple[str, ...]
    refresh: Callable[[], Awaitable[str]] | None = None
    tried: set[str] = field(default_factory=set, init=False)
    failures: int = field(default=0, init=False)

    async def next_source(self, max_retry: int) -> tuple[str, str]:
        """Called inside the existing retry budget, only after a transfer failure."""
        if not self.failures or (self.failures == 1 and max_retry > 1):
            return self.current, ""

        # Re-probe at most once. Leave a slot for the interface candidate, even
        # with a reduced retry budget. A refresh must not start its own retry loop.
        if self.refresh is not None:
            probe, self.refresh = self.refresh, None
            if self.failures < max_retry or not self.candidates:
                fresh = await probe()
                if fresh and fresh not in self.tried and fresh not in self.candidates:
                    return fresh, "刷新原画地址"

        for url in self.candidates:
            if url not in self.tried:
                if self.tried.isdisjoint(self.candidates):
                    return url, "回退到接口最佳候选地址"
                return url, "切换同一画质的备用地址"
        return self.current, ""

    def failed(self) -> None:
        self.tried.add(self.current)
        self.failures += 1
