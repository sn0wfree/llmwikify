"""Unit tests for the text-mode tool-call parser.

Models that cannot emit structured tool calls wrap them in text:
``[TOOL_CALL] {tool => "...", args => {...}} [/TOOL_CALL]`` (llmwikify
style) or ``<minimax:tool_call><invoke .../></minimax:tool_call>``
(MiniMax style). The blocks may also straddle stream chunks.
"""

from __future__ import annotations

import json

import pytest

from llmwikify.apps.chat.agent.text_mode_tool import (
    TextModeParser,
    _extract_args_block,
    _normalize_tool_name,
    _unquote,
    parse_minimax_tool_call,
    parse_perl_args,
    parse_text_tool_call,
)

# ── _unquote ─────────────────────────────────────────────────────


def test_unquote_strips_a_single_layer_of_double_quotes():
    assert _unquote('"value"') == "value"


def test_unquote_strips_a_single_layer_of_single_quotes():
    assert _unquote("'value'") == "value"


def test_unquote_leaves_unquoted_text_alone():
    assert _unquote("value") == "value"


def test_unquote_strips_only_one_layer():
    assert _unquote('""value""') == '"value"'


def test_unquote_keeps_mismatched_quotes():
    assert _unquote('"value') == '"value'
    assert _unquote("'value\"") == "'value\""


def test_unquote_leaves_short_strings_alone():
    assert _unquote('"') == '"'


# ── parse_perl_args ──────────────────────────────────────────────


def test_parse_perl_args_reads_arrow_pairs():
    out = parse_perl_args('{tool => "wiki_read_page", page_name => "overview"}')
    assert out == {"tool": "wiki_read_page", "page_name": "overview"}


def test_parse_perl_args_reads_dashed_pairs():
    assert parse_perl_args('--page_name "overview"') == {"page_name": "overview"}


def test_parse_perl_args_handles_a_single_pair_without_braces():
    assert parse_perl_args('tool => "x"') == {"tool": "x"}


def test_parse_perl_args_unquotes_values():
    out = parse_perl_args('{a => "1", b => \'2\', c => 3}')
    assert out == {"a": "1", "b": "2", "c": "3"}


def test_parse_perl_args_accepts_unquoted_keys():
    assert parse_perl_args('{page_name => "overview"}') == {"page_name": "overview"}


def test_parse_perl_args_splits_on_commas():
    out = parse_perl_args('{a => "1", b => "2"}')
    assert out == {"a": "1", "b": "2"}


def test_parse_perl_args_ignores_empty_parts():
    assert parse_perl_args('{a => "1", , b => "2"}') == {"a": "1", "b": "2"}


def test_parse_perl_args_on_empty_input():
    assert parse_perl_args("") == {}
    assert parse_perl_args("{}") == {}


def test_parse_perl_args_keeps_the_last_value_for_a_repeated_key():
    assert parse_perl_args('{a => "1", a => "2"}') == {"a": "2"}


# ── _extract_args_block ──────────────────────────────────────────


def test_extract_args_block_parses_the_inner_hash():
    body = 'tool => "wiki_read_page", args => { --page_name "overview" }'
    assert _extract_args_block(body) == {"page_name": "overview"}


def test_extract_args_block_returns_empty_without_an_args_section():
    assert _extract_args_block('tool => "wiki_read_page"') == {}


def test_extract_args_block_counts_nested_braces():
    """A brace inside a string value does not end the block early."""
    body = 'tool => "x", args => { --cfg "{\\"a\\": 1}" }'
    out = _extract_args_block(body)
    # `_unquote` strips the surrounding quotes only — escape sequences
    # inside the value are left as-is.
    assert out["cfg"] == '{\\"a\\": 1}'


def test_extract_args_block_ignores_braces_inside_strings():
    body = 'tool => "x", args => { --note "a } b", --other "c" }'
    out = _extract_args_block(body)
    assert out["note"] == "a } b"
    assert out["other"] == "c"


def test_extract_args_block_handles_escaped_quotes_inside_strings():
    body = 'tool => "x", args => { --note "a \\" } b", --other "c" }'
    out = _extract_args_block(body)
    assert out["other"] == "c"


def test_extract_args_block_returns_empty_for_an_unterminated_block():
    assert _extract_args_block('tool => "x", args => { --a "b"') == {}


# ── _normalize_tool_name ─────────────────────────────────────────


def test_normalize_tool_name_maps_the_compound_alias():
    assert _normalize_tool_name("autoresearch_compound") == "autoresearch_compound_run"


def test_normalize_tool_name_leaves_other_names_alone():
    assert _normalize_tool_name("wiki_search") == "wiki_search"


# ── parse_minimax_tool_call ──────────────────────────────────────


def test_parse_minimax_tool_call_reads_invoke_parameters():
    body = (
        '<invoke name="wiki_search">'
        '<parameter name="query">gold mining</parameter>'
        "</invoke>"
    )
    assert parse_minimax_tool_call(body) == ("wiki_search", {"query": "gold mining"})


