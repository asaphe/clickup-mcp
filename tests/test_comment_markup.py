import pytest
from mcp.server.mcpserver.exceptions import ToolError

from clickup_mcp_server.comment_markup import (
    MentionResolutionError,
    build_comment_blocks,
    check_mentions_allowed,
    check_mentions_used,
    has_markup,
    has_mentions,
)
from clickup_mcp_server.models import UserInfo

MEMBERS = [
    UserInfo(id=1, username="Jordan Example", email="jordan.e@example.com"),
    UserInfo(id=2, username="Jordan Sample", email="jordan.s@example.com"),
    UserInfo(id=3, username="Casey Test", email="casey@example.com"),
    UserInfo(id=4, username="Casey Test", email="casey.t2@example.com"),
]


ALL_REFS = [
    "Jordan Example",
    "JORDAN.S@EXAMPLE.COM",
    "Jordan",
    "Casey Test",
    "Nobody Here",
    " ",
]


def _build(text: str, members: list[UserInfo]) -> list[dict[str, object]]:
    return build_comment_blocks(text, members, ALL_REFS)


def test_plain_text_has_no_markup() -> None:
    assert not has_markup("[adr-draft] a * b @ c [d]")


def test_resolution_error_is_a_tool_error() -> None:
    assert issubclass(MentionResolutionError, ToolError)


def test_bold_and_mention_become_blocks_in_order() -> None:
    blocks = _build("@[Jordan Example] re: **My position:** no.\n", MEMBERS)
    assert blocks == [
        {"type": "tag", "user": {"id": 1}},
        {"text": " re: "},
        {"text": "My position:", "attributes": {"bold": True}},
        {"text": " no.\n"},
    ]


def test_mention_matches_email_case_insensitively() -> None:
    blocks = _build("cc @[JORDAN.S@EXAMPLE.COM]", MEMBERS)
    assert blocks[-1] == {"type": "tag", "user": {"id": 2}}


def test_partial_name_is_rejected_not_guessed() -> None:
    with pytest.raises(MentionResolutionError, match="No workspace member"):
        _build("@[Jordan] hi", MEMBERS)


def test_duplicate_username_is_rejected() -> None:
    with pytest.raises(MentionResolutionError, match="matches 2"):
        _build("@[Casey Test] hi", MEMBERS)


def test_bold_does_not_span_lines() -> None:
    assert not has_markup("**a\nb**")


def test_unclosed_fence_is_code_to_the_end() -> None:
    assert _build("```\nf(**a, **b)\n", MEMBERS) == [{"text": "```\nf(**a, **b)\n"}]


def test_pasted_code_is_left_literal() -> None:
    code = "    return f(*args, **kwargs)\n    g(**opts)\n"
    assert not has_markup(code)
    assert has_markup("use `a**b**c` here")
    assert not has_markup("```\nf(**a, **b)\n```")


def test_markup_outside_code_still_renders() -> None:
    blocks = _build("`x**y**` and **z**", MEMBERS)
    assert blocks == [
        {"text": "x**y**", "attributes": {"code": True}},
        {"text": " and "},
        {"text": "z", "attributes": {"bold": True}},
    ]


def test_mention_inside_bold_is_rejected() -> None:
    with pytest.raises(MentionResolutionError, match="inside bold"):
        _build("**cc @[Nobody Here]** please", MEMBERS)


def test_empty_mention_is_rejected_even_when_a_member_has_no_email() -> None:
    members = [UserInfo(id=9, username="No Email", email="")]
    with pytest.raises(MentionResolutionError, match="Empty mention"):
        _build("@[ ] hi", members)


def test_has_mentions_ignores_bold_only() -> None:
    assert not has_mentions("**bold** only")
    assert has_mentions("**bold** and @[Casey Test]")


def test_unlisted_mention_is_rejected_before_lookup() -> None:
    with pytest.raises(MentionResolutionError, match="not in mentions"):
        build_comment_blocks("cc @[Jordan Example]", MEMBERS, [])


def test_listed_mention_matches_case_and_space_insensitively() -> None:
    blocks = build_comment_blocks(
        "cc @[Jordan Example]", MEMBERS, ["  jordan example "]
    )
    assert blocks[-1] == {"type": "tag", "user": {"id": 1}}


def test_one_unlisted_mention_fails_the_whole_comment() -> None:
    with pytest.raises(MentionResolutionError, match=r"@\[Jordan Sample\] is not in"):
        build_comment_blocks(
            "@[Jordan Example] and @[Jordan Sample]", MEMBERS, ["Jordan Example"]
        )


def test_code_hides_bold_delimiters() -> None:
    assert _build("**a `b** c`", []) == [
        {"text": "**a "},
        {"text": "b** c", "attributes": {"code": True}},
    ]
    assert has_markup("**run `@[x]`**")


def test_unclosed_mentions_scan_in_linear_time() -> None:
    import time

    start = time.perf_counter()
    assert not has_markup("@[" * 40000)
    assert time.perf_counter() - start < 2


