# ADR-0095: Mechanism guide: one short page per registered feature, every mechanism a feature, and a unit test that none is missing

Status: Accepted · Date: 2026-11-03 · Candidate `beads-orch-ts27` · Spec `openspec/changes/docs-guide` · Extends [ADR-0065](0065-config-coverage.md) (feature registry and `config-coverage`) and [ADR-0058](0058-docs-site.md) (docs site and generated references); builds on [ADR-0023](0023-orch-doctor-and-check-registry.md) (doctor), [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency), [ADR-0086](0086-layered-config.md) (key catalog `confkeys.KEYS`) and ADR-0044 Decision 5 (functional rules go to OpenSpec specs)

## Context

Observations (proposal "Why", measured on develop on 2026-11-01, `beads-orch-ts27`):

- **No short, readable page describes most mechanisms.** The human guide (`docs/guide/`, 7 workflow pages) is 11.5 KB in total, about 1.5 KB per page; `docs/overview.md` is 5.5 KB. The mechanisms are described in `docs/extending.md` (210 KB, configuration and extension reference), `docs/architecture.md` (159 KB, contract level), the ADRs and `openspec/specs`. Those texts are precise, but they are neither short nor written for a reader who wants to know what a mechanism does.
- **Whole mechanisms are absent from the guide.** Mentions in `docs/overview.md` and `docs/guide/` on 2026-11-01: gate debt 0, test debt or test budget 0, flaky tests 0, admission, `cpu_target` and parallel limits 0, the follow-up step 0, ranking 2, expedite 1, release 5.
- **The feature registry covers only the opt-in features.** `hooks.FEATURES` registers 11 features: `gate-backends`, `notifications`, `gate-scope`, `candidate-ranking`, `container-engine`, `change-pipeline`, `follow-up`, `model-tiers`, `team-config`, `repo-config` and `review-requests`. Their `docs` pointers name `docs/extending.md`, `README.md` or an ADR, never a guide page. Not registered: parallel dispatch and admission, schedule profiles, gate debt, the test budget, flaky handling, expedite, integration branches, decision records, id allocation, state in Beads, `orch flow`/`orch graph`, `orch doctor`, the run journal and metrics, and others.
- **Nothing keeps the guide current.** The generated references (CLI, configuration, prompts) are checked against the code; the guide is not. A change that adds a mechanism today adds no guide text, and no check notices.

**No saving is claimed.** The change adds documentation, registry fields, a docs check and links in generated pages. It changes no step of the dispatch loop. Whether agents can later read a short page instead of the big references (`beads-orch-sk7v`) is out of scope.

Code facts this decision fits (design "Context", develop `091ad4d2`):

- `hooks.Feature` is a frozen dataclass with `name`, `since`, `keys` (1 to 8 dotted paths), `docs` and `summary` (each 1 to 200 printable characters) and the optional callables `applies`, `configured` and `check`. `register_feature` validates the fields and refuses duplicates. Built-in features are registered at import time in `candidates.py`, `notify.py`, `containers.py`, `kinds.py`, `pipeline.py` (two), `reviewreq.py`, `layers.py` (two), `gatebackends.py` and `gitops.py`.
- Not every registering module is imported by `cli`: in a fresh process importing `cli` and `doctor`, `team-config`, `repo-config` and `review-requests` are missing from `hooks.features()`.
- `doctor._config_coverage` warns once per feature that applies and is not configured, and otherwise reports `ok` with "`<n>` features set up, `<m>` not applicable". It never reports `fail`.
- `tests/unit/test_req_layered_catalog.py` requires every feature key to be a path of `confkeys.KEYS`.
- `docs/_ext/orch_reference.py` writes `docs/reference/generated/{cli,configuration,prompts}.md` at `builder-inited` from `cli.build_parser()`, the bundled templates and the bundled prompts; `tests/unit/test_docs_reference.py` checks the generators.
- `docs/index.md` has seven toctree sections, checked by `tests/unit/test_docs_site.py::test_req306_navigation` (`CAPTIONS`).
- The fake agent recognises roles by the first line of each bundled prompt; a rule line further down changes nothing for it.

