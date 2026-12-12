#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Bind and the store file a workspace merges in (Story 40.7 AC5, AC6, AC7; FR291; Decision P5-13.5).

From BMAD v7.2.0 `read_store.py` no longer reads one `_bmad/custom/ticketing-store-config.toml`: it reads the
file at every root `find_bmad_roots()` returns -- an outer workspace root first, then the repository -- merges
them in that order and lays the result over the store's starter. `--no-workspace` restores the single-root
read. A repository inside a polyrepo workspace therefore inherits the outer root's store file.

Bind's scope does not widen with it (Dev Note D5). What the checks below hold it to, on a fixture that is a
real outer root (`<work>/workspace/_bmad/`) with the project inside it (`<work>/workspace/repo/`):

  upstream    the premise is true at the pin, not assumed: the upstream `read_store.py` of the tree reads an
              outer-root-only key from the project, and `--no-workspace` does not. Without this the other
              checks would fence a statement nobody had verified.
  untouched   (AC5) every file of the outer root -- its store file included -- is byte-identical before and
              after `bind --jira-store`, and again after `unbind`, and the outer root gains and loses no file.
  status      (AC6) `ma-atlassian-bind status` names the outer file by its path, says it is merged under this
              repository's file, and names `--no-workspace`; on a project with no outer root it says none of
              it. The line is a statement, not an unbound item: the verdict is unchanged by it.
  roundtrip   (AC7) in the repository itself, `bind --jira-store` then `unbind` restores every file's hash
              with the new starter, line endings included, and deletes every file bind created.

One project tree is built once (upstream `setup.py` over the installed skills) and copied per case.

Usage: uv run --no-cache tools/test_store_workspace.py --tree BMAD_TREE
Exit: 0 every check passed, 1 a check failed, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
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
import bmad_tree  # noqa: E402  (the grouped upstream layout of BMAD v7.2.0)

SKILL = REPO / "skills" / "ma-atlassian-bind"
BIND = SKILL / "scripts" / "bind.py"
TARGETS = SKILL / "references" / "bind-targets.toml"
STARTER = SKILL / "config" / "jira-onprem-ticketing.toml"
STORE_FILE = "ticketing-store-config.toml"
CORE_RECORDS = ("bmod-core-tools", "bmod-method")
MODULE_FOLDERS = ("bmod-ma-atlassian", "ma-atlassian-bind", "ma-atlassian-confluence-plan",
                  "ma-atlassian-confluence-record-root-page")
ANSWERS = {
    "jira_site": "https://jira.example.test",
    "jira_project_key": "OPS",
    "jira_mcp_server": "",
    "confluence_site": "https://wiki.example.test",
    "confluence_mcp_server": "corp-confluence",
    "planning_space": "PLAN",
    "planning_root_page": "",
    "tickets_space": "",
    "tickets_root_page": "",
}
# A key no starter and no repository file sets, so finding it in the merged read can only mean the outer file.
OUTER_MARK = "ma-agents-40-7-outer-root"
OUTER_STORE = f'# an outer workspace store file\n[tickets]\nkey = "{OUTER_MARK}"\n'


class Prerequisite(RuntimeError):
    pass


def uv() -> str:
    found = shutil.which("uv")
    if not found:
        raise Prerequisite("uv not on PATH")
    return found


def run(argv: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1"}
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          stdin=subprocess.DEVNULL, env=env, check=False)


def remove_tree(root: Path) -> None:
    """Delete the fixture, clearing the read-only bit copytree carries over on Windows; say so if it survives."""
    def retry(func, path, _exc) -> None:
        os.chmod(path, 0o700)
        func(path)

    try:  # `onexc` from 3.12, `onerror` (same arity) before it
        shutil.rmtree(root, **{"onexc" if sys.version_info >= (3, 12) else "onerror": retry})
    except OSError as error:
        print(f"  note: {root} was not fully removed ({error}); delete it by hand", file=sys.stderr)


