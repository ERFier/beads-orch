# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0027-role-catalog-and-cross-family-review.md` with design Decisions 1–6, their rejected alternatives and the invariants paragraph, and add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0026, lists the new keys `description`, `plannable`, `cross_family`, the placeholder `$ROLES` and the state field `review_tool`, and says the change is not BREAKING.

## 2. Configuration

- [ ] 2.1 Validate the role keys `description` (1–500 characters, no control characters), `plannable` (bool) and `cross_family` (bool, kind `review` only) in `config.py`, naming the role and the key; a reload keeps the previous configuration (Decisions 1, 2, 5).
  - Verify with tests in `tests/unit`: defaults, 501 characters, a newline, `plannable = "no"`, `cross_family` on a work role, `cross_family = 1`; one reload test in `tests/integration` for `config reload failed`.

## 3. Role catalog

- [ ] 3.1 Add the bundled default descriptions and `role_catalog(db)` next to `agents.render`, and fill `$ROLES` in `render` (Decisions 1, 2). Document the placeholder and the keys in `docs/extending.md`.
  - Verify with tests in `tests/unit` (program resolution monkeypatched): line format with tools, family and model; configuration order; each exclusion rule (kind, level, `plannable`, `propose_role`, no description, no resolvable program); configured description replaces the default; empty catalog text; no default text contains `local model`.
- [ ] 3.2 Replace the role list in `planner.md` and add `## Roles` with `$ROLES` to `replanner.md`, with example commands using `role:<role>` (Decision 3). Keep both first lines.
  - Verify with tests in `tests/unit`: the rendered prompts contain the catalog lines and no literal `role:impl-simple` outside them; first lines unchanged; the bundled-content guard test still passes. The existing e2e tests with the fake planner and replanner pass unchanged.
- [ ] 3.3 Add `description` keys with the bundled texts to the work and plan roles of both `orch init` templates.
  - Verify with a test in `tests/integration`: `orch init` and `orch init --workspace` write `orch.toml` files that load, and each work and plan role has a `description`.

## 4. Doctor checks

- [ ] 4.1 Register `role-escalation` and `role-catalog` (scope `host`, `warn` only) in `doctor.py` (Decision 4).
  - Verify with tests in `tests/unit` on loaded configurations: same tools, prompt and notes warns naming both roles; different tools is `ok`; a plannable role without any description warns; a `cross_family` role with one family warns; `orch doctor` still exits 0 when only these warn.

## 5. Cross-family review

- [ ] 5.1 Choose the tool of a review ticket of a `cross_family` role from the reviewed ticket's `session.tool` (Decision 5), keeping the review ticket's own last tool first, with the fallback and its log line.
  - Verify with tests in `tests/unit` on `choose_tool`-level functions: Claude → codex, codex → Claude, a generic tool's family is its provider, paused other provider falls back and logs the family, unknown implementer takes the first available tool, own last tool kept, roles without `cross_family` unchanged.
- [ ] 5.2 Record the reviewer (Decision 6): the note `Reviewed with …` on the review ticket, `review_tool` on approval, and optional trailers in `gitops.merge_into` used by the ticket merge.
  - Verify with tests in `tests/integration` (temporary git repos, fake `bd` call log): note text with and without model; merge commit message ends with `Reviewed-by: <coauthor>`; no trailer for state without `review_tool` or a tool without `coauthor`; a `Reviewed-by:` line in ticket text does not reach the merge commit; the target still moves only by compare-and-swap.
- [ ] 5.3 End-to-end: two fake-agent tools with families `claude` and `gpt`, an implementation role on the first and a `cross_family` review role listing both.
  - Verify with a test in `tests/e2e`: one ticket is implemented with the first tool, reviewed with the second, merged, and the merge commit carries the second tool's `Reviewed-by:` trailer.

## 6. Docs

- [ ] 6.1 Update `docs/architecture.md` (catalog rendering, review tool choice, merge trailer), the README role section, and write `changelog.d/+role-catalog.added.md` and `changelog.d/+cross-family-review.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments; `docs/extending.md` names `$ROLES`, `description`, `plannable` and `cross_family`.

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate role-routing --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-0ys` and `beads-orch-afi`.
- In this repo's `orch.toml`: give `impl-complex` a different tool or prompt than `impl-simple` (or accept the `role-escalation` warning), add `codex` to the tools of `review` and `review-opus` with `cross_family = true`, and run `orch doctor` once.
- After the release, check the next planner run's prompt log for the catalog lines and the first merged ticket for a `Reviewed-by:` trailer of a non-Claude tool.
