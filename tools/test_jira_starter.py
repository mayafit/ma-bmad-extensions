#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""The `jira-onprem` store starter `skills/ma-atlassian-bind/config/jira-onprem-ticketing.toml`, MCP form only
(Story 38.2, reduced by Story 40.1; FR289; Decisions P5-11.4, P5-12.1 to P5-12.4).

Static checks, each finding naming the rule that broke (and the line, for the token fences):

- keys: top level `description`, `tickets`, `verbs`; `[tickets]` `store`, `key`, `access`, `fields`,
  `reference`, `types`, `status` -- no `site`, no `mcp_server` (AC3); `[verbs]` `setup`, `write`, `query`;
  `store` is `jira-onprem`, `key` empty for bind to fill.
- REST rule and credential rule (AC1, AC2): the two fences of `test_jira_verbs.py` over every line of the
  starter, comments included (bind writes key by key, but a banned token in a comment is still one).
- form: each verb names every MCP tool it needs, and every tool it names is one of the verb record's table.
- access (AC4): `[tickets] access`, read from the parsed value so a comment cannot satisfy it, holds the
  conditional by its shape: one branch "with ... MCP ... available" and one "with no ... MCP", each a
  complete instruction (no "otherwise continue"), the second naming BMAD's default ticket store.
- agreement (AC3): every `[store.answers]` row of `references/bind-targets.toml` names a key the starter
  declares and no removed answer (`jira_site`, `jira_mcp_server`); every starter key that is empty by
  design is named in a comment as "filled by `bind`" (exactly the `[store.answers]` keys) or "left for the
  project".
- maps (AC6): the `[tickets.types]` and `[tickets.status]` tables are byte-identical to their text at
  `8c7dbad` (frozen below; cross-checked against `git show 8c7dbad:<path>` when the clone has that
  commit); they cover every type and state of the pinned `tickets.py` (with `--tree`); `write` and `query`
  name the resolution Won't Do.
- identity: `access` keeps `assignee = currentUser()`, `jira_get_user_profile`, the shared or service
  account rule and its stop.

With `--tree` (the BMAD-METHOD checkout at the pin): a scratch project gets `bmad-agent-po` from the tree
and the starter as `bind --jira-store` writes it; `read_store.py -k tickets.store` prints `jira-onprem`,
`-k verbs.setup|write|query` print text naming `jira_` tools, the whole read equals the file, `--starters`
does not list `jira-onprem`; `tickets.py next backlog` exits 2 asking for `--synced` and 0 with it.

`--mutants`: one mutation per copy, each required to fail on the rule named for it (and the REST and
credential mutants on that rule alone).

Usage: uv run --no-cache tools/test_jira_starter.py [--tree BMAD_TREE] [--mutants]
Exit: 0 every check (and every mutant) as expected, 1 otherwise, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import bmad_tree  # noqa: E402  (tools/bmad_tree.py: the grouped upstream layout)
import test_jira_verbs  # noqa: E402  (the REST and credential fences, and the verb record's tool table)

SKILL = REPO / "skills" / "ma-atlassian-bind"
STARTER = SKILL / "config" / "jira-onprem-ticketing.toml"
REFERENCE = SKILL / "references" / "jira-onprem-verbs.md"
TARGETS = SKILL / "references" / "bind-targets.toml"
BASE_COMMIT = "8c7dbad"
# BMad types of the pinned tickets.py that [tickets.types] may leave unmapped for now, each with the story that maps
# it. BMAD v7.2.0 adds the container type `program`; Decision P5-13.5 makes that key a separate story (40.7) and
# keeps the 40.1 maps (frozen above) until then. An entry that the starter maps, or that tickets.py no longer has,
# is a finding: the exemption expires with the delta it covers.
DEFERRED_TYPES = {"program": "Story 40.7 (Decision P5-13.5): the `program` key of [tickets.types] at BMAD v7.2.0"}
STARTER_PATH = "skills/ma-atlassian-bind/config/jira-onprem-ticketing.toml"

