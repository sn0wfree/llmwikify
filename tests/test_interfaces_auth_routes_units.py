"""Unit tests for the auth routes' helper functions.

The HTTP surface is covered by ``tests/test_interfaces_auth.py``; these
tests pin the helpers that build the identity payload, the token claims
and the effective host.
"""

from types import SimpleNamespace

import pytest

from llmwikify.foundation.auth import _jwt
from llmwikify.interfaces.server.http import auth_routes
from llmwikify.interfaces.server.http.auth_routes import (
    _build_user_claims,
    _known_wiki_ids,
    _resolve_effective_host,
    _user_to_dict,
)


def _request(host="testserver", app_state=None):
    from starlette.requests import Request

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/auth/me",
        "raw_path": b"/api/auth/me",
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("1.2.3.4", 1234),
        "server": (host, 80),
        "app": SimpleNamespace(state=SimpleNamespace(**(app_state or {}))),
    }
    return Request(scope)


def _user(user_id="u1", email="a@b.c", admin=False):
    return SimpleNamespace(id=user_id, email=email, is_first_admin=admin)


# ── _user_to_dict ────────────────────────────────────────────────


def test_user_to_dict_exposes_identity_and_capability():
    claims = _jwt.TokenClaims(
        sub="user:u1", scope="write", wikis=["a", "b"], wgrants={}, exp=1, iat=0
    )
    data = _user_to_dict(_user(email="real@x.y"), claims, local_mode=False)
    assert data["email"] == "real@x.y"
    assert data["is_first_admin"] is False
    assert data["can_edit"] is True
    assert data["wikis"] == ["a", "b"]
    assert data["local_mode"] is False


def test_user_to_dict_read_scope_cannot_edit():
    claims = _jwt.TokenClaims(
        sub="user:u1", scope="read", wikis=[], wgrants={}, exp=1, iat=0
    )
    assert _user_to_dict(_user(), claims, local_mode=False)["can_edit"] is False


def test_user_to_dict_local_mode_masks_the_identity():
    """In local mode the real email must not leak."""
    claims = _jwt.TokenClaims(
        sub="user:u1", scope="write", wikis=["*"], wgrants={}, exp=1, iat=0
    )
    data = _user_to_dict(_user(email="real@x.y"), claims, local_mode=True)
    assert data["email"] == "local@host"
    assert data["is_first_admin"] is True


# ── _known_wiki_ids ──────────────────────────────────────────────


def test_known_wiki_ids_without_a_registry():
    assert _known_wiki_ids(_request()) == []


def test_known_wiki_ids_lists_registered_wikis():
    registry = SimpleNamespace(
        list_wikis=lambda: [SimpleNamespace(wiki_id="a"), SimpleNamespace(wiki_id="b")]
    )
    request = _request(app_state={"wiki_registry": registry})
    assert _known_wiki_ids(request) == ["a", "b"]


def test_known_wiki_ids_swallows_registry_errors():
    def boom():
        raise RuntimeError("registry down")

    request = _request(app_state={"wiki_registry": SimpleNamespace(list_wikis=boom)})
    assert _known_wiki_ids(request) == []


# ── _build_user_claims ───────────────────────────────────────────


def test_admin_claims_carry_the_wildcard(monkeypatch):
    monkeypatch.setattr(
        auth_routes,  # module-level import path used by the helper
        "_known_wiki_ids",
        lambda request: ["a"],
    )
    import llmwikify.foundation.auth as auth_pkg

    monkeypatch.setattr(
        auth_pkg, "snapshot_for_user", lambda uid, known, is_admin=False: (["*"], {}, "write")
    )
    claims = _build_user_claims(_user(admin=True), _request())
    assert claims.wikis == ["*"]
    assert claims.scope == "write"
    assert claims.sub == "user:u1"


def test_non_admin_claims_carry_the_concrete_snapshot(monkeypatch):
    import llmwikify.foundation.auth as auth_pkg

    monkeypatch.setattr(
        auth_pkg,
        "snapshot_for_user",
        lambda uid, known, is_admin=False: (["a"], {"a": "rw"}, "write"),
    )
    claims = _build_user_claims(_user(), _request())
    assert claims.wikis == ["a"]
    assert claims.wgrants == {"a": "rw"}
    assert claims.scope == "write"


def test_pat_scope_acts_as_a_ceiling(monkeypatch):
    """A read-scoped PAT can never widen what the grants allow."""
    import llmwikify.foundation.auth as auth_pkg

    monkeypatch.setattr(
        auth_pkg,
        "snapshot_for_user",
        lambda uid, known, is_admin=False: (["a"], {"a": "rw"}, "write"),
    )
    claims = _build_user_claims(_user(), _request(), scope="read")
    assert claims.scope == "read"


def test_scope_ceiling_keeps_write_when_both_allow_it(monkeypatch):
    import llmwikify.foundation.auth as auth_pkg

    monkeypatch.setattr(
        auth_pkg,
        "snapshot_for_user",
        lambda uid, known, is_admin=False: (["a"], {"a": "rw"}, "write"),
    )
    claims = _build_user_claims(_user(), _request(), scope="write")
    assert claims.scope == "write"


# ── _resolve_effective_host ──────────────────────────────────────


def test_effective_host_prefers_the_request_hostname():
    assert _resolve_effective_host(_request(host="wiki.local")) == "wiki.local"


def test_effective_host_falls_back_to_the_env_host(monkeypatch):
    monkeypatch.setattr(auth_routes, "env_host", lambda: "0.0.0.0")
    request = _request(host="")
    assert _resolve_effective_host(request) == "0.0.0.0"


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "localhost", "::1"]
)
def test_loopback_hosts_are_local_default(host):
    from llmwikify.foundation.auth import is_local_default

    assert is_local_default(host)


def test_non_loopback_host_is_not_local():
    from llmwikify.foundation.auth import is_local_default

    assert not is_local_default("10.0.0.5")
