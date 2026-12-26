"""The guard in conftest.py holds for a connection that is already open as well."""

import http.client
import io
from urllib.request import ProxyHandler, build_opener

import pytest
import requests
from urllib3.connection import HTTPConnection
from urllib3.connectionpool import HTTPConnectionPool


class Open:
    """A socket in memory, connected before the test began."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []

    def sendall(self, data: bytes) -> None:
        self.sent.append(data)

    def settimeout(self, value: float | None) -> None: ...

    def close(self) -> None: ...

    def makefile(self, *args: object) -> io.BytesIO:
        return io.BytesIO(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nOK")


def _pooled(sock: Open) -> None:
    connection = HTTPConnection("example.invalid")
    connection.sock = sock
    pool = HTTPConnectionPool("example.invalid")
    pool._get_conn()
    pool._put_conn(connection)
    pool.urlopen("GET", "/", retries=False)


def _plain(sock: Open) -> None:
    connection = http.client.HTTPConnection("example.invalid")
    connection.sock = sock
    connection.request("GET", "/")


@pytest.mark.parametrize("ask", [_pooled, _plain])
def test_an_open_connection_sends_nothing(ask, monkeypatch) -> None:
    monkeypatch.setattr("urllib3.connectionpool.is_connection_dropped", lambda connection: False)
    sock = Open()
    with pytest.raises(pytest.fail.Exception, match="network"):
        ask(sock)
    assert sock.sent == []


def test_a_new_connection_is_refused() -> None:
    with pytest.raises(pytest.fail.Exception, match="network"):
        requests.get("http://example.invalid/", timeout=1)
    with pytest.raises(pytest.fail.Exception, match="network"):
        build_opener(ProxyHandler({})).open("http://example.invalid/", timeout=1)
