# Confluence Root Page Record Workflow

**Goal:** Record a Confluence page as the root page of the planning or the tickets destination: check through the Atlassian MCP server's tools that the page exists in the destination's space, then have `bmad` change the module answer.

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
| destination | the user's request: the planning destination (`planning`) or the tickets destination (`tickets`); ask when unclear | which answer to change |
| page | the page the user names: its exact title, its page id, or its page URL; ask when missing. For "the page named for the project", use `core.project_name`, the title the first publish gave the root page | the page to look up |

Read the destination's space and current answer with one call, from `{project-root}`:
`uv run --no-cache {project-root}/_bmad/scripts/resolve_config.py --project-root {project-root} --key core.project_name --key modules.ma-atlassian.planning_space --key modules.ma-atlassian.planning_root_page --key modules.ma-atlassian.tickets_space --key modules.ma-atlassian.tickets_root_page`

The tickets destination's space is `tickets_space`, or `planning_space` when that answer is empty. An empty `planning_space` leaves the module unbound: say `unbound: missing answer planning_space`, offer to ask `bmad` to run `bmad setup ma-atlassian`, and stop.

## Flow

1. When the page the user named already is the destination's recorded root page, say so and stop.
2. Look the page up:
   - **With Atlassian MCP tools available:** make one read call, never a write. For a title: `confluence_get_page` with `title` and `space_key` (the destination's space). For a page id, or a page URL (take the id from its `pageId=` parameter or its `/pages/<id>/` segment): `confluence_get_page` with `page_id`. Read the page's id, exact title and space, never its content.
     - Found, and its space is the destination's space: go to step 3 with its exact title.
     - Found in another space: tell the user the destination's space and the page's, ask for another page, and stop.
     - Not found: tell the user, ask for another page, and stop.
     - The call fails or the tool is missing from the server: show the error once and stop; the answer stays as it is.
   - **With no Atlassian MCP tools available:** say once that the page cannot be checked without them. Offer to record the exact title the user gave, unchecked, only if the user confirms; otherwise stop. With nothing published while no MCP tools are available, the answer takes effect at the first publish that has them.
3. Ask `bmad` to change the answer `modules.ma-atlassian.<destination>_root_page` of module `ma-atlassian` to the exact title (the Answers step of `bmad setup`, which keeps every other answer). Do not edit a configuration file yourself.
4. Tell the user to run `ma-atlassian-bind bind` again: the bound skills name the root page, and `ma-atlassian-bind status` reports them `outdated` until then. Pages published under another root page stay where they are; the next publish places new pages under the recorded one.

{{ workflow.on_complete }}