This ADR takes the candidate `beads-orch-ts27`.

Goals:
- a reader finds one short page per mechanism that says what it does, when it acts, what they see and what they can decide;
- the registry is the single list of mechanisms: the guide, the doctor and the generated references read it;
- a missing page, an orphan page or an unmapped command, key or role prompt fails a unit test.

Non-goals:
- generating guide prose from code or specs; the pages are written by hand, and only their presence, size, headings and mapping are checked;
- changing what `config-coverage` warns about;
- moving text out of `docs/extending.md` or `docs/architecture.md`, or rewriting the existing workflow pages;
- feeding guide pages to agents (`beads-orch-sk7v`), a component map (`beads-orch-1lgy`) and a requirements library (`beads-orch-rd84`);
- commands, keys and prompts other open changes add (for example `agent-context`): whichever change merges later maps its additions.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/docs-guide`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/docs-guide). The ADDED requirements have the reserved ids REQ-494..REQ-498, each with class `spec` in the Requirement index of `docs/security/security-requirements.md`.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-494 | One short guide page per mechanism | mechanism-guide | ADDED |
| REQ-495 | Every built-in feature has a guide page and every page names a feature | mechanism-guide | ADDED |
| REQ-496 | Every command, key and role prompt belongs to a feature | mechanism-guide | ADDED |
| REQ-497 | Changes keep the guide current | mechanism-guide | ADDED |
| REQ-498 | The built-in mechanisms are registered as default-on features | workspace-doctor | ADDED |
| — | Features register their config coverage | workspace-doctor | MODIFIED |
| — | Doctor reports features the config does not set up | workspace-doctor | MODIFIED |
| — | The site has the agreed sections | docs-site | MODIFIED |
| — | The CLI reference is generated | docs-site | MODIFIED |
| — | The configuration reference is generated | docs-site | MODIFIED |
| — | The prompt and role reference is generated | docs-site | MODIFIED |

No risk id and no threat-model row: feature descriptors are code, not input, and the guide pages are static Markdown; the generator reads only code and bundled files (ADR-0058).

## Decision

### Decision 1: One folder, one page per mechanism, a fixed shape (REQ-494)

Pages live in `docs/guide/how/<page>.md`. Each page:

- starts with `# <Title>`, then one line ``Features: `<name>`[, `<name>` …]`` naming the registered features it describes;
- has the five second-level headings `## What it does`, `## When it acts`, `## What you see`, `## What you can decide` and `## Details`, in this order;
- is at most 4 096 bytes (about one screen);
- links its keys to `docs/reference/configuration.md` and its commands to `docs/reference/cli.md`, and under "Details" to at least one ADR or `openspec/specs/<capability>/spec.md`.

A page may describe several features (for example `change-pipeline` and `follow-up`). Every built-in feature has exactly one page.

Rejected:
- **One section per mechanism in one long page.** It grows like `docs/extending.md` and cannot be linked per feature as simply.
- **YAML front matter for the feature names.** The check would need a YAML parser (ADR-0004), and readers would not see the line.
- **No size limit.** "Short" without a number does not stay short.

### Decision 2: Default-on features in the same registry (REQ-498, workspace-doctor MODIFIED)

`Feature` gets `default_on: bool = False`. A default-on feature works without any key, so:

- its `keys` may be empty (0 to 8 paths); an opt-in feature still needs 1 to 8;
- `config-coverage` skips it entirely: no warning, no count, no call of `applies`, `configured` or `check`.

Rejected:
- **A second registry for mechanisms.** The guide, the generator and the doctor would read two lists that drift.
- **Registering default-on mechanisms with `configured` returning `True`.** The `ok` line would count them as "set up" and their `check` would run, which changes doctor output for every workspace.

