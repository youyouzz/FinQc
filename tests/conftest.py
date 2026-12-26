"""No test may reach a site. One that forgets to replace a source fails at once instead.

This holds for the process of the tests, from the start of each test. A child process does not
inherit it. Run the suite in a sandbox without a network to cover that as well."""

import http.client
import socket

import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        pytest.fail("a test tried to open a network connection")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    # What urllib, urllib3 and requests send with. A connection left open needs neither of the above.
    monkeypatch.setattr(http.client.HTTPConnection, "send", refuse)
