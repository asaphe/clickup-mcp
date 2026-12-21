# ClickUp MCP Server

A [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) server that connects Claude Code and Claude Desktop to ClickUp. Provides task management, sprint tracking, reporting, workspace navigation, and Doc creation through 28 tools.

## Features

- **Task management** — create, update, search, and bulk-edit tasks
- **Sprint tracking** — auto-detect current sprint, list sprint tasks, filter by assignee/status
- **Reporting** — sprint reports with at-risk detection, PR link extraction, status summaries
- **Workspace navigation** — browse spaces, folders, lists; resolve custom task IDs
- **Comments** — read and write task comments
- **Docs** — create a native ClickUp Doc with real markdown tables/headers, unlike a task description

## Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (`brew install uv`)
- A ClickUp personal API token

## Quick Start

```bash
uv tool install "clickup-mcp-server @ git+https://github.com/asaphe/clickup-mcp.git"
clickup-mcp-server setup --code
```

The setup script walks you through:
1. Token retrieval (1Password integration or manual paste)
2. Workspace configuration (workspace ID required, sprint/team IDs optional)
3. Client registration (Claude Code, Claude Desktop, or both)
4. Automatic restart of Claude Desktop if running

To configure Claude Desktop instead, run:

```bash
clickup-mcp-server setup --desktop
```

To configure both clients:

```bash
clickup-mcp-server setup --both
```

### Alternative: Run from a Local Clone

Use this flow when you want to hack on the server itself:

```bash
git clone https://github.com/asaphe/clickup-mcp.git
cd clickup-mcp
uv sync --dev
uv tool install --editable .
python3 setup_mcp.py
```

This uses the same setup wizard, but runs it from the repo root layout used by this public package.
Run `uv tool install --editable .` first: the setup wizard only installs
`clickup-mcp-server` via `uv tool install` when it isn't already on your PATH,
so an editable install done beforehand is preserved instead of being replaced
by the published GitHub version.

## Configuration

All configuration is via environment variables. Only `CLICKUP_API_TOKEN` and `WORKSPACE_ID` are required — the rest enable optional features.

### Required

| Variable | Description |
|----------|-------------|
| `CLICKUP_API_TOKEN` | Personal API token from https://app.clickup.com/settings/apps |
| `WORKSPACE_ID` | Your ClickUp workspace (team) ID |

### Optional — Sprint Detection

| Variable | Description |
|----------|-------------|
| `DEVELOPMENT_SPACE_ID` | Space ID containing your sprints. Required for sprint tools. |
| `SPRINTS_FOLDER_ID` | Folder ID within the space that holds sprint lists. Required for sprint tools. |

### Optional — Team Labels

| Variable | Description |
|----------|-------------|
| `COMPONENT_TEAM_FIELD_ID` | Custom field ID for Component/Team labels. With `DEVELOPMENT_SPACE_ID`, required to resolve team names. |
| `CLICKUP_TEAM_LABELS` | Optional JSON mapping of alias names to label IDs (see below) |

Team names are the field's live labels, read from ClickUp on every team write, lowercased with spaces as hyphens (the label `Platform Team` is passed as `platform-team`). `list_teams` shows the names. The `team` parameter is accepted by `create_task`, `create_sprint_task`, `update_task`, `bulk_update_tasks` (as `team`) and `ensure_task_fields` (as `default_team`).

`CLICKUP_TEAM_LABELS` is optional: it adds aliases for labels whose names callers cannot use directly. Example:
```json
{"backend": "uuid-1", "frontend": "uuid-2"}
```

An alias resolves only while its label ID is live in the field. A name that matches both an alias and a different live label is ambiguous and rejected. Alias names are matched ignoring case (Unicode case folding, so `Straße` matches `STRASSE`), and two names that are equal ignoring case, or one name given twice, make the value invalid. Label IDs must be integers or strings that are not empty or whitespace-only; an invalid value is ignored as a whole (one bad ID disables every alias), and the setup wizard rejects it. `check_team_labels` audits the aliases against the live options.