### Decision 3: What belongs to a feature (workspace-doctor MODIFIED, REQ-496)

`Feature` gets three tuples, each validated by `register_feature`:

- `tunes`: 0 to 16 dotted paths in the `keys` syntax: keys that tune the feature without turning it on;
- `commands`: 0 to 8 top-level `orch` command names matching `[a-z][a-z0-9-]{0,39}`;
- `prompts`: 0 to 8 bundled prompt file names matching `[a-z0-9-]{1,40}\.md`.

A catalog key belongs to a feature when one of the feature's `keys` or `tunes` equals it, or is a prefix of it at a dot boundary (`repos.*.pipeline` covers `repos.*.pipeline.steps`). `*` matches one segment. The helper `hooks.features_of_key(path, features)` implements this once for the generator and the check.

Rejected:
- **Deriving commands from module names.** `cli.py` defines every command, so the module says nothing.
- **Putting all tuning keys into `keys`.** `keys` decide whether an opt-in feature is configured; widening them would hide doctor warnings.

### Decision 4: The `docs` pointer starts with the guide page (REQ-498)

For every built-in feature, `docs` starts with `docs/guide/how/<page>.md`; a reference may follow after a comma (`docs/guide/how/change-pipeline.md, docs/extending.md#change-pipeline-reposdbpipeline`). Doctor hints (`see <docs>`) then lead to the short page first. Plugin features keep free text.

Rejected: **a separate `guide` field.** The candidate asks for the docs pointer to name the page, and two pointers per feature invite disagreement.

### Decision 5: All built-in features without plugins (workspace-doctor MODIFIED)

`hooks.BUILTIN_FEATURE_MODULES` lists the modules that register built-in features. Each built-in call is `register_feature(Feature(...), module=__name__)`, and the registry remembers the module per feature. `hooks.builtin_features()` imports the listed modules (no plugin is loaded) and returns the features registered with one of them, in registration order. The docs generator, the check and the doctor test use it, so a module `cli` does not import is still seen.

Rejected: **importing every module of the package by walking it.** A module with import-time side effects would run in the docs build.

### Decision 6: The check and its exemptions (REQ-495, REQ-496)

A unit test over `builtin_features()` and the real `docs/guide/how/` fails when one of these does not hold, and every failure names the feature, page, command, key or prompt:

- every built-in feature's `docs` starts with an existing page of the folder, and that page's `Features:` line names it;
- every page of the folder names at least one feature, and only registered ones;
- every page has the shape of Decision 1;
- every public top-level command of `cli.build_parser()` (without `HIDDEN_COMMANDS`), every path of `confkeys.KEYS` and every bundled prompt whose first line is not empty belongs to a built-in feature or is listed in `EXEMPT` with a reason;
- every `tunes` path is in the catalog (or a prefix of a catalog path), every `commands` entry is a public command, every `prompts` entry a bundled prompt;
- an `EXEMPT` entry that does belong to a feature, or no longer exists, fails as stale; an entry without a reason fails.

The first `EXEMPT` list is small and named in the test, for example: `init` and `completion` (setup, covered by `docs/guide/getting-started.md` and the README), `spec-constitution` (agent context, covered by `docs/specs.md`), and the basic layout keys `workspace.root`, `workspace.system_repo`, `workspace.worktree_root`, `workspace.snapshot_root`, `workspace.temp_root`, `workspace.data_dir`, `host.name`, `repos.*.path` and `repos.*.base_branch`. A task may add an entry only with a reason that names the page covering it.

Rejected:
- **An exemption list without reasons, or one that is never checked for staleness.** It would become the back door the check exists to close (Risks).
- **A doctor check instead of a unit test.** The guide and the registry ship together in the package's source tree; a workspace cannot fix a missing page, so the gate of this repo is the place to fail.

### Decision 7: The generated references link to the guide (docs-site MODIFIED)

