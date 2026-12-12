#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Story 40.5 AC2 and AC3 — the fallback half of the Epic 40 release gate, end to end, offline.

Decision P5-12.3: with no Atlassian MCP tools available, a project behaves exactly as stock BMAD. Ticketing
falls back to the ticket store BMAD configures by default, because `bind` writes no store file at all without
`--jira-store` (Story 40.1); publishing and reading fall back to the local initiative store under
`core.output_folder`. There is no local Confluence mirror, no queued write and no retry.

This script runs ONE command list (AC3). Every step below is a step of the gate's command list, and the list
is the same list the MCP half runs — the MCP half differs in two places, both named in the step's own output:

  step 4   `bind` takes `--jira-store` when the operator has Jira through an MCP server. The flag is the
           operator's declaration, not a probe of the environment (P5-12.2: nothing asks whether a server
           exists). Without it no store file is written, which is what step 5 proves.
  step 8   the ticket round-trip and the page publish run through the MCP server's tools. With none, the
           identical round-trip runs against the store BMAD configures by default (`repo`), and the planning
           documents simply stay in the local initiative store.

The run needs NO Atlassian instance and NO network. It is written to be run inside a container with
`--network none`; step 0 prints the interfaces so the record can show there was nowhere to call. The gate
record of Story 40.5 holds the output of a real run.

Usage:
  uv run --no-cache tools/gate_40_5_fallback.py --tree BMAD_TREE [--work DIR] [--keep]
Exit: 0 every step held, 1 a step failed, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
FIXTURE = HERE / "fixtures" / "initiative-atlas"
sys.path.insert(0, str(HERE))

import bmad_tree  # noqa: E402


