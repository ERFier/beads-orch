# Design

## Context

Code facts this design fits (develop at 091ad4d2):
- `hooks.Feature` is a frozen dataclass with `name`, `since`, `keys` (1 to 8 dotted paths), `docs` and `summary` (each 1 to 200 printable characters) and the optional callables `applies`, `configured` and `check`. `register_feature` validates the fields and refuses duplicates. Built-in features are registered at import time in `candidates.py`, `notify.py`, `containers.py`, `kinds.py`, `pipeline.py` (two), `reviewreq.py`, `layers.py` (two), `gatebackends.py` and `gitops.py`.
- Not every registering module is imported by `cli`: in a fresh process importing `cli` and `doctor`, `team-config`, `repo-config` and `review-requests` are missing from `hooks.features()`.
- `doctor._config_coverage` warns once per feature that applies and is not configured and otherwise reports `ok` with "`<n>` features set up, `<m>` not applicable". It never reports `fail`.
- `tests/unit/test_req_layered_catalog.py` requires every feature key to be a path of the configuration catalog `confkeys.KEYS`.
- `docs/_ext/orch_reference.py` writes `docs/reference/generated/{cli,configuration,prompts}.md` at `builder-inited` from `cli.build_parser()`, the bundled templates and the bundled prompts. `tests/unit/test_docs_reference.py` checks the generators. `docs/reference/*.md` include the generated files.
- `docs/index.md` has seven toctree sections, checked by `tests/unit/test_docs_site.py::test_req306_navigation` (`CAPTIONS`). The same file checks local links of the site pages.
- Public top-level commands today: `answer`, `approve`, `ask`, `backlog`, `candidates`, `completion`, `config`, `decisions`, `doctor`, `expedite`, `flow`, `gate`, `graph`, `ids`, `init`, `logs`, `metrics`, `notify`, `pause`, `pending`, `pipeline`, `plan`, `prompts`, `questions`, `queue`, `run`, `secret`, `spec-constitution`, `status`, `unexpedite`, `unpause`.
- The fake agent recognises roles by the first line of each bundled prompt. A rule line further down changes nothing for it.

Security contracts touched: none. Feature descriptors are code, not input. Guide pages are static Markdown and the generator reads only code and bundled files (ADR-0058).

## Goals / Non-Goals

Goals:
- A reader finds one short page per mechanism that says what it does, when it acts, what they see and what they can decide.
- The registry is the single list of mechanisms: the guide, the doctor and the generated references read it.
- A missing page, an orphan page or an unmapped command, key or role prompt fails a unit test.

Non-goals:
- Generating guide prose from code or specs. The pages are written by hand; only their presence, size, headings and mapping are checked.
- Changing what `config-coverage` warns about.
- Moving text out of `docs/extending.md` or `docs/architecture.md`.

## Decisions

### Decision 1: One folder, one page per mechanism, a fixed shape

Pages live in `docs/guide/how/<page>.md`. Each page:
- starts with `# <Title>`, then one line `Features: \`<name>\`[, \`<name>\` …]` naming the registered features it describes;
- has the five second-level headings `## What it does`, `## When it acts`, `## What you see`, `## What you can decide` and `## Details`, in this order;
- is at most 4 096 bytes (about one screen);
- links its keys to `docs/reference/configuration.md` and its commands to `docs/reference/cli.md`, and under "Details" to at least one ADR or `openspec/specs/<capability>/spec.md`.

A page may describe several features (for example `change-pipeline` and `follow-up`). Every built-in feature has exactly one page.

Rejected:
- One section per mechanism in one long page. It grows like `docs/extending.md` and cannot be linked per feature as simply.
- YAML front matter for the feature names. The check would need a YAML parser (ADR-0004) and readers would not see the line.
- No size limit. "Short" without a number does not stay short.

### Decision 2: Default-on features in the same registry

`Feature` gets `default_on: bool = False`. A default-on feature works without any key, so:
- its `keys` may be empty (0 to 8 paths); an opt-in feature still needs 1 to 8;
- `config-coverage` skips it entirely: no warning, no count, no `check` call.

Rejected:
- A second registry for mechanisms. The guide, the generator and the doctor would read two lists that drift.
- Registering default-on mechanisms with `configured` returning `True`. The `ok` line would count them as "set up" and their `check` would run, which changes doctor output for every workspace.

### Decision 3: What belongs to a feature

`Feature` gets three tuples, each validated by `register_feature`:
- `tunes`: 0 to 16 dotted paths in the `keys` syntax, keys that tune the feature without turning it on;
- `commands`: 0 to 8 top-level `orch` command names matching `[a-z][a-z0-9-]{0,39}`;
- `prompts`: 0 to 8 bundled prompt file names matching `[a-z0-9-]{1,40}\.md`.

A catalog key belongs to a feature when one of the feature's `keys` or `tunes` equals it, or is a prefix of it at a dot boundary (`repos.*.pipeline` covers `repos.*.pipeline.steps`). `*` matches one segment. The helper `hooks.features_of_key(path, features)` implements this once for the generator and the check.

