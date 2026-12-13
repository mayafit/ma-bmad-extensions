# ma-bmad-extensions

BMAD v7 modules of ma-agents 4.x: `ma-ops`, `ma-standards`, `ma-knowledge`, `ma-atlassian`.

Each module installs alone with the Skills CLI (`npx skills add mayafit/ma-bmad-extensions --skill <name> ...`) followed by `bmad setup <code>` on a BMAD v7 project that has the `method` module. See the ma-agents PRD capability F29 and Decision P5-11.

## Layout

- `skills/bmod-<code>/` — one module record per module: `bmod.toml`, `SKILL.md`, `help/help.md`, `retired.toml`, and `roster.toml` where the module has agents.
- `skills/<name>/` — every member skill, side by side: `SKILL.md`, `workflow.md`, `customize.toml`, and `bmod.toml` with a `[skill]` table; scripts under `scripts/` (declared in `[skill] scripts`, every one run as `uv run --no-cache`), bundled files under `assets/`, `examples/` and `references/`.
- `tools/` — the CI checks, each a script that runs the same way locally (`sweep.py` is the cross-module sweep: configuration keys and files, no `bmad-*` name, every cross-module reference declared in its record, no 3.x sprint skill or 3.x project file named outside a migration; its audit reports sit under `tools/reports/`); `tools/fixtures/` holds the instruction-file coexistence case table of ma-agents Story 36.5 that `ma-standards-apply` must pass, the 3.x tracking-data fixture (`migrate-v6/`, the collision cases of ma-agents Story 36.1 AC9) that `ma-ops-dev-epic/scripts/migrate_v6_backlog.py` must migrate idempotently, and the v7 initiative `initiative-atlas/` that `ma-knowledge-atlas` must render with every epic, ticket and status (FR305).
- One version line: every record carries the same `version`; a change to any module bumps it, and a tag `v<version>` marks each release. `update_source` and every member `source` are `github:mayafit/ma-bmad-extensions/skills`.

Install one module, naming the record and every member (a record alone installs no member):

```bash
npx skills add mayafit/ma-bmad-extensions#v<version> --skill bmod-<code> --skill <member> ... -y --agent <tool>
```

then ask `bmad` to run `bmad setup <code>`.

## Checks

CI (`.github/workflows/ci.yml`) runs these against BMAD-METHOD at the pinned commit (`BMAD_CORE` in the workflow: **BMAD v7.2.1, `5b9138e6`**, whose tree is grouped, `skills/<module>/<skill>/`; `tools/bmad_tree.py` is the one place the tools write that layout down, and `tools/test_pin.py` fences every superseded pin and the flat paths out). Each module record declares `{ skill = "bmad", version = … }` at **the `[bmod] version` of `bmod-core-tools` in that pinned tree** — `7.2.1` — because that is the number `setup.py` compares an installed core against (Decision P5-15.1). It is not upstream's floor, which is lower, and it is not the records' own `[bmod] version`: **a re-pin therefore moves all four records, in the same commit as `BMAD_CORE`** (Decisions P5-15.3, P5-15.5), and `tools/test_pin.py`'s `record-version` check fails if the four ever drift apart or fall behind the pin. Locally, with Node ≥ 22.20, git and uv:

