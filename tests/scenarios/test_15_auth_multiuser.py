# tests/scenarios/test_15_auth_multiuser.py
"""Scenario 15: Multi-user authorization — end to end.

Walks the full admin → user → token → request → revoke flow the way an
operator would: create users, grant read/write per wiki, sign a token
from the live snapshot, then make decisions against it as the live
grant table changes.

No server and no LLM required.
"""

from __future__ import annotations

import pytest

from llmwikify.foundation.auth import (
    GrantRepository,
    TokenClaims,
    UserRepository,
    authorize_request,
    snapshot_for_user,
)

KNOWN_WIKIS = ["research", "trading", "personal"]


@pytest.fixture
def auth_db(tmp_path):
    """A fresh auth.db with an admin and two regular users."""
    path = tmp_path / "auth.db"
    users = UserRepository(db_path=path)
    admin = users.create(email="admin@example.com", is_first_admin=True)
    alice = users.create(email="alice@example.com", is_first_admin=False)
    bob = users.create(email="bob@example.com", is_first_admin=False)
    return path, users, admin, alice, bob


def _token(user_id: str, db_path, *, as_admin: bool = False) -> TokenClaims:
    """Sign a token the way `auth token` does: from the live snapshot."""
    wikis, wgrants, scope = snapshot_for_user(
        user_id, KNOWN_WIKIS, is_admin=as_admin, db_path=db_path
    )
    return TokenClaims.new(
        sub=f"user:{user_id}", scope=scope, wikis=wikis, wgrants=wgrants
    )


def _can(claims: TokenClaims, wiki_id: str, *, write: bool, db_path):
    return authorize_request(
        claims, wiki_id=wiki_id, need_write=write, db_path=db_path
    )


class TestAdminBootstrap:
    """The first admin can reach every wiki immediately."""

    def test_admin_token_covers_all_known_wikis(self, auth_db):
        path, _, admin, _, _ = auth_db
        claims = _token(admin.id, path, as_admin=True)
        assert claims.wikis == ["*"]
        assert claims.wgrants == {}
        assert claims.scope == "write"

    def test_admin_decision_passes_without_a_grant_row(self, auth_db):
        path, _, admin, _, _ = auth_db
        claims = _token(admin.id, path, as_admin=True)
        for wiki in KNOWN_WIKIS:
            assert _can(claims, wiki, write=True, db_path=path).allowed


class TestGrantThenAccess:
    """A grant shows up in the next signed token."""

    def test_user_with_no_grant_is_denied_everywhere(self, auth_db):
        path, _, _, alice, _ = auth_db
        claims = _token(alice.id, path)
        assert claims.wikis == []
        assert claims.scope == "read"
        assert not _can(claims, "research", write=False, db_path=path).allowed

    def test_read_grant_allows_reading_only(self, auth_db):
        path, _, _, alice, _ = auth_db
        GrantRepository(db_path=path).grant("user", alice.id, "research", read=True)
        claims = _token(alice.id, path)

        assert claims.wikis == ["research"]
        assert claims.wgrants == {"research": "r"}
        assert claims.scope == "read"

        assert _can(claims, "research", write=False, db_path=path).allowed
        denied = _can(claims, "research", write=True, db_path=path)
        assert not denied.allowed
        assert denied.code == "forbidden_scope"

    def test_write_grant_allows_reading_and_writing(self, auth_db):
        path, _, _, alice, _ = auth_db
        GrantRepository(db_path=path).grant("user", alice.id, "trading", write=True)
        claims = _token(alice.id, path)

        assert claims.wgrants == {"trading": "rw"}
        assert claims.scope == "write"
        assert _can(claims, "trading", write=True, db_path=path).allowed

    def test_other_wikis_stay_out_of_reach(self, auth_db):
        path, _, _, alice, _ = auth_db
        GrantRepository(db_path=path).grant("user", alice.id, "research", read=True)
        claims = _token(alice.id, path)
        assert not _can(claims, "trading", write=False, db_path=path).allowed


class TestRevokeIsImmediate:
    """D6=A: revoking a grant takes effect on the very next request."""

    def test_revoke_denies_the_same_token(self, auth_db):
        path, _, _, alice, _ = auth_db
        grants = GrantRepository(db_path=path)
        grants.grant("user", alice.id, "research", read=True)
        claims = _token(alice.id, path)
        assert _can(claims, "research", write=False, db_path=path).allowed

        grants.revoke("user", alice.id, "research")

        decision = _can(claims, "research", write=False, db_path=path)
        assert not decision.allowed
        assert decision.status == 403
        assert decision.code == "forbidden_wiki"

    def test_grant_after_signing_is_not_retroactive(self, auth_db):
        """A new grant needs a re-signed token — the snapshot is the ceiling."""
        path, _, _, alice, _ = auth_db
        claims = _token(alice.id, path)  # signs while holding nothing

        GrantRepository(db_path=path).grant("user", alice.id, "research", read=True)

        # live table says yes, snapshot says no
        dead = _can(claims, "research", write=False, db_path=path)
        assert not dead.allowed
        assert "snapshot" in dead.detail.lower() or dead.code == "forbidden_wiki"

        # re-signing picks it up
        fresh = _token(alice.id, path)
        assert _can(fresh, "research", write=False, db_path=path).allowed