- CLI reference: under each top-level command's section, a line `Guide: [<Title>](/docs/guide/how/<page>.md)` per feature listing it; subcommand sections get none (the parent has it).
- Configuration reference: a last column "Guide" with the page links of `features_of_key(<section>.<key>)`, `-` when none.
- Prompt reference: a third column "Guide" with the page of the feature listing the prompt, `-` for input fragments and exempt prompts.

Links are site-absolute (`/docs/guide/how/…`), the form `docs/index.md` already uses, so they resolve from the included generated files.

Rejected: **relative links in the generated files.** The generated files are included from `docs/reference/*.md`, so a relative link would resolve against a different directory than the one it was written for.

### Decision 8: Pages and features (REQ-494, REQ-498)

The initial mapping. Existing features keep name, `since` and `keys`; new features are default-on, with `since` the version that ships this change. Names, pages and tuples may be adjusted by the tasks when the code shows a better fit; the check of Decision 6 decides completeness.

| Page | Features | Commands | Typical tunes |
| --- | --- | --- | --- |
| `dispatch.md` | `parallel-dispatch` (new), `schedule-profiles` (new) | `run`, `status`, `queue` | `tools.*.max_parallel`, `profiles`, `schedule` |
| `dispatch-order.md` | `expedite` (new) | `expedite`, `unexpedite` | `general.wip_limit` |
| `pauses.md` | `provider-pause` (new) | `pause`, `unpause` | – |
| `gate.md` | `acceptance-gate` (new), `gate-backends` | `gate` | `repos.*.test_command`, `repos.*.gate_setup`, `repos.*.gate_rules`, `repos.*.reuse_gate_results`, `general.gate_shell` |
| `flaky-tests.md` | `flaky-tests` (new) | – | `repos.*.gate_rerun` |
| `gate-debt.md` | `gate-debt` (new) | – | `repos.*.gate_target_s`, `repos.*.gate_target_window`, `repos.*.gate_debt_role` |
| `test-budget.md` | `test-budget` (new) | – | `repos.*.test_budget_s`, `repos.*.test_budget_e2e`, `repos.*.test_budget_e2e_group` |
| `integration-branches.md` | `integration-branches` (new), `gate-scope` | – | `repos.*.integration_branches`, `repos.*.integration_conflict_role` |
| `review.md` | `review` (new) | – | `general.max_review_rounds`, `roles.*.review_role`, `roles.*.cross_family` |
| `merge-approval.md` | `merge-approval` (new) | `approve`, `pending` | `repos.*.require_approval`, `repos.*.approval` |
| `review-requests.md` | `review-requests` | – | – |
| `questions-and-answers.md` | `questions` (new) | `ask`, `answer`, `questions` | `roles.*.escalate_to`, `roles.*.question_triage` |
| `retries.md` | `retries-and-replans` (new) | – | `general.max_attempts`, `general.timeout_s`, `general.max_replans`, `general.max_sendbacks` |
| `roles-and-tools.md` | `roles-and-tools` (new) | – | `roles.*.kind`, `roles.*.tools`, `tools.*.cmd`, `tools.*.model` |
| `model-tiers.md` | `model-tiers` | – | – |
| `notifications.md` | `notifications` | `notify` | `notify` |
| `candidates.md` | `candidate-ranking` | `candidates`, `backlog` | `candidates` |
| `change-pipeline.md` | `change-pipeline`, `follow-up` | `pipeline`, `plan` | `repos.*.openspec_validate` |
| `threat-modelling.md` | `threat-modelling` (new) | – | `general.security_review_role`, `repos.*.security_dir` |
| `decision-records.md` | `decision-records` (new) | `decisions` | `repos.*.adr_dir`, `repos.*.decisions_file` |
| `id-allocation.md` | `id-allocation` (new) | `ids` | – |
| `state-in-beads.md` | `state-in-beads` (new) | – | – |
| `flow-graph.md` | `flow-graph` (new) | `flow`, `graph` | – |
| `doctor.md` | `doctor` (new) | `doctor` | – |
| `run-journal.md` | `run-journal` (new) | `logs`, `metrics` | `general.journal` |
| `container-engine.md` | `container-engine` | – | – |
| `layered-config.md` | `team-config`, `repo-config` | `config` | `team` |
| `secrets.md` | `secrets` (new) | `secret` | `secrets.keyring_service` |
| `prompts-and-plugins.md` | `prompt-overrides` (new), `plugins` (new) | `prompts` | `workspace.prompts_dir`, `plugins` |