TOP = {"description", "tickets", "verbs"}
TICKETS = {"store", "key", "access", "fields", "reference", "types", "status"}
VERBS = {"setup", "write", "query"}
REMOVED_ANSWERS = {"jira_site", "jira_mcp_server"}  # FR300 / P5-12.6
FILLED = "filled by `bind`"
LEFT = "left for the project"
# What each verb must call (F29: write covers create, transition, assign and link; Story 38.1 D8 adds edit and comment).
NEEDS: dict[str, set[str]] = {
    "setup": {"jira_get_user_profile", "jira_get_project_issue_types", "jira_get_link_types", "jira_get_issue"},
    "write": {"jira_create_issue", "jira_update_issue", "jira_get_transitions", "jira_transition_issue",
              "jira_assign_issue", "jira_create_issue_link", "jira_add_comment"},
    "query": {"jira_get_issue", "jira_search"},
}
TOOL = re.compile(r"`(jira_[a-z_]+)\b")  # a tool is written in backticks; toolset names (jira_links) are not
# AC6: the two map tables as they stood at 8c7dbad (Epic 38), header to the line before the next blank line.
FROZEN_MAPS = {
    "tickets.types": (
        '[tickets.types]\n'
        'initiative = ""   # empty: the initiative stays local. Set to "Initiative" only when the project has a level above Epic\n'
        'epic = "Epic"\n'
        'story = "Story"\n'
        'spike = "Task"   # plus label spike\n'
        'bug = "Bug"\n'
    ),
    "tickets.status": (
        '[tickets.status]\n'
        'backlog = "To Do"\n'
        'in-progress = "In Progress"\n'
        'review = "In Review"   # not a default Jira status; `setup` asks for it. With no review status, set it to the in-progress one\n'
        'done = "Done"\n'
        'dropped = "Done"   # with resolution Won\'t Do, set by the same transition (`write`); `query` reads it back as dropped\n'
    ),
}
F29_TYPES = {"initiative": "", "epic": "Epic", "story": "Story", "spike": "Task", "bug": "Bug"}
F29_STATUS = {"backlog": "To Do", "in-progress": "In Progress", "review": "In Review", "done": "Done", "dropped": "Done"}
POSITIVE = re.compile(r"^-\s+with\b(?!\s+no\b)[^:\n]*\bMCP\b[^:\n]*\bavailable\b", re.I)
NEGATIVE = re.compile(r"^-\s+(?:with\s+no|without|with\s+none)\b[^:\n]*\bMCP\b", re.I)
HOLLOW = re.compile(r"\botherwise,?\s+continue\b|\bskip\b\s*\.?\s*$", re.I)


def leaves(table: dict, prefix: str = "") -> list[tuple[str, object]]:
    out: list[tuple[str, object]] = []
    for key, value in table.items():
        out += leaves(value, f"{prefix}{key}.") if isinstance(value, dict) else [(f"{prefix}{key}", value)]
    return out


def lookup(data: dict, path: str) -> tuple[bool, object]:
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            return False, None
        data = data[part]
    return True, data


def key_lines(text: str) -> dict[str, tuple[int, str]]:
    """Dotted key -> (line number, its inline comment) for every single-line `key = value` of the file."""
    out: dict[str, tuple[int, str]] = {}
    table, in_string = "", False
    for number, line in enumerate(text.splitlines(), 1):
        if in_string:
            in_string = line.count('"""') % 2 == 0
            continue
        header = re.match(r"^\[([A-Za-z0-9_.-]+)\]\s*(?:#.*)?$", line)
        if header:
            table = header.group(1) + "."
            continue
        match = re.match(r'^([A-Za-z0-9_-]+)\s*=\s*(.*)$', line)
        if match:
            rest = match.group(2)
            if rest.count('"""') == 1:
                in_string = True
                continue
            comment = re.match(r'^(?:"(?:[^"\\]|\\.)*"|[^#]*?)\s*(#.*)?$', rest)
            out[table + match.group(1)] = (number, (comment.group(1) or "") if comment else "")
    return out


def comment_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.lstrip().startswith("#")]


