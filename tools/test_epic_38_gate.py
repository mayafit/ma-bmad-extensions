#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""Epic 38 release gate (Story 38.6; FR289, FR290, FR291, FR300; Decisions P5-11.4, P5-11.9).

Five end-to-end propositions that no single Story 38.1-38.5 test asserts, composed from the tools those
stories shipped rather than reimplemented: a Jira story round-trip (create, transition, status read-back)
against the Jira Data Center mock of Story 38.1; a PRD run published to the planning destination and a story
to the tickets destination against the Confluence Data Center mock of Story 38.4 (the fixture this story
names, as `references/confluence-verbs.md` already records); bind then unbind leaving a scratch project
byte-identical over the WHOLE tree, not only the files bind happened to touch; a user-authored override
surviving a bind as a reported collision; and the module installing alone.

This gate does NOT re-run the five per-story checks of `ci.yml`. It imports `jira_dc_mock`,
`confluence_dc_mock`, `test_bind`, `test_confluence_engine` and `install_test`, so a change in any of them
reaches this gate instead of drifting away from a private copy.

LIVE RUNS ARE NOT COVERED HERE. The round-trip runs against the Data Center mock; the live on-prem Jira and
Confluence runs belong to the release owner and are pasted into the gate record, following the precedent
Story 38.1 set ("live-instance run left to the PO") and the conditional-PASS form of Story 37.6's record.
Jira Cloud cannot stand in for the live on-prem run: the module is `jira-onprem`, FR289 names Jira Server and
Data Center, the epic brief puts Jira Cloud out of scope, and the mock 404s `/rest/api/3` for that reason.

Usage: uv run --no-cache tools/test_epic_38_gate.py --tree BMAD_TREE [--skills-cli DIR] [--case NAME ...] [--keep]
Exit: 0 every selected case passed, 1 a case failed, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

TOKEN = "mock-pat-38-6"
PROJECT = "MOCK"
USER = "jdoe"
JIRA_VERSION = "9.17.0"


class Prerequisite(RuntimeError):
    """A tool, a checkout or a flag this gate needs is not available."""


def load(path: Path, name: str):
    """Load a sibling tool as a module under its own name (the idiom test_confluence_engine uses)."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise Prerequisite(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------------------
# AC1 -- Jira story round-trip against the Data Center mock
# --------------------------------------------------------------------------------------


def jira_call(site: str, method: str, path: str, token: str | None = TOKEN, body=None):
    """One REST call against the mock. Returns (status, parsed body or None)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(site + path, data=data, method=method)
    if token is not None:
        request.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read().decode("utf-8")
            return response.status, (json.loads(raw) if raw.strip() else None)
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8")
        try:
            return error.code, (json.loads(raw) if raw.strip() else None)
        except json.JSONDecodeError:
            return error.code, raw


class JiraMock:
    """The Story 38.1 mock on a free port.

    `jira_dc_mock.serve()` assigns state on the shared `Handler` CLASS, so only one Jira mock may exist per
    process and a second `serve()` resets the first. Every Jira case therefore runs inside one `with` block.
    """

    def __init__(self, module) -> None:
        self.server = module.serve(0, TOKEN, None, PROJECT, USER, JIRA_VERSION, quiet=True)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def __enter__(self) -> "JiraMock":
        return self

    def __exit__(self, *_exc) -> None:
        self.server.shutdown()
        self.server.server_close()


def status_of(site: str, key: str) -> tuple[str, str, str | None]:
    """Read a status back: (status name, statusCategory key, resolution name or None)."""
    code, body = jira_call(site, "GET", f"/rest/api/2/issue/{key}")
    assert code == 200, f"read-back of {key} returned {code}: {body}"
    fields = body["fields"]
    resolution = fields.get("resolution")
    return (
        fields["status"]["name"],
        fields["status"]["statusCategory"]["key"],
        resolution["name"] if resolution else None,
    )


