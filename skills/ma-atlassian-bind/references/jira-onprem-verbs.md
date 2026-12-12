# `jira-onprem` store verbs: the MCP form, verified (Story 38.1; reduced to the MCP form by Story 40.1)

This file is the verification record of the verb forms the `jira-onprem` store starter (`config/jira-onprem-ticketing.toml`, Story 38.2) gives `bmad-agent-po`. Sofia reads the starter through `uv run --no-cache {skill-root}/scripts/read_store.py --project-root {project-root} -k verbs.<name>` and follows the text; the verb set is hers, `setup`, `write` and `query`, and `write` covers create, edit, transition, assign and link (ma-agents PRD F29 "Jira store"; FR289; Decisions P5-11.4 and P5-12.4).

Every verb has one form: the tools of an Atlassian MCP server available to the agent. The server holds the Jira instance, its address and its credentials; this module and the project hold none of them (Decision P5-12.1). With no Atlassian MCP tools available the store is not selected: `bind` writes no store file and `bmad-agent-po` uses the ticket store BMAD configures by default (Decision P5-12.3).

## Sources

| What | Where | Version |
|---|---|---|
| MCP server for Server/Data Center | `https://github.com/sooperset/mcp-atlassian` (`docs/tools-reference.mdx`, `docs/tools/jira-*.mdx`, `src/mcp_atlassian/servers/jira.py`, `utils/toolsets.py`) | `mcp-atlassian` v0.24.4, released 2026-11-13 (MIT; not an Atlassian product) |
| Upstream Jira Cloud starter | `bmad-agent-po/config/jira-ticketing.toml` | BMAD `v7.2.0` (`c978bf85`): the `program` key of `[tickets.types]` read there and in every other shipped starter (Story 40.7, Decision P5-13.5) |
| Upstream store reading | `bmad-agent-po/scripts/read_store.py`, `references/store-setup.md`, `references/board.md`; `bmod-method/scripts/tickets.py`; ma-agents 36.1 gate findings AC8 (GO-38) | BMAD `v7.2.0` (`c978bf85`): the `tickets.py body` payload and the workspace-merged store file (Story 40.7, Decision P5-13.5) |
| ma-agents 3.x | the 3.x "what's next" skill (the JQL and the shared-account rule); `lib/store-backends.js` | 3.18.x |

What the 3.x line is evidence of: ma-agents 3.x never called Jira itself. Its store backends are `file-system` and `confluence` only; its one Jira skill, the 3.x "what's next" skill that Sofia's board replaces (FR296), handed the JQL `project = <KEY> AND assignee = currentUser() AND statusCategory != Done ORDER BY priority DESC, rank ASC` to "whatever Jira-capable tool is available" and stopped when the tool was authenticated as a shared account. So the 3.x evidence is the JQL and the identity rule, both kept below.

## Placeholders

| Placeholder | Meaning |
|---|---|
| `<KEY>` | `jira_project_key`, the default project |
| `<ISSUE>` | an existing work item key |
| `<EPIC>` | an existing Epic key |
| `<BLOCKER>` | the key of the work item that blocks `<ISSUE>` |
| `<TRANSITION>` | a transition id read with `jira_get_transitions` |
| `<USER>` | a Jira username (`name`, not the display name) |

## The server and its tools

The product depends on an Atlassian MCP server being available to the agent, not on one particular server. The forms below were verified against `mcp-atlassian` v0.24.4 by sooperset, which documents Jira Server/Data Center (8.14+); the tool names and arguments are that server's. Another Atlassian MCP server offers the same operations under its own names: the operation each row names is what the verb needs, and that server's tool for it is the one to call. The server is configured in the coding tool by the user, with the instance and the credentials in its own configuration; nothing of ma-agents writes, reads or names them. Tool names are `jira_<function>`; the ones the verbs use, with their documented arguments:

| Verb part | Tool | Arguments |
|---|---|---|
| setup: who am I | `jira_get_user_profile` | `user_identifier: "me"` |
| setup: project and types | `jira_get_project_issue_types` | `project_key` |
| setup: link types | `jira_get_link_types` | (none; `name_filter` optional) |
| write: create | `jira_create_issue` | `project_key`, `summary`, `issue_type`, `description`, `additional_fields` (JSON string: `labels`, `parent`) |
| write: edit | `jira_update_issue` | `issue_key`, `fields` (JSON string), `additional_fields` |
| write: transitions | `jira_get_transitions` | `issue_key` |
| write: transition | `jira_transition_issue` | `issue_key`, `transition_id` (id or name), `fields` (JSON string, e.g. the resolution) |
| write: assign | `jira_assign_issue` | `issue_key`, `assignee` (username; empty unassigns) |
| write: link | `jira_create_issue_link` | `link_type`, `inward_issue_key`, `outward_issue_key` |
| write: link to epic | `jira_link_to_epic` | `issue_key`, `epic_key` |
| write: comment | `jira_add_comment` | `issue_key`, `body` (Markdown; `comment` is accepted as an alias), `visibility` |
| query: one item | `jira_get_issue` | `issue_key`, `fields`, `include` |
| query: search | `jira_search` | `jql`, `fields`, `limit` (1-50), `start_at` |

