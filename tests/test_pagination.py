from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from clickup_mcp_server.client import clickup_client, parse_response
from clickup_mcp_server.tools import tasks as tasks_mod
from clickup_mcp_server.tools.sprint import _fetch_tasks_by_tags, fetch_all_list_tasks


async def _list_ids() -> list[str]:
    return [str(t["id"]) for t in await fetch_all_list_tasks("901")]


async def _tag_ids() -> list[str]:
    return [t.id for t in await _fetch_tasks_by_tags(["7-committed"])]


BOTH = pytest.mark.parametrize("read", [_list_ids, _tag_ids], ids=["list", "tags"])
Read = Callable[[], Awaitable[list[str]]]


def _page(*ids: str, **fields: object) -> httpx.Response:
    tasks = [{"id": i, "name": i} for i in ids]
    return httpx.Response(200, json={"tasks": tasks, **fields})


def _serve(*pages: httpx.Response) -> AsyncMock:
    return AsyncMock(side_effect=pages)


def _params(get: AsyncMock) -> list[dict[str, str]]:
    return [dict(call.kwargs["params"]) for call in get.call_args_list]


@BOTH
@pytest.mark.asyncio
async def test_reads_to_the_last_page_through_short_and_empty_pages(read: Read) -> None:
    pages = [_page(str(i), last_page=False) for i in range(11)]
    get = _serve(*pages, _page(last_page=False), _page("end", last_page=True))
    with patch.object(clickup_client, "get", get):
        assert await read() == [*(str(i) for i in range(11)), "end"]

    assert [p["page"] for p in _params(get)] == [str(i) for i in range(13)]
    assert all(p["include_closed"] == p["subtasks"] == "true" for p in _params(get))


@BOTH
@pytest.mark.parametrize(
    "bad",
    [
        httpx.Response(200),
        httpx.Response(200, json={"last_page": True}),
        httpx.Response(200, json={"tasks": {"a": 1}, "last_page": True}),
        _page("b", last_page="false"),
        httpx.Response(200, text="<html>maintenance</html>"),
    ],
    ids=["empty-body", "no-tasks", "tasks-not-a-list", "last-page-string", "not-json"],
)
@pytest.mark.asyncio
async def test_a_bad_page_raises_instead_of_returning_a_partial_list(
    read: Read, bad: httpx.Response
) -> None:
    get = _serve(_page("a", last_page=False), bad)
    with (
        patch.object(clickup_client, "get", get),
        pytest.raises(ToolError, match="^ClickUp (returned|sent)"),
    ):
        await read()


@BOTH
@pytest.mark.asyncio
async def test_paging_that_never_ends_raises_at_the_cap(read: Read) -> None:
    get = AsyncMock(return_value=_page("a", last_page=False))
    with (
        patch.object(clickup_client, "get", get),
        pytest.raises(ToolError, match="did not end within 200 pages"),
    ):
        await read()

    assert get.call_count == 200


@pytest.mark.asyncio
async def test_a_list_page_without_last_page_raises() -> None:
    with (
        patch.object(clickup_client, "get", _serve(_page("a"))),
        pytest.raises(ToolError, match="no boolean 'last_page'"),
    ):
        await _list_ids()


@pytest.mark.asyncio
async def test_a_tag_search_without_last_page_ends_at_an_empty_page() -> None:
    get = _serve(_page("a"), _page())
    with patch.object(clickup_client, "get", get):
        assert await _tag_ids() == ["a"]

    assert ("tags[]", "7-committed") in get.call_args.kwargs["params"]


@pytest.mark.parametrize(
    ("tool", "args"), [("get_list_tasks", {"list_id": "901"}), ("search_tasks", {})]
)
@pytest.mark.asyncio
async def test_the_mcp_user_sees_why_a_read_failed(
    tool: str, args: dict[str, object]
) -> None:
    server = MCPServer("test")
    tasks_mod.register_task_tools(server)
    with (
        patch.object(clickup_client, "get", _serve(httpx.Response(200))),
        pytest.raises(ToolError, match="no 'tasks' list"),
    ):
        await server.call_tool(tool, args)


@pytest.mark.asyncio
async def test_get_list_tasks_passes_its_filters_to_every_page() -> None:
    server = MCPServer("test")
    tasks_mod.register_task_tools(server)
    get = _serve(_page("a", last_page=False), _page("b", last_page=True))
    with patch.object(clickup_client, "get", get):
        await server.call_tool(
            "get_list_tasks", {"list_id": "901", "status": "todo", "subtasks": False}
        )

    assert _params(get) == [
        {"statuses[]": "todo", "page": "0"},
        {"statuses[]": "todo", "page": "1"},
    ]


def test_an_empty_body_is_still_accepted_after_a_write() -> None:
    assert parse_response(httpx.Response(200)) == {}
