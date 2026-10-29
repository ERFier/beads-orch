# Design

## Context

The decisions rely on these code facts (`src/beads_orch/doctor.py`, `hooks.py`, `config.py`, `cli.py`, `candidates.py`, `pipeline.py`, `gitops.py`, `notify.py`; ADR-0023, ADR-0025, ADR-0026):

- **The doctor registry.** `doctor.register(Check)` checks the name against `NAME_RE` (`^[a-z][a-z0-9-]{0,39}$`), the scope and the flag. It raises `ValueError` for a duplicate name and appends in order. `doctor._call` turns a raising check into one `fail` line. `_line` replaces non-printable characters and cuts the message to 300 and the hint to 200 characters.
- **Plugins in `orch doctor`.** `cli._load_for_doctor` loads the config, then `hooks.load_plugins()`, then the strategies. If any of them fails, the context has no config, and checks with `needs_config` are skipped.
- **`hooks.py`** holds the other registries (`KINDS`, `STRATEGIES`, `HOOKS`, `STEP_KINDS`). It imports only `config` and `util`, so every module can import it without a cycle.
- **The import graph.** `doctor` imports `gitops` (which imports `notify`) and `strategies`. `pipeline` imports `candidates`, `gitops` and `notify`. None of them imports `doctor`. `cli` already imports `pipeline`, so importing it from `doctor` loads nothing new for `orch` or `orch-agent`.
- **Defaults that hide a missing setting.**
  - `CANDIDATES_DEFAULTS["role"]` is `"rank"`. Without `[candidates]`, `Config.load` checks no rank role, and `orch candidates rank` fails later.
  - `_check_pipeline_table` checks `propose_role` but not the rank role that `next_batch` needs. A pipeline with `propose` and no ranking waits with `no candidate ranking yet`.
  - `integration_test_command` is read only for the gate scope `integration` (`gitops`, gate scopes of ADR-0028). Without it, the integration merge runs the full `test_command`.
  - `follow-up` (ADR-0062) runs only when listed after `release`.
  - `notify.notify` sends nothing without `[notify] ntfy_url` and without a `notify` hook.

Goals:
- `orch doctor` tells the operator which features of the installed orch are not set up, and how to set them up.
- The list stays in step with the code: each feature is declared where it is implemented.
- Plugins declare their features the same way.