Rejected:
- Deriving commands from module names. `cli.py` defines every command, so the module says nothing.
- Putting all tuning keys into `keys`. `keys` decide whether an opt-in feature is configured; widening them would hide doctor warnings.

### Decision 4: The `docs` pointer starts with the guide page

For every built-in feature, `docs` starts with `docs/guide/how/<page>.md`; a reference may follow after a comma (`docs/guide/how/change-pipeline.md, docs/extending.md#change-pipeline-reposdbpipeline`). Doctor hints (`see <docs>`) then lead to the short page first. Plugin features keep free text.

Rejected: a separate `guide` field. The ticket asks for the docs pointer to name the page, and two pointers per feature invite disagreement.

### Decision 5: All built-in features without plugins

`hooks.BUILTIN_FEATURE_MODULES` lists the modules that register built-in features. Each built-in call is `register_feature(Feature(...), module=__name__)`, and the registry remembers the module per feature. `hooks.builtin_features()` imports the listed modules (no plugin is loaded) and returns the features registered with one of them, in registration order. The docs generator, the check and the doctor test use it, so a module `cli` does not import is still seen.

Rejected: importing every module of the package by walking it. A module with import-time side effects would run in the docs build.

### Decision 6: The check and its exemptions

A unit test (REQ-495, REQ-496) over `builtin_features()` and the real `docs/guide/how/`:
- every built-in feature's `docs` starts with an existing page of the folder, and that page's `Features:` line names it;
- every page of the folder names at least one feature, and only registered ones;
- every page has the shape of Decision 1;
- every public top-level command of `cli.build_parser()`, every path of `confkeys.KEYS` and every bundled prompt whose first line is not empty belongs to a built-in feature or is listed in `EXEMPT` with a reason;
- every `tunes` path is in the catalog (or a prefix of a catalog path), every `commands` entry is a public command, every `prompts` entry a bundled prompt;
- an `EXEMPT` entry that does belong to a feature, or no longer exists, fails as stale.

The first `EXEMPT` list is small and named in the test, for example: `init` and `completion` (setup, covered by `docs/guide/getting-started.md` and the README), `spec-constitution` (agent context, covered by `docs/specs.md`), and the basic layout keys `workspace.root`, `workspace.system_repo`, `workspace.worktree_root`, `workspace.snapshot_root`, `workspace.temp_root`, `workspace.data_dir`, `host.name`, `repos.*.path` and `repos.*.base_branch`. Tasks may add an entry only with a reason that names the page covering it.

### Decision 7: The generated references link to the guide

- CLI reference: under each top-level command's section, a line `Guide: [<Title>](/docs/guide/how/<page>.md)` per feature listing it; subcommand sections get none (the parent has it).
- Configuration reference: a last column "Guide" with the page links of `features_of_key(<section>.<key>)`, `-` when none.
- Prompt reference: a third column "Guide" with the page of the feature listing the prompt, `-` for input fragments and exempt prompts.

Links are site-absolute (`/docs/guide/how/…`), the form `docs/index.md` already uses, so they resolve from the included generated files.

### Decision 8: Pages and features

The initial mapping. Existing features keep name, `since` and `keys`; new features are default-on with `since` the version that ships this change. Names, pages and tuples may be adjusted by the tasks when the code shows a better fit; the check of Decision 6 decides completeness.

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

Role prompts go to the feature of their role (for example `ranker.md` to `candidate-ranking`, `proposer.md` and `planner.md` to `change-pipeline`, `reviewer.md` to `review`, `answerer.md` to `questions`, `merge-resolver.md` to `integration-branches`, `security-architect.md` to `threat-modelling`, `worker.md` to `roles-and-tools`).

### Decision 9: Agents keep the guide current

`proposer.md` and `planner.md` each get one rule line: a change that adds or changes a user-visible mechanism adds or updates its page in `docs/guide/how/` and its feature registration (`docs`, `tunes`, `commands`, `prompts`) in the same change, and a new mechanism is a new feature. This repo's `openspec/config.yaml` gets the same rule under `proposal` and `tasks`. The check of Decision 6 is the mechanical part: a new command, catalog key or role prompt without a feature fails the unit tests, so the gate catches what the prompt rule misses.

Rejected: a reviewer rule alone. The reviewer sees the diff after the plan, when adding a page is a new task.

## Risks / Trade-offs

- **Pages go stale in content while passing the check.** The check sees presence, shape and mapping, not truth. Mitigation: the prompt rule of Decision 9, links to the authoritative ADR and spec under "Details", and the 4 KB limit, which keeps a page cheap to reread.
- **Parallel changes collide on the check.** A change that adds a command (for example `agent-context`) fails REQ-496 once this change is on develop. That is intended; its tasks then map the command. The design names this in ADR-0095.
- **The exemption list grows into a back door.** Each entry needs a reason naming the covering page, and stale entries fail.
- **`builtin_features()` imports more modules in the docs build.** The modules are already part of the package and imported by `orch run`; none has side effects beyond registration.

## Migration

No `orch.toml`, state or result-file change. Plugin features register unchanged. Doctor output is unchanged except that hints of built-in features name the guide page first. The site gains a section; old links stay valid.