### Toolsets, and a tool missing from the server's list

`mcp-atlassian` groups its tools in toolsets (`TOOLSETS`; source `utils/toolsets.py` at v0.24.4): the thirteen tools above sit in `jira_issues`, `jira_transitions`, `jira_comments` (default on), `jira_links`, `jira_users` and `jira_projects` (default off). `TOOLSETS` unset or `all` enables every toolset; `TOOLSETS=default` leaves out the link, user-profile and project-type tools (Story 38.2). `READ_ONLY_MODE=true` on the server disables every write tool, and `ENABLED_TOOLS` can restrict the set to the thirteen above.

When a tool a verb needs is missing from the server's list, the agent tells the user which toolset to enable on their MCP server (on `mcp-atlassian`: add it to `TOOLSETS`, or set `TOOLSETS=all`; with `READ_ONLY_MODE=true`, turn read-only mode off for the write tools) and does not run that verb until the tool is listed. On another Atlassian MCP server, the user enables that server's tool for the named operation. The user can instead proceed without the Jira store: `unbind atlassian`, then `bind atlassian` without the Jira store, and `bmad-agent-po` uses the ticket store BMAD configures by default.

### How the forms were verified

The MCP forms are checked against the server's documentation and source at v0.24.4, and once by hand (Story 38.1 verification record): the PyPI package `mcp-atlassian==0.24.4` installed into a throwaway environment and started as `mcp-atlassian --transport stdio` against a local stand-in for the Jira Data Center endpoints ran in Server/Data Center mode, listed 61 `jira_*` tools including the twelve of Story 38.1 (every row above but `jira_add_comment`) with the argument names in the table, and `jira_get_user_profile {"user_identifier": "me"}`, `jira_get_issue`, `jira_search`, `jira_get_transitions` and `jira_get_link_types` each reached the stand-in and returned the item. CI does not run an MCP client; the five calls are the hand-run half of the record, and the Epic 40 gate (Decision P5-12.9) is where a real server is exercised.

## Verb `setup`

Connect and check the instance: who the MCP server acts as (the identity clause: "my work" means `assignee = currentUser()`; a shared or service account stops the run and asks for a personal identity), the project, its types and statuses against `[tickets.types]` and `[tickets.status]`, and the link type the `after` relation uses.

`jira_get_user_profile {"user_identifier": "me"}` prints the user's `name` (the username the identity clause compares with `assignee`), `displayName` and `active`; a service account shows in `name`/`displayName`. `jira_get_project_issue_types {"project_key": "<KEY>"}` lists the work types the user can create: compare them with `[tickets.types]` (Epic, Story, Task, Bug). `jira_get_link_types {}` must list a type named `Blocks` (outward "blocks", inward "is blocked by"), the one `after` publishes as. The statuses per type have no tool of their own: read one existing item with `jira_get_issue {"issue_key": "<ISSUE>", "fields": "issuetype,status", "include": "transitions"}` and compare its status and `transitions` with `[tickets.status]` (To Do, In Progress, In Review, Done); tell the user what to add in Jira or which map entry to set.

## Verb `write`

The project is the ticket's own `key`, else that of the nearest container above it, else `[tickets] key`. `tracker_id` is the work item's key, `remote` its url. Status never moves by edit: it moves by transition. A JSON-valued argument is a JSON string.

**The payload (Story 40.7; BMAD v7.2.0, Decision P5-13.5).** What `create` and `edit` send as the summary and the description is the `title` and the `body` that `_bmad/method/scripts/tickets.py body` prints for the ticket, never the ticket file as it stands on disk. `tickets.py` ships in the `bmod-method` record upstream and installs at that path; `references/board.md` of `bmad-agent-po` is where Publish states the same rule. Which call prints them: for a leaf (story, spike, bug), `tickets.py body [<epic folder>] <ref>`, the folder defaulting to the active initiative; for a container (program, initiative, epic), `tickets.py body <file>`, the path to the container's own file. That `title` goes in `summary` and that `body` in `description`, unchanged. What the body leaves out of the file and what it adds to it is upstream's rule and moves with the installed version, so neither this record nor the starter restates it: run the command and send what it prints.

