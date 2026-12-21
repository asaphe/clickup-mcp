import asyncio
import re
import time
from datetime import UTC, datetime

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from clickup_mcp_server.client import clickup_client, parse_response
from clickup_mcp_server.config import settings
from clickup_mcp_server.models import (
    SprintInfo,
    TaskSummary,
    compact_json,
    map_task_summary,
)
from clickup_mcp_server.tools.workspace import get_current_user_cached

_SPRINT_NUMBER_RE = re.compile(r"Sprint\s+(\d+)", re.IGNORECASE)
# ClickUp serves 100 tasks per page, so this bounds a list or tag search at ~20k tasks.
_MAX_PAGES = 200
SPRINT_TAG_SUFFIXES = ("committed", "suggest", "spillover")

_sprint_task: asyncio.Task[SprintInfo] | None = None


def extract_sprint_number(sprint_name: str) -> str | None:
    match = _SPRINT_NUMBER_RE.search(sprint_name)
    return match.group(1) if match else None


async def fetch_all_list_tasks(
    list_id: str,
    *,
    include_closed: bool = True,
    subtasks: bool = True,
    status: str | None = None,
) -> list[dict[str, object]]:
    """Fetch every task in a list, or raise; never return a partial list.

    Only `last_page` ends the read: a page can be short while more remain.
    """
    base_params: dict[str, str] = {}
    if subtasks:
        base_params["subtasks"] = "true"
    if include_closed:
        base_params["include_closed"] = "true"
    if status:
        base_params["statuses[]"] = status

    tasks: list[dict[str, object]] = []
    for page in range(_MAX_PAGES):
        response = await clickup_client.get(
            f"/list/{list_id}/task", params={**base_params, "page": str(page)}
        )
        data = parse_response(response)
        tasks_raw = data.get("tasks")
        if not isinstance(tasks_raw, list):
            raise ToolError(
                f"ClickUp returned no 'tasks' list for list {list_id} on page {page}"
            )
        tasks.extend(t for t in tasks_raw if isinstance(t, dict))

        last_page = data.get("last_page")
        if not isinstance(last_page, bool):
            raise ToolError(
                f"ClickUp sent no boolean 'last_page' for list {list_id} on page {page}, "
                "so the list may be incomplete"
            )
        if last_page:
            return tasks

    raise ToolError(f"List {list_id} did not end within {_MAX_PAGES} pages")


async def _fetch_tasks_by_tags(tags: list[str]) -> list[TaskSummary]:
    tasks: list[TaskSummary] = []
    for page in range(_MAX_PAGES):
        params: list[tuple[str, str]] = [
            ("page", str(page)),
            ("subtasks", "true"),
            ("include_closed", "true"),
        ]
        for tag in tags:
            params.append(("tags[]", tag))

        response = await clickup_client.get(
            f"/team/{settings.workspace_id}/task",
            params=params,
        )
        data = parse_response(response)
        tasks_raw = data.get("tasks")
        if not isinstance(tasks_raw, list):
            raise ToolError(
                f"ClickUp returned no 'tasks' list for tags {', '.join(tags)} "
                f"on page {page}"
            )
        tasks.extend(map_task_summary(t) for t in tasks_raw if isinstance(t, dict))
        last_page = data.get("last_page")
        if last_page is not None and not isinstance(last_page, bool):
            raise ToolError(
                f"ClickUp sent a non-boolean 'last_page' for tags {', '.join(tags)} "
                f"on page {page}"
            )
        # ClickUp's API spec does not list `last_page` here, so without it an empty page is the end.
        if last_page or (last_page is None and not tasks_raw):
            return tasks

    raise ToolError(
        f"The search for tags {', '.join(tags)} did not end within {_MAX_PAGES} pages"
    )


