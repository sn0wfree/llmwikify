"""Unit tests for the OpenAI-compatible endpoint's request helpers.

Covers the single-message body parser and the per-session lock
registry. Response-shape helpers and the SSE stream translator are
covered by ``tests/test_apps_api_openai.py``.
"""

from __future__ import annotations

import asyncio

import pytest

from llmwikify.interfaces.server.http.openai_server import (
    _parse_user_message,
    _SessionLockRegistry,
)

# ── _parse_user_message ──────────────────────────────────────────


def test_parse_single_string_message():
    text, session_id, stream = _parse_user_message(
        {"messages": [{"role": "user", "content": "hello"}]}
    )
    assert text == "hello"
    assert session_id is None
    assert stream is False


def test_parse_forwards_session_id_and_stream_flag():
    text, session_id, stream = _parse_user_message(
        {
            "messages": [{"role": "user", "content": "hi"}],
            "session_id": "s42",
            "stream": True,
        }
    )
    assert text == "hi"
    assert session_id == "s42"
    assert stream is True


def test_parse_stream_defaults_to_false():
    _, _, stream = _parse_user_message(
        {"messages": [{"role": "user", "content": "hi"}], "stream": False}
    )
    assert stream is False


def test_parse_extracts_text_parts_from_vision_format():
    body = {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "describe"},
                    {"type": "image_url", "image_url": {"url": "data:x"}},
                    {"type": "text", "text": "this"},
                ],
            }
        ]
    }
    text, _, _ = _parse_user_message(body)
    assert text == "describe this"


def test_parse_ignores_image_url_parts_entirely():
    body = {
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": "data:x"}},
                    {"type": "text", "text": "only-text"},
                ],
            }
        ]
    }
    text, _, _ = _parse_user_message(body)
    assert text == "only-text"


def test_parse_rejects_missing_or_non_list_messages():
    with pytest.raises(ValueError, match="single user message"):
        _parse_user_message({})
    with pytest.raises(ValueError, match="single user message"):
        _parse_user_message({"messages": "not-a-list"})


def test_parse_rejects_multiple_messages():
    body = {
        "messages": [
            {"role": "user", "content": "a"},
            {"role": "user", "content": "b"},
        ]
    }
    with pytest.raises(ValueError, match="single user message"):
        _parse_user_message(body)


def test_parse_rejects_non_user_roles():
    body = {"messages": [{"role": "assistant", "content": "hi"}]}
    with pytest.raises(ValueError, match="single user message"):
        _parse_user_message(body)


def test_parse_rejects_unsupported_content_types():
    body = {"messages": [{"role": "user", "content": 42}]}
    with pytest.raises(ValueError, match="Invalid content format"):
        _parse_user_message(body)


@pytest.mark.parametrize("content", ["", "   ", "\n\t"])
def test_parse_rejects_empty_content(content):
    body = {"messages": [{"role": "user", "content": content}]}
    with pytest.raises(ValueError, match="Empty message content"):
        _parse_user_message(body)


def test_parse_rejects_vision_format_with_no_text_parts():
    body = {
        "messages": [
            {
                "role": "user",
                "content": [{"type": "image_url", "image_url": {"url": "data:x"}}],
            }
        ]
    }
    with pytest.raises(ValueError, match="Empty message content"):
        _parse_user_message(body)


# ── _SessionLockRegistry ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_lock_for_reuses_the_same_lock_per_session():
    registry = _SessionLockRegistry()
    first = await registry.lock_for("s1")
    second = await registry.lock_for("s1")
    assert first is second


@pytest.mark.asyncio
async def test_lock_for_gives_each_session_its_own_lock():
    registry = _SessionLockRegistry()
    a = await registry.lock_for("s1")
    b = await registry.lock_for("s2")
    assert a is not b


@pytest.mark.asyncio
async def test_lock_for_is_safe_under_concurrent_calls():
    """Two tasks racing for the same key must still share one lock."""
    registry = _SessionLockRegistry()
    locks = await asyncio.gather(*[registry.lock_for("s1") for _ in range(10)])
    assert len({id(lock) for lock in locks}) == 1


@pytest.mark.asyncio
async def test_session_lock_actually_serialises():
    registry = _SessionLockRegistry()
    lock = await registry.lock_for("s1")
    order: list[str] = []

    async def worker(name: str) -> None:
        async with lock:
            order.append(f"{name}-in")
            await asyncio.sleep(0)
            order.append(f"{name}-out")

    await asyncio.gather(worker("a"), worker("b"))
    # Never interleave: whoever gets the lock must finish before the other enters.
    assert order[0].endswith("-in")
    assert order[1].endswith("-out")
    assert order[0][:1] == order[1][:1]
