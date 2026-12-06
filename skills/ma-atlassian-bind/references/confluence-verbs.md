# Confluence through an Atlassian MCP server: the tool calls (Story 38.4, reduced by Story 40.2)

This file is the record of the calls an agent makes to publish to and read from the two `ma-atlassian` Confluence destinations (ma-agents PRD F29 "Destinations"; FR290, FR300; Decision P5-12). The module ships **no Confluence client**: no script, no endpoint, no credential (Decision P5-12.1). Publishing and reading are the agent driving the tools of an Atlassian MCP server available to it. With none available, the bound skills keep their documents in the initiative store under `core.output_folder` and publish nothing (Decision P5-12.3).

The page rules — which files become which pages, titles, and the collisions that stop a publish — are written in `ma-atlassian-confluence-plan`'s workflow, and in compact form in the publish texts `bind` writes (the `publish_engine` entry of `[vars]` in `references/bind-targets.toml`). This file records the tool calls that carry those rules out.

Story 38.4 also shipped a publish engine that called Confluence itself, three scripts run with `node`. Decision P5-12 removed that path and Story 40.2 deleted it, with the mock and the tests that existed only to exercise it.

## Sources

| What | Where | Version |
|---|---|---|
| MCP server for Server/Data Center | `https://github.com/sooperset/mcp-atlassian` (`src/mcp_atlassian/servers/confluence.py`, `utils/io.py`, `utils/toolsets.py`) | `mcp-atlassian` v0.24.4 (MIT; not an Atlassian product), the version `references/jira-onprem-verbs.md` records. It is the server these calls were verified against, not a requirement: any Atlassian MCP server with equivalent tools serves |
| ma-agents 3.x engine | `lib/confluence-page-tree.js` (page tree, collision predicate), `lib/confluence-publish-hook.js` (the 3.x override generator; replaced by `scripts/bind.py`) | 3.18.x (Epic 31); the origin of the page rules |

## Conventions

| Name | Meaning |
|---|---|
| `<SPACE>` | the destination's space: `planning_space`, or for the tickets destination `tickets_space` (empty: `planning_space`) |
| `<ROOT>` | the destination's root page title: the `planning_root_page` / `tickets_root_page` answer, or `core.project_name` when that answer is empty |

- Page identity is (space, title): Confluence refuses a second page with a title the space already holds, and a lookup by title finds whichever page holds it. The parent is placement, not identity.
- The MCP server is configured in the coding tool with its own Confluence endpoint and its own credentials. `ma-atlassian` asks for neither, stores neither and names neither: that is the reason for using an MCP server.

## MCP calls (the agent makes these)

Per page, in plan order (parents before children); `<id of "T">` is the id an earlier call returned for page `T`. In `mcp-atlassian` the four tools sit in its `confluence_pages` toolset.

| Step | Tool | Arguments |
|---|---|---|
| read: identity | `confluence_get_page` | `title`, `space_key`, `include_metadata: true`, `convert_to_markdown: true` |
| read: inside the root page (each found page but the root) | `confluence_search` | `query: type = page AND space = "<SPACE>" AND title = "<title>" AND ancestor = <id of "<ROOT>">`, `limit: 1`; no result: a `foreign` collision, stop before any write |
| write: create a document page | `confluence_create_page` | `space_key`, `title`, `content_file` (the document's absolute path), `content_format: markdown`, `parent_id` (left out for the root page) |
| write: update a document page | `confluence_update_page` | `page_id`, `title`, `content_file`, `content_format: markdown`, `parent_id`, `version_comment: ma-atlassian` |
| write: create a folder or root page | `confluence_create_page` | `space_key`, `title`, `content: <p></p>`, `content_format: storage`, `parent_id` |

- `content_file` is read by the MCP server, which confines it to `MCP_ATLASSIAN_FILES_DIR`, or, with no such variable and the stdio transport, to the server's working directory: start the server from the project root, or set `MCP_ATLASSIAN_FILES_DIR` to it. Otherwise the server answers "Path traversal detected".
- The server converts the Markdown itself (`content_format: markdown`), so the page body is the server's rendering of the file.
- `READ_ONLY_MODE=true` on the server disables the two write tools.
- **The `foreign` check is the agent's to make.** A script used to make the search above and refuse; now the agent makes it and stops before the first write.

## Re-publishing updates every page

A re-publish updates every document page it finds. The MCP form has no recorded hash to compare: the engine Story 38.4 shipped wrote `ma-atlassian sha256:<hash of the body>` into each page's version message and reported an unchanged page as `unchanged`, and that engine is gone (Decision P5-12.5). So a second publish of an unchanged store writes a new version of each document page. Folder and root pages that exist are left as they are. The publish texts tell the agent to say so when it reports, and `ma-atlassian-confluence-plan` says so before a publish.

## Verification record

- MCP calls, by hand (2026-11-16, Story 38.4): the PyPI package `mcp-atlassian==0.24.4` in a throwaway environment, started as `mcp-atlassian --transport stdio` against a local Confluence Data Center mock, with `MCP_ATLASSIAN_FILES_DIR` set to the folder of the Markdown file, listed 35 `confluence_*` tools including the four above. `confluence_get_page` by title (not found, then found), `confluence_create_page` with `content: <p></p>` / `content_format: storage` (the root page) and with `content_file` / `content_format: markdown` and `parent_id` (a child page), `confluence_search` with the `ancestor` CQL (one result) and `confluence_update_page` with `content_file`, `parent_id` and `version_comment` (version 2) each succeeded. Without `MCP_ATLASSIAN_FILES_DIR` the `content_file` calls answered "Path traversal detected" (the confinement noted above). Story 40.2 removed that mock; CI runs no MCP client.
- The source of the re-publish statement above is this file's Story 38.4 text: "the MCP form always updates a found document page (it has no recorded hash to compare)".

## Live run

Story 40.5's gate runs the publish and the read through an Atlassian MCP server available to the gate runner, and records the server, its version and the pages written. With no server available that half of the gate records a FAIL or a named waiver, never a skip (Decision P5-12.9). Questions the live run must answer: whether Confluence accepts the empty body of a folder page, and how the server renders a document's front matter and fenced code.
