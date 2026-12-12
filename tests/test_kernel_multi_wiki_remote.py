"""Unit tests for the ``RemoteWiki`` HTTP client.

A fake session replaces ``requests.Session`` so every request shape,
header and error mapping is checked without touching the network.
"""

from __future__ import annotations

from typing import Any

import pytest
import requests

from llmwikify.kernel.multi_wiki.remote import RemoteWiki


class FakeResponse:
    def __init__(self, payload: Any, status_error: Exception | None = None):
        self._payload = payload
        self._status_error = status_error

    def raise_for_status(self) -> None:
        if self._status_error is not None:
            raise self._status_error

    def json(self) -> Any:
        return self._payload


class FakeSession:
    """Records requests and replays a canned response or exception."""

    def __init__(self, payload: Any = None, error: Exception | None = None):
        self.payload = payload if payload is not None else {}
        self.error = error
        self.calls: list[dict[str, Any]] = []
        self.verify: bool = True
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def request(self, **kwargs: Any) -> FakeResponse:
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return FakeResponse(self.payload)


def _client(payload: Any = None, error: Exception | None = None, **kwargs: Any):
    rw = RemoteWiki("https://remote.example/", api_key="k1", **kwargs)
    session = FakeSession(payload=payload, error=error)
    rw._session = session  # type: ignore[assignment]
    return rw, session


# ── construction ─────────────────────────────────────────────────


def test_url_loses_its_trailing_slash():
    assert RemoteWiki("https://remote.example/").url == "https://remote.example"
    assert RemoteWiki("https://remote.example").url == "https://remote.example"


def test_defaults_are_kept():
    rw = RemoteWiki("https://remote.example")
    assert rw.timeout == 30
    assert rw.verify_ssl is True
    assert rw.api_key is None
    assert rw._session is None


# ── headers ──────────────────────────────────────────────────────


def test_headers_include_the_bearer_token_when_a_key_is_set():
    headers = RemoteWiki("https://x", api_key="secret")._get_headers()
    assert headers["Authorization"] == "Bearer secret"
    assert headers["Content-Type"] == "application/json"


def test_headers_omit_authorization_without_a_key():
    headers = RemoteWiki("https://x")._get_headers()
    assert "Authorization" not in headers
    assert headers["Content-Type"] == "application/json"


def test_session_is_created_lazily_and_reused():
    rw = RemoteWiki("https://x", verify_ssl=False)
    first = rw._get_session()
    assert rw._get_session() is first
    assert first.verify is False


# ── request plumbing ─────────────────────────────────────────────


def test_request_builds_the_url_and_passes_headers_and_timeout():
    rw, session = _client(payload={"ok": True})
    result = rw._request("GET", "/api/wiki/status")
    assert result == {"ok": True}
    call = session.calls[0]
    assert call["method"] == "GET"
    assert call["url"] == "https://remote.example/api/wiki/status"
    assert call["timeout"] == 30
    assert call["headers"]["Authorization"] == "Bearer k1"


def test_request_passes_extra_kwargs_through():
    rw, session = _client()
    rw._request("POST", "/api/wiki/write", json={"a": 1})
    assert session.calls[0]["json"] == {"a": 1}


def test_request_maps_a_timeout_to_timeout_error():
    rw, _ = _client(error=requests.exceptions.Timeout("slow"))
    with pytest.raises(TimeoutError, match="timed out"):
        rw._request("GET", "/api/wiki/status")


def test_request_maps_a_connection_error_to_connection_error():
    rw, _ = _client(error=requests.exceptions.ConnectionError("refused"))
    with pytest.raises(ConnectionError, match="Cannot connect"):
        rw._request("GET", "/api/wiki/status")


def test_request_maps_an_http_error_to_runtime_error():
    rw, _ = _client(
        error=requests.exceptions.HTTPError("404 Not Found"),
    )
    with pytest.raises(RuntimeError, match="HTTP error"):
        rw._request("GET", "/api/wiki/status")


# ── public methods hit the expected endpoints ────────────────────


def test_health_and_status_use_the_status_endpoint():
    rw, session = _client(payload={"status": "ok"})
    assert rw.health() == {"status": "ok"}
    assert rw.get_status() == {"status": "ok"}
    assert [c["url"] for c in session.calls] == [
        "https://remote.example/api/wiki/status",
        "https://remote.example/api/wiki/status",
    ]


def test_search_sends_the_query_and_limit_as_params():
    rw, session = _client(payload=[{"page": "p"}])
    assert rw.search("gold", limit=3) == [{"page": "p"}]
    assert session.calls[0]["params"] == {"q": "gold", "limit": 3}


def test_read_page_targets_the_page_endpoint():
    rw, session = _client(payload={"content": "x"})
    rw.read_page("Gold Mining")
    assert session.calls[0]["url"].endswith("/api/wiki/page/Gold Mining")


def test_write_page_posts_the_content():
    rw, session = _client(payload={"ok": True})
    rw.write_page("P", "body")
    call = session.calls[0]
    assert call["method"] == "POST"
    assert call["json"]["content"] == "body"


def test_lint_passes_the_format_through():
    rw, session = _client(payload={"issue_count": 0})
    rw.lint(format="full")
    assert session.calls[0]["params"] == {"format": "full"}


def test_get_references_passes_the_detail_flag():
    rw, session = _client(payload={})
    rw.get_references("P", detail=False)
    assert session.calls[0]["params"]["detail"] is False


def test_close_releases_the_session():
    rw, session = _client()
    rw.close()
    assert session.closed is True
    assert rw._session is None