def tree_hashes(root: Path) -> dict[str, str]:
    """Every file under `root`, by its path relative to it, with the sha256 of its bytes (line endings included)."""
    out: dict[str, str] = {}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        out[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return out


# ----------------------------------------------------------------------------- the fixture


class World:
    """The base project (installed skills + `_bmad/` after upstream setup) and a fresh copy per case."""

    def __init__(self, tree: Path, work: Path) -> None:
        self.tree, self.work = tree, work
        self.base = work / "base"
        self.skills = self.base / ".claude" / "skills"
        self.counter = 0

    def build(self) -> None:
        names: list[str] = []
        for record in CORE_RECORDS:
            data = tomllib.loads((bmad_tree.skill_dir(self.tree, record) / "bmod.toml").read_text(encoding="utf-8"))["bmod"]
            names += [record, *data["skills"]]
        self.skills.mkdir(parents=True)
        for name in names:  # grouped upstream, side by side once installed
            shutil.copytree(bmad_tree.skill_dir(self.tree, name), self.skills / name)
        for name in MODULE_FOLDERS:
            shutil.copytree(REPO / "skills" / name, self.skills / name, ignore=shutil.ignore_patterns("__pycache__"))
        setup = [uv(), "run", "--no-cache", str(bmad_tree.bmad_script(self.tree, "setup.py")), "--project-root",
                 str(self.base), "--skill", str(self.skills / "bmad"), "--root", str(self.skills)]
        listed = run(setup + ["--list-config-questions"])
        if listed.returncode != 0:
            raise Prerequisite(f"setup.py --list-config-questions exited {listed.returncode}: {listed.stderr or listed.stdout}")
        tables: dict[str, dict] = {"ma-atlassian": dict(ANSWERS)}
        for question in json.loads(listed.stdout):
            if question["module"] != "ma-atlassian":
                tables.setdefault(question["module"], {})[question["key"]] = question.get("default", "")
        answers = self.work / "answers.toml"
        answers.write_text("".join(f'[modules."{module}"]\n' + "".join(f"{json.dumps(k)} = {json.dumps(v)}\n"
                                                                       for k, v in values.items()) + "\n"
                                   for module, values in sorted(tables.items())), encoding="utf-8")
        result = run(setup + ["--module-answers", str(answers)])
        answers.unlink()
        if result.returncode != 0:
            raise Prerequisite(f"setup.py --module-answers exited {result.returncode}: {result.stderr or result.stdout}")

    def project(self, *, outer: bool) -> tuple[Path, Path | None]:
        """A fresh project; with `outer`, inside a workspace root that holds its own store file."""
        self.counter += 1
        case = self.work / f"c{self.counter:02d}"
        workspace = (case / "workspace") if outer else None
        project = (workspace / "repo") if workspace else (case / "repo")
        shutil.copytree(self.base / "_bmad", project / "_bmad", ignore=shutil.ignore_patterns("render"))
        if workspace is not None:
            custom = workspace / "_bmad" / "custom"
            custom.mkdir(parents=True)
            (workspace / "_bmad" / "config.toml").write_text('[core]\noutput_folder = "_bmad-output"\n', encoding="utf-8")
            (custom / STORE_FILE).write_text(OUTER_STORE, encoding="utf-8")
        return project, workspace

    def bind(self, command: str, project: Path, *, jira_store: bool = True) -> subprocess.CompletedProcess:
        argv = [uv(), "run", "--no-cache", str(BIND), command, "--project-root", str(project),
                "--skills-root", str(self.skills), "--targets", str(TARGETS), "--starter", str(STARTER)]
        return run(argv + (["--jira-store"] if jira_store and command == "bind" else []))


# ----------------------------------------------------------------------------- the checks


def c_upstream(w: World) -> list[str]:
    """The premise: upstream really does merge the outer root's store file into the project's read."""
    project, workspace = w.project(outer=True)
    assert workspace is not None
    read_store = bmad_tree.skill_dir(w.tree, "bmad-agent-po") / "scripts" / "read_store.py"
    base = [uv(), "run", "--no-cache", str(read_store), "--project-root", str(project), "-k", "tickets.key"]
    merged, alone = run(base), run(base + ["--no-workspace"])
    findings = []
    if merged.returncode != 0 or merged.stdout.strip() != OUTER_MARK:
        findings.append(f"upstream: read_store.py -k tickets.key exited {merged.returncode} with "
                        f"{merged.stdout.strip()[:120]!r}, expected the outer root's {OUTER_MARK!r}: this "
                        f"repository's statement about the workspace-merged store file no longer holds")
    # The switch has to be honoured, not merely to fail: argparse also exits 2 on an option it does not know,
    # which a bare "the outer key did not come back" would accept. The project itself sets no store file, so
    # the single-root read has no `tickets.key` at all -- read_store.py's documented exit 2, `missing: <key>`,
    # is what proves the outer file was left out, and an unknown-option exit 2 is told apart by its message.
    noise = (alone.stderr or "") + (alone.stdout or "")
    if "unrecognized arguments" in noise or "no such option" in noise:
        findings.append(f"upstream: read_store.py does not know --no-workspace ({noise.strip()[:160]!r}); the "
                        f"switch this repository's status line and verb record name is gone or renamed")
    elif alone.returncode == 2 and "missing: tickets.key" in noise:
        pass  # the single-root read has no key: the outer file was not merged in, which is the point
    elif alone.returncode == 0 and alone.stdout.strip() != OUTER_MARK:
        pass  # a key from somewhere else, but not the outer root's
    else:
        findings.append(f"upstream: read_store.py --no-workspace exited {alone.returncode} with "
                        f"{alone.stdout.strip()[:120]!r} / {(alone.stderr or '').strip()[:120]!r}; expected the "
                        f"single-root read to lack the outer root's {OUTER_MARK!r}")
    return findings


def c_untouched(w: World) -> list[str]:
    """AC5: bind and unbind leave every byte of the outer root alone."""
    project, workspace = w.project(outer=True)
    assert workspace is not None
    outer_only = {k: v for k, v in tree_hashes(workspace).items() if not k.startswith("repo/")}
    findings = []
    if not outer_only:
        return ["untouched: the fixture's outer workspace root holds no file, so nothing was compared"]
    # `status` is in the list on purpose: it is the one command that reaches outside the repository at all
    for command in ("status", "bind", "status", "unbind"):
        result = w.bind(command, project)
        if result.returncode != 0:
            findings.append(f"untouched: {command} exited {result.returncode}: {(result.stderr or result.stdout).strip()[:300]}")
            continue
        now = {k: v for k, v in tree_hashes(workspace).items() if not k.startswith("repo/")}
        if now != outer_only:
            changed = sorted(set(now) ^ set(outer_only)) or [k for k in outer_only if now.get(k) != outer_only[k]]
            findings.append(f"untouched: {command} changed the outer workspace root: {changed}")
    store = workspace / "_bmad" / "custom" / STORE_FILE
    if store.read_text(encoding="utf-8") != OUTER_STORE:
        findings.append(f"untouched: the outer store file was rewritten: {store.read_text(encoding='utf-8')[:200]!r}")
    return findings


def c_status(w: World) -> list[str]:
    """AC6: status names the outer file where there is one, and says nothing of one where there is not."""
    findings = []
    project, workspace = w.project(outer=True)
    assert workspace is not None
    outer = (workspace / "_bmad" / "custom" / STORE_FILE).resolve()
    result = w.bind("status", project)
    if result.returncode != 0:
        return [f"status: exited {result.returncode}: {(result.stderr or result.stdout).strip()[:300]}"]
    lines = result.stdout.splitlines()
    named = [line for line in lines if outer.as_posix() in line]
    if len(named) != 1:
        findings.append(f"status: {len(named)} line(s) name the outer store file {outer.as_posix()}, expected 1")
    else:
        for claim in ("merges it under this repository's file", "--no-workspace", "bind writes only this repository's file"):
            if claim not in named[0]:
                findings.append(f"status: the outer-file line does not state {claim!r}: {named[0]!r}")
    verdict = [line for line in lines if line.startswith("status: ")]
    if len(verdict) != 1 or not verdict[0].startswith("status: unbound"):
        findings.append(f"status: expected one 'status: unbound' verdict on a fresh project, got {verdict}")
    # the same project bound: the outer-file line is still a statement, and the verdict is bound
    if w.bind("bind", project).returncode != 0:
        findings.append("status: bind on the workspace fixture did not succeed")
    else:
        bound = w.bind("status", project)
        after = [line for line in bound.stdout.splitlines() if line.startswith("status: ")]
        if after != ["status: bound"]:
            findings.append(f"status: the outer-file line counted as an unbound item: {after}")
        if not any(outer.as_posix() in line for line in bound.stdout.splitlines()):
            findings.append("status: the outer store file is not named once the project is bound")
    lone, _ = w.project(outer=False)
    # the negative case is only a negative case if nothing above the temp dir is itself a BMad root
    above = [p for p in lone.parents if (p / "_bmad").is_dir()]
    if above:
        findings.append(f"status: the no-outer-root case was skipped: {above[0]} holds a _bmad/ of its own, so "
                        f"this machine's temp directory sits inside a BMad workspace")
        return findings
    result = w.bind("status", lone)
    if result.returncode != 0:
        return findings + [f"status: exited {result.returncode} on a project with no outer root: "
                           f"{(result.stderr or result.stdout).strip()[:300]}"]
    for needle in ("outer workspace", "--no-workspace"):
        if needle in result.stdout:
            findings.append(f"status: a project with no outer BMad root was told about {needle!r}: "
                            f"{[l for l in result.stdout.splitlines() if needle in l]}")
    return findings


def c_roundtrip(w: World) -> list[str]:
    """AC7: bind then unbind restores every file of the repository byte for byte with the new starter."""
    project, _ = w.project(outer=False)
    before = tree_hashes(project)
    findings = []
    if w.bind("bind", project).returncode != 0:
        return ["roundtrip: bind did not succeed"]
    store = project / "_bmad" / "custom" / STORE_FILE
    if not store.is_file():
        findings.append(f"roundtrip: bind --jira-store wrote no {STORE_FILE}")
    else:
        data = tomllib.loads(store.read_text(encoding="utf-8"))
        if data.get("tickets", {}).get("types", {}).get("program", "<missing>") != "":
            findings.append(f"roundtrip: the written store file maps program to "
                            f"{data.get('tickets', {}).get('types', {}).get('program', '<missing>')!r}, expected \"\"")
        if "tickets.py body" not in str(data.get("verbs", {}).get("write", "")):
            findings.append("roundtrip: the written store file's write verb does not name `tickets.py body`")
    if w.bind("unbind", project).returncode != 0:
        return findings + ["roundtrip: unbind did not succeed"]
    after = tree_hashes(project)
    for name in sorted(set(before) | set(after)):
        if before.get(name) != after.get(name):
            findings.append(f"roundtrip: {name} is {'added' if name not in before else 'missing' if name not in after else 'changed'} "
                            f"after bind then unbind")
    return findings


CHECKS = {"upstream": c_upstream, "untouched": c_untouched, "status": c_status, "roundtrip": c_roundtrip}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", type=Path, default=os.environ.get("BMAD_TREE"),
                        help="BMAD-METHOD checkout at the pinned commit (BMAD_TREE)")
    args = parser.parse_args(argv)
    if args.tree is None:
        print("prerequisite missing: --tree / BMAD_TREE (the BMAD-METHOD checkout at the pin)", file=sys.stderr)
        return 2
    tree = Path(args.tree).resolve()
    try:
        if not bmad_tree.has_file(tree, "bmad-agent-po", "scripts", "read_store.py"):
            raise Prerequisite(f"{tree} is not a BMAD v7.2.0 tree (no skills/method/bmad-agent-po)")
        for path in (BIND, TARGETS, STARTER):
            if not path.is_file():
                raise Prerequisite(f"{path} is missing")
        work = Path(tempfile.mkdtemp(prefix="store-workspace-"))
        try:
            world = World(tree, work)
            world.build()
            findings: list[str] = []
            for name, check in CHECKS.items():
                found = check(world)
                print(f"  {'ok  ' if not found else 'FAIL'} {name}")
                for problem in found:
                    print(f"       {problem}")
                findings += found
        finally:
            remove_tree(work)
    except Prerequisite as error:
        print(f"prerequisite missing: {error}", file=sys.stderr)
        return 2
    if findings:
        print(f"the workspace-merged store file failed ({len(findings)}):", file=sys.stderr)
        return 1
    print("OK: upstream merges the outer root's store file, bind leaves it byte for byte, status names it and "
          "--no-workspace, and bind then unbind restores the repository")
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
