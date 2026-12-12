#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""The single declaration, for every tool of this repository, of what the product has REMOVED.

A fence has to be able to name what it bans, and more than one fence bans these. Declaring them once means
`tools/test_atlassian_reduction.py` exempts ONE shared file instead of one file per fence, and that two fences
can never disagree about which keys are retired.

Nothing here is a rule by itself. The rules are:
  - `tools/test_atlassian_reduction.py`   no file of `skills/` or `tools/` names a retired answer, except the
                                          migration that removes it, that migration's test, and this file.
  - `tools/sweep.py`                      a migration may name a retired answer or a retired upstream skill;
                                          nothing else may, and a name on neither list is a finding anywhere.
  - `tools/test_jira_starter.py`          no `[store.answers]` row of the bind target table names a retired
                                          answer.

This module is imported, never run.
"""

from __future__ import annotations

# The four `ma-atlassian` config questions FR300 / Decision P5-12.6 deleted (Story 40.4). An Atlassian MCP
# server holds the site, its own identity and its credentials, so none of the four is anything the module can
# usefully ask. `skills/bmod-ma-atlassian/migration-2.toml` drops them from a project that still records them.
RETIRED_ANSWERS: tuple[str, ...] = ("jira_site", "jira_mcp_server", "confluence_site", "confluence_mcp_server")
RETIRED_ANSWERS_MODULE = "ma-atlassian"

# The five upstream skills BMAD v7.2.0 removed (Decision P5-13.2). An Epic 38 bind wrote overrides into their
# `_bmad/custom/<skill>.toml` files, and `bind` clears them; a migration must be able to name them.
RETIRED_UPSTREAM_SKILLS: tuple[str, ...] = (
    "bmad-prd", "bmad-architecture", "bmad-ux", "bmad-product-brief", "bmad-prfaq",
)

RETIRED_MODULE_KEYS = frozenset((RETIRED_ANSWERS_MODULE, key) for key in RETIRED_ANSWERS)
