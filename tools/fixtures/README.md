# Test fixtures

## `coexistence-case-table.json` — a COPY, not a source

A verbatim copy of ma-agents `test/fixtures/instruction-file-coexistence/case-table.json`
(Story 36.5). `tools/test_apply_block.py` runs those 32 cases against the real
`ma-standards` block writer.

**ma-agents is the source of truth.** Regenerate it there with
`node test/instruction-file-coexistence.test.js --write-case-table`, then copy
the file here unchanged.

It drifted once and nobody noticed: the `ma-agents` bodies here predated Story
39.7 AC3, so this repository simulated a block *without* the tool-managed retain
notice for as long as that notice had existed — and that notice is the whole of
what protects our block from an agent that edits `AGENTS.md` freely. Re-synced by
Story 41.1, with a tripwire in `test_apply_block.py` (`t_table_in_sync`) that
fails if the bodies lose the notice again.

## `legacy-fenced-block-template.md` — FROZEN, do not re-record

The foreign marker-fenced block the coexistence cases write alongside ours. Its
markers and body are read from this file at run time.

A verbatim copy of upstream `bmad-project-context`'s template at BMAD v7.2.1 —
the shape upstream wrote until then.

**Frozen at that content on purpose.** It no longer tracks the pin, because at
v7.3.0 upstream stopped fencing its block: the skill now calls those markers
legacy, offers to remove them, and edits `AGENTS.md` directly through an
LLM-authored diff the user approves section by section. That is not a mechanical
splice and cannot be simulated, so the arm stopped claiming to model current
upstream and now models *a* foreign fenced block — which other tools still write,
and which upstream itself must still handle when it meets one.

`check_upstream_unfenced()` in `test_apply_block.py` is the tripwire: it fails if
the pinned template regains markers (restore the live model then), or if this
fixture is re-recorded from the current pin.

ma-agents keeps the same fixture, for the same reason, at
`test/fixtures/instruction-file-coexistence/legacy-fenced-block-template.md`.

## `initiative-atlas/`, `migrate-v6/`

Inputs for `test_atlas.py` and `test_migrate_v6_backlog.py`.