### Optional — Task Types

| Variable | Description |
|----------|-------------|
| `CLICKUP_TASK_TYPES` | JSON mapping of task type names to custom task type IDs (see below). Enables the `task_type` parameter on `create_task`, `create_sprint_task`, `update_task` and `bulk_update_tasks`, and the `task_type` field in task details. |

Example `CLICKUP_TASK_TYPES`:
```json
{"task": 0, "bug": 1234, "epic": 5678}
```

Names are matched ignoring case, as team names are, and two names that are equal ignoring case, or one name given twice, make the value invalid. Without this variable, tasks are created with ClickUp's default type and `task_type` is rejected. IDs must be integers (a quoted integer such as "1234" is also accepted); an invalid value is ignored as a whole (one bad ID disables the whole mapping), and the setup wizard rejects it.

### Optional — Tuning

| Variable | Default | Description |
|----------|---------|-------------|
| `API_BASE_URL` | `https://api.clickup.com/api/v2` | ClickUp API base URL |
| `REQUEST_TIMEOUT` | `15.0` | HTTP request timeout in seconds |
| `MAX_RETRIES` | `3` | Max retry attempts for failed/rate-limited requests |

### Finding Your IDs

- **Workspace ID**: Settings → Workspaces → look at the URL or API response
- **Space ID**: Click on a Space → the ID is in the URL (`/s/{space_id}/...`)
- **Folder ID**: Click on a Folder → inspect the URL or use the `get_workspace_hierarchy` tool
- **Custom Field ID**: Use the ClickUp API: `GET /list/{list_id}/field`
- **Team Label IDs** (only for aliases): Use the ClickUp API: `GET /list/{list_id}/field` → find the labels dropdown field → extract option IDs, or run `list_teams`
- **Task Type IDs**: Use the ClickUp API: `GET /team/{workspace_id}/custom_item` → each custom task type's `id`

## Tools

28 tools across 6 categories:

### Sprint Management
| Tool | Description |
|------|-------------|
| `get_current_sprint` | Auto-detect the active sprint by date |
| `refresh_sprint_cache` | Force-refresh the cached sprint |
| `get_sprint_tasks` | List tasks in the current sprint (filter by assignee/status) |

### Task Management
| Tool | Description |
|------|-------------|
| `get_task` | Get task details by ID (DEV-1234 or UUID) |
| `create_task` | Create a task in any list |
| `create_sprint_task` | Create a task in the current sprint (auto-assign, team, points) |
| `update_task` | Update status, assignee, description, points, team, dates |
| `search_tasks` | Search tasks by name |
| `get_my_tasks` | Get tasks assigned to the current user |
| `get_list_tasks` | Get all tasks in a specific list |
| `move_task_to_list` | Move a task to a different list |
| `bulk_update_tasks` | Batch-update status/team/assignee across multiple tasks |
| `ensure_task_fields` | Check and fix missing fields (assignee, team, points) |
| `delete_task` | Delete a task permanently |

### Comments
| Tool | Description |
|------|-------------|
| `add_task_comment` | Post a task comment with single-line `**bold**`, `` `inline code` ``, `[label](url)` links (http, https or mailto), and `@[Full Name]` or `@[email]` mentions |
| `get_task_comments` | Retrieve comments from a task |

Bold can contain code and links. Link labels can be bold or code. Triple-backtick
fences stay literal. Mentions inside code or fences never notify anyone.

Each mention must appear outside bold and link labels, match exactly one current
workspace member, and be listed in `mentions`. Every listed name must appear as
an `@[...]` outside code. If any check fails, nothing is posted.

### Reporting
| Tool | Description |
|------|-------------|
| `get_sprint_report` | Sprint report by assignee with status counts and at-risk flags |