Role prompts go to the feature of their role: for example `ranker.md` to `candidate-ranking`, `proposer.md` and `planner.md` to `change-pipeline`, `reviewer.md` to `review`, `answerer.md` to `questions`, `merge-resolver.md` to `integration-branches`, `security-architect.md` to `threat-modelling`, `worker.md` to `roles-and-tools`.

Rejected: **one page per feature, always.** Some features are halves of one mechanism (`change-pipeline` and `follow-up`, `team-config` and `repo-config`); two pages would repeat each other.

### Decision 9: Agents keep the guide current (REQ-497)

`proposer.md` and `planner.md` each get one rule line below their first line: a change that adds or changes a user-visible mechanism adds or updates its page in `docs/guide/how/` and its feature registration (`docs`, `tunes`, `commands`, `prompts`) in the same change, and a new mechanism is a new feature. The first line of both prompts stays unchanged, so the fake agent still recognises them. This repo's `openspec/config.yaml` gets the same rule under `proposal` and `tasks`. The check of Decision 6 is the mechanical part: a new command, catalog key or role prompt without a feature fails the unit tests, so the gate catches what the prompt rule misses.

Rejected: **a reviewer rule alone.** The reviewer sees the diff after the plan, when adding a page is a new task.

## Invariants

- **No push, tag or branch move is added;** merges still go only through `merge_into`.
- **A plugin hook still never stops the loop;** no hook event is added. Plugin features register unchanged, because the new fields have defaults.
- **`config-coverage` still never reports `fail`** and warns about exactly the features it warns about today.
- **No runtime dependency** (ADR-0004): the check parses the `Features:` line and the headings with `re`, not YAML.
- **No untrusted text reaches the guide:** the pages are static, hand-written Markdown; no ticket, candidate or result text is written into them, and the generator reads only code and bundled files.

## Implementation guidance

The tasks of `openspec/changes/docs-guide/tasks.md` cut the work. No new module; the changes are in `hooks.py`, `doctor.py`, the registering modules, `docs/_ext/orch_reference.py`, two bundled prompts and the docs. The module dependency direction is unchanged: `hooks.builtin_features()` imports the registering modules lazily inside the function (they already import `hooks`), so `hooks` gains no import-time dependency.

Typed additions to `hooks.py`:

```python
@dataclass(frozen=True)
class Feature:
    name: str
    since: str
    keys: tuple[str, ...]
    docs: str
    summary: str
    applies: Callable[[Config], bool] | None = None
    configured: Callable[[Config], bool] | None = None
    check: Callable[[Config], list[str]] | None = None
    default_on: bool = False
    tunes: tuple[str, ...] = ()  # 0..16 dotted paths, keys syntax
    commands: tuple[str, ...] = ()  # 0..8, [a-z][a-z0-9-]{0,39}
    prompts: tuple[str, ...] = ()  # 0..8, [a-z0-9-]{1,40}\.md


BUILTIN_FEATURE_MODULES: tuple[str, ...]  # e.g. "beads_orch.candidates", ...


def register_feature(feature: Feature, *, module: str | None = None) -> Feature: ...
def builtin_features() -> list[Feature]: ...
def features_of_key(path: str, features: Iterable[Feature]) -> list[Feature]: ...
```

(The existing field order and callable types of `Feature` stay as they are; the four fields are appended with defaults.)

