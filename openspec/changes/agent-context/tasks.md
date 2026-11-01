# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command. Keep these reserved ids: ADDED requirements REQ-469 to REQ-480, ADR number ADR-0091 and risk R-197. The MODIFIED requirement keeps its name and existing scenarios: bundled-content "No project-specific names in shipped content".

Where the tests go:
- **Unit:** the OpenSpec text, the line-based merge, the alias output, both doctor checks with stubbed git and files, skill resolution and listing, the skill content checks, the reference check, the inventory with a stubbed `util.program_path`. All in-process.
- **Integration:** `orch spec-context --write`, `orch skills install` and `orch init --detect --json` as processes on temporary directories and git repos, and the neutral-content guard in `tests/integration/test_init.py`.
- **e2e:** none. No loop behaviour changes. `tests/e2e/test_speckit.py` and `tests/e2e/test_pipeline_propose.py` must pass unchanged.

No test may call a real model or a real `bd`. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0091-agent-context.md` and the security docs.
  - Content:
    - design Decisions 1–12 with their rejected alternatives, the invariants, R-197 and the migration;
    - the observations of the proposal's Why (the 2026-10-19 hand-written `openspec/config.yaml`, `spec-constitution` as the only generator, the supervisor knowledge outside orch, the 2026-10-29 decision-records request);
    - that no saving is claimed;
    - the candidates `beads-orch-2mmz` and `beads-orch-b3d`, REQ-469 to REQ-480 and the modified bundled-content requirement.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0091` and the areas `specs` and `cli`. Do not create a decisions file (ADR-0074).
  - Security docs:
    - `docs/security/threat-model.md`: a section `## agent-context surfaces (ADR-0091)` covering the two file writers (`--write`, `orch skills install`), the `skills_dir` input with class `policy`, and that no ticket, candidate or result text reaches either output;
    - `docs/security/security-requirements.md`: index lines in class `spec` for REQ-469 to REQ-480, as `<capability>: <requirement name>`;
    - `docs/security/risk-register.md`: R-197, "a bundled or overridden skill leads an interactive agent to an unsafe or outward-facing action", with the mitigations of design "Risks" and treatment `Accepted (human, ADR-0091)` when the rating is outside the band.
  - Files: `docs/adr/0091-agent-context.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Spec context

- [ ] 2.1 Print the OpenSpec context and add `orch spec-context` (REQ-469, REQ-471, design Decisions 1, 2 and 4).
  - Bundled `src/beads_orch/prompts/openspec-config.yaml`: `schema: spec-driven`, a `context: |` block and `rules` for `proposal`, `specs`, `design` and `tasks`. It covers the rule topics of this repo's `openspec/config.yaml` in neutral words, with placeholders `$REPO`, `$ADR_DIR`, `$SECURITY_DIR`, `$SCHEMAS_DIR`, `$GATE`, `$BASE` and `$SYSTEM_REPO` only inside the `context` block.
  - `openspec.config_text(db)`: fill the template through `C.prompt_text`, with every line break in a value replaced by a space.
  - `cli.py`: `cmd_spec_context` with `--repo` (default the system repo) and the required `--format speckit|openspec`; `spec-constitution` calls the same code for `speckit` and prints the deprecation note on stderr.
  - Files: `src/beads_orch/prompts/openspec-config.yaml`, `src/beads_orch/openspec.py`, `src/beads_orch/cli.py`, `tests/unit/test_spec_context.py` (new), `tests/integration/test_prompts.py`.
  - Verify (unit): every scenario of REQ-469 as `test_req469_…`, the speckit output compared with `speckit.constitution`; "Alias output" as `test_req471_…` with captured stdout and stderr. (integration): the bundled prompt list in `tests/integration/test_prompts.py` includes `openspec-config.yaml`.
  - Gate: `python -m pytest -q tests/unit/test_spec_context.py tests/integration/test_prompts.py tests/e2e/test_speckit.py`

- [ ] 2.2 Merge into `openspec/config.yaml` with `--write` (REQ-470, design Decision 3).
  - `openspec.has_context(text)` and `openspec.merge_config(old, new, force)` on top-level key lines; the 51 200-byte limit; `--write` and `--force` in `cmd_spec_context`, writing through a temporary file and `os.replace` below `config.repo_path(R)`; exit 2 for `--write` with `speckit`.
  - Files: `src/beads_orch/openspec.py`, `src/beads_orch/cli.py`, `tests/unit/test_spec_context.py`, `tests/integration/test_spec_context_write.py` (new).
  - Verify (unit): "Other keys kept", "Existing context refused", "Forced replacement" and "Too large" on `merge_config` as `test_req470_…`. (integration): "New config file" in a temporary git repo, checking no new commit, and "Write for Spec Kit", as `test_req470_…`.
  - Gate: `python -m pytest -q tests/unit/test_spec_context.py tests/integration/test_spec_context_write.py`

- [ ] 2.3 Add the doctor check `spec-context` (REQ-472, design Decision 5).
  - `doctor.py`: a `Check("spec-context", "repo", …)` that runs `git cat-file -e <base>:openspec` and `git show <base>:openspec/config.yaml` (at most 51 200 bytes) through the existing git helper, uses `openspec.has_context`, and reports `warn` or `ok`, never `fail`.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_doctor_spec_context.py` (new).
  - Verify (unit, git stubbed): every scenario of REQ-472 as `test_req472_…`, plus a git error giving `warn`.
  - Gate: `python -m pytest -q tests/unit/test_doctor_spec_context.py tests/unit/test_doctor_prompts_dir.py`