def c_jira_roundtrip(r) -> None:
    """AC1: create, transition, read the status back; assign, link, comment; JQL; status is not a PUT field."""
    with JiraMock(r.jira_mock) as mock:
        site = mock.url

        # -- create -----------------------------------------------------------------
        code, created = jira_call(
            site,
            "POST",
            "/rest/api/2/issue",
            body={
                "fields": {
                    "project": {"key": PROJECT},
                    "issuetype": {"name": "Story"},
                    "summary": "Epic 38 gate: round-trip story",
                    "description": "Created by tools/test_epic_38_gate.py",
                    "labels": ["epic-38-gate"],
                }
            },
        )
        assert code == 201, f"create returned {code}: {created}"
        key = created["key"]
        assert key.startswith(f"{PROJECT}-"), f"unexpected key {key!r}"
        r.log(f"      created {key}")

        name, category, resolution = status_of(site, key)
        assert (name, resolution) == ("To Do", None), f"a new Story is {name!r}/{resolution!r}, expected To Do/None"
        assert category == "new", f"statusCategory {category!r}, expected 'new'"

        # -- transition To Do -> In Progress ----------------------------------------
        code, _ = jira_call(site, "POST", f"/rest/api/2/issue/{key}/transitions", body={"transition": {"id": "21"}})
        assert code == 204, f"transition 21 returned {code}"
        name, category, _ = status_of(site, key)
        assert name == "In Progress", f"after transition 21 the status is {name!r}"
        assert category == "indeterminate", f"statusCategory {category!r}, expected 'indeterminate'"
        r.log(f"      {key} -> In Progress")

        # -- transition In Progress -> Done, with a resolution ----------------------
        code, _ = jira_call(
            site,
            "POST",
            f"/rest/api/2/issue/{key}/transitions",
            body={"transition": {"id": "41"}, "fields": {"resolution": {"name": "Done"}}},
        )
        assert code == 204, f"transition 41 returned {code}"
        name, category, resolution = status_of(site, key)
        assert name == "Done", f"after transition 41 the status is {name!r}"
        assert category == "done", f"statusCategory {category!r}, expected 'done'"
        assert resolution == "Done", f"resolution {resolution!r}, expected 'Done'"
        r.log(f"      {key} -> Done (resolution Done)")

        # -- the same read-back through JQL -----------------------------------------
        # A store that writes correctly but cannot find the issue again is not a working store.
        code, found = jira_call(site, "GET", f"/rest/api/2/search?jql=project%20%3D%20{PROJECT}")
        assert code == 200, f"JQL search returned {code}: {found}"
        keys = {issue["key"] for issue in found["issues"]}
        assert key in keys, f"{key} is absent from a project-wide JQL search ({sorted(keys)})"

        # -- the rest of the `write` verb (38.2: create, edit, transition, assign, link, comment) --
        code, _ = jira_call(site, "PUT", f"/rest/api/2/issue/{key}/assignee", body={"name": USER})
        assert code in (204, 200), f"assign returned {code}"
        code, _ = jira_call(
            site,
            "POST",
            "/rest/api/2/issueLink",
            body={"type": {"name": "Relates"}, "inwardIssue": {"key": key}, "outwardIssue": {"key": f"{PROJECT}-1"}},
        )
        assert code in (200, 201, 204), f"link returned {code}"
        code, _ = jira_call(site, "POST", f"/rest/api/2/issue/{key}/comment", body={"body": "gate comment"})
        assert code in (200, 201), f"comment returned {code}"
        code, _ = jira_call(site, "PUT", f"/rest/api/2/issue/{key}", body={"fields": {"summary": "edited by the gate"}})
        assert code in (204, 200), f"edit returned {code}"

        # -- negative: status is not settable through PUT ---------------------------
        code, _ = jira_call(site, "PUT", f"/rest/api/2/issue/{key}", body={"fields": {"status": {"name": "To Do"}}})
        assert code == 400, f"PUT fields.status returned {code}, expected 400 (status moves only by transition)"
        name, _, _ = status_of(site, key)
        assert name == "Done", f"a refused PUT changed the status to {name!r}"

        # -- negative: this is a Data Center mock, not Cloud -------------------------
        code, _ = jira_call(site, "GET", "/rest/api/3/myself")
        assert code == 404, f"/rest/api/3 returned {code}, expected 404 (jira-onprem is not Jira Cloud)"

        # -- negative: authentication is required ------------------------------------
        code, _ = jira_call(site, "GET", f"/rest/api/2/issue/{key}", token=None)
        assert code == 401, f"an unauthenticated read returned {code}, expected 401"