- create: `jira_create_issue {"project_key": "<KEY>", "summary": "...", "issue_type": "Story", "description": "...", "additional_fields": "{\"labels\": [\"story\"], \"parent\": {\"key\": \"<EPIC>\"}}"}`. `issue_type` is the `[tickets.types]` value; `labels` carries the BMad type, `hitl` and `risk-<risk>` as the Cloud starter does; a spike is `Task` plus the label `spike`. `parent` names the epic; an epic sits loose while `[tickets.types].initiative` is empty: leave `parent` out.
- edit: `jira_update_issue {"issue_key": "<ISSUE>", "fields": "{\"description\": \"...\"}", "additional_fields": "{\"labels\": [\"story\", \"hitl\"]}"}`: body, labels and priority, never the status.
- transition: `jira_get_transitions {"issue_key": "<ISSUE>"}` then `jira_transition_issue {"issue_key": "<ISSUE>", "transition_id": "<TRANSITION>"}`, the transition whose target status is `[tickets.status].<state>`. `dropped` shares the `Done` status with `done`; the resolution distinguishes them, set in the same call: `..., "fields": "{\"resolution\": {\"name\": \"Won't Do\"}}"`. A workflow whose Done transition has no resolution on its screen rejects the resolution; then a Jira admin adds it to the transition screen, or `dropped` maps to a status of its own.
- assign: `jira_assign_issue {"issue_key": "<ISSUE>", "assignee": "<USER>"}` (empty `assignee` unassigns). Data Center takes the username (Cloud's `accountId` does not exist there). "Assign to me" uses the `name` that `jira_get_user_profile` printed.
- link: `jira_create_issue_link {"link_type": "Blocks", "outward_issue_key": "<BLOCKER>", "inward_issue_key": "<ISSUE>"}`: `after` (this ticket waits on `<BLOCKER>`), the blocker outward ("blocks"), the blocked ticket inward ("is blocked by"). A story under an epic on an instance that uses Epic Link: `jira_link_to_epic {"issue_key": "<ISSUE>", "epic_key": "<EPIC>"}`.
- comment: `jira_add_comment {"issue_key": "<ISSUE>", "body": "Started by BMad."}` (added by Story 38.2 from `servers/jira.py` of the v0.24.4 package, `add_comment`; not among the five tools called by hand).

## Verb `query`

`jira_get_issue {"issue_key": "<ISSUE>", "fields": "key,issuetype,summary,status,assignee,parent,labels,issuelinks,resolution,description"}`: map the status name back through `[tickets.status]` (`Done` with resolution `Won't Do` is `dropped`); the assignee's username; the `is blocked by` links are `after`; the parent's key.

`jira_search {"jql": "parent = <EPIC> ORDER BY created ASC", "fields": "key,issuetype,summary,status,assignee,labels", "limit": 50}` for the children of an epic; the words search `project = <KEY> AND text ~ "<words>" ORDER BY updated DESC`; my work `project = <KEY> AND assignee = currentUser() AND statusCategory != Done ORDER BY priority DESC, rank ASC`, the 3.x "what's next" query unchanged. `limit` is capped at 50 per call; page with `start_at`.

## The store file, and the one an outer workspace root contributes

`bind --jira-store` writes the starter into `_bmad/custom/ticketing-store-config.toml` at **the repository's own root**, and that is the only store file bind writes, reads back or removes: it never writes or edits one at any other root (Story 40.7; FR291).

Reading is wider than writing. From BMAD v7.2.0 `read_store.py` reads `_bmad/custom/ticketing-store-config.toml` at **every** BMad root that `find_bmad_roots()` returns — an outer workspace root first, then the repository — and merges them in that order before laying the result over the store's starter. A repository that sits inside a polyrepo workspace therefore inherits the outer root's store file: its keys apply here unless the repository's own file sets them, because the nearer file is merged last and wins key by key. `read_store.py --no-workspace` reads the repository's own file alone and is how to see what this repository sets by itself.

So a type mapping, a status or a verb that does not match what `bind status` reports may be coming from the outer file. `ma-atlassian-bind status` names that file by its path when one exists, and says nothing about it when the project has no outer BMad root. Changing it is the user's to do, at that root: nothing in this module writes outside the repository.

## Errors

A tool that returns an error stops the verb: report the error the tool returned verbatim. A missing tool is the case above (toolsets).

## Live run (for the PO)

In a coding tool with an Atlassian MCP server connected to the on-prem Jira, and a sandbox project: run the `setup` calls first; create a test item with `jira_create_issue` (it prints `<ISSUE>`); then edit, transitions, transition, assign, link (with `<BLOCKER>` any other item), comment, and the three searches; last, move the item to Done with resolution `Won't Do` and confirm `jira_get_issue` reads `Done` + `Won't Do` back (that is `dropped`). Record the server's name and version with the result in the gate record (Decision P5-12.9); the store starter's forms do not change unless a call returns something else.