async def _fetch_sprint() -> SprintInfo:
    if not settings.development_space_id:
        raise ToolError(
            "DEVELOPMENT_SPACE_ID is not configured. Set it to use sprint detection."
        )
    if not settings.sprints_folder_id:
        raise ToolError(
            "SPRINTS_FOLDER_ID is not configured. Set it to use sprint detection."
        )

    response = await clickup_client.get(
        f"/space/{settings.development_space_id}/folder"
    )
    data = parse_response(response)

    now_ms = int(time.time() * 1000)
    sprints_folder = None

    folders_raw = data.get("folders", [])
    if not isinstance(folders_raw, list):
        raise TypeError("Unexpected /space folder response format")
    for folder in folders_raw:
        if not isinstance(folder, dict):
            continue
        if str(folder.get("id")) == settings.sprints_folder_id:
            sprints_folder = folder
            break

    if not sprints_folder:
        raise ToolError(f"Sprints folder {settings.sprints_folder_id} not found")

    best_list = None
    best_start = 0

    for lst in sprints_folder.get("lists", []):
        if not isinstance(lst, dict):
            continue
        start = lst.get("start_date")
        end = lst.get("due_date")
        if not start or not end:
            continue
        start_ms = int(start)
        end_ms = int(end)

        if start_ms <= now_ms <= end_ms and start_ms > best_start:
            best_list = lst
            best_start = start_ms

    if not best_list:
        all_lists = sprints_folder.get("lists", [])
        if isinstance(all_lists, list) and all_lists:
            future_lists = [
                lst
                for lst in all_lists
                if isinstance(lst, dict)
                and lst.get("start_date")
                and int(lst["start_date"]) > now_ms
            ]
            if future_lists:
                future_lists.sort(key=lambda x: int(x["start_date"]))
                best_list = future_lists[0]
            else:
                past_lists = [
                    lst
                    for lst in all_lists
                    if isinstance(lst, dict)
                    and lst.get("due_date")
                    and lst.get("start_date")
                ]
                if past_lists:
                    past_lists.sort(key=lambda x: int(x["due_date"]), reverse=True)
                    best_list = past_lists[0]

    if (
        not best_list
        or not best_list.get("start_date")
        or not best_list.get("due_date")
    ):
        raise ToolError("No sprint lists found in sprints folder")

    start_dt = datetime.fromtimestamp(int(best_list["start_date"]) / 1000, tz=UTC)
    end_dt = datetime.fromtimestamp(int(best_list["due_date"]) / 1000, tz=UTC)

    return SprintInfo(
        list_id=str(best_list["id"]),
        name=str(best_list.get("name", "")),
        start_date=start_dt.strftime("%Y-%m-%d"),
        end_date=end_dt.strftime("%Y-%m-%d"),
    )


async def get_current_sprint_cached() -> SprintInfo:
    global _sprint_task
    if _sprint_task is None:
        _sprint_task = asyncio.create_task(_fetch_sprint())
    try:
        return await asyncio.shield(_sprint_task)
    except Exception:
        _sprint_task = None
        raise


def register_sprint_tools(server: MCPServer) -> None:
    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        )
    )
    async def get_current_sprint() -> str:
        """Get the current sprint's info (list ID, name, date range).

        Auto-detected by date. Cached per session — use refresh_sprint_cache if
        the sprint rolled over.

        Requires DEVELOPMENT_SPACE_ID and SPRINTS_FOLDER_ID to be configured.
        """
        sprint = await get_current_sprint_cached()
        return compact_json(sprint)

    @server.tool(
        annotations=ToolAnnotations(
            idempotent_hint=True,
            open_world_hint=False,
        )
    )
    async def refresh_sprint_cache() -> str:
        """Clear and re-fetch the cached sprint info.

        Use when a sprint rolls over mid-session or if get_current_sprint
        returns stale data.
        """
        global _sprint_task
        _sprint_task = None
        sprint = await get_current_sprint_cached()
        return compact_json(sprint)

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=True,
            open_world_hint=False,
        )
    )
    async def get_sprint_tasks(
        assignee: str | None = None,
        status: str | None = None,
    ) -> str:
        """List tasks in the current sprint, optionally filtered.

        Includes tasks directly in the sprint list and tasks tagged for the sprint.

        Args:
            assignee: Filter by assignee. Use "me" for the current user, or a username.
            status: Filter by status (e.g., "in progress", "done", "todo").
        """
        sprint = await get_current_sprint_cached()
        list_tasks: list[TaskSummary] = [
            map_task_summary(t) for t in await fetch_all_list_tasks(sprint.list_id)
        ]

        sprint_num = extract_sprint_number(sprint.name)
        if sprint_num:
            tags = [f"{sprint_num}-{suffix}" for suffix in SPRINT_TAG_SUFFIXES]
            tagged_tasks = await _fetch_tasks_by_tags(tags)
            seen_ids = {t.id for t in list_tasks}
            for task in tagged_tasks:
                if task.id not in seen_ids:
                    list_tasks.append(task)
                    seen_ids.add(task.id)

        if assignee:
            target = assignee.lower()
            if target == "me":
                user = await get_current_user_cached()
                target = user.username.lower()
            list_tasks = [
                t for t in list_tasks if any(a.lower() == target for a in t.assignees)
            ]

        if status:
            status_lower = status.lower()
            list_tasks = [
                task for task in list_tasks if task.status.lower() == status_lower
            ]

        result = {
            "sprint": sprint.name,
            "total": len(list_tasks),
            "tasks": [t.model_dump(exclude_none=True) for t in list_tasks],
        }
        return compact_json(result)
