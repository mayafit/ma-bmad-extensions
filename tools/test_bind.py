#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Tests of `skills/ma-atlassian-bind/scripts/bind.py` (Story 38.3; FR289, FR290, FR291, FR300, FR301, FR303).

A scratch project gets the pinned `core-tools` and `method` skills (the member lists read from the tree's
records, copied, not installed through the Skills CLI) and this repository's `ma-atlassian` record and members,
then `setup.py --module-answers` writes the five answers of FR300. Each case runs on a fresh copy of that project's
`_bmad/` against the copied skills, and calls `bind.main()` in process (the resolver and `resolve_config.py`
still run as `uv run --no-cache` subprocesses, as in a real run). The store starter is the shipped one,
`skills/ma-atlassian-bind/config/jira-onprem-ticketing.toml` (Story 38.2), unless `--starter FILE` names
another; the expected key counts are read from it.

The bind target table is the ten slots on seven skills of Decision P5-13.2 as Story 41.1 extended it; the
one target without a `workflow.md` is `bmad-facilitate`, whose `on_complete` stays unbound.

The texts each slot carries are the conditionals of Story 40.3 (Decisions P5-12.2, P5-12.3, P5-13.3): with
Atlassian MCP tools the agent publishes and reads through them, with none it runs the stock BMAD flow against
the local initiative store under `core.output_folder`. The `conditional` and `no-credentials` cases read the
texts as `bind` resolves them and carry their own table mutants, so a text that loses a branch, names a
degraded Atlassian path, re-introduces a `.cjs` script or carries an endpoint or a credential fails here.

