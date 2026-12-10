# Confluence Page Tree Preview Workflow

**Goal:** Show the user the Confluence page tree the initiative store would publish to the planning and tickets destinations, and every collision that would make a publish refuse, without writing anything.

## On Activation

### Step 1: Execute Prepend Steps

Execute each of these steps in order before proceeding (`_None._` means skip):

{{ workflow.activation_steps_prepend }}

### Step 2: Load Persistent Facts

Treat every entry below as foundational context you carry for the rest of the workflow run. Entries prefixed `file:` are paths or globs under `{project-root}` -- load the referenced contents as facts. All other entries are facts verbatim (`_None._` means none):

{{ workflow.persistent_facts }}

### Step 3: Execute Append Steps

Execute each of these steps in order (`_None._` means skip):

{{ workflow.activation_steps_append }}

Activation is complete after all activation steps have run.

## Inputs

| Input | Where | Use |
|-------|-------|-----|
| destination | the user's request: the planning destination (`planning`), the tickets destination (`tickets`), or both (`both`, the default) | which tree to show |
| files | documents the user names, if any (default: the whole initiative store) | limit the tree to those files and the pages above them |

Read the answers and core keys with one call, from `{project-root}`:
`uv run --no-cache {project-root}/_bmad/scripts/resolve_config.py --project-root {project-root} --key core.output_folder --key core.project_name --key modules.ma-atlassian.planning_space --key modules.ma-atlassian.planning_root_page --key modules.ma-atlassian.tickets_space --key modules.ma-atlassian.tickets_root_page`

- An empty `planning_space` leaves the module unbound: say `unbound: missing answer planning_space`, offer to ask `bmad` to run `bmad setup ma-atlassian`, and stop.
- The tickets destination's space is `tickets_space`, or `planning_space` when that answer is empty.
- Each destination's root page is titled with its `planning_root_page` / `tickets_root_page` answer, or with `core.project_name` when that answer is empty (the first publish creates a page named for the project). When both are empty, say so, offer `ma-atlassian-confluence-record-root-page`, and stop.

## Page rules

These rules are the publish layout of ma-atlassian (Decision P5-12.5). The bound skills follow the same rules when they publish, so the tree you show is the tree a publish would write.

Work over the files under `core.output_folder`, by their path relative to it. Do not follow symbolic links.

1. **Left out, each with its reason:** a path with any segment that starts with `.` (`hidden path`: `.memlog.md`, `.working/`); a file that is not `.md` (`not Markdown`: `tickets.toml`); a Markdown file directly in the output folder, or one that is neither a ticket nor inside a planning run (`neither a ticket nor a planning document`: `glossary.md`).
2. **Which destination.** The ticket-tree folders are `initiative-*`, `epic-*`, `tickets` and `backlog`. A file with any folder in its path that is not a ticket-tree folder belongs to a **planning run** and goes to the **planning** destination. A file whose folders are all ticket-tree folders goes to the **tickets** destination when its name is a ticket — `initiative-*.md`, `epic-*.md`, `story-*.md`, `spike-*.md`, `bug-*.md`, or a build plan `*-plan.md` — and is left out otherwise.
3. **One page per Markdown file**, nested under the destination's root page as the file's folders are. A folder is a page titled with the folder name and carries **no body**; nothing else is generated for it.
4. **A `tickets/` folder is not a page:** its content hangs under the container that owns it, so an epic is a child of its initiative and a story a child of its epic.
5. **A file named after its own folder is that folder's page** (`epic-cart/epic-cart.md`, `prd-x/prd-x.md`): the file gives the body, the folder gives the children.
6. **Titles.** A file's page is titled with its name without `.md`. Inside a planning run — the first folder of the path that is not a ticket-tree folder — a page below the run's own folder is titled `<run> - <name>` (`ux-checkout - DESIGN`), unless its name already is the run's name or starts with `<run>-`.
7. **Order.** Parent pages come before their children; at one depth, by path.

**Collisions.** Page identity is (space, title): Confluence titles are unique within a space, and a lookup by title finds whichever page holds it. A publish writes nothing when any of these holds:

- **same page:** two files map to one page of a destination;
- **in destination:** two pages of one destination carry one title, the root page included;
- **cross destination:** the planning and tickets destinations share a space and one title names two different pages. Two root pages with one title are one shared root, and a folder page with no body under the same parent as the other destination's page is that page, so neither of those clashes;
- **foreign** (needs Confluence): a page of the tree already exists in the space outside the destination's root page. Publishing would overwrite a page this module does not own.

## Flow

1. Apply the page rules to the store (or to the named files) for the chosen destinations. Write nothing.
2. Show, per destination: a line with the space (say when an empty `tickets_space` means the planning space) and the root page (say when it is the page named for the project); then the pages under it, indented by depth, each marked `document <file>` or `folder page, no body`; then a `left out` list with each file's reason.
3. Show every local collision (same page, in destination, cross destination) with the two files or pages involved, and say which file to rename or which answer to change (separate spaces, or one root page for both destinations). A collision means a publish would write nothing.
4. The foreign check:
   - **With Atlassian MCP tools available:** offer it. When the user agrees, for each page of the tree make read calls only — `confluence_get_page` by `title` and `space_key`, and for each page found other than the root, `confluence_search` with `type = page AND space = "<space>" AND title = "<title>" AND ancestor = <id of the root page>`, `limit: 1`. A page found by title but not by that search is a foreign collision: name it with its page id. Never make a create or update call.
   - **With no Atlassian MCP tools available:** say once that the foreign check needs them and was not made, and that publishing is skipped too: the bound skills keep the documents in the initiative store under `core.output_folder` and publish nothing.
5. Say once that publishing again rewrites every document page it finds as a new version: the MCP tools keep no record that tells an unchanged page from a changed one.
6. Change no file and publish nothing: the bound skills publish when they finish their documents (`ma-atlassian-bind`).

{{ workflow.on_complete }}
