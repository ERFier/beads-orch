# ADR-0114: The spec-context templates use placeholders for an optional schema folder

Status: Accepted · Date: 2026-11-04 · Spec `none` (bug fix beads-orch-tg3t) · Amends [ADR-0091](0091-agent-context.md) (Context, Decision 1 and "New (contract changes)" list, placeholders of the bundled templates) · Builds on [ADR-0086](0086-layered-config.md) (`orch.toml` values only) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

ADR-0091 is accepted and therefore immutable. It names the placeholders of the bundled templates `prompts/constitution.md` (`$REPO`, `$ADR_DIR`, `$SECURITY_DIR`, `$SCHEMAS_DIR`, `$GATE`, `$SYSTEM_REPO`) and of `prompts/openspec-config.yaml` (the same plus `$BASE`).

A repo without `schemas_dir` printed the placeholder text `(the repo's schema folder)` inside the sentences "the schemas in … before planning" (OpenSpec `context`) and "Interchange formats live in … with examples" (Spec Kit constitution). That text is not a folder, so a generated config or constitution named a path that does not exist (`beads-orch-tg3t`, found by `beads-orch-j3on`).

The fix changes what the two bundled templates use. A workspace that overrides a template in `prompts_dir` is affected by that change, so the placeholder set is a contract that this ADR records.

## Decision

### Decision 1: The optional schema part is a placeholder that carries its own words (REQ-469)

Both bundled templates take the schema part from a placeholder that is empty or complete. orch computes the values from `orch.toml` only:

| Template | Placeholder | With `schemas_dir = "X"` | Without `schemas_dir` |
|---|---|---|---|
| `openspec-config.yaml` (`context`) | `$SCHEMAS_CLAUSE` | ` and the schemas in X` | empty string |
| `constitution.md` (Principle III) | `$FORMATS_SENTENCE` | `Interchange formats live in X with examples` | `Interchange formats come with examples` |

The OpenSpec template therefore reads "…`$SECURITY_DIR`$SCHEMAS_CLAUSE before planning" and the constitution "$FORMATS_SENTENCE that the tests validate".

`$SCHEMAS_DIR` stays in both templates' value set, for workspace overrides that still use it. Its value is `schemas_dir` when set and `(none)` otherwise. A `(none)` in an override is that override's text; orch never prints the old `(the repo's schema folder)` text.

Rejected:
- **Keep `$SCHEMAS_DIR` and fall back to `docs/schemas`.** orch has no such default folder, and a repo that has none would get a path that does not exist.
- **Remove `$SCHEMAS_DIR`.** A workspace `prompts_dir` copy that uses it would then print the raw placeholder.

### Decision 2: The placeholders are in the contract, the rest of the template set is unchanged (REQ-469)

`$SCHEMAS_CLAUSE` and `$FORMATS_SENTENCE` are public placeholders of the two overridable templates above, documented in [Custom prompts](../extending.md#2-custom-prompts). They have no meaning in other prompts and are not substituted there. No other template, no result-file field, no `orch.toml` key and no state field changes. A `prompts_dir` override that uses neither placeholder renders as before.

## Consequences and risks

- **New (contract changes):** the placeholders `$SCHEMAS_CLAUSE` and `$FORMATS_SENTENCE` in the two bundled templates; the value of `$SCHEMAS_DIR` is `(none)` when `schemas_dir` is unset (it was the placeholder text).
- **Not breaking.** Output for a repo with `schemas_dir` is unchanged. Output for a repo without it loses only the invalid folder name. Workspace overrides keep working.
- **Migration:** a workspace that copied `openspec-config.yaml` or `constitution.md` into `prompts_dir` and wants the clean sentence changes its copy to use the new placeholder; otherwise it keeps its text.
- Covered by `tests/unit/test_spec_context.py` (`test_req469_no_placeholder_without_schemas_dir`, `test_req469_override_clause_placeholders`).