# --------------------------------------------------------------------------------------
# AC2, AC3 -- the two Confluence destinations
# --------------------------------------------------------------------------------------


def published_pages(mock) -> dict:
    """Every page the engine created, by title."""
    return {page["title"]: page for page in mock.state.pages.values()}


def c_publish_planning(r) -> None:
    """AC2: a PRD run publishes to the planning destination, under the planning root page."""
    tce = r.tce
    mock = tce.Mock()
    try:
        project = r.world.project(confluence_site=mock.url, planning_space="PLAN", tickets_space="TICK")
        result = r.conf.publish(project, "--destination", "planning")
        assert result.returncode == 0, tce.show(result)
        assert "published: yes (" in result.stdout, tce.show(result)

        pages = published_pages(mock)
        prd = [title for title in pages if "PRD" in title or "prd" in title.lower()]
        assert prd, f"no PRD page was published; pages: {sorted(pages)}"
        for title in prd:
            assert pages[title]["space"] == "PLAN", f"{title!r} landed in {pages[title]['space']!r}, expected PLAN"
        r.log(f"      planning: {len(pages)} page(s), PRD as {prd[0]!r}")

        # Nothing of the planning run may land in the tickets space.
        stray = [t for t, p in pages.items() if p["space"] == "TICK"]
        assert not stray, f"a planning-only run wrote into the tickets space: {stray}"
    finally:
        mock.close()


def c_publish_tickets(r) -> None:
    """AC3: a story publishes to the tickets destination when tickets_space is set."""
    tce = r.tce
    mock = tce.Mock()
    try:
        project = r.world.project(confluence_site=mock.url, planning_space="PLAN", tickets_space="TICK")
        result = r.conf.publish(project, "--destination", "tickets")
        assert result.returncode == 0, tce.show(result)
        assert "published: yes (" in result.stdout, tce.show(result)

        pages = published_pages(mock)
        in_tickets = {t: p for t, p in pages.items() if p["space"] == "TICK"}
        assert in_tickets, f"nothing landed in TICK; pages: {sorted(pages)}"
        assert "created the tickets root page" in result.stdout or any(
            p["parent"] is None for p in in_tickets.values()
        ), "the tickets root page was neither created nor already present"
        r.log(f"      tickets: {len(in_tickets)} page(s) in TICK")
    finally:
        mock.close()


def c_tickets_fallback(r) -> None:
    """AC3 (FR300): tickets_space = "" means the planning space."""
    tce = r.tce
    mock = tce.Mock()
    try:
        project = r.world.project(confluence_site=mock.url, planning_space="PLAN", tickets_space="")
        result = r.conf.publish(project, "--destination", "tickets")
        assert result.returncode == 0, tce.show(result)

        pages = published_pages(mock)
        assert pages, "the fallback run published nothing"
        spaces = {p["space"] for p in pages.values()}
        assert spaces == {"PLAN"}, f'with tickets_space = "" every page must land in PLAN, got {sorted(spaces)}'
        r.log(f'      fallback: {len(pages)} page(s), all in PLAN')
    finally:
        mock.close()


# --------------------------------------------------------------------------------------
# AC4, AC5 -- bind leaves no trace, and a user override survives
# --------------------------------------------------------------------------------------

USER_FILE = b"# my own notes\r\n[workflow]\r\nmy_key = \"mine\"\r\n"
USER_FILE_NO_EOL = b"[workflow]\nkeep = \"this\""


