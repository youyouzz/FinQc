"""Small, run-scoped HTTP client for the official Chinese statistical feeds.

Migrated from PersonalAgent `sources/macro/web.py`. Only public `.gov.cn` pages are
reachable, redirects included; nothing is written to disk.
"""

from __future__ import annotations

import gzip
from functools import lru_cache
from http.client import RemoteDisconnected
from typing import Any
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

USER_AGENT = "Mozilla/5.0 (compatible)"
TIMEOUT = 15
MAX_BYTES = 16_000_000
# The statistics bureau is never asked twice for one page: its reader ends the run at the first
# request that fails in any way, a dropped connection included (`nbs_property.read`).
ASKED_ONCE = "stats.gov.cn"


class OffSite(ValueError):
    """An address outside the official sites, which only a redirect can lead to."""


class Stopped(ValueError):
    """Nothing was asked for, because an earlier request of this run had failed."""


def official(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if (
        parts.scheme not in ("https", "http")
        or not host.endswith(".gov.cn")
        or parts.username
    ):
        raise OffSite("来源超出官方公开站点范围")
    return url


class _Redirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return super().redirect_request(req, fp, code, msg, headers, official(newurl))


class Client:
    """Reuse one page when several indicators share a publication. No persistent raw files.

    Call as `get(url, data=None, encoding=None)`. A dict `data` is form-encoded and sent
    as POST; `encoding="bytes"` returns raw bytes, another encoding decodes with it, and
    the default tries UTF-8 (with BOM) then GB18030.
    """

    def __init__(self) -> None:
        self.requests = 0
        self._read = lru_cache(maxsize=32)(self._read)  # type: ignore[method-assign]

    def __call__(self, url: str, data: Any = None, encoding: str | None = None) -> Any:
        if isinstance(data, dict):
            data = urlencode(data).encode()
        return self._read(url, data, encoding)

    def _read(self, url: str, data: bytes | None, encoding: str | None) -> Any:
        # Retry a dropped connection once, never a verification page or HTTP refusal.
        host = urlsplit(url).hostname or ""
        if host == ASKED_ONCE or host.endswith("." + ASKED_ONCE):
            return self._download(url, data, encoding)
        try:
            return self._download(url, data, encoding)
        except (TimeoutError, RemoteDisconnected):
            pass
        except URLError as exc:
            if not isinstance(exc.reason, (TimeoutError, ConnectionResetError)):
                raise
        return self._download(url, data, encoding)

    def _download(self, url: str, data: bytes | None, encoding: str | None) -> Any:
        req = Request(
            official(url),
            data=data,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
        )
        self.requests += 1
        with build_opener(_Redirect).open(req, timeout=TIMEOUT) as response:
            if response.status != 200:  # accepted, no content: not the page that was asked for
                raise ValueError(f"官方站点返回 HTTP {response.status}")
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("官方页面过大")
            if response.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            if encoding == "bytes":
                return raw
            if encoding:
                return raw.decode(encoding)
            try:
                return raw.decode("utf-8-sig") or raw.decode()  # a lone byte order mark is no empty page
            except UnicodeDecodeError:
                return raw.decode("gb18030")