- [ ] 2.4 Point the proposer prompt to the spec context (REQ-473, design Decision 6).
  - `src/beads_orch/prompts/proposer.md`: one line under "What you do" naming `openspec/config.yaml` (`context` and `rules`) and the Spec Kit constitution as the repo's conventions. Keep the first line and every existing rule. The fake agent needs no change.
  - Files: `src/beads_orch/prompts/proposer.md`, `tests/unit/test_proposer_prompt.py`.
  - Verify (unit): "Rendered proposer prompt" as `test_req473_…`. (e2e, existing): "Fake agent still recognises the role" by `tests/e2e/test_pipeline_propose.py` passing unchanged.
  - Gate: `python -m pytest -q tests/unit/test_proposer_prompt.py tests/unit/test_req_prompt_rules.py tests/e2e/test_pipeline_propose.py`

## 3. Skills

- [ ] 3.1 Resolve, list and install skills (REQ-474, REQ-475, REQ-476 resolution, design Decisions 7–9).
  - `src/beads_orch/skills.py` (new): `bundled()`, `resolved(cfg=None)` with the `skills_dir` override and the name check, `install(dest, targets, force, check)` returning per-file states `written`, `unchanged`, `differs` and `missing`.
  - `cli.py`: `orch skills list` and `orch skills install` with `--target`, `--dir`, `--force` and `--check`, `needs_config=False`, using `skills_dir` when a configuration loads.
  - `confkeys.py` and `config.py`: `workspace.skills_dir`, class `policy`, like `workspace.prompts_dir`; `C.skills_dir`.
  - Five placeholder `SKILL.md` files with valid front matter, filled by tasks 3.4 and 3.5.
  - Files: `src/beads_orch/skills.py`, `src/beads_orch/skills/*/SKILL.md`, `src/beads_orch/cli.py`, `src/beads_orch/confkeys.py`, `src/beads_orch/config.py`, `tests/unit/test_skills.py` (new), `tests/integration/test_skills_install.py` (new).
  - Verify (unit): the scenarios of REQ-474 and "Override and addition" and "Name mismatch" of REQ-476 as `test_req474_…`/`test_req476_…`; the layered-config catalog tests still pass with the new key. (integration): every scenario of REQ-475 as `test_req475_…`, run without `orch.toml` in a temporary directory.
  - Gate: `python -m pytest -q tests/unit/test_skills.py tests/integration/test_skills_install.py tests/unit/test_req_layered_catalog.py`

- [ ] 3.2 Add the doctor check `skills-dir` (REQ-476 doctor, design Decision 9).
  - `doctor.py`: `Check("skills-dir", "host", …)` mirroring `_prompts_dir`, comparing each `skills_dir/<name>/SKILL.md` of a bundled name with the bundled skill; non-regular files give `warn` without blocking.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_doctor_skills_dir.py` (new).
  - Verify (unit): "Stale override" and "No skills_dir" as `test_req476_…`, plus a FIFO override.
  - Gate: `python -m pytest -q tests/unit/test_doctor_skills_dir.py tests/unit/test_doctor_prompts_dir.py`

- [ ] 3.3 Print the project inventory (REQ-480, design Decision 11).
  - `cli.detect_inventory(cwd) -> dict` using `detect_base_branch`, `detect_gate`, the fixed decision-source list and `util.program_path` for each `hooks.STRATEGIES` entry with a `probe_program`; `orch init --detect --json` prints it and writes nothing; either option alone exits 2.
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_init.py`, `tests/integration/test_init.py`.
  - Verify (unit, `util.program_path` stubbed): "Agent programs" and "Nothing detected" as `test_req480_…`. (integration): "Inventory of a project" in a temporary git repo and "Incomplete options" as `test_req480_…`.
  - Gate: `python -m pytest -q tests/unit/test_init.py tests/integration/test_init.py`