### Workspace
| Tool | Description |
|------|-------------|
| `get_current_user` | Show the authenticated user |
| `get_workspace_hierarchy` | Browse spaces, folders, and lists |
| `task_url` | Get the ClickUp URL for a task |
| `add_tag_to_task` | Add a tag to a task |
| `list_teams` | List the team names callers can pass (live labels plus live aliases) |
| `check_team_labels` | Audit `CLICKUP_TEAM_LABELS` aliases against live ClickUp options (stale aliases, unmapped live options) |

### Docs
| Tool | Description |
|------|-------------|
| `create_doc` | Create a native ClickUp Doc (v3 API) with one page of markdown content; returns its URL. Create-only, PRIVATE by default — sharing is a manual follow-up in the ClickUp UI. |
| `update_doc_page` | Overwrite an existing Doc page's content in place (replace-only), with an optional retitle; returns its URL. |
| `get_doc` | Get a Doc's metadata (name, parent location, visibility). |
| `get_doc_pages` | Get every page of a Doc, content included, as a flat list — sub-pages are flattened in, not dropped. |
| `get_doc_page` | Get a single page's content by `doc_id`/`page_id`. |

ClickUp's v3 Docs API has no DELETE endpoint for Docs or Pages — confirmed against
developer.clickup.com's own `llms.txt` index and public OpenAPI spec, and empirically
(a live `DELETE` call against a real doc returned `405 Method Not Allowed`, not `404`,
meaning the route exists but the verb is rejected). So there's no `delete_doc` tool, and
`update_doc_page` is replace-only by design: the client retries transport errors,
including a timeout that can fire after the server already applied the edit — a replace
is idempotent under retry, but append/prepend would silently double-apply.

ClickUp's public API also has no Doc/page comment endpoint (only task/list/view
comments exist) — reading a Doc's comment panel still requires the browser.

## Usage Examples

In Claude Code or Claude Desktop, just ask naturally:

- "show my tasks"
- "sprint report for backend"
- "create a task for fixing the login bug"
- "mark DEV-1234 as done"
- "what's the current sprint?"
- "show unassigned tasks in the sprint"
- "write this up as a doc so the tables render properly"
- "read that doc back to me"

## Key Patterns

- **Task IDs**: Both custom IDs (`DEV-1234`, `PROJ-456`) and UUIDs are accepted everywhere
- **"me" as assignee**: Resolved automatically from the API token
- **Sprint auto-detection**: Current sprint is detected by date and cached per session
- **Rate limiting**: Automatic retry with exponential backoff on 429 responses
- **Concurrent comment fetching**: Sprint reports fetch PR links from comments with bounded concurrency

## Coexistence with Built-in ClickUp MCP

This server works alongside the official ClickUp MCP connector. The built-in handles features not covered here (time tracking, chat, and a Doc's comment panel — ClickUp's public API has no Doc-comment endpoint). Doc create/read/update are covered here; deletion isn't possible via either server, since the v3 Docs API exposes no delete endpoint. You can register both, though having both may cause tool-selection ambiguity for overlapping operations.

## Development

```bash
uv sync --dev
uv run pytest
uv run mypy clickup_mcp_server
uv run ruff check .
```

## Architecture

```
clickup_mcp_server/
  server.py       — MCPServer entry point and instructions
  client.py       — Async HTTP client with retry and rate-limit handling
  config.py       — Settings (env var based, no hardcoded IDs)
  models.py       — Pydantic models for API responses
  comment_markup.py — Bold, inline code, links and mentions → rich comment blocks
  tools/
    sprint.py     — Sprint detection and caching
    tasks.py      — Task CRUD, search, bulk operations
    comments.py   — Comment read/write
    reporting.py  — Sprint reports with at-risk detection
    workspace.py  — User info, workspace members, hierarchy, tags
    docs.py       — Doc create/read/update (v3 API)
```

## License

MIT