def c_unbind_no_trace(r) -> None:
    """AC4: bind then unbind leaves the WHOLE project tree byte-identical."""
    tb, tce = r.tb, r.tce
    project = r.bind_world.project()

    # Seed user-authored files bind will have to coexist with, including a CRLF file and one with no
    # final newline, so the comparison covers the byte shapes most likely to be normalised by accident.
    tb.custom(project, "bmad-prd.toml").write_bytes(USER_FILE)
    tb.custom(project, "bmad-ux.toml").write_bytes(USER_FILE_NO_EOL)

    before = tce.tree_digest(project)

    code, out = r.bind.call("bind", project)
    assert code == 0, f"bind exited {code}: {out[-5:]}"
    assert any("slot(s) bound" in line for line in out), f"no bind summary: {out[-5:]}"
    after_bind = tce.tree_digest(project)
    assert after_bind != before, "bind changed nothing, so this case would prove nothing"

    code, out = r.bind.call("unbind", project)
    assert code == 0, f"unbind exited {code}: {out[-5:]}"

    after_unbind = tce.tree_digest(project)
    assert after_unbind == before, (
        "bind then unbind did not restore the project tree.\n"
        f"  before: {before}\n  after:  {after_unbind}"
    )
    r.log("      whole-tree digest restored")

    code, out = r.bind.call("unbind", project)
    assert code == 0 and out and out[-1].endswith("nothing was bound"), f"second unbind: {out[-3:]}"


def c_override_survives(r) -> None:
    """AC5: a user-authored value in an owned key is a collision; the file is left byte-identical."""
    tb = r.tb
    project = r.bind_world.project()

    slots = tb.tomllib.loads(tb.TARGETS.read_text(encoding="utf-8"))["slot"]
    target = slots[0]
    skill, table, key = target["skill"], target["table"], target["key"]

    # The user has already set the very key bind owns, plus prose and a table of their own.
    owned = (
        "# hand written, do not touch\r\n"
        f"[{table}]\r\n"
        f'{key} = "the user\'s own value"\r\n'
        "other = 1\r\n"
    ).encode("utf-8")
    path = tb.custom(project, f"{skill}.toml")
    path.write_bytes(owned)

    code, out = r.bind.call("bind", project)
    assert path.read_bytes() == owned, f"bind rewrote a user-authored {skill}.toml"
    assert code == 1, f"a collision must exit 1, got {code}: {out[-5:]}"
    reported = [line for line in out if skill in line and key in line]
    assert reported, f"the collision on {skill}.{table}.{key} was not reported: {out[-8:]}"
    r.log(f"      collision reported on {skill}.{table}.{key}, file untouched")

    # The remaining slots still bound, and unbind does not take the user's value away.
    code, _ = r.bind.call("unbind", project)
    assert path.read_bytes() == owned, "unbind removed a user-authored value it never wrote"


# --------------------------------------------------------------------------------------
# AC6 -- the module installs alone
# --------------------------------------------------------------------------------------


def c_installs_alone(r) -> None:
    """AC6 (NFR84): ma-atlassian installs on its own, with no sibling module present."""
    if r.skills_cli is None:
        raise Prerequisite("--skills-cli is required for the installs-alone case (tools/pack-skills-cli.mjs)")
    # `cli` is the packed Skills CLI COMMAND (a list), not the directory: install_test does `[*cli, "add", ...]`.
    r.install_test.test_module(
        "ma-atlassian",
        str(REPO),
        r.tree,
        r.install_test.skills_cli(r.skills_cli),
        r.work / "install-alone",
        r.log,
    )


# --------------------------------------------------------------------------------------
# Harness
# --------------------------------------------------------------------------------------

CASES = {
    "jira-roundtrip": (c_jira_roundtrip, "AC1 create, transition, status read-back, JQL, assign/link/comment"),
    "publish-planning": (c_publish_planning, "AC2 a PRD run publishes to the planning destination"),
    "publish-tickets": (c_publish_tickets, "AC3 a story publishes to the tickets destination"),
    "tickets-fallback": (c_tickets_fallback, 'AC3 tickets_space = "" falls back to the planning space'),
    "unbind-no-trace": (c_unbind_no_trace, "AC4 bind then unbind restores the whole tree byte for byte"),
    "override-survives": (c_override_survives, "AC5 a user-authored override is a reported collision"),
    "installs-alone": (c_installs_alone, "AC6 the module installs alone"),
}