```bash
git init <tree> && git -C <tree> fetch --depth 1 https://github.com/bmad-code-org/BMAD-METHOD.git <BMAD_CORE> && git -C <tree> checkout FETCH_HEAD
uv run --no-cache <tree>/skills/core-tools/bmad/scripts/validate_manifests.py --project-root .
uv run --no-cache tools/validate_customize.py --skills-root skills --tree <tree> --render
uv run --no-cache tools/test_validate_customize.py --mutants
uv run --no-cache tools/test_pin.py --tree <tree> --mutants
uv run --no-cache tools/test_skills_cli.py --mutants   # add --package-json <ma-agents>/package.json to read a local checkout
uv run --no-cache tools/lint_uv_guidance.py
uv run --no-cache tools/check_assignment.py --complete
uv run --no-cache tools/check_names.py
uv run --no-cache tools/check_unique_names.py --tree <tree>
uv run --no-cache tools/test_gate_checks.py --tree <tree>
uv run --no-cache tools/sweep.py --tree <tree>
uv run --no-cache tools/test_sweep.py --tree <tree>
uv run --no-cache tools/test_apply_block.py --tree <tree>
uv run --no-cache tools/test_migrate_v6_backlog.py --tree <tree>
uv run --no-cache tools/test_atlas.py
uv run --no-cache tools/test_jira_verbs.py --mutants
uv run --no-cache tools/test_jira_starter.py --tree <tree> --mutants
uv run --no-cache tools/test_bind.py --tree <tree> --mutants
uv run --no-cache tools/test_migrate_binding.py --tree <tree> --mutants
uv run --no-cache tools/test_atlassian_reduction.py --mutants
uv run --no-cache tools/test_epic_38_gate.py --tree <tree> --skills-cli <packed-cli>
node tools/pack-skills-cli.mjs 1.10.1 <cli>
uv run --no-cache tools/install_test.py --tree <tree> --skills-cli <cli> --work <scratch> --expect-update current
uv run --no-cache tools/install_test.py --tree <tree> --skills-cli <cli> --work <scratch> --from-tag mayafit/ma-bmad-extensions --expect-update current
```

`test_skills_cli.py` holds `ci.yml`'s `SKILLS_CLI` to `bmadRef.skillsCli` of `ma-agents` `package.json` — the npm `skills` version the installer actually bundles, and the source of truth for both repositories. It reads the other repository's value from `mayafit/AI_Agents` over HTTPS (`--ma-agents-ref`, default `main`) or from a local checkout (`--package-json`), and **fails when that value cannot be read**: a fence that goes green while blind to the thing it compares against is not a fence. It also keeps a superseded CLI version from returning to `.github/` or `tools/`. `--mutants` requires each of those — a moved `SKILLS_CLI`, a range, a duplicate, a superseded version re-inserted, the other repository's value moved, missing, unparsable or inexact — to turn its check red. `check_assignment.py --complete` is the release gate of FR295: every package-map skill ships, except in a module `tools/package-map.toml` marks `pending = "<epic>"` (listed, not failed; a marker on a fully shipped module fails). `test_jira_verbs.py` holds `skills/ma-atlassian-bind/references/jira-onprem-verbs.md` to the MCP form alone: no REST call, no credential, the `mcp-atlassian` toolsets the verbs need and the tool table; `--mutants` requires each re-inserted REST line, credential clause or dropped toolset to turn it red. `test_bind.py` runs `skills/ma-atlassian-bind/scripts/bind.py` (`bind`, `unbind`, `status` over `references/bind-targets.toml`) on a scratch project holding the pinned core skills and the `ma-atlassian` members, with the answers written by `setup.py --module-answers`: fresh and repeated bind, collisions, undeclared slots, unparsable files, byte-for-byte unbind, status, `render_skill.py` and `validate_customize.py` on the output; `--mutants` requires every source mutant of the script to turn its case red. With `--jira-store` it writes the shipped starter `config/jira-onprem-ticketing.toml` into the store file (`--starter` names another); without it no store file is written. `test_migrate_binding.py` runs `skills/ma-atlassian-bind/scripts/migrate_binding.js` (the script of `bmod-ma-atlassian/migration-1.toml`, run with `node`) on 3.x binding fixtures it writes into a scratch project whose `ma-atlassian` questions are pending: answers mapped or asked and written through `setup.py --module-answers`, the 3.x publish blocks deleted byte for byte, bind, backups and report, a second run that changes nothing, damaged markers and partial bindings; `--mutants` as for bind. `test_atlassian_reduction.py` keeps the Confluence engine gone (Story 40.2; Decision P5-12): no file names one of the deleted engine scripts, no file of the `ma-atlassian` module holds a REST endpoint, a credential variable, a bearer header or a curl call, and the page rules the engine held are stated as instructions in `ma-atlassian-confluence-plan` and in the publish texts `bind` writes, with the statement that a re-publish updates every document page; `--mutants` requires every source mutant to turn its check red, including one that moves a required sentence into a comment. Story 40.5 completed it into the four return fences of Decision P5-12.9: the deleted-script check also bans the two Data Center mocks and the Confluence engine test that left the product with the REST halves (AC4); two repository-wide checks over `skills/`, `tools/` and this file ban a REST endpoint, a site path under a REST root, a curl aimed at a site and an HTTP method used as a call (AC5), and a credential variable, a bearer header or an authentication clause of the kind the REST path carried (AC6), each exemption one named path with its reason and never a directory; the removed-answer check is AC7. This file is deliberately **not** exempt, which is why the sentence you are reading names none of the banned tokens — the patterns want a target, not a word, and a fence its own README cannot survive is a fence that gets deleted. The same four run in `ma-agents` (`test/atlassian-return-fences.test.js` and `test/atlassian-removed-answers.test.js`), because the surface spans both repositories and a fence in only one would miss half of it. `gate_40_5_fallback.py` is the fallback half of that gate (AC2, AC3): on a scratch project it runs one command list — `read_store.py`, `bind.py status / bind / unbind`, the nine resolved slot texts, and a `tickets.py` round-trip (create, transition, assign, read back) against the store BMAD configures by default — with no Atlassian MCP tools and no network, and prints the container's interfaces so the record can show there was nowhere to call. It is run by hand under `docker run --network none` with a wheelhouse for `tickets.py`'s one dependency, not in `ci.yml`. The module ships no Confluence or Jira client: publishing and reading are the agent driving an Atlassian MCP server's tools (`skills/ma-atlassian-bind/references/confluence-verbs.md` records the calls). `test_epic_38_gate.py` is the Epic 38 release gate (Story 38.6) as Epic 40 reduced it: bind then unbind restoring the WHOLE project tree byte for byte, not only the files bind touched; a user-authored override left byte-identical and reported as a collision; and `ma-atlassian` installing alone. It imports `test_bind.py` and `install_test.py` rather than copying them. Its Jira round-trip and Confluence publish cases went with the REST path they exercised; Story 40.5's gate proves the MCP and no-MCP paths. Without `--tree` the gate exits 2 rather than quietly running the one case that needs no checkout. `--expect-update current` asserts what `setup.py --status` reads anonymously from `main` of this repository (NFR84); on a branch that bumps the version pass `current,ahead`. `--from-tag` also takes a clone URL (`https://<host>/<repo>.git`) for the same tag install from a mirror; a tag install is judged by the tag's own records (fetched into `<scratch>/tag-source`), so a branch that adds a member the tag does not ship stays green.