class TestGroupGrants:
    """A group grant reaches every member."""

    def test_group_grant_is_expanded_for_members(self, auth_db):
        path, _, _, alice, bob = auth_db
        grants = GrantRepository(db_path=path)
        gid = grants.create_group("analysts")
        grants.add_member(gid, alice.id)
        grants.grant("group", gid, "research", read=True)

        for user in (alice, bob):
            claims = _token(user.id, path)
            allowed = _can(claims, "research", write=False, db_path=path).allowed
            # alice is a member; bob is not
            assert allowed is (user is alice)

    def test_removing_a_member_revokes_access(self, auth_db):
        path, _, _, alice, _ = auth_db
        grants = GrantRepository(db_path=path)
        gid = grants.create_group("analysts")
        grants.add_member(gid, alice.id)
        grants.grant("group", gid, "research", read=True)
        claims = _token(alice.id, path)
        assert _can(claims, "research", write=False, db_path=path).allowed

        grants.remove_member(gid, alice.id)

        assert not _can(claims, "research", write=False, db_path=path).allowed


class TestDisableUser:
    """Disabling an account kills its tokens without deleting them."""

    def test_disabled_user_gets_401(self, auth_db):
        path, users, _, alice, _ = auth_db
        GrantRepository(db_path=path).grant("user", alice.id, "research", read=True)
        claims = _token(alice.id, path)
        assert _can(claims, "research", write=False, db_path=path).allowed

        users.disable(alice.id)

        decision = _can(claims, "research", write=False, db_path=path)
        assert not decision.allowed
        assert decision.status == 401
        assert decision.code == "user_disabled"

    def test_enabling_restores_access(self, auth_db):
        path, users, _, alice, _ = auth_db
        GrantRepository(db_path=path).grant("user", alice.id, "research", read=True)
        claims = _token(alice.id, path)
        users.disable(alice.id)
        users.enable(alice.id)
        assert _can(claims, "research", write=False, db_path=path).allowed


class TestDeletedUser:
    """A token for a deleted account dies with the account."""

    def test_missing_user_gets_401(self, auth_db):
        path, users, _, alice, _ = auth_db
        GrantRepository(db_path=path).grant("user", alice.id, "research", read=True)
        claims = _token(alice.id, path)

        conn = users._connect()
        conn.execute("DELETE FROM users WHERE id = ?", (alice.id,))
        conn.commit()

        decision = _can(claims, "research", write=False, db_path=path)
        assert not decision.allowed
        assert decision.status == 401
        assert decision.code == "user_not_found"


class TestWildcardGrant:
    """A `*` grant widens the live bound but not an already-signed snapshot."""

    def test_wildcard_is_expanded_at_signing_time(self, auth_db):
        path, _, _, alice, _ = auth_db
        GrantRepository(db_path=path).grant("user", alice.id, "*", read=True)

        claims = _token(alice.id, path)
        # snapshots never store the wildcard — it is expanded to concrete ids
        assert "*" not in claims.wgrants
        assert set(claims.wgrants) == set(KNOWN_WIKIS)
        for wiki in KNOWN_WIKIS:
            assert _can(claims, wiki, write=False, db_path=path).allowed

    def test_a_wiki_created_after_signing_needs_a_re_signed_token(self, auth_db):
        """Q3: the live wildcard row allows it, the snapshot does not."""
        path, _, _, alice, _ = auth_db
        grants = GrantRepository(db_path=path)
        grants.grant("user", alice.id, "*", read=True)
        claims = _token(alice.id, path)

        # the live bound does cover the new wiki …
        assert grants.effective(alice.id, "brand-new") == (True, False)
        # … but the token snapshot was expanded before it existed
        denied = _can(claims, "brand-new", write=False, db_path=path)
        assert not denied.allowed
        assert denied.code == "forbidden_wiki"

        # re-signing with the new wiki known picks it up
        wikis, wgrants, scope = snapshot_for_user(
            alice.id, [*KNOWN_WIKIS, "brand-new"], is_admin=False, db_path=path
        )
        fresh = TokenClaims.new(
            sub=f"user:{alice.id}", scope=scope, wikis=wikis, wgrants=wgrants
        )
        assert _can(fresh, "brand-new", write=False, db_path=path).allowed
