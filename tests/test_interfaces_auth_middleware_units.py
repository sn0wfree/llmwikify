"""Unit tests for the auth middleware's pure helpers and short-circuit paths.

The HTTP-level behaviour is covered by ``tests/test_interfaces_auth.py``;
these tests pin the exact boundaries of the path/token/exclusion helpers
and the middleware's short-circuit order.
"""

from types import SimpleNamespace

import pytest
from starlette.requests import Request
from starlette.responses import JSONResponse

from llmwikify.foundation.auth._jwt import TokenClaims
from llmwikify.interfaces.server.http.middleware import (
    JWTAuthMiddleware,
    _check_wikis_claim,
    _wiki_id_from_path,
)


def _claims(*wikis: str) -> TokenClaims:
    return TokenClaims(
        sub="user:1",
        scope="read",
        wikis=list(wikis),
        wgrants={},
        exp=9999999999,
        iat=0,
    )


def _request(path="/api/wikis", headers=None, cookies=None):
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    if cookies:
        raw.append(
            (b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode())
        )
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": raw,
        "client": ("1.2.3.4", 1234),
        "server": ("testserver", 80),
        "app": SimpleNamespace(state=SimpleNamespace()),
    }
    return Request(scope)


async def _ok(request):
    return JSONResponse({"ok": True})


# ── _wiki_id_from_path ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/api/wiki/mywiki/pages", "mywiki"),
        ("/api/wiki/mywiki/page/Foo", "mywiki"),
        ("/api/wiki/mywiki/", "mywiki"),
    ],
)
def test_wiki_id_extracted_from_wiki_scoped_paths(path, expected):
    assert _wiki_id_from_path(path) == expected


@pytest.mark.parametrize(
    "path",
    [
        "/api/wiki/status",  # fixed route, not wiki-scoped
        "/api/wiki/sink/query",  # sink prefix
        "/api/wiki/mywiki",  # no sub-path -> not wiki-scoped
        "/api/wikis",
        "/api/agent/chat",
        "/",
    ],
)
def test_non_wiki_scoped_paths_have_no_wiki_id(path):
    assert _wiki_id_from_path(path) is None


# ── _check_wikis_claim ───────────────────────────────────────────


def test_legacy_claim_wildcard_covers_any_wiki():
    claims = _claims("*")
    assert _check_wikis_claim("/api/wiki/other/page", claims) is None


def test_legacy_claim_covers_listed_wiki():
    claims = _claims("mine")
    assert _check_wikis_claim("/api/wiki/mine/page", claims) is None


def test_legacy_claim_reports_uncovered_wiki():
    claims = _claims("mine")
    message = _check_wikis_claim("/api/wiki/other/page", claims)
    assert message is not None
    assert "other" in message
    assert "mine" in message


def test_legacy_claim_ignored_for_non_wiki_paths():
    claims = _claims()
    assert _check_wikis_claim("/api/wikis", claims) is None


# ── token extraction ─────────────────────────────────────────────


def test_cookie_token_is_preferred_over_the_header():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    req = _request(
        headers={"Authorization": "Bearer from-header"},
        cookies={"llmwikify_token": "from-cookie"},
    )
    assert mw._extract_token(req) == "from-cookie"


def test_bearer_header_is_used_when_no_cookie():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    req = _request(headers={"Authorization": "Bearer from-header"})
    assert mw._extract_token(req) == "from-header"


def test_bearer_scheme_is_case_insensitive():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    req = _request(headers={"Authorization": "bearer tok"})
    assert mw._extract_token(req) == "tok"


def test_non_bearer_authorization_header_yields_no_token():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    req = _request(headers={"Authorization": "Basic abc"})
    assert mw._extract_token(req) == ""


def test_missing_credentials_yield_no_token():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    assert mw._extract_token(_request()) == ""


# ── excluded paths ───────────────────────────────────────────────


def test_known_paths_are_excluded():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    assert mw._is_excluded("/api/health")
    assert mw._is_excluded("/api/auth/verify")
    assert mw._is_excluded("/docs")


def test_asset_prefix_is_excluded():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    assert mw._is_excluded("/assets/index.js")


def test_api_paths_are_not_excluded():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    assert not mw._is_excluded("/api/wikis")
    assert not mw._is_excluded("/api/agent/chat")


# ── dispatch short-circuits ──────────────────────────────────────


@pytest.mark.asyncio
async def test_local_mode_bypasses_authentication():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32, local_mode=True)
    response = await mw.dispatch(_request("/api/wikis"), _ok)
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_excluded_path_bypasses_authentication():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    response = await mw.dispatch(_request("/api/health"), _ok)
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_missing_token_is_rejected_with_401():
    """P4b: no token -> 401, regardless of public_read."""
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32, public_read=True)
    response = await mw.dispatch(_request("/api/wikis"), _ok)
    assert response.status_code == 401
    body = response.body.decode()
    assert "auth_required" in body


@pytest.mark.asyncio
async def test_invalid_token_is_rejected_with_401():
    mw = JWTAuthMiddleware(_ok, secret=b"x" * 32)
    req = _request("/api/wikis", headers={"Authorization": "Bearer garbage"})
    response = await mw.dispatch(req, _ok)
    assert response.status_code == 401
    body = response.body.decode()
    assert "invalid_token" in body