def test_parse_minimax_tool_call_maps_topic_to_question():
    body = (
        '<invoke name="autoresearch_compound">'
        '<parameter name="topic">gold</parameter>'
        "</invoke>"
    )
    name, args = parse_minimax_tool_call(body)
    assert name == "autoresearch_compound_run"
    assert args["question"] == "gold"
    assert args["topic"] == "gold"


def test_parse_minimax_tool_call_keeps_an_explicit_question():
    body = (
        '<invoke name="autoresearch_compound">'
        '<parameter name="question">gold</parameter>'
        '<parameter name="topic">ignored</parameter>'
        "</invoke>"
    )
    _, args = parse_minimax_tool_call(body)
    assert args["question"] == "gold"


def test_parse_minimax_tool_call_returns_none_without_an_invoke():
    assert parse_minimax_tool_call("just prose") is None


# ── parse_text_tool_call ─────────────────────────────────────────


def test_parse_text_tool_call_reads_the_tool_and_args_block():
    body = 'tool => "wiki_read_page", args => { --page_name "overview" }'
    assert parse_text_tool_call(body) == ("wiki_read_page", {"page_name": "overview"})


def test_parse_text_tool_call_prefers_the_minimax_form():
    body = (
        'tool => "ignored", args => { --x "1" } '
        '<invoke name="wiki_search"><parameter name="q">v</parameter></invoke>'
    )
    name, args = parse_text_tool_call(body)
    assert name == "wiki_search"
    assert args == {"q": "v"}


def test_parse_text_tool_call_returns_none_for_plain_prose():
    assert parse_text_tool_call("just a normal answer") is None


def test_parse_text_tool_call_handles_a_tool_without_args():
    assert parse_text_tool_call('tool => "wiki_list"') == ("wiki_list", {})


# ── TextModeParser ───────────────────────────────────────────────


async def _feed(parser: TextModeParser, *chunks: str) -> list[dict]:
    events: list[dict] = []
    for chunk in chunks:
        async for event in parser.feed({"type": "content", "text": chunk}):
            events.append(event)
    return events


@pytest.mark.asyncio
async def test_parser_emits_the_prefix_as_content_then_the_tool_call():
    parser = TextModeParser()
    events = await _feed(
        parser,
        'before [TOOL_CALL] {tool => "wiki_read_page", args => { --page_name "p" }} [/TOOL_CALL] after',
    )
    assert events[0] == {"type": "content", "text": "before "}
    assert events[1]["type"] == "tool_call"
    assert events[1]["tool"] == "wiki_read_page"
    assert json.loads(events[1]["args"]) == {"page_name": "p"}
    # Text after the block stays buffered until the next event or flush().
    assert parser.flush() == [{"type": "content", "text": " after"}]


@pytest.mark.asyncio
async def test_parser_reassembles_a_block_split_across_chunks():
    parser = TextModeParser()
    events = await _feed(
        parser,
        "[TOOL_CALL] {tool => ",
        '"wiki_read_page", args => ',
        '{ --page_name "p" }} [/TOOL_CALL]',
    )
    tool_events = [e for e in events if e["type"] == "tool_call"]
    assert len(tool_events) == 1
    assert tool_events[0]["tool"] == "wiki_read_page"
    assert json.loads(tool_events[0]["args"]) == {"page_name": "p"}


@pytest.mark.asyncio
async def test_parser_parses_the_minimax_wrapper():
    parser = TextModeParser()
    events = await _feed(
        parser,
        '<minimax:tool_call><invoke name="wiki_search">'
        '<parameter name="q">gold</parameter></invoke></minimax:tool_call>',
    )
    tool_events = [e for e in events if e["type"] == "tool_call"]
    assert tool_events[0]["tool"] == "wiki_search"
    assert json.loads(tool_events[0]["args"]) == {"q": "gold"}


@pytest.mark.asyncio
async def test_parser_passes_an_unparsable_block_through_as_content():
    parser = TextModeParser()
    events = await _feed(parser, "[TOOL_CALL] not a real tool call [/TOOL_CALL]")
    assert all(e["type"] == "content" for e in events)
    assert "not a real tool call" in events[0]["text"]


@pytest.mark.asyncio
async def test_parser_flushes_an_unterminated_block_as_content():
    parser = TextModeParser()
    events = await _feed(parser, "[TOOL_CALL] {tool => ")
    assert events == []
    tail = parser.flush()
    assert tail == [{"type": "content", "text": "[TOOL_CALL] {tool => "}]
    # the buffer is empty afterwards
    assert parser.flush() == []


@pytest.mark.asyncio
async def test_parser_flushes_the_buffer_before_a_non_content_event():
    parser = TextModeParser()
    await _feed(parser, "partial text")
    events: list[dict] = []
    async for event in parser.feed({"type": "done"}):
        events.append(event)
    assert events[0] == {"type": "content", "text": "partial text"}
    assert events[1] == {"type": "done"}


@pytest.mark.asyncio
async def test_parser_reset_drops_the_buffer():
    parser = TextModeParser()
    await _feed(parser, "partial text")
    parser.reset()
    assert parser.flush() == []