# Cases that need only Python: usable on a machine with no uv, no node and no BMAD checkout.
STANDALONE = {"jira-roundtrip"}


class Gate:
    """Everything the cases share. Built lazily so a standalone run needs no checkout."""

    def __init__(self, tree: Path | None, skills_cli: Path | None, work: Path, log) -> None:
        self.tree = tree
        self.skills_cli = skills_cli
        self.work = work
        self.log = log
        self.jira_mock = load(HERE / "jira_dc_mock.py", "gate_jira_dc_mock")
        self._heavy = False

    def build_heavy(self) -> None:
        """Build what the Confluence, bind and install cases need."""
        if self._heavy:
            return
        if self.tree is None:
            raise Prerequisite("--tree (a BMAD-METHOD checkout at the pinned commit) is required")
        self.tb = load(HERE / "test_bind.py", "gate_test_bind")
        self.tce = load(HERE / "test_confluence_engine.py", "gate_test_confluence_engine")
        self.install_test = load(HERE / "install_test.py", "gate_install_test")

        node = shutil.which("node")
        if node is None:
            raise Prerequisite("node is required (the Confluence engine is JavaScript, Decision P5-11.9)")

        # The Confluence world installs the module's scripts; its World.build() reuses test_bind's.
        self.world = self.tce.World(self.tree, self.work / "conf", self.tb.uv(), node)
        self.world.build()
        self.conf = self.tce.Runner(self.world, self.world.installed)

        # A separate bind world, so a Confluence case cannot leave state behind for a bind case.
        self.bind_world = self.tb.World(self.tree, self.work / "bind", self.tb.STARTER)
        self.bind_world.build()
        self.bind = self.tb.Runner(self.bind_world, self.tb.load(self.tb.SCRIPT))
        self._heavy = True


def run_cases(gate: Gate, names: list[str], log) -> list[str]:
    failed = []
    for name in names:
        fn, label = CASES[name]
        start = time.monotonic()
        try:
            fn(gate)
        except Exception:  # noqa: BLE001 - report every failure and keep going
            failed.append(name)
            log(f"  x {name}: {label}")
            log("    " + " | ".join(traceback.format_exc().strip().splitlines()[-3:])[-900:])
            continue
        log(f"  + {name}: {label} ({time.monotonic() - start:.1f}s)")
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--tree",
        type=Path,
        default=os.environ.get("BMAD_V7_TREE") or os.environ.get("BMAD_TREE"),
        help="BMAD-METHOD checkout at the pinned commit",
    )
    parser.add_argument("--skills-cli", type=Path, default=None, help="packed Skills CLI (tools/pack-skills-cli.mjs)")
    parser.add_argument("--case", action="append", default=[], choices=sorted(CASES))
    parser.add_argument("--keep", action="store_true", help="keep the scratch folder")
    args = parser.parse_args(argv)

    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    log = lambda s: print(s, flush=True)  # noqa: E731

    names = args.case or list(CASES)
    work = Path(tempfile.mkdtemp(prefix="test-epic-38-gate-"))
    try:
        gate = Gate(Path(args.tree).resolve() if args.tree else None, args.skills_cli, work, log)
        if set(names) - STANDALONE:
            # A gate that quietly runs one case out of seven is worse than one that refuses.
            gate.build_heavy()
    except Prerequisite as error:
        print(f"prerequisite: {error}", file=sys.stderr)
        shutil.rmtree(work, ignore_errors=True)
        return 2

    log(f"\n  Epic 38 gate: {len(names)} case(s)\n")
    failed = run_cases(gate, names, log)

    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    log(f"\n  {len(names) - len(failed)} passed, {len(failed)} failed\n")
    if failed:
        return 1
    log("  OK: Epic 38 gate green against the Data Center mocks.")
    log("  LEFT TO THE RELEASE OWNER: the live on-prem Jira round-trip and the live Confluence publish;")
    log("  see references/confluence-verbs.md for the three questions a live Confluence run must answer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