Non-goals:
- Making any feature mandatory, or failing the doctor for a missing one.
- Editing `orch.toml`.
- Repeating checks that `Config.load` or an existing doctor check already makes (`role-catalog`).

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-338..REQ-341 (reserved with `orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The ADR number ADR-0065 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-338 | Features register their config coverage | workspace-doctor |
| REQ-339 | Doctor reports features the config does not set up | workspace-doctor |
| REQ-340 | Doctor reports inconsistent feature settings and contains feature errors | workspace-doctor |
| REQ-341 | The built-in opt-in features are registered | workspace-doctor |

## Decisions

### Decision 1: A feature registry in `hooks.py`, filled by the implementing modules

`hooks.py` gets:

```python
@dataclass(frozen=True)
class Feature:
    name: str                       # FEATURE_NAME_RE, the pattern of doctor.NAME_RE
    since: str                      # the version that added it, FEATURE_SINCE_RE
    keys: tuple[str, ...]           # 1..8 orch.toml paths that turn it on, FEATURE_KEY_RE
    docs: str                       # 1..200 printable characters: where it is documented
    summary: str                    # 1..200 printable characters: what it does
    applies: Callable[[Config], bool] | None = None     # None: always
    configured: Callable[[Config], bool] | None = None  # None: has_key(cfg.raw, k) for a k in keys
    check: Callable[[Config], list[str]] | None = None  # consistency problems
```

- `FEATURE_SINCE_RE = ^\d{1,4}\.\d{1,4}(\.\d{1,6})?$`.
- `FEATURE_KEY_RE = ^(?:[A-Za-z0-9_-]+|\*)(?:\.(?:[A-Za-z0-9_-]+|\*)){0,5}$`: a dotted path of up to six parts, where a part is a key or `*`.
- `register_feature(feature) -> Feature` raises `ValueError` naming the feature for:
  - a malformed field, or a function field that is neither `None` nor callable;
  - a duplicate name.
  It appends in order and returns the feature, like `doctor.register`.
- `features() -> list[Feature]` returns a copy.
- `has_key(raw, path)` is a pure function. It walks the parsed TOML: a key part takes that key of a table, and `*` takes every value of a table. The path is present when at least one walk reaches a value, of any value.

Each built-in feature is registered at import of the module that implements it (Decision 5). `doctor.py` imports `pipeline` (`# noqa: F401 (registers features)`), which imports `candidates`, `gitops` and `notify`. The registry is therefore full whenever the doctor runs, as `strategies` is today. A plugin calls `hooks.register_feature` at import; `cli._load_for_doctor` loads plugins before the checks run.

*Rejected:*
- **The registry in `doctor.py`.** `candidates`, `pipeline`, `gitops` and `notify` would import `doctor`, which imports most of the package, a cycle (`doctor` → `gitops` → `doctor`). `hooks.py` is the module for extension points and imports only `config` and `util`.
- **One central list of features in one file** (the candidate's first idea). The user rejected it (notes of `beads-orch-pgi3`): a list away from the code goes out of step with it.
- **An abstract base class that each feature implements.** A frozen dataclass with optional functions covers the same cases, matches `doctor.Check`, and plugins already know that style.
- **Only functions, no declared `keys`.** The hint and the docs need the keys as text. A default `configured` from the keys keeps most features to one declaration.

### Decision 2: A host doctor check `config-coverage` that only warns

`doctor.py` registers `Check("config-coverage", "host", _config_coverage, doc="Opt-in features of this orch are set up in orch.toml.")` after `role-catalog`. It needs the config. For each feature in registration order:

1. If `applies` is set and returns `False`, the feature counts as not applicable, with no line.
2. If `configured` is `False`: one `warn` line.
   - Message: `<name> (since <since>) is not set up: <summary>`.
   - Hint: `add <k1> or <k2> …; see <docs>`, with each key as written in `keys`.
3. Otherwise, each string `check` returns gives one `warn` line `<name>: <problem>` with the hint `see <docs>`.

Without any `warn` line the check returns one `ok` line: `<c> features set up, <n> not applicable`.

The check never returns `fail`, so `orch doctor` keeps its exit code. `_line` cleans and cuts every message as for any check.

*Rejected:*
- **`fail` for a missing feature.** Features are opt-in. A `fail` would make `orch doctor` exit 1 on every workspace that does not want, say, notifications.
- **One check per feature.** It would fill `--list` with one line per feature. Plugin features would also have to pick check names that do not clash with doctor checks.
- **An `ok` line per configured feature.** It makes the output longer without telling the operator anything to do.
- **A per-workspace list of features to ignore.** That would be a new `orch.toml` key. It can come later if the warnings prove noisy.

### Decision 3: A feature's errors stay inside its own line

`_config_coverage` calls `applies`, `configured` and `check` of one feature inside one `try`. Each of these cases gives one `warn` line for that feature, and the next feature still runs:

- An exception: `<name>: feature check raised <Type>: <message>`.
- A result of the wrong type: `<name>: feature check returned an invalid result`. `applies` and `configured` must return a `bool`. `check` must return a list of `str`.

*Rejected:*
- **Letting the exception reach `doctor._call`.** One broken plugin feature would hide every other feature's line behind a single `fail`.
- **`fail` for a broken feature.** It would let a plugin bug turn the doctor's exit code to 1 through a check that is meant only to advise.

### Decision 4: `since` and `docs` are text for the operator, not a version gate

`since` is shown in the message so the operator sees which release brought the feature. The check does not compare it with `__version__`: every registered feature belongs to the code that is running. `docs` is a short pointer such as `docs/extending.md, "Candidate ranking"`, not a URL that orch opens.

*Rejected:*
- **Hiding features newer than the config's "last seen" version.** That would need a new state or `orch.toml` field, for no gain: the code that registers a feature is the installed one.

### Decision 5: The built-in features

| name | module | since | keys | applies | configured | check |
|---|---|---|---|---|---|---|
| `candidate-ranking` | `candidates.py` | 0.16.0 | `roles.rank`, `candidates.role` | always | the role named by `cfg.candidates["role"]` exists | that role's kind is not `rank` (possible only without `[candidates]`, which `Config.load` checks): `role rank has kind <k>; orch candidates needs kind "rank"` |
| `change-pipeline` | `pipeline.py` | 0.17.0 | `repos.*.pipeline` | always | default (the key) | per repo with a `propose` step when the role named by `cfg.candidates["role"]` is missing or not of kind `rank`: `[repos.<db>.pipeline] has a propose step, but no rank role ranks the candidates it proposes from` |
| `follow-up` | `pipeline.py` | 0.39.0 | `repos.*.pipeline.steps` | some pipeline lists `release` | every pipeline that lists `release` also lists `follow-up` | none |
| `gate-scope` | `gitops.py` | 0.19.0 | `repos.*.integration_test_command` | some repo has `integration_branches = true` | every such repo sets `integration_test_command` | none |
| `notifications` | `notify.py` | 0.1.0 | `notify.ntfy_url` | always | default (the key), or a `notify` hook is registered in `hooks.HOOKS` | none |

The `since` values come from `CHANGELOG.md`: the release in which the feature's first entry appears. `notifications` came with the first import (commit `b577a9c`, tag `v0.1.0`), so it gets 0.1.0. A unit test checks that each built-in `since` is a release heading of `CHANGELOG.md`.

Each feature function reads only the `Config` it gets (`cfg.raw`, `cfg.roles`, `cfg.repos`, `cfg.pipelines`, `cfg.candidates`) and `hooks.HOOKS`. It runs no command and opens no file. A repo name in a message comes from `orch.toml` and goes through `_line`'s cleaning.

*Rejected:*
- **A `role-descriptions` feature.** The `role-catalog` check already warns about plannable roles without a description. A second warning about the same thing would be noise.
- **Checking that `propose_role` uses the prompt `proposer.md`.** A workspace may give the role its own prompt file, and the warning could not be silenced.
- **Features for every optional key** (`gate_rules`, `test_budget_s`, `machine.toml`, …). They tune a working setup. They do not turn on a function that stays off without them. Later changes add features where that is the case (Decision 6).

### Decision 6: Later changes keep the registry in step

`openspec/config.yaml` gets a `design` rule: a change that adds an opt-in `orch.toml` setting, without which a function of orch stays off, registers a `Feature` for it in the module that implements it. `docs/extending.md` says the same for plugins. There is no automatic guard, because whether a key turns on a function cannot be told from the code.

*Rejected:*
- **A test that every `orch.toml` key is named by some feature.** Most keys are tuning keys with working defaults (Decision 5). Such a test would need an exception list as long as the key list.

## Invariants

- **No push, merge, branch move or tag.** The check reads the loaded config and in-process registries only. It writes nothing to Beads, git or orch's state.
- **Hooks never stop the loop.** Features run only inside `orch doctor`, never in `orch run` or its preflight. A raising feature is contained (Decision 3).
- **Untrusted data.** No agent output, ticket text or candidate text reaches the check. Feature descriptors come from orch's code or from operator-installed plugins (operator zone, like plugin checks of ADR-0023). Config values in messages are cleaned by `_line`.
- **No runtime dependency.** Standard library only.

## Consequences and risks

- Workspaces that do not use a feature see a `warn` line for it on every `orch doctor`. The exit code stays 0. A way to silence a warning can follow if this proves noisy (a new key, so a new ADR).
- A plugin that registers a feature with the name of a built-in feature fails at import with `ValueError`. `orch doctor` then reports the config as not loaded (`plugin loading failed: ValueError: …`), and `orch run` stops at plugin loading as for any broken plugin.
- The built-in list covers the features named in the candidate. A feature added by a later change without its registration goes unreported until someone adds it (Decision 6).