- [ ] 3.4 Write the onboarding skill (REQ-477, design Decision 12).
  - `skills/orch-onboard/SKILL.md`: the steps of REQ-477 in order, pointing to `orch init --detect --json`, `orch init`, `bd init`, `orch decisions import --dry-run`, `orch secret`, `orch doctor` and `docs/guide/getting-started.md` instead of copying them; the human questions of REQ-477; no `decisions_file`.
  - Files: `src/beads_orch/skills/orch-onboard/SKILL.md`, `tests/unit/test_skills_content.py` (new).
  - Verify (unit): both scenarios of REQ-477 as `test_req477_…`.
  - Gate: `python -m pytest -q tests/unit/test_skills_content.py tests/unit/test_skills.py`

- [ ] 3.5 Write the operating skills (REQ-478, design Decision 12).
  - `skills/orch-operate/SKILL.md`: status, queue, questions and who answers them, pipeline holds, skip and resume, metrics, the Workflow follow-up after a release, safe `orch.toml` changes with `orch --config <copy> doctor`.
  - `skills/orch-candidates/SKILL.md`: capture, refine, pin, rank and propose candidates with the label `openspec-candidate` only; `backlog` stays for `orch backlog`.
  - `skills/orch-configure/SKILL.md`: explain and change a key with `orch config show` and `orch prompts show`.
  - `skills/orch-troubleshoot/SKILL.md`: `orch logs`, needs-human tickets, gate failures and `orch gate`, flaky tests, lost runs, stale worktrees.
  - Files: the four `SKILL.md` files, `tests/unit/test_skills_content.py`.
  - Verify (unit): every scenario of REQ-478 as `test_req478_…`.
  - Gate: `python -m pytest -q tests/unit/test_skills_content.py`

- [ ] 3.6 Check the references in every skill (REQ-479, design Decision 10).
  - A unit test over `skills.bundled()`: `orch …` code spans parse with `cli.build_parser()` up to the first `<…>`; `[table] key` and dotted keys are in the `confkeys` catalog; `docs/<path>.md#<anchor>` names an existing file and heading. Fix any skill the test finds.
  - Files: `tests/unit/test_skills_references.py` (new), the skills if they need fixes.
  - Verify (unit): every scenario of REQ-479 as `test_req479_…` on synthetic skill texts, plus the pass over all bundled skills.
  - Gate: `python -m pytest -q tests/unit/test_skills_references.py`

## 4. Docs and changelog

- [ ] 4.1 Update the docs, the neutral-content guard and the changelog (modified bundled-content requirement).
  - `docs/specs.md` "Agent instructions": `orch spec-context` for both formats, `--write`, the doctor warning, and the deprecated `spec-constitution`.
  - `docs/guide/skills.md` (new, in the "Workflows" toctree of `docs/index.md`): the five skills, `orch skills list|install`, `--check` after an upgrade, `skills_dir`, `orch init --detect --json`.
  - `docs/extending.md`: overriding `openspec-config.yaml` and skills. `docs/architecture.md`: `skills.py` in the module map. The generated configuration and CLI references pick up the new key and commands.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: a commented `skills_dir` next to `prompts_dir`.
  - `tests/integration/test_init.py`: the guard also scans `skills/` and both `orch spec-context` outputs for a neutral configuration.
  - Fragments `changelog.d/+agent-context.added.md` ("`orch spec-context` prints the agent context for OpenSpec (`openspec/config.yaml`, with `--write`) and Spec Kit; `orch skills install` installs bundled skills for onboarding and operating orch; `orch init --detect --json` prints the project inventory.") and `changelog.d/+agent-context.changed.md` ("`orch spec-constitution` is deprecated in favour of `orch spec-context --format speckit` and will be removed in the next release.").
  - Files: the docs, the templates, `tests/integration/test_init.py` and the fragments above.
  - Verify (unit/integration): the docs-site, docs-reference and workspace-template checks and the guard "Guard test over shipped content" pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/integration/test_workspace_template.py tests/integration/test_init.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate agent-context --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–4, that `orch spec-constitution` prints the same stdout as before, and that the existing e2e flows pass unchanged.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate agent-context --strict`

## Workflow follow-up

- After the release that ships this change, run `orch spec-context --repo beads-orch --format openspec` and compare it with this repo's hand-written `openspec/config.yaml`. Move any rule the generated text lacks into a `prompts_dir` copy of `openspec-config.yaml` or into a candidate for the bundled template; then decide whether to replace the hand-written blocks with `--write --force` on a `docs/` branch.
- Check that `orch doctor` shows `spec-context` as `ok` for this repo, and `skills-dir` as `ok`.
- Run `orch skills install --check` in this repo, then `orch skills install` on a `docs/` branch if the human wants the skills committed next to the existing `.claude/skills/` and `.agents/skills/` folders.
- Try `orch-operate` in one interactive supervising session. If it covers the supervisor handover note and script, retire them; otherwise file a candidate for what it lacks.
- Try `orch-onboard` on one existing project with its own ADR folder, and record which questions it asked the human and whether `orch decisions import` took the right sources.
- File a candidate to remove `orch spec-constitution` with a `removed` fragment in the release after this one.