def table_block(text: str, name: str) -> str | None:
    """`[name]` through the line before the next blank line, header or comment line."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.rstrip("\r\n") == f"[{name}]":
            block = [line]
            for follow in lines[i + 1:]:
                if not follow.strip() or follow.startswith("[") or follow.lstrip().startswith("#"):
                    break
                block.append(follow)
            return "".join(block)
    return None


def tickets_vocabulary(tree: Path | None) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """STATES and the leaf and container types of the pinned tickets.py (read, not imported); the F29 sets without a tree."""
    if tree is None:
        return tuple(F29_STATUS), tuple(F29_TYPES), "F29 (no --tree)"
    path = bmad_tree.method_script(tree, "tickets.py")  # the bmod-method record at v7.2.0
    values: dict[str, tuple[str, ...]] = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in ("STATES", "LEAF_TYPES", "CONTAINER_TYPES"):
                values[node.targets[0].id] = tuple(ast.literal_eval(node.value))
    missing = {"STATES", "LEAF_TYPES", "CONTAINER_TYPES"} - set(values)
    if missing:
        raise ValueError(f"{path}: no {sorted(missing)}")
    return values["STATES"], values["CONTAINER_TYPES"] + values["LEAF_TYPES"], f"tickets.py at {tree.name}"


def bullets(text: str) -> list[str]:
    """The `- ` items of a text, each with its indented continuation lines joined."""
    items: list[str] = []
    open_item = False
    for line in text.splitlines():
        if line.startswith("- "):
            items.append(line)
            open_item = True
        elif open_item and line.startswith("  "):
            items[-1] += " " + line.strip()
        else:
            open_item = False
    return items


def check_access(access: str) -> list[str]:
    """AC4 by shape: one 'with MCP tools available' branch and one 'with no MCP tools' branch, both complete."""
    findings: list[str] = []
    items = bullets(access)
    positive = [b for b in items if POSITIVE.match(b)]
    negative = [b for b in items if NEGATIVE.match(b)]
    if len(positive) != 1:
        findings.append(f"access rule: {len(positive)} branch(es) of the shape '- With ... MCP ... available:' in [tickets] access, expected 1")
    if len(negative) != 1:
        findings.append(f"access rule: {len(negative)} branch(es) of the shape '- With no ... MCP ...:' in [tickets] access, expected 1")
    for label, branch in (("MCP-available", positive), ("no-MCP", negative)):
        for b in branch:
            body = b.split(":", 1)[-1]
            if HOLLOW.search(body) or len(body.split()) < 12:
                findings.append(f"access rule: the {label} branch is not a complete instruction: {b[:120]!r}")
    for b in negative:
        if not (re.search(r"\bBMAD\b", b) and re.search(r"\bdefault\b", b, re.I) and re.search(r"\bticket store\b", b, re.I)):
            findings.append(f"access rule: the no-MCP branch does not name the ticket store BMAD configures by default: {b[:120]!r}")
    for b in positive:
        if not re.search(r"\btools?\b", b.split(":", 1)[-1], re.I):
            findings.append(f"access rule: the MCP-available branch does not say to use the tools: {b[:120]!r}")
    return findings


def check_agreement(text: str, data: dict, targets: Path) -> list[str]:
    """AC3: the starter and [store.answers] agree; every empty-by-design key is named in a comment."""
    findings: list[str] = []
    answers = tomllib.loads(targets.read_text(encoding="utf-8")).get("store", {}).get("answers", {})
    for path, answer in answers.items():
        if not lookup(data, path)[0]:
            findings.append(f"agreement rule: [store.answers] {path!r} names no key of the starter")
        if answer in REMOVED_ANSWERS:
            findings.append(f"agreement rule: [store.answers] {path!r} is fed by {answer}, an answer FR300 removed")
    lines = key_lines(text)
    comments = comment_lines(text)
    for path, value in leaves(data):
        if value != "":
            continue
        inline = lines.get(path, (0, ""))[1]
        said = [c for c in [inline] + [c for c in comments if f"`{path}`" in c] if FILLED in c or LEFT in c]
        if not said:
            findings.append(f"agreement rule: {path} is empty by design but no comment names it as \"{FILLED}\" or \"{LEFT}\"")
            continue
        filled = any(FILLED in c for c in said)
        if filled and path not in answers:
            findings.append(f"agreement rule: {path} says \"{FILLED}\" but [store.answers] has no row for it")
        if not filled and path in answers:
            findings.append(f"agreement rule: [store.answers] fills {path} but its comment says \"{LEFT}\"")
    return findings


def check_maps(text: str, data: dict, tree: Path | None, log) -> list[str]:
    findings: list[str] = []
    for name, frozen in FROZEN_MAPS.items():
        block = table_block(text, name)
        if block is None:
            findings.append(f"maps rule: [{name}] is missing")
        elif block.replace("\r\n", "\n") != frozen:
            findings.append(f"maps rule: [{name}] differs from its {BASE_COMMIT} text: {block!r}")
    tickets = data.get("tickets") if isinstance(data.get("tickets"), dict) else {}
    states, types, source = tickets_vocabulary(tree)
    type_map = tickets.get("types") if isinstance(tickets.get("types"), dict) else {}
    status_map = tickets.get("status") if isinstance(tickets.get("status"), dict) else {}
    for state in states:
        if not (isinstance(status_map.get(state), str) and status_map.get(state)):
            findings.append(f"maps rule: BMad state {state!r} ({source}) has no Jira status in [tickets.status]")
    for kind in types:
        if kind not in type_map and kind not in DEFERRED_TYPES:
            findings.append(f"maps rule: BMad type {kind!r} ({source}) has no Jira work type in [tickets.types]")
    for kind, why in DEFERRED_TYPES.items():
        if kind in type_map:
            findings.append(f"maps rule: BMad type {kind!r} is mapped now; remove its DEFERRED_TYPES exemption ({why})")
        elif tree is not None and kind not in types:
            findings.append(f"maps rule: {source} has no type {kind!r}; remove its DEFERRED_TYPES exemption ({why})")
        elif tree is not None:
            log(f"  maps: BMad type {kind!r} left unmapped, deferred to {why}")
    verbs = data.get("verbs") if isinstance(data.get("verbs"), dict) else {}
    for verb in ("write", "query"):
        if "Won't Do" not in str(verbs.get(verb, "")):
            findings.append(f"maps rule: verbs.{verb} does not name the resolution Won't Do that tells dropped from done")
    log(f"  maps: [tickets.types] and [tickets.status] byte-identical to {BASE_COMMIT}; {len(states)} state(s) and {len(types)} type(s) of {source}")
    return findings


def check_starter(text: str, reference: Path, targets: Path, tree: Path | None, log) -> list[str]:
    """The static checks; one finding per failure."""
    findings = test_jira_verbs.rest_findings(text, "starter") + test_jira_verbs.credential_findings(text, "starter")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        return findings + [f"parse: {error}"]
    tickets = data.get("tickets") if isinstance(data.get("tickets"), dict) else {}
    verbs = data.get("verbs") if isinstance(data.get("verbs"), dict) else {}

    for label, have, want in (("top level", set(data), TOP), ("[tickets]", set(tickets), TICKETS), ("[verbs]", set(verbs), VERBS)):
        if have != want:
            findings.append(f"keys rule: {label} has {sorted(have)}, expected {sorted(want)}"
                            + (f" (missing {sorted(want - have)})" if want - have else "")
                            + (f" (extra {sorted(have - want)})" if have - want else ""))
    if tickets.get("store") != "jira-onprem":
        findings.append(f"keys rule: [tickets] store is {tickets.get('store')!r}, expected 'jira-onprem'")
    if tickets.get("key", "") != "":
        findings.append(f"keys rule: [tickets] key is {tickets['key']!r}; the starter leaves it empty for bind to fill")
    for key in ("access", "fields", "reference"):
        if not (isinstance(tickets.get(key), str) and tickets[key].strip()):
            findings.append(f"keys rule: [tickets] {key} is missing or empty")
    if not (isinstance(data.get("description"), str) and data["description"].strip()):
        findings.append("keys rule: description is empty")
    log(f"  keys: top {sorted(data)}; [tickets] {sorted(tickets)}; [verbs] {sorted(verbs)}")

    findings += check_agreement(text, data, targets)
    findings += check_access(str(tickets.get("access", "")))
    findings += check_maps(text, data, tree, log)

    access = str(tickets.get("access", ""))
    for needle in ("assignee = currentUser()", "jira_get_user_profile", "shared or service account", "stop"):
        if needle not in access:
            findings.append(f"identity rule: [tickets] access lacks {needle!r}")

    tools = test_jira_verbs.table_tools(reference.read_text(encoding="utf-8"))
    if not tools:
        findings.append(f"form rule: {reference.name} yields no MCP tool table")
    for where, value in leaves(data):
        for tool in TOOL.findall(str(value)):
            if tool not in tools:
                findings.append(f"mcp rule: {where}: {tool} is not in the MCP tool table of {reference.name}")
    for verb, needed in NEEDS.items():
        text_v = str(verbs.get(verb, ""))
        if not text_v.strip():
            findings.append(f"form rule: verbs.{verb} is missing or empty")
            continue
        for tool in sorted(needed - set(TOOL.findall(text_v))):
            findings.append(f"form rule: verbs.{verb} lacks the MCP tool {tool}")
    log(f"  forms: one MCP form per verb, every tool one of the {len(tools)} of {reference.name}; "
        f"{len(text.splitlines())} line(s) read for the REST and credential rules")
    return findings


def scratch_project(tree: Path, starter_text: str) -> Path:
    """A project with the pinned bmad-agent-po installed and the starter written as `bind --jira-store` writes it."""
    root = Path(tempfile.mkdtemp(prefix="jira-starter-"))
    (root / "_bmad" / "custom").mkdir(parents=True)
    (root / "_bmad" / "scripts").mkdir()
    (root / "_bmad-output" / "backlog").mkdir(parents=True)
    shutil.copytree(bmad_tree.skill_dir(tree, "bmad-agent-po"), root / ".claude" / "skills" / "bmad-agent-po")
    shutil.copy(bmad_tree.bmad_script(tree, "config_utils.py"), root / "_bmad" / "scripts" / "config_utils.py")
    # tickets.py (with its sibling frontmatter.py) installs from the bmod-method record into _bmad/method/scripts/
    shutil.copytree(bmad_tree.method_script(tree, "tickets.py").parent, root / "_bmad" / "method" / "scripts")
    (root / "_bmad" / "config.toml").write_text('[core]\noutput_folder = "_bmad-output"\n', encoding="utf-8")
    starter_text = re.sub(r'^key = ""', 'key = "MOCK"', starter_text, count=1, flags=re.M)
    (root / "_bmad" / "custom" / "ticketing-store-config.toml").write_text(starter_text, encoding="utf-8")
    return root


def run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1"}
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", cwd=cwd, env=env, check=False)


def check_upstream(tree: Path, starter_text: str, uv: str, log) -> list[str]:
    findings: list[str] = []
    root = scratch_project(tree, starter_text)
    try:
        scripts = root / ".claude" / "skills" / "bmad-agent-po" / "scripts"
        rs = [uv, "run", "--no-cache", str(scripts / "read_store.py"), "--project-root", str(root)]
        r = run(rs + ["-k", "tickets.store", "-k", "tickets.key"], root)
        got = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("{") else {}
        if got.get("tickets.store") != "jira-onprem" or got.get("tickets.key") != "MOCK":
            findings.append(f"read_store: -k tickets.store -k tickets.key exit {r.returncode}, printed {r.stdout.strip()[:200]!r} {r.stderr.strip()[-200:]}")
        else:
            log(f"  read_store.py -k tickets.store -k tickets.key -> jira-onprem, MOCK (exit 0)")
        for verb in sorted(VERBS):
            r = run(rs + ["-k", f"verbs.{verb}"], root)
            if r.returncode != 0 or "`jira_" not in r.stdout:
                findings.append(f"read_store: -k verbs.{verb} exit {r.returncode}, {len(r.stdout)} char(s), names a jira_ tool: "
                                f"{'`jira_' in r.stdout}; {r.stderr.strip()[-200:]}")
            else:
                log(f"  read_store.py -k verbs.{verb} -> {len(r.stdout.splitlines())} line(s), names jira_ tools (exit 0)")
        r = run(rs, root)
        project_file = tomllib.loads((root / "_bmad" / "custom" / "ticketing-store-config.toml").read_text(encoding="utf-8"))
        if r.returncode != 0 or json.loads(r.stdout or "null") != project_file:
            findings.append(f"read_store: the whole read (exit {r.returncode}) differs from the project file: an upstream starter merged in?")
        else:
            log("  read_store.py (whole config) == the project file: no upstream starter of this name merges in")
        r = run(rs[:4] + ["--starters"], root)
        starters = json.loads(r.stdout or "{}") if r.returncode == 0 else None
        if starters is None or "jira-onprem" in starters:
            findings.append(f"read_store: --starters exit {r.returncode}, lists {sorted(starters or {})}")
        else:
            log(f"  read_store.py --starters -> {sorted(starters)} (no jira-onprem: bind writes the whole file)")
        tp = [uv, "run", "--no-cache", str(root / "_bmad" / "method" / "scripts" / "tickets.py"), "--project-root", str(root), "next", "backlog"]
        r = run(tp, root)
        if r.returncode != 2 or "--synced" not in r.stdout + r.stderr or "jira-onprem" not in r.stdout + r.stderr:
            findings.append(f"tickets.py next backlog: exit {r.returncode}, {(r.stdout + r.stderr).strip()[:200]!r}; expected 2 asking for --synced")
        else:
            log(f"  tickets.py next backlog -> exit 2 {(r.stdout + r.stderr).strip().splitlines()[-1]}")
        r = run(tp + ["--synced"], root)
        out = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith("{") else {}
        if r.returncode != 0 or out.get("store") != "jira-onprem":
            findings.append(f"tickets.py next backlog --synced: exit {r.returncode}, {(r.stdout + r.stderr).strip()[:200]!r}")
        else:
            log(f"  tickets.py next backlog --synced -> exit 0, store {out['store']}")
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return findings


def git_cross_check(log) -> list[str]:
    """The frozen maps equal `git show 8c7dbad:<starter>` when this clone has the commit (CI's shallow clone does not)."""
    git = shutil.which("git")
    if not git:
        log(f"  maps: git not on PATH; the frozen {BASE_COMMIT} text stands")
        return []
    r = subprocess.run([git, "-C", str(REPO), "show", f"{BASE_COMMIT}:{STARTER_PATH}"], capture_output=True, text=True,
                       encoding="utf-8", check=False)
    if r.returncode != 0:
        log(f"  maps: {BASE_COMMIT} is not in this clone (a shallow checkout); the frozen {BASE_COMMIT} text stands")
        return []
    findings = []
    for name, frozen in FROZEN_MAPS.items():
        if (table_block(r.stdout, name) or "").replace("\r\n", "\n") != frozen:
            findings.append(f"maps rule: the frozen [{name}] differs from `git show {BASE_COMMIT}:{STARTER_PATH}`")
    log(f"  maps: the frozen tables equal `git show {BASE_COMMIT}:{STARTER_PATH}`")
    return findings


def mutants(text: str) -> list[tuple[str, str, str, str, str | None]]:
    """(name, old, new, the rule that must break, a rule that must not break)."""
    start = text.index("- With no Atlassian MCP tools available:")
    no_branch = text[start:text.index("Identity: ", start)]
    return [
        ("m1 state review unmapped", 'review = "In Review"', "", "maps rule", None),
        ("m2 REST call re-inserted into setup", "1. `jira_get_user_profile", "1. `GET <site>/rest/api/2/myself`, then `jira_get_user_profile",
         "REST rule", "credential rule"),
        ("m3 REST call only in a TOML comment", "# BMad state -> Jira status.\n", "# BMad state -> Jira status.\n# curl -sS <site>/rest/api/2/myself\n",
         "REST rule", "credential rule"),
        ("m4 credential clause in access", "Failures: a tool", "The token is in JIRA_PERSONAL_TOKEN; never print it.\nFailures: a tool",
         "credential rule", "REST rule"),
        ("m5 changed map entry", 'epic = "Epic"', 'epic = "Feature"', "maps rule", None),
        ("m6 changed map comment only", "# plus label spike", "# plus the label spike", "maps rule", None),
        ("m7 verb query missing", '\nquery = """', '\nquery_removed = """', "keys rule", None),
        ("m8 MCP tool not in the reference", "`jira_add_comment {", "`jira_comment_issue {", "mcp rule", None),
        ("m9 site key re-added", '\nkey = ""', '\nsite = ""        # filled by `bind` from jira_site\nkey = ""', "agreement rule", None),
        ("m10 key comment does not say who fills it", "# filled by `bind` from jira_project_key", "# from jira_project_key", "agreement rule", None),
        ("m11 no-MCP branch removed", no_branch, "", "access rule", None),
        ("m12 no-MCP branch only in a TOML comment", no_branch, "",
         "access rule", None),  # paired with the comment below in run_mutants
        ("m13 no-MCP branch reads 'otherwise continue'", no_branch, "- With no Atlassian MCP tools available: otherwise continue.\n", "access rule", None),
        ("m14 a deferred type mapped: its exemption expires", 'epic = "Epic"', 'epic = "Epic"\nprogram = "Program"', "DEFERRED_TYPES exemption", None),
    ]


def run_mutants(text: str, reference: Path, targets: Path, tree: Path | None, uv: str | None, log) -> list[str]:
    findings: list[str] = []
    quiet = lambda _line: None  # noqa: E731
    for name, old, new, must, must_not in mutants(text):
        if old not in text:
            findings.append(f"mutant {name}: {old[:50]!r} not found in {STARTER.name}")
            continue
        copy = text.replace(old, new, 1)
        if name.startswith("m12"):
            # the whole no-MCP branch moved into comments above [tickets]: a comment must not satisfy the access fence
            commented = "".join(f"# {line}\n" for line in old.splitlines())
            copy = copy.replace("[tickets]\n", commented + "[tickets]\n", 1)
        red = check_starter(copy, reference, targets, tree, quiet)
        hit = [f for f in red if must in f]
        stray = [f for f in red if must_not and must_not in f]
        extra = ""
        if name.startswith("m7") and tree is not None and uv:
            root = scratch_project(tree, copy)
            try:
                rs = root / ".claude" / "skills" / "bmad-agent-po" / "scripts" / "read_store.py"
                r = run([uv, "run", "--no-cache", str(rs), "--project-root", str(root), "-k", "verbs.query"], root)
                if r.returncode == 2 and "missing: verbs.query" in r.stderr:
                    extra = "; read_store.py -k verbs.query exit 2 `missing: verbs.query`"
                else:
                    findings.append(f"mutant {name}: read_store.py -k verbs.query exit {r.returncode}, expected 2 `missing: verbs.query`")
            finally:
                shutil.rmtree(root, ignore_errors=True)
        ok = bool(hit) and not stray
        log(f"  {'ok  ' if ok else 'FAIL'} mutant {name}: {(hit[0][:170] if hit else 'stayed green on ' + must)}{extra}"
            + (f"; also broke {must_not}: {stray[0][:100]}" if stray else ""))
        if not ok:
            findings.append(f"mutant {name}: " + (f"broke {must_not} too" if stray else f"{must} stayed green"))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--starter", type=Path, default=STARTER)
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--targets", type=Path, default=TARGETS)
    parser.add_argument("--tree", type=Path, default=os.environ.get("BMAD_TREE"), help="BMAD-METHOD checkout at the pinned commit")
    parser.add_argument("--mutants", action="store_true", help="also run the mutants of the starter")
    args = parser.parse_args(argv)
    for path in (args.starter, args.reference, args.targets):
        if not path.is_file():
            print(f"prerequisite missing: {path}", file=sys.stderr)
            return 2
    tree = args.tree.resolve() if args.tree else None
    if tree is not None and not bmad_tree.has_file(tree, "bmad-agent-po", "scripts", "read_store.py"):
        print(f"prerequisite missing: {tree} holds no skills/method/bmad-agent-po (not a BMAD v7.2.0 tree)", file=sys.stderr)
        return 2
    uv = shutil.which("uv")
    if tree is not None and not uv:
        print("uv not on PATH", file=sys.stderr)
        return 2
    text = args.starter.read_text(encoding="utf-8")
    log = print
    print(f"{args.starter.name}")
    findings = check_starter(text, args.reference, args.targets, tree, log)
    findings += git_cross_check(log)
    if tree is not None:
        findings += check_upstream(tree, text, uv, log)
    else:
        print("  - read_store.py / tickets.py checks skipped: no --tree / BMAD_TREE")
    if args.mutants:
        findings += run_mutants(text, args.reference, args.targets, tree, uv, log)
    if findings:
        print(f"jira-onprem starter failed ({len(findings)}):", file=sys.stderr)
        for finding in findings:
            print(f"  {finding}", file=sys.stderr)
        return 1
    print(f"OK: {args.starter.name} holds one MCP form per verb, no REST form and no credential, the MCP conditional "
          f"in access, keys that agree with [store.answers], and the {BASE_COMMIT} maps"
          + ("; read_store.py and tickets.py read it" if tree else "")
          + ("; every mutant red on its rule" if args.mutants else ""))
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