Cases: the conditional over every slot and the credential fence over the written files (Story 40.3); fresh bind (every slot, each declared by the installed `customize.toml` with its shape, `status` bound,
`on_complete` absent from `bmad-facilitate.toml`, every written file clean under `resolve_customization.py
--check`, the store file, Sofia's `read_store.py`, the target without `workflow.md` through the resolver);
idempotent re-bind (no write); user-key collision (file unchanged) and a scalar in the personal layer;
undeclared key (slot missing, never written, an earlier pair removed); unparsable file and damaged markers
(unchanged); existing header reused, CRLF and no-final-newline bytes kept; unbind restoring every file byte for
byte (created files deleted, user store keys kept); status (destinations, missing answers, `tickets_space`
fallback, outdated after an answer change); not installed; starter missing; a personal layer that does not parse
on the target without `workflow.md` (the resolver check restores the file); a file `resolve_customization.py
--check` rejects (an undeclared key: refused, left byte for byte; Decision P5-13.4); `render_skill.py` on the
bound targets that have a `workflow.md`; the output through `tools/validate_customize.py`; the command line
through `uv run --no-cache`.

`--mutants` applies one source mutation per copy of `bind.py` and requires the case named for it to fail.

Usage: uv run --no-cache tools/test_bind.py --tree BMAD_TREE [--mutants] [--case NAME ...] [--starter FILE]
Exit: 0 every case passed (and every mutant red), 1 otherwise, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
import traceback
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import bmad_tree  # noqa: E402  (tools/bmad_tree.py: the grouped upstream layout)

SKILL = REPO / "skills" / "ma-atlassian-bind"
SCRIPT = SKILL / "scripts" / "bind.py"
TARGETS = SKILL / "references" / "bind-targets.toml"
STARTER = SKILL / "config" / "jira-onprem-ticketing.toml"
VALIDATOR = HERE / "validate_customize.py"
CORE_RECORDS = ("bmod-core-tools", "bmod-method")
MODULE_FOLDERS = ("bmod-ma-atlassian", "ma-atlassian-bind", "ma-atlassian-confluence-plan", "ma-atlassian-confluence-record-root-page")
NO_WORKFLOW = ("bmad-facilitate",)  # the one bind target without a workflow.md at BMAD v7.2.0 (P5-13.4)
SLOTS = 10  # Decision P5-13.2 + Story 41.1 (bmad-agent-dev): ten slots on seven skills
# The five questions of FR300 (Decision P5-12.6), as `bmod-ma-atlassian/bmod.toml` declares them since Story
# 40.4. Four more were asked before it -- two sites and two MCP server names -- and the setup below answers
# exactly what the record lists, so a question re-added to the record would make this dict incomplete and the
# run fail rather than pass quietly.
ANSWERS = {
    "jira_project_key": "SHOP",
    "planning_space": "PLAN",
    "planning_root_page": "",
    "tickets_space": "",
    "tickets_root_page": "",
}
OLD = 978307200  # an mtime no write can produce


class Prerequisite(RuntimeError):
    pass


def leaf_paths(table: dict, prefix: str = "") -> list[str]:
    out: list[str] = []
    for key, value in table.items():
        out += leaf_paths(value, f"{prefix}{key}.") if isinstance(value, dict) else [f"{prefix}{key}"]
    return out


def uv() -> str:
    found = shutil.which("uv")
    if not found:
        raise Prerequisite("uv not on PATH")
    return found


def run(argv: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, env=env, check=False)


def load(path: Path):
    spec = importlib.util.spec_from_file_location(f"bind_{abs(hash(str(path)))}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module  # dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


# ----------------------------------------------------------------------------- the scratch project


class World:
    """The base project (skills + `_bmad/` after setup) and per-case copies."""

    def __init__(self, tree: Path, work: Path, starter: Path) -> None:
        self.tree, self.work, self.starter = tree, work, starter
        self.base = work / "base"
        self.skills = self.base / ".claude" / "skills"
        self.counter = 0
        self.keys = len(leaf_paths(tomllib.loads(starter.read_text(encoding="utf-8"))))

    def build(self) -> None:
        names: list[str] = []
        for record in CORE_RECORDS:
            data = tomllib.loads((bmad_tree.skill_dir(self.tree, record) / "bmod.toml").read_text(encoding="utf-8"))["bmod"]
            names += [record, *data["skills"]]
        self.skills.mkdir(parents=True)
        for name in names:  # skills/<module>/<name>/ upstream; side by side in the installed folder
            shutil.copytree(bmad_tree.skill_dir(self.tree, name), self.skills / name)
        for name in MODULE_FOLDERS:
            shutil.copytree(REPO / "skills" / name, self.skills / name, ignore=shutil.ignore_patterns("__pycache__"))
        setup = [uv(), "run", "--no-cache", str(bmad_tree.bmad_script(self.tree, "setup.py")), "--project-root",
                 str(self.base), "--skill", str(self.skills / "bmad"), "--root", str(self.skills)]
        # every pending question answered: ma-atlassian's with ANSWERS, the core modules' (v7.2.0 asks some,
        # e.g. core-tools.design_system) with their defaults, as install_test.py does
        listed = run(setup + ["--list-config-questions"])
        if listed.returncode != 0:
            raise Prerequisite(f"setup.py --list-config-questions exited {listed.returncode}: {listed.stderr or listed.stdout}")
        tables: dict[str, dict] = {"ma-atlassian": dict(ANSWERS)}
        for question in json.loads(listed.stdout):
            if question["module"] != "ma-atlassian":
                tables.setdefault(question["module"], {})[question["key"]] = question.get("default", "")
        answers = self.work / "answers.toml"
        answers.write_text("".join(f'[modules."{module}"]\n' + "".join(f"{json.dumps(k)} = {json.dumps(v)}\n" for k, v in values.items()) + "\n"
                                   for module, values in sorted(tables.items())), encoding="utf-8")
        result = run(setup + ["--module-answers", str(answers)])
        answers.unlink()
        if result.returncode != 0:
            raise Prerequisite(f"setup.py --module-answers exited {result.returncode}: {result.stderr or result.stdout}")
        self.names = names

    def project(self) -> Path:
        self.counter += 1
        project = self.work / f"p{self.counter:02d}"
        shutil.copytree(self.base / "_bmad", project / "_bmad", ignore=shutil.ignore_patterns("render"))
        return project

    def skills_copy(self, drop: tuple[str, ...] = ()) -> Path:
        self.counter += 1
        root = self.work / f"s{self.counter:02d}"
        shutil.copytree(self.skills, root, ignore=lambda d, names: [n for n in names if Path(d) == self.skills and n in drop])
        return root


class Runner:
    def __init__(self, world: World, module) -> None:
        self.w, self.b = world, module

    def call(self, command: str, project: Path, skills: Path | None = None, starter: Path | None = None,
             jira_store: bool = True) -> tuple[int, list[str]]:
        """`jira_store` passes `--jira-store` (Story 40.1): the cases written before it bind the Jira store."""
        lines: list[str] = []
        code = self.b.main([command, "--project-root", str(project), "--skills-root", str(skills or self.w.skills),
                            "--targets", str(TARGETS), "--starter", str(starter or self.w.starter)]
                           + (["--jira-store"] if jira_store else []), out=lines.append)
        return code, lines


def custom(project: Path, name: str) -> Path:
    return project / "_bmad" / "custom" / name


def slot_lines(lines: list[str], state: str) -> list[str]:
    return [l for l in lines if l.split(": ", 1)[-1].startswith(state) and (" [workflow] " in l or " [agent] " in l)]


def table_slots() -> list[dict]:
    return tomllib.loads(TARGETS.read_text(encoding="utf-8"))["slot"]


def resolve(world: World, project: Path, skill: str, keys: list[str], skills: Path | None = None) -> dict:
    argv = [uv(), "run", "--no-cache", str(project / "_bmad" / "scripts" / "resolve_customization.py"),
            "--skill", str((skills or world.skills) / skill), "--project-root", str(project)]
    for key in keys:
        argv += ["--key", key]
    result = run(argv)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def contract_check(world: World, project: Path, skill: str) -> dict:
    """`resolve_customization.py --check` (BMAD v7.2.0) on one skill: the report, independent of bind.py."""
    result = run([uv(), "run", "--no-cache", str(project / "_bmad" / "scripts" / "resolve_customization.py"),
                  "--skill", str(world.skills / skill), "--project-root", str(project), "--check"])
    assert result.returncode in (0, 1), result.stderr
    return json.loads(result.stdout)


def validator(world: World, project: Path) -> subprocess.CompletedProcess:
    return run([uv(), "run", "--no-cache", str(VALIDATOR), "--tree", str(world.tree), "--custom-dir", str(project / "_bmad" / "custom")])


def set_team_answers(project: Path, **values: str) -> None:
    custom(project, "config.toml").write_text(
        "[modules.ma-atlassian]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in values.items()), encoding="utf-8")


# ----------------------------------------------------------------------------- cases


# --------------------------------------------------------- the conditional texts (Story 40.3; AC1-AC4)
#
# Every slot's text is a conditional with two complete branches (Decision P5-12.2): what the agent does with
# Atlassian MCP tools, and what it does with none, which is the stock BMAD flow against the local initiative
# store (P5-12.3). The checks below read the texts as `bind` resolves them -- through the shipped bind.py, so a
# placeholder that no longer has a source fails here too -- and name the slot by skill, table and key.

MCP_BRANCH = "With Atlassian MCP tools available"
NO_MCP_BRANCH = "With no Atlassian MCP tools available:"
LOCAL_STORE = "initiative store under `core.output_folder`"
# A fallback that reaches for one of these is a second Atlassian integration wearing the fallback's name, which
# is what P5-12.3 rules out; `.cjs` is a deleted engine script (Story 40.2, AC3).
DEGRADED = {
    "a mirror": re.compile(r"\bmirror", re.I),
    "a queue": re.compile(r"\bqueu(?:e|ed|ing)\b", re.I),
    "a retry": re.compile(r"\bretry|\bretries|\btry again|\btries again", re.I),
    "a wait for Confluence": re.compile(r"comes? back|is back again|when Confluence returns|once Confluence is", re.I),
    "an offline mode": re.compile(r"\boffline\b", re.I),
    "a deleted engine script": re.compile(r"\.cjs\b", re.I),
}
# Nothing bind writes may carry an endpoint or a credential (FR289, FR290; AC4).
BANNED_IN_WRITTEN = {
    "a REST endpoint": re.compile(r"rest/api/", re.I),
    "a Confluence credential variable": re.compile(r"CONFLUENCE_PERSONAL_TOKEN"),
    "a Jira credential variable": re.compile(r"JIRA_PERSONAL_TOKEN"),
    "an Authorization header": re.compile(r"Authorization", re.I),
    "a site URL": re.compile(r"https?://"),
}


def resolved_slots(targets: Path = TARGETS) -> list[tuple[str, list[str]]]:
    """(slot name, the text(s) bind writes into it) for every slot of `targets`, resolved as bind resolves."""
    shipped = load(SCRIPT)
    table = shipped.load_table(targets)
    values = shipped.derived(ANSWERS)
    out = []
    for slot in table.slots:
        value = shipped.slot_value(slot, table, values)
        out.append((f"{slot.skill} [{slot.table}] {slot.key}", value if isinstance(value, list) else [value]))
    return out


def conditional_problems(targets: Path = TARGETS) -> list[str]:
    """Every slot of `targets`, text by text: both branches named, the fallback local, no banned word."""
    slots = resolved_slots(targets)
    problems = [] if len(slots) == SLOTS else [f"{len(slots)} slot(s), expected {SLOTS} (Decision P5-13.2)"]
    for name, texts in slots:
        for index, text in enumerate(texts, 1):
            label = name if len(texts) == 1 else f"{name} (text {index} of {len(texts)})"
            if MCP_BRANCH not in text:
                problems.append(f"{label}: no with-MCP branch ({MCP_BRANCH!r})")
            if NO_MCP_BRANCH not in text:
                problems.append(f"{label}: no no-MCP branch ({NO_MCP_BRANCH!r}); "
                                "a text without one leaves an agent with no MCP server nothing to do")
            elif LOCAL_STORE not in text.split(NO_MCP_BRANCH, 1)[1]:
                problems.append(f"{label}: the no-MCP branch does not name the local initiative store")
            for what, pattern in DEGRADED.items():
                if pattern.search(text):
                    problems.append(f"{label}: names {what}")
    return problems


def mutate(work: Path, tag: str, old: str, new: str) -> Path:
    """A copy of the bind target table with one replacement, for a fence's own mutant."""
    text = TARGETS.read_text(encoding="utf-8")
    assert text.count(old) == 1, f"mutant {tag}: {old[:60]!r} occurs {text.count(old)} times"
    copy = work / f"targets-{tag}.toml"
    copy.write_text(text.replace(old, new), encoding="utf-8")
    return copy


def c_conditional(r: Runner) -> None:
    """AC1, AC2, AC3: every slot resolves, names both branches, falls back to the local store, no .cjs."""
    assert not conditional_problems(), conditional_problems()
    assert len(resolved_slots()) == SLOTS
    work = r.w.work
    # Each mutant must be caught, and caught by the slot (or the count) it damages.
    mutants = [
        ("no-fallback", "{no_mcp_branch} read the ticket's own file", "Otherwise, continue. ",
         "bmad-build [workflow] activation_steps_prepend"),
        ("no-mcp-branch", "publish_planning = \"{mcp_branch} publish each", "publish_planning = \"Publish each",
         "bmad-facilitate [workflow] external_handoffs"),
        # any .cjs, not one of the three deleted names: tools/test_atlassian_reduction.py bans naming those
        ("cjs-back", "(content_format markdown)", "(run publish_pages.cjs)",
         "bmad-facilitate [workflow] external_handoffs"),
        ("queued-fallback", "The changed ticket and plan files in {local_store} are",
         "Queue the pages and publish them when Confluence comes back. The changed ticket and plan files in {local_store} are",
         "bmad-agent-po [workflow] board_after"),
        ("fallback-not-local", "read the documents of earlier runs in {local_store} and use what applies",
         "use whatever you remember", "bmad-facilitate [workflow] external_sources"),
        # Named for when the table had nine slots; Story 41.1 made it ten, so this adds an
        # eleventh. The tag is kept so the mutant's history stays greppable.
        ("tenth-slot", "[text]\npublish_planning", "[text]\nbare = \"Publish the document.\"\npublish_planning",
         "expected 10"),
    ]
    for tag, old, new, expected in mutants:
        copy = mutate(work, tag, old, new)
        if tag == "tenth-slot":
            copy.write_text(copy.read_text(encoding="utf-8")
                            + '\n[[slot]]\nskill = "bmad-build"\ntable = "workflow"\nkey = "activation_steps_append"\n'
                              'role = "one slot too many, with no conditional"\nform = "list"\ntext = "bare"\n', encoding="utf-8")
        problems = conditional_problems(copy)
        assert any(expected in p for p in problems), (tag, problems)
    # the mutated tables are data for the checker only; the shipped table is still clean
    assert not conditional_problems()


def c_no_credentials(r: Runner) -> None:
    """AC4: no endpoint and no credential in the files bind actually wrote, nor in any resolved slot text."""
    p = r.w.project()
    code, out = r.call("bind", p)
    assert code == 0, out
    written = sorted({custom(p, f"{s['skill']}.toml") for s in table_slots()} | {custom(p, "ticketing-store-config.toml")})
    assert len(written) == 8 and all(f.is_file() for f in written), [f.name for f in written]
    hits = []
    for path in written:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for what, pattern in BANNED_IN_WRITTEN.items():
                match = pattern.search(line)
                if match:
                    hits.append(f"{path.name} line {number}: {what}: {match.group(0)}")
    for name, texts in resolved_slots():
        for text in texts:
            for what, pattern in BANNED_IN_WRITTEN.items():
                match = pattern.search(text)
                if match:
                    hits.append(f"{name}: {what}: {match.group(0)}")
    assert not hits, hits
    # the fence's own mutants: each banned token, re-inserted into a text, must be found
    for tag, token in (("endpoint", "rest/api/content"), ("credential", "CONFLUENCE_PERSONAL_TOKEN"),
                       ("header", "Authorization: Bearer"), ("site", "https://wiki.example.test")):
        copy = mutate(r.w.work, f"banned-{tag}", "{no_mcp_branch} publish nothing, call no Confluence tool and make no network request. The finished document",
                      "{no_mcp_branch} fall back to " + token + ". The finished document")
        found = [f"{name}: {what}" for name, texts in resolved_slots(copy) for text in texts
                 for what, pattern in BANNED_IN_WRITTEN.items() if pattern.search(text)]
        assert any("bmad-facilitate [workflow] external_handoffs" in f for f in found), (tag, found)


def c_fresh(r: Runner) -> None:
    p = r.w.project()
    code, out = r.call("bind", p)
    assert code == 0, out
    slots = table_slots()
    assert len(slot_lines(out, "written")) == len(slots) == SLOTS, out
    # FR303: every slot is declared by the installed (v7.2.0) customize.toml with the shape the table writes
    for s in slots:
        default = tomllib.loads((r.w.skills / s["skill"] / "customize.toml").read_text(encoding="utf-8"))
        found, value = r.b.lookup(default, f"{s['table']}.{s['key']}")
        assert found and isinstance(value, list if s["form"] == "list" else str), (s["skill"], s["key"])
    # P5-13.2: bmad-facilitate on_complete stays unbound
    facilitate = tomllib.loads(custom(p, "bmad-facilitate.toml").read_text(encoding="utf-8"))
    assert "on_complete" not in facilitate["workflow"], facilitate
    assert "on_complete" not in custom(p, "bmad-facilitate.toml").read_text(encoding="utf-8")
    # P5-13.4: every file bind wrote passes resolve_customization.py --check
    for skill in sorted({s["skill"] for s in slots}):
        report = contract_check(r.w, p, skill)
        assert report["ok"] and not report["errors"], (skill, report)
    code, status = r.call("status", p)
    assert code == 0 and len(slot_lines(status, "bound")) == SLOTS and status[-1] == "status: bound", status
    for skill in {s["skill"] for s in slots}:
        text = custom(p, f"{skill}.toml").read_text(encoding="utf-8")
        for s in (s for s in slots if s["skill"] == skill):
            assert f"# ma-atlassian:start {s['table']}.{s['key']}\n" in text, (skill, s["key"])
        assert text.count("# ma-atlassian:end") == text.count("# ma-atlassian:start ")
    store = custom(p, "ticketing-store-config.toml")
    data = tomllib.loads(store.read_text(encoding="utf-8"))
    # Story 40.1 AC3 (P5-12.4): `site` and `mcp_server` are gone; `key` is the one key bind fills
    assert data["tickets"]["store"] == "jira-onprem" and data["tickets"]["key"] == ANSWERS["jira_project_key"]
    assert "site" not in data["tickets"] and "mcp_server" not in data["tickets"], data["tickets"].keys()
    starter = tomllib.loads(r.w.starter.read_text(encoding="utf-8"))
    for path, value in r.b.leaves(starter):
        if path != "tickets.key":
            assert r.b.lookup(data, path) == (True, value), path
    rs = run([uv(), "run", "--no-cache", str(r.w.skills / "bmad-agent-po" / "scripts" / "read_store.py"),
              "--project-root", str(p), "-k", "tickets.store", "-k", "tickets.key", "-k", "verbs.write"])
    got = json.loads(rs.stdout)
    assert rs.returncode == 0 and got["tickets.store"] == "jira-onprem" and got["tickets.key"] == ANSWERS["jira_project_key"], rs.stdout + rs.stderr
    # the target without workflow.md: present, bound, and the resolver returns our value
    for skill in NO_WORKFLOW:
        assert not (r.w.skills / skill / "workflow.md").exists(), f"{skill} has a workflow.md at the pin"
        mine = [s for s in slots if s["skill"] == skill]
        assert mine, skill
        resolved = resolve(r.w, p, skill, [f"{s['table']}.{s['key']}" for s in mine])
        own = tomllib.loads(custom(p, f"{skill}.toml").read_text(encoding="utf-8"))
        for s in mine:
            path = f"{s['table']}.{s['key']}"
            assert r.b.contains(resolved[path], r.b.lookup(own, path)[1]), (skill, path)
    # values: answers substituted, MCP server name never embedded, {project-root} left for the agent
    po = custom(p, "bmad-agent-po.toml").read_text(encoding="utf-8")
    # Sofia's facts point at the store's identity rule (the starter's [tickets] access) instead of copying it
    assert "-k tickets.access" in po and "currentUser()" not in po and "currentUser()" in data["tickets"]["access"], po
    assert ANSWERS["jira_project_key"] in po and "mcp_server" not in po
    assert "{project-root}" in po and "{planning_root}" not in po and "{tickets_space}" not in po


def c_idempotent(r: Runner) -> None:
    p = r.w.project()
    assert r.call("bind", p)[0] == 0
    files = sorted(custom(p, "").glob("*.toml"))
    before = {f: f.read_bytes() for f in files}
    for f in files:
        os.utime(f, (OLD, OLD))
    code, out = r.call("bind", p)
    assert code == 0, out
    assert len(slot_lines(out, "unchanged")) == SLOTS and not slot_lines(out, "written") and not slot_lines(out, "updated"), out
    assert any(f"0 key(s) written, 0 updated, {r.w.keys} unchanged" in l for l in out), out
    for f in files:
        assert f.read_bytes() == before[f] and int(f.stat().st_mtime) == OLD, f"{f.name} rewritten by an idempotent bind"


def c_collision(r: Runner) -> None:
    p = r.w.project()
    user = b'# our team\n[workflow]\nexternal_handoffs = ["Mirror every document to our wiki."]\n'
    fac = custom(p, "bmad-facilitate.toml")
    fac.write_bytes(user)
    po_user = custom(p, "bmad-agent-po.user.toml")
    po_user.write_bytes(b'[workflow]\nboard_after = "Tell me when done."\n')
    code, out = r.call("bind", p)
    assert code == 1, out
    assert any(l.startswith("bmad-facilitate [workflow] external_handoffs: collision (user value in _bmad/custom/bmad-facilitate.toml; file unchanged)") for l in out), out
    assert any(l.startswith("bmad-facilitate [workflow] external_sources: not written (the file has a collision)") for l in out), out
    assert fac.read_bytes() == user, "a file with a collision was changed"
    assert any(l.startswith("bmad-agent-po [workflow] board_after: collision (user layer)") for l in out), out
    assert not custom(p, "bmad-agent-po.toml").exists(), "bmad-agent-po.toml written although the personal layer sets board_after"
    assert any(l.startswith("bmad-build [workflow] activation_steps_prepend: written") for l in out), "other targets must still bind"
    code, out = r.call("status", p)
    assert any("bmad-facilitate [workflow] external_handoffs: collision (user value in _bmad/custom/bmad-facilitate.toml)" in l for l in out), out
    assert any("bmad-agent-po [workflow] board_after: collision (user value in bmad-agent-po.user.toml)" in l for l in out), out
    # AC5/AC6: the refused file is byte-identical after the bind, and unbind restores the tree with the
    # collision in place. A collision is about the key, not the text the new conditional carries.
    assert fac.read_bytes() == user and po_user.read_bytes() == b'[workflow]\nboard_after = "Tell me when done."\n'
    before = {f.name: f.read_bytes() for f in sorted(custom(p, "").glob("*.toml"))}
    code, out = r.call("unbind", p)
    assert code == 0, out
    assert fac.read_bytes() == user, "unbind changed the file bind refused"
    assert po_user.read_bytes() == before["bmad-agent-po.user.toml"], "unbind touched the personal layer"
    for name in ("bmad-build.toml", "bmad-build-auto.toml", "bmad-code-review.toml", "bmad-retrospective.toml"):
        assert not custom(p, name).exists(), f"{name}, created by bind, not deleted by unbind"


def c_undeclared(r: Runner) -> None:
    p = r.w.project()
    assert r.call("bind", p)[0] == 0
    skills = r.w.skills_copy()
    cfg = skills / "bmad-facilitate" / "customize.toml"
    text = cfg.read_text(encoding="utf-8")
    assert "\nexternal_sources = []" in text
    cfg.write_text(text.replace("\nexternal_sources = []", "\n"), encoding="utf-8")
    po = skills / "bmad-agent-po" / "customize.toml"
    po.write_text(po.read_text(encoding="utf-8").replace('\nstore_after = ""', '\nstore_after = []'), encoding="utf-8")
    code, out = r.call("bind", p, skills=skills)
    assert code == 0, out
    assert any(l.startswith("bmad-facilitate [workflow] external_sources: slot missing") and "stale pair removed" in l for l in out), out
    assert any(l.startswith("bmad-agent-po [workflow] store_after: slot missing") for l in out), out
    fac = tomllib.loads(custom(p, "bmad-facilitate.toml").read_text(encoding="utf-8"))
    assert "external_sources" not in fac["workflow"] and "external_handoffs" in fac["workflow"], fac
    assert "store_after" not in tomllib.loads(custom(p, "bmad-agent-po.toml").read_text(encoding="utf-8"))["workflow"]
    q = r.w.project()
    code, out = r.call("bind", q, skills=skills)
    assert not r.b.lookup(tomllib.loads(custom(q, "bmad-facilitate.toml").read_text(encoding="utf-8")), "workflow.external_sources")[0]
    code, out = r.call("status", q, skills=skills)
    assert any(l.startswith("bmad-facilitate [workflow] external_sources: slot missing") for l in out), out
    # render_skill.py would halt bmad-agent-po on an undeclared key; the output must render against the changed skill
    result = run([uv(), "run", "--no-cache", str(q / "_bmad" / "scripts" / "render_skill.py"), "--project-root", str(q),
                  "--skill", str(skills / "bmad-agent-po")])
    assert result.returncode == 0, result.stdout[-500:]


def c_unparsable(r: Runner) -> None:
    p = r.w.project()
    bad = b"[workflow\nexternal_handoffs = \n"
    fac = custom(p, "bmad-facilitate.toml")
    fac.write_bytes(bad)
    damaged = b"[workflow]\n# ma-atlassian:start workflow.activation_steps_prepend\nactivation_steps_prepend = []\n"
    build = custom(p, "bmad-build.toml")
    build.write_bytes(damaged)
    code, out = r.call("bind", p)
    assert code == 1, out
    assert any(l.startswith("bmad-facilitate [workflow] external_handoffs: refused") and "does not parse as TOML" in l for l in out), out
    assert any(l.startswith("bmad-build [workflow] activation_steps_prepend: refused") and "no end marker" in l for l in out), out
    assert fac.read_bytes() == bad and build.read_bytes() == damaged, "a refused file was changed"
    code, out = r.call("unbind", p)
    assert code == 1 and fac.read_bytes() == bad and build.read_bytes() == damaged, out


def c_bytes(r: Runner) -> None:
    p = r.w.project()
    fac = custom(p, "bmad-facilitate.toml")
    # bmad-facilitate declares only [workflow]: a second table would be an undeclared key, which --check refuses
    fac_user = b"# team planning rules\r\n[workflow]\r\npersistent_facts = [\r\n  \"Money is integer cents.\",\r\n]\r\n\r\n# keep this comment\r\n"
    fac.write_bytes(fac_user)
    build = custom(p, "bmad-build.toml")
    build_user = b"[workflow]\nactivation_steps_append = []"  # no final newline
    build.write_bytes(build_user)
    code, out = r.call("bind", p)
    text = fac.read_bytes()
    assert code == 0, out
    assert text.startswith(b"# team planning rules\r\n[workflow]\r\npersistent_facts = [\r\n  \"Money is integer cents.\",\r\n]\r\n# ma-atlassian:start workflow.external_handoffs\r\n"), text[:300]
    assert text.count(b"[workflow]") == 1, "the existing [workflow] header was not reused"
    assert b"ma-atlassian:created" not in text
    assert not any(line.endswith(b"\n") and not line.endswith(b"\r\n") for line in text.splitlines(keepends=True)), "an LF line in a CRLF file"
    assert text.endswith(b"# ma-atlassian:end\r\n\r\n# keep this comment\r\n"), text[-120:]
    data = tomllib.loads(text.decode("utf-8"))
    assert data["workflow"]["persistent_facts"] == ["Money is integer cents."]
    u = build.read_bytes()
    assert u.startswith(build_user + b"\n# ma-atlassian:start workflow.activation_steps_prepend\n") and u.endswith(b"# ma-atlassian:end"), u


def c_unbind(r: Runner) -> None:
    p = r.w.project()
    originals = {
        "bmad-facilitate.toml": b"# team planning rules\r\n[workflow]\r\npersistent_facts = [\"x\"]\r\n\r\n# keep\r\n",
        "bmad-code-review.toml": b"[workflow]\nactivation_steps_append = []",
        "bmad-agent-po.toml": b"# Sofia team rules\n[workflow]\npublication = \"on_start\"\n",
        "bmad-build.toml": b"[workflow]\n",
        "ticketing-store-config.toml": b"# our store\n[tickets]\nkey = \"OPS\"\n",
    }
    for name, data in originals.items():
        custom(p, name).write_bytes(data)
    code, out = r.call("bind", p)
    assert code == 0, out
    assert any("1 kept (user value): tickets.key" in l for l in out), out
    store = tomllib.loads(custom(p, "ticketing-store-config.toml").read_text(encoding="utf-8"))
    assert store["tickets"]["key"] == "OPS" and store["tickets"]["store"] == "jira-onprem"
    code, out = r.call("status", p)
    assert any(f"ticketing-store-config.toml: bound ({r.w.keys - 1} of {r.w.keys} starter key(s) written by bind, 1 kept from the user)" in l for l in out), out
    code, out = r.call("unbind", p)
    assert code == 0, out
    for name, data in originals.items():
        assert custom(p, name).read_bytes() == data, f"{name} not restored: {custom(p, name).read_bytes()!r}"
    created = {f"{s['skill']}.toml" for s in table_slots()} - set(originals)
    for name in created:
        assert not custom(p, name).exists(), f"{name}, created by bind, not deleted by unbind"
    # Story 40.4 AC2: all five questions are team-scoped, so setup writes no `config.user.toml` on this
    # module's behalf -- the scratch project is answered through `setup.py --module-answers` and the file is
    # simply never created. Neither bind nor unbind may create one, and a personal layer a USER wrote must
    # survive unbind untouched, which is what the file below checks (it is never bind's to remove).
    assert not custom(p, "config.user.toml").exists(), "a user-scoped answer file exists; the module declares none"
    mine = custom(p, "bmad-build.user.toml")
    mine.write_bytes(b"[workflow]\nmine = 1\n")
    code, out = r.call("unbind", p)
    assert code == 0 and out[-1].endswith("nothing was bound"), out
    assert mine.read_bytes() == b"[workflow]\nmine = 1\n", "unbind touched a personal layer it never wrote"
    assert not custom(p, "config.user.toml").exists(), "unbind created a user-scoped answer file"


def c_status(r: Runner) -> None:
    p = r.w.project()
    code, out = r.call("status", p)
    assert code == 0, out
    # AC9 of Story 40.4: the five questions of FR300. No destination line names a site -- the MCP server
    # carries it -- and the only required answers are `jira_project_key` and `planning_space`.
    assert out[0] == "destination planning: space PLAN, root page (empty: a page named for the project)", out[0]
    assert out[1].startswith("destination tickets: space PLAN (empty: the planning space)"), out[1]
    assert not any("site http" in l for l in out), out
    assert len(slot_lines(out, "unbound")) == SLOTS and out[-1].startswith("status: unbound"), out
    set_team_answers(p, planning_space="")
    code, out = r.call("status", p)
    assert "unbound: missing answer planning_space" in out, out
    missing = [l for l in out if l.startswith("unbound: missing answer ")]
    assert missing == ["unbound: missing answer planning_space"], missing
    code, out = r.call("bind", p)
    assert code == 2 and "unbound: missing answer planning_space" in out, out
    assert not custom(p, "bmad-facilitate.toml").exists(), "bind wrote with a required answer empty"
    # the other required answer, alone: each of the two refuses on its own and names only itself
    set_team_answers(p, jira_project_key="")
    code, out = r.call("status", p)
    assert [l for l in out if l.startswith("unbound: missing answer ")] == ["unbound: missing answer jira_project_key"], out
    code, out = r.call("bind", p)
    assert code == 2 and not custom(p, "bmad-facilitate.toml").exists(), out
    set_team_answers(p, tickets_space="TIX", tickets_root_page="Tickets home")
    assert r.call("bind", p)[0] == 0
    code, out = r.call("status", p)
    assert out[1] == "destination tickets: space TIX, root page Tickets home", out[1]
    assert out[-1] == "status: bound", out
    build = custom(p, "bmad-build.toml").read_text(encoding="utf-8")
    assert "space TIX, under the page \\\"Tickets home\\\"" in build and "space PLAN" not in build, build
    set_team_answers(p, tickets_space="TIX", tickets_root_page="Tickets archive")
    code, out = r.call("status", p)
    # every slot that names the tickets destination; the planning slots and Sofia's facts do not
    assert len(slot_lines(out, "outdated")) == SLOTS - 3 and any(l.startswith("bmad-agent-po [agent] persistent_facts: bound") for l in out), out
    code, out = r.call("bind", p)
    assert code == 0 and len(slot_lines(out, "updated")) == SLOTS - 3 and len(slot_lines(out, "unchanged")) == 3, out
    assert r.call("status", p)[1][-1] == "status: bound"
    q = r.w.project()
    assert r.call("bind", q)[0] == 0
    assert "space PLAN, under the page named for the project" in custom(q, "bmad-build.toml").read_text(encoding="utf-8")


def c_not_installed(r: Runner) -> None:
    p = r.w.project()
    skills = r.w.skills_copy(drop=("bmad-retrospective",))
    code, out = r.call("bind", p, skills=skills)
    assert code == 0, out
    assert "bmad-retrospective [workflow] activation_steps_prepend: not installed" in out and not custom(p, "bmad-retrospective.toml").exists(), out
    assert "bmad-retrospective [workflow] activation_steps_prepend: not installed  -- read the ticket's Confluence page" in r.call("status", p, skills=skills)[1]


def c_starter_missing(r: Runner) -> None:
    p = r.w.project()
    code, out = r.call("bind", p, starter=r.w.work / "no-such-starter.toml")
    assert code == 1, out
    assert any(l.startswith("ticketing-store-config.toml: starter missing") for l in out), out
    assert len(slot_lines(out, "written")) == SLOTS and not custom(p, "ticketing-store-config.toml").exists(), out


def c_resolver_check(r: Runner) -> None:
    p = r.w.project()
    custom(p, "bmad-facilitate.user.toml").write_bytes(b"[workflow\n")
    code, out = r.call("bind", p)
    assert code == 1, out
    assert any(l.startswith("bmad-facilitate [workflow] external_handoffs: refused (resolve_customization.py exited") and "file restored" in l for l in out), out
    assert not custom(p, "bmad-facilitate.toml").exists(), "a file whose values the resolver does not return was kept"
    assert any(l.startswith("bmad-build [workflow] activation_steps_prepend: written") for l in out)


def c_contract_check(r: Runner) -> None:
    """P5-13.4: after the write, bind runs resolve_customization.py --check; a file it rejects is reported and left
    byte for byte. bmad-facilitate has no workflow.md, so render_skill.py never validates it."""
    p = r.w.project()
    fac = custom(p, "bmad-facilitate.toml")
    unknown = b"# team planning rules\n[workflow]\npublish_to_wiki = true\n"  # a key bmad-facilitate does not declare
    fac.write_bytes(unknown)
    assert not contract_check(r.w, p, "bmad-facilitate")["ok"], "--check must reject an undeclared key before bind runs"
    code, out = r.call("bind", p)
    assert code == 1, out
    for key in ("external_handoffs", "external_sources"):
        line = next((l for l in out if l.startswith(f"bmad-facilitate [workflow] {key}: refused")), None)
        assert line and "resolve_customization.py --check" in line and "unknown-key" in line and "workflow.publish_to_wiki" in line \
            and "file restored" in line, out
    assert fac.read_bytes() == unknown, "a file --check rejects was left changed"
    assert any(l.startswith("bmad-build [workflow] activation_steps_prepend: written") for l in out), "other targets must still bind"
    # an error --check finds in another layer (here the personal file) is not in the file bind wrote: bind proceeds
    q = r.w.project()
    custom(q, "bmad-facilitate.user.toml").write_bytes(b"[workflow]\nmine = 1\n")
    code, out = r.call("bind", q)
    assert code == 0 and custom(q, "bmad-facilitate.toml").exists(), out
    report = contract_check(r.w, q, "bmad-facilitate")
    assert not report["ok"] and all(not e["file"].endswith("bmad-facilitate.toml") for e in report["errors"]), report


def c_orphaned(r: Runner) -> None:
    """Story 40.6: a project bound before the re-pin holds pairs for bmad-prd and bmad-ux, which BMAD v7.2.0 removed.
    status reports them; bind removes them byte for byte (the user's bytes back, a file bind created deleted)."""
    p = r.w.project()
    user = b"# team PRD rules\r\n[workflow]\r\npersistent_facts = [\"x\"]\r\n"
    prd = custom(p, "bmad-prd.toml")
    prd.write_bytes(user + b'# ma-atlassian:start workflow.external_handoffs\r\nexternal_handoffs = ["Publish."]\r\n# ma-atlassian:end\r\n')
    ux = custom(p, "bmad-ux.toml")
    ux.write_bytes(b'[workflow]  # ma-atlassian:created\n# ma-atlassian:start workflow.on_complete\non_complete = "Publish."\n# ma-atlassian:end\n')
    keep = custom(p, "bmad-prfaq.user.toml")  # a personal layer is never bind's
    keep.write_bytes(b"# ma-atlassian:start workflow.on_complete\n")
    code, out = r.call("status", p)
    for name in ("bmad-prd", "bmad-ux"):
        assert any(l.startswith(f"_bmad/custom/{name}.toml: orphaned ma-atlassian lines ({name} is no longer a bind target)") for l in out), out
    assert not any("bmad-prfaq" in l for l in out) and out[-1].startswith("status: unbound"), out
    code, out = r.call("bind", p)
    assert code == 0, out
    assert any(l.startswith("_bmad/custom/bmad-prd.toml: bmad-prd is no longer a bind target") for l in out), out
    assert prd.read_bytes() == user, prd.read_bytes()
    assert not ux.exists(), "a file only bind wrote, for a removed skill, was kept"
    assert keep.read_bytes() == b"# ma-atlassian:start workflow.on_complete\n"
    assert r.call("status", p)[1][-1] == "status: bound"


def c_render(r: Runner) -> None:
    p = r.w.project()
    assert r.call("bind", p)[0] == 0
    rendered = 0
    for skill in sorted({s["skill"] for s in table_slots()}):
        if not (r.w.skills / skill / "workflow.md").is_file():
            continue
        result = run([uv(), "run", "--no-cache", str(p / "_bmad" / "scripts" / "render_skill.py"), "--project-root", str(p),
                      "--skill", str(r.w.skills / skill)])
        assert result.returncode == 0 and not result.stdout.startswith("HALT"), f"{skill}: {result.stdout[-400:]}"
        rendered += 1
    assert rendered == 6, rendered  # bmad-agent-dev, bmad-agent-po, bmad-build, bmad-build-auto, bmad-code-review, bmad-retrospective


def c_validator(r: Runner) -> None:
    p = r.w.project()
    custom(p, "bmad-agent-po.toml").write_bytes(b"[workflow]\npublication = \"on_start\"\n")
    custom(p, "ticketing-store-config.toml").write_bytes(b"[tickets]\nkey = \"OPS\"\n")
    assert r.call("bind", p)[0] == 0
    result = validator(r.w, p)
    assert result.returncode == 0, result.stdout + result.stderr
    # seven: one per bound skill (six at BMAD v7.2.0) and the store file. There is no `config.user.toml`
    # any more -- the module declares no user-scoped question (Story 40.4 AC2).
    assert result.stdout.strip().splitlines()[-1] == "OK: 0 member file(s), 8 override file(s), 0 finding(s)", result.stdout
    # AC8: the validator reaches every one of the six written files, not just the directory -- the written file
    # is what the agent reads, and `bmad-facilitate` has no workflow.md for render_skill.py to halt on. The
    # report is read per file: each target's `<skill>.toml` is an override the validator opened, it holds the
    # keys the table owns for that skill, and no finding names it. (The validator resolves against the project,
    # so a file lifted out of `_bmad/custom/` cannot be validated on its own.)
    report = json.loads(run([uv(), "run", "--no-cache", str(VALIDATOR), "--tree", str(r.w.tree),
                             "--custom-dir", str(custom(p, "")), "--json"]).stdout)
    assert report["ok"] and not report["findings"], report["findings"]
    seen = {e["skill"]: e for e in report["overrides"] if e["skill"]}
    targets = sorted({s["skill"] for s in table_slots()})
    assert len(targets) == 7, targets
    for skill in targets:
        assert custom(p, f"{skill}.toml").is_file(), skill
        assert skill in seen, (skill, sorted(seen))
        assert seen[skill]["file"].endswith(f"{skill}.toml"), seen[skill]["file"]
        owned = {(o["table"], o["key"]): o.get("classification") for o in seen[skill]["owned"]}
        for s in (s for s in table_slots() if s["skill"] == skill):
            assert owned.get((s["table"], s["key"])) == "defined", (skill, s["key"], owned)
        assert not [f for f in report["findings"] if f.get("file", "").endswith(f"{skill}.toml")], skill


def c_cli(r: Runner) -> None:
    script = r.w.skills / "ma-atlassian-bind" / "scripts" / "bind.py"
    result = run([uv(), "run", "--no-cache", str(script), "--help"])
    assert result.returncode == 0 and "bind" in result.stdout, result.stderr
    p = r.w.project()
    result = run([uv(), "run", "--no-cache", str(script), "bind", "--project-root", str(p), "--starter", str(r.w.starter)])
    assert result.returncode == 0 and f"bind: {SLOTS} slot(s) bound" in result.stdout, result.stdout + result.stderr
    result = run([uv(), "run", "--no-cache", str(script), "status", "--project-root", str(p), "--starter", str(r.w.starter)])
    assert result.returncode == 0 and result.stdout.strip().splitlines()[-1] == "status: bound", result.stdout
    result = run([uv(), "run", "--no-cache", str(script), "status", "--project-root", str(r.w.work)])
    assert result.returncode == 2 and "prerequisite:" in result.stdout, result.stdout


def c_no_jira_store(r: Runner) -> None:
    """Story 40.1 AC4/AC5 (Decision P5-12.3): `bind` without `--jira-store` -- what the agent runs with no Atlassian MCP
    tools -- writes no store file, and no file under `_bmad/custom/` holds a Jira URL, a `rest/api/` path or a
    credential variable name; status reports the absent store file as a normal state; `unbind` still removes the
    store keys an earlier `bind --jira-store` wrote, with or without the flag."""
    # No exemption is left: Story 40.3 rewrote the texts, and no text names a site placeholder any more. The
    # mechanism stays so a future text that needs one declares it by name rather than by directory.
    exempt_texts: dict[str, str] = {}
    banned = (
        ("a Jira URL", re.compile(r"https?://[^\s\"'<>`]*jira[^\s\"'<>`]*", re.I)),
        ("a rest/api/ path", re.compile(r"rest/api/", re.I)),
        ("a credential variable name", re.compile(r"\b[A-Z][A-Z0-9]*_(?:PERSONAL_)?(?:TOKEN|PAT|PASSWORD|SECRET)\b")),
    )
    p = r.w.project()
    code, out = r.call("bind", p, jira_store=False)
    assert code == 0, out
    assert len(slot_lines(out, "written")) == SLOTS, out
    assert not custom(p, "ticketing-store-config.toml").exists(), "bind without --jira-store wrote the store file"
    assert any(l.startswith("ticketing-store-config.toml: not written (no --jira-store)") for l in out), out
    # the exempt expansions come from the shipped bind.py and table, never from the code under test
    shipped = load(SCRIPT)
    table = shipped.load_table(TARGETS)
    values = shipped.derived(ANSWERS)
    expansions = {name: shipped.expand(table.texts[name], table, values) for name in exempt_texts}
    carriers = {name: {f"{s['skill']}.toml" for s in table_slots() if name in ([s["text"]] if isinstance(s["text"], str) else s["text"])}
                for name in exempt_texts}
    hits = []
    for path in sorted(custom(p, "").rglob("*")):
        if not path.is_file():
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for what, pattern in banned:
                for match in pattern.finditer(line):
                    if any(match.group(0) in expansions[n] and path.name in carriers[n] for n in exempt_texts):
                        continue
                    hits.append(f"{path.name} line {number}: {what}: {match.group(0)}")
    assert not hits, hits
    code, out = r.call("status", p, jira_store=False)
    assert code == 0, out
    assert "ticketing-store-config.toml: not written (BMAD's default ticket store in use; bind writes it only with --jira-store)" in out, out
    assert out[-1] == "status: bound", out
    for flag in (False, True):
        q = r.w.project()
        assert r.call("bind", q)[0] == 0 and custom(q, "ticketing-store-config.toml").exists()
        code, out = r.call("bind", q, jira_store=False)
        assert code == 0 and any(l.startswith("ticketing-store-config.toml: not written (no --jira-store); the existing file is left") for l in out), out
        code, out = r.call("unbind", q, jira_store=flag)
        assert code == 0 and not custom(q, "ticketing-store-config.toml").exists(), (flag, out)


CASES = {
    "conditional": (c_conditional, "every slot's text names both branches, the fallback is the local store, no .cjs; six table mutants red (Story 40.3 AC1-AC3)"),
    "no-credentials": (c_no_credentials, "no endpoint, credential, Authorization header or site URL in the files bind wrote or in any resolved text; four mutants red (AC4)"),
    "fresh": (c_fresh, "fresh bind: the ten slots declared at the pin, status bound, on_complete unbound, --check clean, every starter key, read_store.py, bmad-facilitate through the resolver"),
    "idempotent": (c_idempotent, "re-bind writes nothing (bytes and mtime unchanged)"),
    "collision": (c_collision, "a user key: collision, file unchanged; a personal-layer scalar: collision, nothing written; unbind then restores the tree with the collision in place (AC5, AC6)"),
    "undeclared": (c_undeclared, "undeclared or reshaped slot: reported missing, never written, earlier pair removed, render still exits 0"),
    "unparsable": (c_unparsable, "a file that does not parse and one with a damaged marker: refused, unchanged by bind and unbind"),
    "bytes": (c_bytes, "existing header reused; CRLF and no-final-newline bytes kept"),
    "unbind": (c_unbind, "unbind restores every file byte for byte, deletes created files, keeps user store keys"),
    "status": (c_status, "status: destinations, missing answers, tickets_space fallback, outdated after an answer change"),
    "not-installed": (c_not_installed, "a target absent on disk is reported, not failed"),
    "starter-missing": (c_starter_missing, "starter missing: reported, skill targets still bound, exit 1"),
    "resolver": (c_resolver_check, "a target without workflow.md whose values the resolver does not return: file restored"),
    "contract-check": (c_contract_check, "a file resolve_customization.py --check rejects (undeclared key): refused, left byte for byte (P5-13.4)"),
    "orphaned": (c_orphaned, "pairs left for a skill no longer a target (removed at v7.2.0): status reports, bind removes byte for byte"),
    "render": (c_render, "render_skill.py exits 0 on the six bound targets that have a workflow.md"),
    "validator": (c_validator, "bind's output passes tools/validate_customize.py (36.4 contract)"),
    "cli": (c_cli, "command line: uv run --no-cache bind.py --help / bind / status; exit 2 without _bmad"),
    "no-jira-store": (c_no_jira_store, "bind without --jira-store: no store file, no Jira URL / rest/api/ / credential name under _bmad/custom/; status normal; unbind removes store keys"),
}

# (name, old, new, the case that must fail)
MUTANTS = (
    ("collision ignored", "        if defined or masked:\n", "        if False:\n", "collision"),
    ("undeclared key written", "            if slot_declared(defaults, slot):\n", "            if True:\n", "undeclared"),
    ("parse error ignored", '        raise Refused(f"{what} does not parse as TOML: {error}") from None\n', "        return {}\n", "unparsable"),
    ("header always created", "    if header is not None:\n        insert_after", "    if False:\n        insert_after", "bytes"),
    ("re-bind reports updated", '"unchanged" if current == want.value else "updated"', '"updated"', "idempotent"),
    ("unbind keeps created headers", "    headers = removed_created(lines)\n", "    headers = 0\n", "unbind"),
    ("no final-newline shape on delete", '        lines[first - 1][1] = ""\n', "        pass\n", "unbind"),
    ("store overwrites user keys", '"kept" if store else', '"written" if store else', "unbind"),
    ("status hides missing answers", '    for key in missing:\n        out(f"unbound: missing answer {key}")\n    unbound = len(missing)\n', "    unbound = 0\n", "status"),
    ("no tickets_space fallback", '"tickets_space": answers["tickets_space"] or answers["planning_space"]', '"tickets_space": answers["tickets_space"]', "status"),
    ("resolver check skipped", "                invalid = resolver_holds(ctx, skill, ours) if ours else None\n", "                invalid = None\n", "resolver"),
    ("resolver check only with workflow.md", "                invalid = resolver_holds(ctx, skill, ours) if ours else None\n",
     '                invalid = resolver_holds(ctx, skill, ours) if ours and (ctx.skills_root / skill / "workflow.md").is_file() else None\n', "resolver"),
    ("LF written into CRLF files", "    eol = first_eol(lines)\n    for path in stale:", '    eol = "\\n"\n    for path in stale:', "bytes"),
    ("--check skipped", "                invalid = invalid or contract_holds(ctx, skill, path)\n", "                invalid = invalid\n", "contract-check"),
    ("--check errors ignored", "    if not errors:\n        return None\n", "    if True:\n        return None\n", "contract-check"),
    ("unknown key written to bmad-facilitate, --check skipped",
     "                invalid = invalid or contract_holds(ctx, skill, path)\n",
     '                invalid = invalid\n                if skill == "bmad-facilitate":\n                    write_text(path, plan.text + "\\n[workflow.ma_unknown]\\nx = 1\\n")\n', "fresh"),
    ("unknown key written to bmad-facilitate, --check active",
     "                invalid = invalid or contract_holds(ctx, skill, path)\n",
     '                if skill == "bmad-facilitate":\n                    write_text(path, plan.text + "\\n[workflow.ma_unknown]\\nx = 1\\n")\n'
     "                invalid = invalid or contract_holds(ctx, skill, path)\n", "fresh"),
    ("orphaned pairs left", "    for path in orphans(ctx):\n        try:\n", "    for path in []:\n        try:\n", "orphaned"),
    ("idempotent re-bind rewrites", "        if plan.changed:\n            write_text(path, plan.text)\n            ours",
     "        if True:\n            write_text(path, plan.text or text)\n            ours", "idempotent"),
)


def run_cases(runner: Runner, names: list[str], log) -> list[str]:
    failed = []
    for name in names:
        fn, label = CASES[name]
        start = time.monotonic()
        try:
            fn(runner)
        except Exception:  # noqa: BLE001 - report every failure and keep going
            failed.append(name)
            log(f"  x {name}: {label}")
            log("    " + " | ".join(traceback.format_exc().strip().splitlines()[-3:])[-900:])
            continue
        log(f"  + {name}: {label} ({time.monotonic() - start:.1f}s)")
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", type=Path, default=os.environ.get("BMAD_V7_TREE"), help="BMAD-METHOD checkout at the pinned commit")
    parser.add_argument("--mutants", action="store_true", help="also run every mutant of bind.py")
    parser.add_argument("--case", action="append", default=[], choices=sorted(CASES))
    parser.add_argument("--starter", type=Path, default=STARTER, help="store starter (default: the shipped config/jira-onprem-ticketing.toml)")
    parser.add_argument("--keep", action="store_true", help="keep the scratch folder")
    args = parser.parse_args(argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731
    starter = args.starter.resolve()
    work = Path(tempfile.mkdtemp(prefix="test-bind-"))
    try:
        if args.tree is None or not bmad_tree.is_tree(Path(args.tree)):
            raise Prerequisite("--tree (or BMAD_V7_TREE) must be a BMAD-METHOD checkout at the pinned commit")
        if not starter.is_file():
            raise Prerequisite(f"store starter {starter} not found")
        world = World(Path(args.tree).resolve(), work, starter)
        world.build()
    except Prerequisite as error:
        print(f"prerequisite: {error}", file=sys.stderr)
        shutil.rmtree(work, ignore_errors=True)
        return 2
    log(f"\n ma-atlassian-bind bind / unbind / status (Story 38.3)\n")
    log(f"  scratch project: {len(world.names)} core skills + {list(MODULE_FOLDERS)}; answers through setup.py --module-answers; starter {starter.name} ({world.keys} keys)\n")
    names = args.case or list(CASES)
    failed = run_cases(Runner(world, load(SCRIPT)), names, log)
    green = []
    if args.mutants:
        log("\n  mutants of bind.py (each must turn its case red):")
        source = SCRIPT.read_text(encoding="utf-8")
        for name, old, new, case in MUTANTS:
            if source.count(old) != 1:
                failed.append(f"mutant {name}")
                log(f"  x mutant {name}: the text to mutate occurs {source.count(old)} times")
                continue
            copy = work / f"mutant-{len(green)}-{abs(hash(name))}.py"
            copy.write_text(source.replace(old, new), encoding="utf-8")
            sink: list[str] = []
            try:
                module = load(copy)
            except SyntaxError as error:  # a mutant that does not compile proves nothing: it fails the run
                failed.append(f"mutant {name}")
                log(f"  x mutant {name}: the mutated bind.py does not compile ({error})")
                continue
            red = run_cases(Runner(world, module), [case], sink.append)
            if red:
                log(f"  ok mutant {name}: {case} red ({sink[-1].strip()[:200]})")
            else:
                green.append(name)
                log(f"  x mutant {name}: {case} stayed green")
    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    total = len(names)
    log(f"\n  {total - len(failed)} passed, {len(failed)} failed" + (f"; {len(MUTANTS) - len(green)} of {len(MUTANTS)} mutants red" if args.mutants else "") + "\n")
    return 1 if failed or green else 0


if __name__ == "__main__":
    sys.exit(main())