Error paths: `register_feature` raises `ValueError` naming the feature and the field for a non-bool `default_on`, more than 16 `tunes` or a malformed path, more than 8 `commands` or `prompts` or a name not matching its pattern, and for empty `keys` on a feature without `default_on` (naming `keys`). A duplicate name still raises. `builtin_features()` lets an `ImportError` of a listed module propagate: a listed module that does not import is a packaging bug the tests must see.

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR and index | this ADR; `docs/security/security-requirements.md` (REQ-494..REQ-498) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Registry fields | `hooks.Feature`, `register_feature(..., module=)`, `BUILTIN_FEATURE_MODULES`, `builtin_features()`, `features_of_key()` | 2, 3, 5 | `tests/unit/test_feature_registry.py` |
| Coverage skip | `doctor._config_coverage` skips `default_on` | 2 | `tests/unit/test_doctor_config_coverage.py` |
| Default-on registrations and guide pointers | the modules that implement each mechanism of Decision 8; existing registrations get guide `docs`, `tunes`, `commands`, `prompts` | 4, 8 | `tests/unit/test_req498_*.py` |
| Guide pages and check | `docs/guide/how/*.md`; the check with synthetic pages and over the real tree | 1, 6, 8 | `tests/unit/test_mechanism_guide.py` |
| Generated references | `docs/_ext/orch_reference.py`: `cli_markdown`, `config_markdown`, `prompts_markdown` | 7 | `tests/unit/test_docs_reference.py` |
| Navigation | `docs/index.md`: section "How orch works" after "Workflows" | 1 | `tests/unit/test_docs_site.py` (`CAPTIONS`) |
| Prompt rule | `src/beads_orch/prompts/proposer.md`, `planner.md`; `openspec/config.yaml` | 9 | `tests/unit/test_proposer_prompt.py`, `tests/unit/test_prompts.py`; `tests/e2e/test_pipeline_propose.py` unchanged |
| Docs | `docs/extending.md` (the new feature fields for plugins), `docs/architecture.md` (the guide check next to the reference checks), an `added` fragment | all | `tests/unit/test_docs_site.py` |

No integration or e2e test is added: no process, git or loop behaviour changes. No ticket of this change is `security-sensitive` by the repo rule (no subprocess, git operation, agent-output parsing, gate or plugin-loading change); the registry validation is an input check on code, not on agent output.

## Consequences

- **New:** the `Feature` fields `default_on`, `tunes`, `commands` and `prompts`; the keyword `module` of `register_feature`; `hooks.BUILTIN_FEATURE_MODULES`, `hooks.builtin_features()` and `hooks.features_of_key()`; about 24 default-on features; the folder `docs/guide/how/` and the navigation section "How orch works"; guide links in the generated CLI, configuration and prompt references. No new `orch.toml` key, CLI command, state field, journal field, hook event, Beads label, result-file field, prompt placeholder or dependency.
- **Not BREAKING.** The new fields have defaults, so plugin features register as before. The `docs` pointer is free text and only shown in doctor hints. Doctor output is unchanged except that hints of built-in features name the guide page first.
- **Migration:** none. No `orch.toml`, state or result-file change. The site gains a section; old links stay valid.
- **Risks and trade-offs.**
  - **Pages go stale in content while passing the check.** The check sees presence, shape and mapping, not truth. Mitigation: the prompt rule of Decision 9, links to the authoritative ADR and spec under "Details", and the 4 KB limit, which keeps a page cheap to reread.
  - **Parallel changes collide on the check.** A change that adds a command, catalog key or role prompt (for example `agent-context`) fails REQ-496 once this change is on develop. That is intended: its tasks then map the addition to a feature, or give an exemption with a reason. Whichever of the two changes merges second carries that work.
  - **The exemption list grows into a back door.** Each entry needs a reason naming the covering page, and stale entries fail (Decision 6).
  - **`builtin_features()` imports more modules in the docs build.** The modules are already part of the package and imported by `orch run`; none has side effects beyond registration.
  - **No saving is claimed.** The change costs a docs folder of about 30 short pages and one unit test; it changes no step of the dispatch loop.
