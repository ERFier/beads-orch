# Proposal

## Why

- **No short, readable page describes most mechanisms.** The human guide (`docs/guide/`, 7 workflow pages) is 11.5 KB in total, about 1.5 KB per page; `docs/overview.md` is 5.5 KB. The mechanisms are described in `docs/extending.md` (210 KB, configuration and extension reference), `docs/architecture.md` (159 KB, contract level), the ADRs and `openspec/specs`. Those texts are precise, but they are neither short nor written for a reader who wants to know what a mechanism does (measured on develop, 2026-11-01, `beads-orch-ts27`).
- **Whole mechanisms are absent from the guide.** Mentions in `docs/overview.md` and `docs/guide/` on 2026-11-01: gate debt 0, test debt or test budget 0, flaky tests 0, admission, `cpu_target` and parallel limits 0, the follow-up step 0, ranking 2, expedite 1, release 5.
- **The feature registry covers only the opt-in features.** `hooks.FEATURES` registers 11 features (`gate-backends`, `notifications`, `gate-scope`, `candidate-ranking`, `container-engine`, `change-pipeline`, `follow-up`, `model-tiers`, `team-config`, `repo-config`, `review-requests`). Their `docs` pointers name `docs/extending.md`, `README.md` or an ADR, never a guide page. Not registered: parallel dispatch and admission, schedule profiles, gate debt, the test budget, flaky handling, expedite, integration branches, decision records, id allocation, state in Beads, `orch flow`/`orch graph`, `orch doctor`, the run journal and metrics, and others.
- **Nothing keeps the guide current.** The generated references (CLI, configuration, prompts) are checked against the code, the guide is not. A change that adds a mechanism today adds no guide text, and no check notices.
- **No saving is claimed.** The change adds documentation, registry fields, a docs check and links in generated pages. It changes no step of the dispatch loop. Whether agents can later read a short page instead of the big references (`beads-orch-sk7v`) is out of scope.

Candidates: beads-orch-ts27

This change takes the candidate `beads-orch-ts27`.

## What Changes

- **A "How orch works" section (REQ-494).** A new folder `docs/guide/how/` with one short page per mechanism, at most 4 096 bytes each, with the same five headings: what it does, when it acts, what you see, what you can decide, details. Each page links to the generated configuration and CLI references for its keys and commands and to its ADR and spec. The site gets a new navigation section "How orch works" after "Workflows".
- **Every user-visible mechanism is a registered feature (REQ-498).** The built-in mechanisms that work without configuration register as features with the new flag `default_on = True`. `orch doctor`'s `config-coverage` check skips them, so it warns about nothing new.
- **The registry knows what belongs to a feature.** `hooks.Feature` gets the optional fields `default_on`, `tunes` (`orch.toml` keys that tune the feature without turning it on), `commands` (top-level `orch` commands) and `prompts` (bundled prompt files). The `docs` pointer of every built-in feature starts with its guide page.
- **A check that none is missing (REQ-495, REQ-496).** A unit test fails when a built-in feature has no guide page, when a guide page names no registered feature, or when a public `orch` command, a key of the configuration catalog or a bundled role prompt belongs to no feature and is not on the test's exemption list.
- **Generated references link to the guide.** The CLI reference names the guide page of each command, the configuration reference has a "Guide" column per key, and the prompt reference a "Guide" column per prompt.
- **Changes keep the guide current (REQ-497).** The bundled `proposer.md` and `planner.md` and this repo's `openspec/config.yaml` say: a change that adds or changes a user-visible mechanism adds or updates its guide page and its feature registration in the same change.
- **Docs.** ADR-0095; the guide pages; `docs/index.md`; `docs/extending.md` (the new feature fields for plugins); `docs/architecture.md` (the guide check next to the reference checks); `docs/security/security-requirements.md` (index lines REQ-494 to REQ-498); an `added` fragment.

New: the `Feature` fields `default_on`, `tunes`, `commands` and `prompts`, the helper `hooks.builtin_features()`, the folder `docs/guide/how/` and the navigation section "How orch works". No new `orch.toml` key, CLI command, state field, journal field, hook event, Beads label, result-file field or dependency.

Not breaking: the new fields have defaults, so plugin features register as before. The `docs` pointer is free text and only shown in doctor hints. `config-coverage` warns about exactly the features it warns about today.

Out of scope:
- Rewriting `docs/extending.md`, `docs/architecture.md` or the existing workflow pages. The guide pages link to them.
- Feeding guide pages to agents instead of the big references (`beads-orch-sk7v`), a component map (`beads-orch-1lgy`) and a requirements library (`beads-orch-rd84`).
- Commands, keys and prompts other open changes add (for example `agent-context`). Whichever change merges later maps its additions; the check of REQ-496 makes that change fail until it does.

## Capabilities

### New Capabilities

- `mechanism-guide`:
  - One short guide page per mechanism (REQ-494).
  - Every built-in feature has a guide page and every guide page names a feature (REQ-495).
  - Every public command, catalog key and role prompt belongs to a feature (REQ-496).
  - Changes keep the guide current (REQ-497).

### Modified Capabilities

- `workspace-doctor`:
  - "Features register their config coverage": the fields `default_on`, `tunes`, `commands` and `prompts`, and `keys` may be empty for a default-on feature.
  - "Doctor reports features the config does not set up": default-on features are skipped and not counted.
  - New requirement "The built-in mechanisms are registered as default-on features" (REQ-498).
- `docs-site`:
  - "The site has the agreed sections": eight sections, "How orch works" after "Workflows".
  - "The CLI reference is generated", "The configuration reference is generated" and "The prompt and role reference is generated": each links to the guide page of the feature an entry belongs to.

## Impact

- **Code:**
  - `hooks.py`: the four `Feature` fields, their validation in `register_feature` and its keyword `module`, `BUILTIN_FEATURE_MODULES`, `builtin_features()`, and `features_of_key(path, features)`, used by the docs generator and the check.
  - `doctor.py`: `_config_coverage` skips features with `default_on`.
  - The modules that implement the mechanisms: one `register_feature` call each for the new default-on features; the existing registrations get guide `docs` pointers, `tunes`, `commands` and `prompts`.
  - `docs/_ext/orch_reference.py`: guide links in `cli_markdown`, `config_markdown` and `prompts_markdown`.
  - Bundled: `prompts/proposer.md` and `prompts/planner.md` (one rule line each; first lines unchanged).
- **Docs:** `docs/guide/how/*.md` (new), `docs/index.md`, `docs/extending.md`, `docs/architecture.md`, `docs/adr/0095-mechanism-guide.md`, `docs/security/security-requirements.md`, `openspec/config.yaml`.
- **Tests:**
  - `tests/unit`: the feature field validation, the coverage skip, the registration of the default-on features, the guide check (REQ-494 to REQ-496) with synthetic pages and over the real tree, the generated-reference links, the prompt rule lines, the site navigation.
  - No integration or e2e test: no process, git or loop behaviour changes. `tests/e2e/test_pipeline_propose.py` must pass unchanged.
- **Invariants:** no push, tag or branch move is added; merges still go only through `merge_into`; a plugin hook still never stops the loop; doctor's `config-coverage` still never reports `fail`. Guide pages are static documentation; no ticket, candidate or result text reaches them.