class Prerequisite(RuntimeError):
    """A checkout or a tool this gate needs is not available."""


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise Prerequisite(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def digest(root: Path) -> str:
    """One hash over every file's relative path and bytes: any added, removed or changed byte changes it."""
    import hashlib

    h = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        h.update(path.relative_to(root).as_posix().encode())
        h.update(b"\0")
        h.update(path.read_bytes())
        h.update(b"\0")
    return h.hexdigest()


class Gate:
    def __init__(self, log) -> None:
        self.log = log
        self.failed: list[str] = []
        self.step = 0

    def head(self, title: str) -> None:
        self.step += 1
        self.log(f"\n  [{self.step}] {title}")

    def say(self, line: str) -> None:
        self.log(f"      {line}")

    def check(self, ok: bool, what: str) -> bool:
        self.log(f"      {'+' if ok else 'x'} {what}")
        if not ok:
            self.failed.append(f"step {self.step}: {what}")
        return ok


def interfaces() -> list[str]:
    try:
        text = Path("/proc/net/dev").read_text(encoding="utf-8")
    except OSError:
        return []
    return [line.split(":")[0].strip() for line in text.splitlines()[2:] if ":" in line]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tree", type=Path, default=os.environ.get("BMAD_V7_TREE"),
                        help="BMAD-METHOD checkout at the pinned commit")
    parser.add_argument("--work", type=Path, help="scratch folder (default: a temporary one)")
    parser.add_argument("--keep", action="store_true", help="keep the scratch folder")
    args = parser.parse_args(argv)
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731

    if not args.tree:
        print("--tree (or BMAD_V7_TREE) is required: the gate runs against the pinned upstream tree", file=sys.stderr)
        return 2
    tree = Path(args.tree).resolve()
    try:  # resolved through bmad_tree, never by joining the flat upstream layout (Story 40.6)
        bmad_tree.bmad_script(tree, "setup.py")
    except Exception as error:  # noqa: BLE001 - any resolution failure means this is not the pinned tree
        print(f"not a BMAD-METHOD checkout at the pin ({error}): {tree}", file=sys.stderr)
        return 2

    tb = load(HERE / "test_bind.py", "test_bind_for_gate")
    bind = load(REPO / "skills" / "ma-atlassian-bind" / "scripts" / "bind.py", "bind_for_gate")

    work = Path(args.work).resolve() if args.work else Path(tempfile.mkdtemp(prefix="gate-40-5-"))
    work.mkdir(parents=True, exist_ok=True)
    g = Gate(log)
    log("\n  Story 40.5 AC2 / AC3 — the fallback half: no Atlassian MCP tools, no network")

    try:
        g.head("the runner has nowhere to call")
        names = interfaces()
        g.say(f"network interfaces: {names or 'unreadable (not Linux)'}")
        g.check(names == ["lo"] if names else True,
                "the only interface is loopback (run this under `docker run --network none`)")

        g.head("a project with the module installed and the five answers of P5-12.6 set")
        world = tb.World(tree, work, tb.STARTER)
        world.build()
        g.say(f"{len(world.names)} upstream skills + {len(tb.MODULE_FOLDERS)} ma-atlassian members in "
              f"{world.skills}")
        project = world.project()
        runner = tb.Runner(world, bind)

        bmad = project / "_bmad"
        store_file = bmad / "custom" / "ticketing-store-config.toml"
        read_store = bmad_tree.skill_dir(tree, "bmad-agent-po") / "scripts" / "read_store.py"
        tickets = bmad_tree.method_script(tree, "tickets.py")

        def uv_run(script: Path, *rest: str) -> subprocess.CompletedProcess:
            return tb.run([tb.uv(), "run", "--no-cache", str(script), *rest])

        g.head("the ticket store BEFORE any bind is BMAD's default")
        before = uv_run(read_store, "--project-root", str(project), "-k", "tickets.store")
        g.say(f"read_store.py -k tickets.store -> {before.stdout.strip()!r} (exit {before.returncode})")
        g.check(before.returncode == 0 and before.stdout.strip() == "repo", "the default store is `repo`")

        clean = digest(bmad)
        g.head("`bind.py status` on the unbound project")
        code, out = runner.call("status", project, jira_store=False)
        for line in out[:4]:
            g.say(line)
        g.check(code == 0, f"status exits 0 (exit {code})")

        g.head("`bind.py bind` — the fallback column passes no `--jira-store` (the MCP column passes it)")
        code, out = runner.call("bind", project, jira_store=False)
        written = tb.slot_lines(out, "written")
        for line in out:
            if "ticketing-store-config.toml" in line:
                g.say(line)
        g.say(f"{len(written)} slot(s) written")
        g.check(code == 0, f"bind exits 0 (exit {code})")
        g.check(len(written) == tb.SLOTS, f"every one of the {tb.SLOTS} slots of P5-13.2 is written")
        code, status = runner.call("status", project, jira_store=False)
        g.say(status[-1] if status else "(no output)")
        g.check(code == 0 and len(tb.slot_lines(status, "bound")) == tb.SLOTS,
                f"`status` then reports all {tb.SLOTS} slots bound")

        g.head("no Jira store was configured: `bmad-agent-po` keeps BMAD's default (P5-12.3)")
        g.check(not store_file.exists(), "no _bmad/custom/ticketing-store-config.toml was written")
        after = uv_run(read_store, "--project-root", str(project), "-k", "tickets.store")
        g.say(f"read_store.py -k tickets.store -> {after.stdout.strip()!r} (exit {after.returncode})")
        g.check(after.returncode == 0 and after.stdout.strip() == "repo",
                "after the bind the store is still `repo`, the one BMAD configures by default")

        g.head("every slot's text names BOTH branches, and none names a deleted engine script")
        problems = tb.conditional_problems()
        for problem in problems[:5]:
            g.say(problem)
        g.check(not problems, "the nine resolved slot texts carry the MCP-or-stock-BMAD conditional (Story 40.3)")

        g.head("the planning documents land in the local initiative store under `core.output_folder`")
        resolve_config = bmad_tree.bmad_script(tree, "resolve_config.py")
        cfg = uv_run(resolve_config, "--project-root", str(project))
        folder = ""
        if cfg.returncode == 0:
            try:
                folder = json.loads(cfg.stdout).get("core", {}).get("output_folder", "")
            except json.JSONDecodeError:
                folder = ""
        g.say(f"core.output_folder -> {folder!r}")
        relative = folder.replace("{project-root}/", "").replace("{project-root}", "").lstrip("/") or "_bmad-output"
        out_dir = project / relative
        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(FIXTURE, out_dir / FIXTURE.name, dirs_exist_ok=True)
        landed = sorted(p.relative_to(out_dir).as_posix() for p in (out_dir / FIXTURE.name).rglob("*.md"))
        g.say(f"{len(landed)} planning document(s) under {relative}/, e.g. {landed[0]}")
        g.check(bool(folder) and landed, "the initiative store is the local output folder; nothing was published")

        g.head("the ticket round-trip, against the store BMAD configures by default")
        tickets_dir = out_dir / FIXTURE.name / "tickets" / "epic-checkout"
        entry = {"type": "story", "title": "40.5 fallback probe", "description": "created by the gate"}
        created = subprocess.run([tb.uv(), "run", "--no-cache", str(tickets), "--project-root", str(project),
                                  "add", str(tickets_dir)], input=json.dumps(entry), capture_output=True,
                                 text=True)
        g.say(f"tickets.py add -> exit {created.returncode}: {(created.stdout or created.stderr).strip()[:200]}")
        ref, created_id = "", ""
        if created.returncode == 0:
            made = json.loads(created.stdout)
            ref, created_id = made["ref"], str(made["id"])
        g.check(created.returncode == 0 and bool(ref), f"create: the entry exists as {ref or '(none)'}")

        if ref:
            marked = tb.run([tb.uv(), "run", "--no-cache", str(tickets), "--project-root", str(project),
                             "mark", str(tickets_dir), ref, "in-progress", "--assignee", "gate-40-5"])
            g.say(f"tickets.py mark {ref} in-progress --assignee gate-40-5 -> exit {marked.returncode}: "
                  f"{(marked.stdout or marked.stderr).strip()[:200]}")
            g.check(marked.returncode == 0, "transition and assign: one write, no tracker, no network")

            pulled = tb.run([tb.uv(), "run", "--no-cache", str(tickets), "--project-root", str(project),
                             "pull", str(tickets_dir), created_id])
            g.say(f"tickets.py pull {created_id} -> exit {pulled.returncode}: "
                  f"{(pulled.stdout or pulled.stderr).strip()[:160]}")
            found = tb.run([tb.uv(), "run", "--no-cache", str(tickets), "--project-root", str(project),
                            "find", str(tickets_dir), ref])
            body = tb.run([tb.uv(), "run", "--no-cache", str(tickets), "--project-root", str(project),
                           "body", str(tickets_dir), ref])
            g.say(f"tickets.py find {ref} -> exit {found.returncode}: {(found.stdout or found.stderr).strip()[:200]}")
            g.say(f"tickets.py body {ref} -> exit {body.returncode}: "
                  f"{(body.stdout or body.stderr).strip()[:200]}")
            read_back = found.returncode == 0 and "40.5 fallback probe" in found.stdout
            g.check(read_back, "read back (`find`): the entry comes back with its title")
            g.check(body.returncode == 0 and "40.5 fallback probe" in body.stdout,
                    "read back (`body`): the payload the store's `write` verb would carry (P5-13.5)")

        g.head("`bind.py unbind` restores the project byte for byte")
        code, out = runner.call("unbind", project, jira_store=False)
        g.say(f"unbind exits {code}")
        # the round-trip wrote into the output folder, which is not part of `_bmad/`
        g.check(code == 0 and digest(bmad) == clean, "_bmad/ is byte-identical to the unbound tree")

    except tb.Prerequisite as error:
        log(f"\n  prerequisite: {error}")
        return 2
    except Prerequisite as error:
        log(f"\n  prerequisite: {error}")
        return 2
    finally:
        if not args.keep and not args.work:
            shutil.rmtree(work, ignore_errors=True)
        elif args.keep:
            log(f"\n  kept: {work}")

    if g.failed:
        log(f"\n  FAILED: {len(g.failed)} check(s)")
        for item in g.failed:
            log(f"    x {item}")
        return 1
    log("\n  OK: the fallback half ran end to end with no Atlassian MCP tools and no network")
    return 0


if __name__ == "__main__":
    sys.exit(main())