def test_bold_with_code_does_not_pair_with_next_bold() -> None:
    blocks = _build("**Root cause: `cfg` drift** fixed. **Next:** deploy", MEMBERS)
    assert blocks == [
        {"text": "Root cause: ", "attributes": {"bold": True}},
        {"text": "cfg", "attributes": {"bold": True, "code": True}},
        {"text": " drift", "attributes": {"bold": True}},
        {"text": " fixed. "},
        {"text": "Next:", "attributes": {"bold": True}},
        {"text": " deploy"},
    ]


def test_mention_between_bold_spans_with_code_renders() -> None:
    blocks = _build("**see `x` now** cc @[Casey Test] **done**", MEMBERS[2:3])
    assert blocks == [
        {"text": "see ", "attributes": {"bold": True}},
        {"text": "x", "attributes": {"bold": True, "code": True}},
        {"text": " now", "attributes": {"bold": True}},
        {"text": " cc "},
        {"type": "tag", "user": {"id": 3}},
        {"text": " "},
        {"text": "done", "attributes": {"bold": True}},
    ]


def test_mention_inside_bold_with_code_is_rejected() -> None:
    assert has_markup("**see `x` @[Casey Test]**")
    with pytest.raises(MentionResolutionError, match="inside bold"):
        _build("**see `x` @[Casey Test]**", MEMBERS)


def test_mention_in_code_inside_bold_with_code_stays_literal() -> None:
    text = "**run `@[x]` now `y`**"
    assert not has_mentions(text)
    assert build_comment_blocks(text, [], [])[1] == {
        "text": "@[x]",
        "attributes": {"bold": True, "code": True},
    }


def test_listed_mention_missing_from_text_is_rejected() -> None:
    with pytest.raises(MentionResolutionError, match="nobody would be notified"):
        check_mentions_used("@Casey Test please look", ["Casey Test"])


def test_listed_mention_only_in_code_is_rejected() -> None:
    with pytest.raises(MentionResolutionError, match="nobody would be notified"):
        check_mentions_used("run `@[Casey Test]`", ["Casey Test"])


def test_listed_mentions_present_pass_case_insensitively() -> None:
    check_mentions_used(
        "cc @[Casey Test] and @[JORDAN.S@EXAMPLE.COM]",
        [" casey test", "jordan.s@example.com"],
    )


def test_bold_with_code_scans_in_linear_time() -> None:
    import time

    start = time.perf_counter()
    assert build_comment_blocks("**`" * 40000, [], [])
    assert not has_markup("**a`" + "x" * 200000)
    assert time.perf_counter() - start < 2


@pytest.mark.parametrize(
    ("markup", "attributes"),
    [
        ("`x`", {"code": True}),
        ("[x](http://example.org/a_(b)/c)", {"link": "http://example.org/a_(b)/c"}),
        (
            "[**x**](mailto:x@example.org)",
            {"link": "mailto:x@example.org", "bold": True},
        ),
        ("[`x`](https://example.org)", {"link": "https://example.org", "code": True}),
        ("**[x](https://example.org)**", {"bold": True, "link": "https://example.org"}),
        (
            "**[**x**](https://example.org)**",
            {"bold": True, "link": "https://example.org"},
        ),
    ],
)
def test_inline_markup_preserves_surrounding_text(
    markup: str, attributes: dict[str, object]
) -> None:
    assert _build(f"π\t {markup}!\r\n", []) == [
        {"text": "π\t "},
        {"text": "x", "attributes": attributes},
        {"text": "!\r\n"},
    ]


def test_mention_split_by_bold_is_still_a_mention() -> None:
    with pytest.raises(MentionResolutionError):
        check_mentions_allowed("**a @[Case**y Test]", [])


def test_mentions_next_to_links_with_asterisks_scan_in_linear_time() -> None:
    import time

    start = time.perf_counter()
    with pytest.raises(MentionResolutionError, match="inside bold text"):
        check_mentions_allowed("@[x](http://a****)" * 2777, ["x"])
    assert time.perf_counter() - start < 2


def test_mention_in_a_non_link_target_is_still_a_mention() -> None:
    text = "[adr-draft](@[Casey Test])"
    with pytest.raises(MentionResolutionError, match="is not in mentions"):
        check_mentions_allowed(text, [])
    check_mentions_used(text, ["Casey Test"])


@pytest.mark.parametrize("suffix", ["(x)", "(https://example.org)"])
def test_mention_takes_precedence_over_link(suffix: str) -> None:
    member = UserInfo(id=1, username="x", email="")
    assert build_comment_blocks(f"@[x]{suffix}", [member], ["x"]) == [
        {"type": "tag", "user": {"id": 1}},
        {"text": suffix},
    ]


@pytest.mark.parametrize(
    ("text", "context"),
    [
        ("**run `make` @[x]**", "bold text"),
        ("[see @[x]](https://example.org)", "link label"),
    ],
)
def test_nested_mention_reports_the_span(text: str, context: str) -> None:
    with pytest.raises(MentionResolutionError) as error:
        build_comment_blocks(text, [], ["x"])
    assert str(error.value) == f"Mention inside {context} is not supported: {text}"