### Offline activation (NFR84, FR282)

The second CI job (`offline`) proves that every skill activates with no network from the ma-agents 4.x runtime (`docs/on-prem-runtime.md` of ma-agents: uv 0.13.8, a managed CPython 3.11, the wheelhouse that `scripts/build-wheelhouse.py` resolves for the pinned tree plus this repository). Locally, with Docker and a Linux runtime folder `<rt>` (`bin/uv`, `python/`, `wheelhouse/linux-x64/` and `wheelhouse/wheelhouse-manifest.json`, prepared with network as the job's "Pre-fetch the runtime" step does):

```bash
docker run --rm --network none -v "$PWD:/ext:ro" -v <tree>:/tree:ro -v <cli>:/cli:ro -v <rt>:/rt:ro -v <scratch>:/work \
  -e UV_PYTHON_INSTALL_DIR=/rt/python -e UV_PYTHON_PREFERENCE=only-managed -e UV_PYTHON_DOWNLOADS=never -e UV_OFFLINE=1 -e UV_NO_CACHE=1 \
  node:22-bookworm /rt/bin/uv run --no-cache /ext/tools/offline_activation.py --tree /tree --skills-cli /cli --runtime /rt --work /work --require-no-network --control
```

`tools/offline_activation.py` also runs on a host with network (without `--require-no-network`; `--platform win-x64` with a Windows runtime folder), where it proves only that the runtime, not the host's uv configuration, feeds the activations.
