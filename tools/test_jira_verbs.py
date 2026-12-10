#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# ///
"""The verb record `skills/ma-atlassian-bind/references/jira-onprem-verbs.md` holds the MCP form alone
(Story 40.1 AC7; FR289; Decisions P5-12.1, P5-12.4).

The record was Story 38.1's REST-and-MCP verification record; Story 40.1 removed its REST half. This test
asserts the reduction holds:

- REST rule (AC1): no `rest/api/`, no `curl`, no HTTP verb used as a call (`GET <...>`, `POST /...`), no
  `<site>` path, no form labelled REST. Every line of the file is read, HTML comments included: a
  banned token in a comment is still a banned token.
- credential rule (AC2): no token variable (`JIRA_PERSONAL_TOKEN`), no personal access token, no `PAT`, no
  `Authorization` / `Bearer` header, no basic-authentication fallback, no "never print it" clause, no
  password. Reported separately from the REST rule, so a failure says which rule broke.
- remedy rule: no sentence offers REST, or clearing `mcp_server`, as the remedy for a missing tool.
- toolsets: the six `mcp-atlassian` toolsets the verbs need are named (HTML comments blanked first, so a
  name only in a comment does not count).
- guidance: a sentence tells the user what to do when a tool is missing from the server's list (enable the
  toolset), comments blanked.
- table: the "Verb part | Tool" table holds exactly the thirteen tools the starter's verbs use.

Each finding names the line it found and the rule that broke. `--mutants` applies one mutation per copy of
the file -- a REST call re-inserted, a REST call inside an HTML comment, a credential clause, a REST remedy,
a toolset dropped, a toolset moved into a comment, the missing-tool guidance removed, a table row dropped --
and requires each copy to fail on the rule named for it, and the credential and REST mutants to fail on
that rule alone.

`test_jira_starter.py` imports the two fences from here, so the starter and the record are held to the same
rules.

Usage: uv run --no-cache tools/test_jira_verbs.py [--reference FILE] [--mutants]
Exit: 0 every check (and every mutant) as expected, 1 otherwise, 2 a prerequisite is missing.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REFERENCE = HERE.parent / "skills" / "ma-atlassian-bind" / "references" / "jira-onprem-verbs.md"

# AC1: the REST form. Each entry is (what it bans, the pattern).
REST_RULES: list[tuple[str, re.Pattern]] = [
    ("a `rest/api/` path", re.compile(r"rest/api/", re.I)),
    ("curl", re.compile(r"\bcurl\b", re.I)),
    ("an HTTP verb used as a call", re.compile(r"\b(?:GET|POST|PUT|DELETE|PATCH)\s+[`\"']?(?:<|/|https?://)")),
    ("a `<site>` path", re.compile(r"<site>", re.I)),
    ("a form labelled REST", re.compile(r"\bREST\b")),
]
# AC2: a credential. Separate from REST_RULES so the failure names the rule that broke.
CREDENTIAL_RULES: list[tuple[str, re.Pattern]] = [
    ("a token variable", re.compile(r"\b[A-Z][A-Z0-9]*_(?:PERSONAL_)?(?:TOKEN|PAT)\b")),
    ("a personal access token", re.compile(r"personal[\s-]+access[\s-]+tokens?", re.I)),
    ("a PAT", re.compile(r"<PAT>|\bPATs?\b")),
    ("an Authorization header", re.compile(r"\bAuthorization\b|\bBearer\b", re.I)),
    ("a basic-authentication fallback", re.compile(r"\bbasic[\s-]+auth|\bcurl\s+-u\b", re.I)),
    ("a never-print clause", re.compile(r"never\s+print|never\s+write\s+it\s+to\s+a\s+file", re.I)),
    ("a password", re.compile(r"\bpassword\b", re.I)),
]
REMEDY = re.compile(r"\b(?:clear|empty|unset|remove)\w*\b[^.\n]*\bmcp_server\b|\bmcp_server\b[^.\n]*\b(?:clear|empty|unset)\w*\b|\buse\s+(?:the\s+)?REST\b|\bREST\s+(?:form|API|instead)\b", re.I)
TOOLSETS = ("jira_issues", "jira_transitions", "jira_comments", "jira_links", "jira_users", "jira_projects")
TOOLS = {
    "jira_get_user_profile", "jira_get_project_issue_types", "jira_get_link_types", "jira_create_issue",
    "jira_update_issue", "jira_get_transitions", "jira_transition_issue", "jira_assign_issue",
    "jira_create_issue_link", "jira_link_to_epic", "jira_add_comment", "jira_get_issue", "jira_search",
}
TABLE_TOOL = re.compile(r"^\|\s*(?:setup|write|query)\b[^|]*\|\s*`(jira_[a-z_]+)`\s*\|", re.M)  # the "Verb part | Tool" rows
HTML_COMMENT = re.compile(r"<!--.*?-->", re.S)


def blank_html_comments(text: str) -> str:
    """HTML comments replaced by blanks, newlines kept, so line numbers stay true. For presence checks only."""
    return HTML_COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def fence(text: str, rules: list[tuple[str, re.Pattern]], rule: str, where: str) -> list[str]:
    """One finding per (line, banned token): `<where> line N: <rule> rule: <what> -- <the line>`. Every line is read."""
    findings = []
    for number, line in enumerate(text.splitlines(), 1):
        for what, pattern in rules:
            if pattern.search(line):
                findings.append(f"{where} line {number}: {rule} rule: {what} -- {line.strip()[:140]}")
    return findings


def rest_findings(text: str, where: str) -> list[str]:
    return fence(text, REST_RULES, "REST", where)


def credential_findings(text: str, where: str) -> list[str]:
    return fence(text, CREDENTIAL_RULES, "credential", where)


def table_tools(text: str) -> set[str]:
    return set(TABLE_TOOL.findall(blank_html_comments(text)))


def sentences(text: str) -> list[tuple[int, str]]:
    """(first line number, sentence) for every sentence of every paragraph; a sentence ends at `. ` or a blank line."""
    out = []
    for para in re.finditer(r"(?:^(?!\s*$).*\n?)+", text, re.M):
        start = text.count("\n", 0, para.start()) + 1
        body = para.group(0)
        for piece in re.finditer(r"[^.]+(?:\.(?=\s|$)|$)", body.replace("\n", " ")):
            if piece.group(0).strip():
                out.append((start + body.count("\n", 0, min(piece.start(), len(body))), piece.group(0).strip()))
    return out


def check_reference(text: str, where: str = "jira-onprem-verbs.md") -> list[str]:
    findings = rest_findings(text, where) + credential_findings(text, where)
    for number, line in enumerate(text.splitlines(), 1):
        if REMEDY.search(line):
            findings.append(f"{where} line {number}: remedy rule: offers REST or clearing `mcp_server` as a remedy -- {line.strip()[:140]}")
    live = blank_html_comments(text)
    for name in TOOLSETS:
        if not re.search(rf"\b{name}\b", live):
            findings.append(f"{where}: toolsets rule: the toolset {name} is not named (outside comments)")
    guidance = [s for _, s in sentences(live) if re.search(r"\bmissing\b", s, re.I) and re.search(r"\btoolset", s, re.I) and re.search(r"\benable", s, re.I)]
    if not guidance:
        findings.append(f"{where}: guidance rule: no sentence tells the user to enable the toolset when a tool is missing from the server's list")
    tools = table_tools(text)
    if tools != TOOLS:
        findings.append(f"{where}: table rule: the tool table has {sorted(tools)}"
                        + (f"; missing {sorted(TOOLS - tools)}" if TOOLS - tools else "")
                        + (f"; extra {sorted(tools - TOOLS)}" if tools - TOOLS else ""))
    return findings


def mutants(text: str) -> list[tuple[str, str, str, str, str | None]]:
    """(name, old, new, the rule that must break, a rule that must not break)."""
    guidance_start = text.index("When a tool a verb needs is missing")
    guidance = text[guidance_start:text.index("\n", guidance_start)]
    return [
        ("v1 REST call re-inserted", "## Verb `setup`\n", "## Verb `setup`\n\n```bash\ncurl -sS -i \"<site>/rest/api/2/myself\"\n```\n", "REST rule", "credential rule"),
        ("v2 REST call inside an HTML comment", "## Verb `query`\n", "## Verb `query`\n\n<!-- GET <site>/rest/api/2/serverInfo -->\n", "REST rule", "credential rule"),
        ("v3 credential clause", "## Errors\n", "## Errors\n\nThe token is in JIRA_PERSONAL_TOKEN in the user's environment; never print it.\n", "credential rule", "REST rule"),
        ("v4 REST remedy for a missing tool", "and does not run that verb until the tool is listed.", "or clear `mcp_server` so the verbs fall back.", "remedy rule", None),
        ("v5 toolset dropped", "`jira_links`, ", "", "toolsets rule", None),
        ("v6 toolset only inside a comment", "`jira_links`, ", "<!-- `jira_links` --> ", "toolsets rule", None),
        ("v7 missing-tool guidance removed", guidance, "", "guidance rule", None),
        ("v8 tool row dropped", "| write: comment | `jira_add_comment` |", "| write: comment | (none) |", "table rule", None),
    ]


def run_mutants(text: str, log) -> list[str]:
    findings: list[str] = []
    for name, old, new, must, must_not in mutants(text):
        if old not in text:
            findings.append(f"mutant {name}: {old[:50]!r} not found")
            continue
        red = check_reference(text.replace(old, new, 1))
        hit = [f for f in red if must in f]
        stray = [f for f in red if must_not and must_not in f]
        ok = bool(hit) and not stray
        log(f"  {'ok  ' if ok else 'FAIL'} mutant {name}: {(hit[0][:170] if hit else 'stayed green on ' + must)}"
            + (f"; also broke {must_not}: {stray[0][:100]}" if stray else ""))
        if not ok:
            findings.append(f"mutant {name}: " + (f"broke {must_not} too" if stray else f"{must} stayed green"))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument("--mutants", action="store_true", help="also run the mutants of the reference file")
    args = parser.parse_args(argv)
    if not args.reference.is_file():
        print(f"prerequisite missing: {args.reference}", file=sys.stderr)
        return 2
    text = args.reference.read_text(encoding="utf-8")
    log = print
    print(args.reference.name)
    findings = check_reference(text, args.reference.name)
    log(f"  {len(text.splitlines())} line(s) read for the REST, credential and remedy rules; "
        f"{len(TOOLSETS)} toolset(s) and {len(table_tools(text))} table tool(s) found")
    if args.mutants:
        findings += run_mutants(text, log)
    if findings:
        print(f"jira verb record failed ({len(findings)}):", file=sys.stderr)
        for finding in findings:
            print(f"  {finding}", file=sys.stderr)
        return 1
    print(f"OK: {args.reference.name} holds the MCP form alone: no REST form, no credential, no REST remedy; "
          "the six toolsets, the missing-tool guidance and the thirteen-tool table survive"
          + ("; every mutant red on its rule" if args.mutants else ""))
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
