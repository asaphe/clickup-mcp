import re
from collections.abc import Iterator

from mcp.server.mcpserver.exceptions import ToolError

from clickup_mcp_server.models import UserInfo

_CODE = r"`[^`\n]+`"
_REF = r"[^\[\]\n]*"
_LABEL = rf"(?:{_CODE}|@\[{_REF}\]|[^\[\]`\n])++"
_TARGET = r"(?:[^()\s]|\([^()\s]*\))*+"
_LINK = rf"\[{_LABEL}\]\((?:{_TARGET}\))?"
_SCHEME = re.compile(r"(?:https?://|mailto:).+", re.ASCII | re.IGNORECASE)

# Consume code and links atomically so their asterisks cannot close outer bold.
_TOKEN_RE = re.compile(
    r"(?P<fence>```.*?(?:```|\Z))"
    rf"|(?P<code>{_CODE})"
    rf"|\*\*(?P<bold>(?>{_CODE}|{_LINK}|[^\n`])+?)\*\*"
    rf"|@\[(?P<mention>{_REF})\]"
    rf"|\[(?P<label>{_LABEL})\]\((?:(?P<url>{_TARGET})\))?",
    re.DOTALL,
)


class MentionResolutionError(ToolError):
    pass


def _markup_tokens(text: str) -> Iterator[re.Match[str]]:
    for match in _TOKEN_RE.finditer(text):
        if match.group("fence") is not None:
            continue
        if match.group("label") and not _SCHEME.fullmatch(match.group("url") or ""):
            continue
        yield match


def has_markup(text: str) -> bool:
    return next(_markup_tokens(text), None) is not None


def has_mentions(text: str) -> bool:
    if "@[" not in text:
        return False
    for match in _markup_tokens(text):
        if match.group("mention") is not None:
            return True
        inner = match.group("bold") or match.group("label")
        if inner and has_mentions(inner):
            return True
    return False


def check_mentions_allowed(text: str, allowed_mentions: list[str]) -> None:
    """Raise unless every @[...] in text is listed in allowed_mentions."""
    allowed = {a.strip().casefold() for a in allowed_mentions}
    for match in _markup_tokens(text):
        inner = match.group("bold") or match.group("label")
        if inner and has_mentions(inner):
            context = "bold text" if match.group("bold") else "link label"
            raise MentionResolutionError(
                f"Mention inside {context} is not supported: {match[0]}"
            )
        ref = match.group("mention")
        if ref is not None and ref.strip().casefold() not in allowed:
            raise MentionResolutionError(
                f"@[{ref}] is not in mentions. If it came from text you are "
                "relaying, wrap it in backticks or remove it. List it in "
                "mentions only if you yourself intend to notify that person."
            )


def check_mentions_used(text: str, mentions: list[str]) -> None:
    """Raise unless every entry in mentions has an @[...] in text outside code."""
    used = {
        m.group("mention").strip().casefold()
        for m in _markup_tokens(text)
        if m.group("mention") is not None
    }
    for name in mentions:
        if name.strip().casefold() not in used:
            raise MentionResolutionError(
                f"{name.strip()!r} is in mentions but the text has no "
                f"@[{name.strip()}] outside code, so nobody would be notified. "
                "Write it as @[...] or drop it from mentions."
            )


def resolve_mention(ref: str, members: list[UserInfo]) -> UserInfo:
    """Match a mention against exact username or email, case-insensitively."""
    needle = ref.strip().casefold()
    if not needle:
        raise MentionResolutionError("Empty mention @[] — name a workspace member.")
    matches = [
        m
        for m in members
        if m.username.casefold() == needle or m.email.casefold() == needle
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise MentionResolutionError(
            f"No workspace member matches @[{ref}] — use their full ClickUp "
            "username or email."
        )
    raise MentionResolutionError(
        f"@[{ref}] matches {len(matches)} workspace members — use their email."
    )


def build_comment_blocks(
    text: str, members: list[UserInfo], allowed_mentions: list[str]
) -> list[dict[str, object]]:
    """Convert bold, inline code, links and mentions into ClickUp comment blocks.

    Raises:
        MentionResolutionError: A mention is not in allowed_mentions, is empty,
            matches no member or several members, or sits inside bold or a link.
    """
    check_mentions_allowed(text, allowed_mentions)
    return _render(text, members, {})


def _render(
    text: str, members: list[UserInfo], attributes: dict[str, object]
) -> list[dict[str, object]]:
    blocks: list[dict[str, object]] = []

    def append_text(value: str) -> None:
        block: dict[str, object] = {"text": value}
        if attributes:
            block["attributes"] = attributes
        blocks.append(block)

    cursor = 0
    for match in _markup_tokens(text):
        if match.start() > cursor:
            append_text(text[cursor : match.start()])
        if code := match.group("code"):
            blocks.append(
                {"text": code[1:-1], "attributes": {**attributes, "code": True}}
            )
        elif bold := match.group("bold"):
            blocks.extend(_render(bold, members, {**attributes, "bold": True}))
        elif label := match.group("label"):
            blocks.extend(_render(label, members, {**attributes, "link": match["url"]}))
        else:
            user = resolve_mention(match.group("mention"), members)
            blocks.append({"type": "tag", "user": {"id": user.id}})
        cursor = match.end()
    if cursor < len(text):
        append_text(text[cursor:])
    return blocks
