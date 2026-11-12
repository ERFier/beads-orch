# ADR-0022: Run journal, usage capture, gate lines, `orch logs` and `orch metrics`

Status: Accepted · Date: 2026-10-17 · Builds on ADR-0004 (stdlib-only runtime package), ADR-0006 (state lock in `save_state`), ADR-0013 (gate stages, reuse and rerun), ADR-0015 (strategies and failure classes), ADR-0016 (Codex)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0026](0026-change-pipeline.md) (D1, D2): new journal line type pipeline; stage release on gate lines; [ADR-0028](0028-gate-scope-and-test-debt.md) (D2, D6): gate lines gain scope and tests; orch metrics gains scope table and --tests; [ADR-0049](0049-gate-profile-journal.md) (D2): gate lines gain profile and resource fields (peak_rss_mb, cpu_s); [ADR-0064](0064-host-in-journal.md) (D2): journal fields host and effective workers; [ADR-0079](0079-gate-backends.md) (D2): gate lines gain backend, steps, fallback_of; [ADR-0113](0113-flaky-debt.md) (D1): journal accepts a debt line type beside agent/gate.

## Context

orch keeps no structured record of what it ran (`openspec/changes/run-journal/proposal.md`, "Why"). Every question about time, cost or progress is answered by reconstructing it from file names, file times and agent transcripts.

- **Agent runs are hard to find.** `.orchestra/logs/<db>__<tid>__<tool>__<epoch>[__rerun].log` holds only the final stdout/stderr, written when the run ends. The transcript lives in the tool's own store (Claude Code: `~/.claude/projects/<cwd slug>/<session>.jsonl`), and nothing links it to the ticket. On 2026-10-16 the 08l.28 agent's reasoning had to be found by guessing the worktree slug.
- **Gate time is invisible.** orch logs no line when a gate starts and no duration when it ends. Today `run_gate` logs nothing at all for a gate it runs; only the reuse line (`<tid>: gate skipped, passed on <commit> with the same tree and command`) and the callers' failure handling appear. On 2026-10-17 the merge time of the parallel suite could only be estimated, and during a merge gate the console's last line named an agent that had already finished.
- **Cost is invisible to orch.** Tokens and cost per run exist only in the developer script `scripts/orch_stats.py`, which matches transcripts to runs by start time. A workspace that does not develop orch has no cost view.
- **Later work needs the data:** ETA estimates (`beads-orch-esx`), the UI (`beads-orch-izs`) and the change pipeline (`beads-orch-m62`).

Code facts this ADR fits (develop at c18e684):

- `agents.run_agent` (agents.py:403) creates `session = str(uuid.uuid4())`, calls `_run_once` once and, for a `protocol`/`unfinished` first run, a second time with the suffix `"__rerun"`. A strategy failure before the launch returns early with class `tool`. `_run_once` names the log `C.logs / f"{db}__{tid}__{tool}__{int(time.time())}{suffix}.log"`. `meta` carries `kind`, `tool`, `provider` and `session` (`None` unless `strategy.sessions`). `run_agent` does not know the role or the attempt number.
- `classify_agent` returns `"agent"` for a readable result (success included) and `"agent"` or `"unfinished"` for a timeout; there is no class `timeout`.
- `strategies.Strategy` has `name`, `default_provider`, `default_family`, `sessions`, `env()`, `command()`, `classify()`. Plugin strategies register through `hooks.STRATEGIES`. Codex has `sessions = False`, so there is no session id to find its transcript by.
- `gitops.run_gate(db, i, path, merge=False, st=None)` decides reuse and calls `_execute_gate(db, cmd, path) -> (ok, why, gate_kind, flaky)`, which runs the `gate_rerun` itself. Callers: `kinds.process_work` (attempt), `gitops.do_merge` (merge) and `gitops._merge_change` (merge gate of an epic's change).
- A merge gate that passed but is discarded because its target moved appends a `gate_discarded` line (`ticket`, `repo`, `target`, `commit`, `reason`, `at`). Metrics consumers can count these records; `orch metrics` does not include a separate count.
- `state.save_state` takes `C.data / "state.lock"` with `_acquire_lock` (O_CREAT|O_EXCL, retry ≤ 10 s, steal after 30 s) and `_release_lock`.

This ADR records Decisions 1–6 of `openspec/changes/run-journal/design.md` (delta specs `run-journal` and `run-metrics`, both new capabilities) and settles what the design leaves open: the module, the line schema, the strategy method signatures (the design's `transcript(session, cwd)` gains the run window for Codex), the gate callback, the class field, the config key and the exact command output.

**Contract changes:** one new optional configuration key (`[general] journal`), one new data file (`<data_dir>/runs.jsonl`, schema v1 below), two optional strategy methods for plugin strategies (`transcript`, `usage`), two new commands (`orch logs`, `orch metrics`) and new console lines for gates. No new result-file field, event, kind or prompt placeholder; no new fake-agent marker; no change to the bundled prompts.

## Decision

### 1. JSON Lines in the data directory, one module

- **File:** `C.data / "runs.jsonl"`. One JSON object per line, each with `"v": 1` and `"type": "agent" | "gate"`.
- **What it holds:** metadata only: ids, names from `orch.toml`, times, exit codes, classes, outcomes, the gate command, file paths and token counts. **The journal holds no prompt text, no agent output (stdout, stderr, result-file content other than a checked `status` word) and no environment values.** Transcripts are recorded by path only; orch never copies them and never opens them for writing.
- **Module:** `src/beads_orch/journal.py` (new). It imports the standard library, `config` (`C`), `util` (`log`) and `state` (`state_lock` only). It must not import `beads`, `gitops`, `agents`, `kinds`, `loop`, `strategies` or `cli`. `gitops`, `agents` and `cli` import it. Dependency order: `config`/`util` ← `beads` ← `state` ← `journal` ← `gitops` ← `agents` ← `kinds` ← `loop` ← `cli`.
- **The lock:** `state.py` gains a public context manager `state_lock()` that wraps the existing `_acquire_lock(C.data / "state.lock")` / `_release_lock`. `save_state` keeps its code; the journal uses `state_lock()`. The lock helpers do not move.
- **Writing:** `append` serializes with `json.dumps(obj, ensure_ascii=True, separators=(",", ":"), allow_nan=False) + "\n"` (ASCII only, so no raw control or line-separator characters reach the file), creates `C.data` if needed, takes `state_lock()`, opens with `os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)` and writes the line with one `os.write`, repeating only for a short write. A journal write never stops the loop: `OSError`, `TimeoutError` (lock not acquired in 10 s) and `ValueError` (not serializable) are caught, logged as `journal: write failed: <exception type name>`, and the line is lost.
- **Reading:** readers open with `encoding="utf-8", errors="replace"`, skip a line longer than 1 MiB, a line that does not parse, a value that is not a dict, `v != 1` (or not an int), or a `type` other than `agent`/`gate`. Field types are checked again where a field is used (a non-string where a string is expected counts as missing).
- **Switch:** `[general] journal = false` turns writing off (Decision 7). Console lines stay.

### 2. Line schema v1

**Agent line** (one per actual agent run, see Decision 4):

| Field | Type | Value |
|---|---|---|
| `v` | int | `1` |
| `type` | str | `"agent"` |
| `ticket` | str | ticket id the run was for (`tid`) |
| `repo` | str | database name (`db`) |
| `role` | str \| null | role name; null when the caller passes none |
| `kind` | str \| null | `C.roles[role].get("kind")` |
| `tool` | str | tool name from `orch.toml` |
| `provider` | str | `strategies.provider_of(tool)` |
| `model` | str \| null | `config.tool_model(tool)` (the configured model, not the one the tool reports) |
| `attempt` | int \| null | attempt number given by the caller (failed attempts so far + 1) |
| `rerun` | bool | true for the continuation/repair run (log suffix `__rerun`) |
| `session` | str \| null | the session id when `strategy.sessions`, else null |
| `start`, `end` | str | wall-clock times, `datetime.now(UTC).isoformat(timespec="seconds")`, e.g. `2026-10-17T10:02:11+00:00`; for display and windows only |
| `duration_s` | float | `time.monotonic()` difference, rounded to 0.1 s |
| `exit` | int \| null | the process's return code; null for a timeout, an `OSError` launch or a strategy failure before the launch |
| `class` | str \| null | `"timeout"` when the run was killed by the timeout; otherwise null when the result file was readable and `classify_agent` returned `"agent"`; otherwise the `classify_agent` class (`protocol`, `quota`, `network`, `tool`, `unfinished`, `agent`) |
| `status` | str \| null | the result file's `status` when it is a string matching `^[a-z_]{1,32}$`; `"other"` for any other string; null without a readable result |
| `log` | str \| null | absolute path of the run's log file; null when no process ran |
| `transcript` | str \| null | absolute path from `strategy.transcript(...)`, else null |
| `usage` | object | only present when the strategy's reader returned usage (Decision 3); absent otherwise, never null |

`usage` object:

| Field | Type | Value |
|---|---|---|
| `input` | int ≥ 0 | input tokens not read from the cache |
| `cached_input` | int ≥ 0 | input tokens read from the cache |
| `cache_write` | int ≥ 0 | tokens written to the cache |
| `output` | int ≥ 0 | output tokens |
| `models` | list[str] | model names the tool reports, sorted, unique, each ≤ 100 characters, at most 10 |
| `cost_usd` | float ≥ 0 \| null | cost the tool reports; null when it reports none |

**Gate line** (one per gate execution, its rerun, and a reused gate):

| Field | Type | Value |
|---|---|---|
| `v`, `type` | | `1`, `"gate"` |
| `ticket`, `repo` | str | `i["id"]` and `db` of the `run_gate` call (the epic for the merge gate of a change) |
| `stage` | str | `"attempt"`, `"merge"` or `"rerun"` |
| `rerun_of` | str \| null | `"attempt"` or `"merge"` on a `rerun` line, else null |
| `command` | str | the command that ran (the gate command, or `gate_rerun` on a `rerun` line), at most 2000 characters |
| `start`, `end` | str | as for agent lines; equal for a reused gate |
| `duration_s` | float \| null | monotonic duration rounded to 0.1 s; null for `reused` |
| `outcome` | str | `"passed"`, `"failed"`, `"timeout"`, `"env"` or `"reused"` |
| `flaky` | bool | true only on a `rerun` line that passed after the first run failed |

String fields that come from orch's own ids and `orch.toml` names are cut to 200 characters, paths to 4096.

Examples (one line each in the file, wrapped here):

```json
{"v":1,"type":"agent","ticket":"beads-orch-6in.3","repo":"beads-orch","role":"impl-simple","kind":"work","tool":"claude-sonnet","provider":"anthropic","model":"sonnet","attempt":1,"rerun":false,"session":"0b7c2f0e-6a43-4c55-9d1e-3f1f5d2b7a10","start":"2026-10-17T10:02:11+00:00","end":"2026-10-17T10:14:15+00:00","duration_s":724.3,"exit":0,"class":null,"status":"done","log":"/ws/.orchestra/logs/beads-orch__beads-orch-6in.3__claude-sonnet__1792231331.log","transcript":"/home/u/.claude/projects/-ws--orch-worktrees-beads-orch-beads-orch-6in-3/0b7c2f0e-6a43-4c55-9d1e-3f1f5d2b7a10.jsonl","usage":{"input":1520,"cached_input":2210400,"cache_write":88120,"output":30544,"models":["claude-sonnet-5-5"],"cost_usd":1.87}}
```

```json
{"v":1,"type":"gate","ticket":"beads-orch-6in.3","repo":"beads-orch","stage":"merge","rerun_of":null,"command":"ruff check . && ruff format --check . && python -m pytest -q -n auto -m \"not serial\" && python -m pytest -q -m serial","start":"2026-10-17T10:31:02+00:00","end":"2026-10-17T10:36:14+00:00","duration_s":312.0,"outcome":"passed","flaky":false}
```

### 3. Transcript path and usage as strategy methods

`strategies.Strategy` gains two optional methods with defaults that return `None`, so `generic` and existing plugin strategies record nothing:

```python
def transcript(self, session: str | None, cwd: Path, start: datetime, end: datetime) -> Path | None:
    """The tool's own record of this run, if it can be named; never created or written."""
    return None


def usage(self, transcript: Path, start: datetime, end: datetime) -> dict | None:
    """Usage of this run read from `transcript` as untrusted data, or None."""
    return None
```

`session` is the session id when `self.sessions`, else `None`. `cwd` is the run's working directory; `start`/`end` are aware UTC datetimes of the run (the window). This extends the design's `transcript(session, cwd)` by the window, because Codex has no session id.

- **Claude Code `transcript`:** `base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"`, `slug = re.sub(r"[^A-Za-z0-9]", "-", str(Path(cwd).resolve()))`, path `base / slug / f"{session}.jsonl"`; returned only when `session` is set and the path `is_file()`, else `None` (also when Claude shortens long slugs differently: no guessing).
- **Codex `transcript`:** `base = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"`. Candidate directories are `base/YYYY/MM/DD` for the local and the UTC dates of `start` and `end` (at most four; no recursive walk of the whole history). Among their `*.jsonl` files, read only the first line (≤ 1 MiB) of each; a file qualifies when that record's `timestamp` parses to a time within `[start - 5 s, end]` and, when its `payload` has a string `cwd`, that equals `str(Path(cwd).resolve())`. Return the qualifying file with the latest first timestamp, else `None`.
- **Shared reader:** `strategies.read_jsonl(path: Path, max_bytes: int = 50 * 2**20, max_line: int = 2**20) -> Iterator[dict]` yields nothing when `path.stat().st_size > max_bytes`, reads bytes line by line, and skips lines over `max_line`, lines that do not decode or parse, and non-dict values. It never raises `OSError` (yields nothing instead).
- **Number checks:** a token count is used only when it is an `int` (not `bool`) ≥ 0; a cost only when it is an `int`/`float` (not `bool`), finite and ≥ 0. A model name only when it is a `str`, cut to 100 characters, `"<synthetic>"` dropped.
- **Claude Code `usage`** (the logic of `scripts/orch_stats.py`, moved into the package):
  - when the transcript has no record with a parsable `timestamp` earlier than `start - 5 s` (the file belongs to this run alone): the last `type == "cost-state"` record's `modelUsage` (`inputTokens`, `cacheReadInputTokens`, `cacheCreationInputTokens`, `outputTokens` per model, summed) and `totalCostUSD`;
  - otherwise (a resumed session holding an earlier run), or without a `cost-state` record: the sum over `type == "assistant"` records whose `timestamp` is within `[start - 5 s, end + 5 s]` of `message.usage` (`input_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`, `output_tokens`), deduplicated by `message.id` (the last record of an id wins), models from `message.model`, `cost_usd` null. This keeps a continuation run from counting the first run again.
- **Codex `usage`:** the last `payload.type == "token_count"` record's `payload.info.total_token_usage`: `cached_input = cached_input_tokens`, `input = input_tokens - cached_input_tokens` (not below 0), `output = output_tokens`, `cache_write = 0`; models from the last `type == "turn_context"` record's `payload.model`; `cost_usd` null.
- **No usage:** a reader returns `None` when it found no usable count; the line then has no `usage` key.
- **Containment:** `agents` calls both methods through one helper that catches `Exception` from a plugin strategy, logs `<tid>: strategy <name> failed: <exception type name>` (as `_safe_classify` does) and treats the result as `None`. A `transcript` result that is not a `Path` or not `is_file()` counts as `None`. A `usage` result goes through `journal.clean_usage`, which keeps only the six known keys with the checked types and returns `None` when no token field is left. So a plugin can neither stop the loop nor put arbitrary data into the journal.

### 4. Which agent runs get a line

`agents.run_agent` gains two keyword-only parameters `role: str | None = None` and `attempt: int | None = None` and writes one agent line per run:

- **every `_run_once`**, the first run (`rerun: false`) and the continuation or repair run (`rerun: true`), each with its own times, exit code, class, status and log;
- **a strategy failure before the launch** (the early return): a line with `exit`, `log`, `transcript` and `session` null, `class` `"tool"`, `start == end`, `duration_s` 0.0, `rerun` false;
- **a timed-out run:** `class` `"timeout"`, `exit` null, `end` set when the process group was ended;
- **not journaled:** a run that raises out of `_run_once` (`InstallChanged`, `KeyboardInterrupt`). These stop the ticket or the loop and are logged; a continuation command that the strategy fails to build creates no second run and no second line.

The kinds call sites pass the role and attempt: `process_work` and `_process_meta` `role=role, attempt=st["attempts"] + 1`; `process_review` `role=role, attempt=rst["attempts"] + 1`; the answer processor `role=role` only. `_run_once` returns `start`, `end` (aware UTC datetimes), `duration_s` and `log` (the log path) in its dict, measured with `time.monotonic()` next to the existing `time.time()`, which stays for the log name and `seconds`.

Order after each `_run_once`: classify (unchanged), then `transcript`, then `usage`, then `journal.append_agent(...)` when `journal.enabled()`. With the journal off, neither strategy method is called.

### 5. Gate lines and the journal in one place

- **Callback:** `_execute_gate(db, cmd, path, report: Callable[[GateRun], None] | None = None)` keeps its return value `(ok, why, gate_kind, flaky)` and calls `report` after each `_gate_once`:

  ```python
  class GateRun(NamedTuple):
      rerun: bool  # False: the gate command; True: gate_rerun
      command: str
      start: datetime  # aware UTC, wall clock
      end: datetime
      seconds: float  # time.monotonic() difference
      outcome: str  # "passed" | "failed" | "timeout" | "env"
      more: bool  # a rerun follows this run
  ```

  Outcome: `rc is None` → `timeout`; `rc == 0` → `passed`; a failed `gate_setup` or `classify_gate(...) == "env"` → `env`; else `failed`.
- **`run_gate`** builds `report` as a closure over `tid`, `db` and `stage = "merge" if merge else "attempt"` and passes it on both of its `_execute_gate` calls (with and without `st`). Right before `_execute_gate` it logs `<tid>: <stage> gate started`. `report` logs one result line per run and appends one gate line:

  | Run | Console line |
  |---|---|
  | first run | `<tid>: <stage> gate passed in <n> s` · `failed in <n> s` · `timed out in <n> s` · `failed (env) in <n> s`, plus `, rerun started` when `more` |
  | rerun | `<tid>: <stage> gate rerun passed in <n> s` (and `failed`, `timed out`, `failed (env)`) |

  `<n>` is `round(seconds)`. The journal line of a rerun has `stage: "rerun"`, `rerun_of: <stage>`, `command` = the `gate_rerun` command and `flaky: outcome == "passed"`; the first run's line has `flaky: false`. The existing `gate flaky: ...` line of `_record_flaky` stays.
- **Reuse:** the existing line `<tid>: gate skipped, passed on <commit> with the same tree and command` stays word for word (tests and operators read it); it is the "gate reused" line of the proposal. A gate line with `outcome: "reused"`, `start == end` (now), `duration_s: null`, `flaky: false` and the stage of the call is appended.
- **No command:** a ticket without a gate command (`run_gate` returns early) logs and journals nothing.
- **Change merge of an epic:** `_merge_change` calls `run_gate(db, epic_issue, p, merge=True, ...)`, so its lines carry the epic id and stage `merge`; nothing extra is needed.
- **Journal off:** the console lines are logged unchanged; only the append is skipped.
- `report` never raises out of the gate: logging and `journal.append` do not raise (Decision 1).

### 6. `orch logs` and `orch metrics`

Both read only the journal and the files it names, plus `bd show` for the per-change mapping below. Times are shown in local time.

**`orch logs <ticket> [--repo NAME] [--last | --run N]`** (`--last` and `--run` mutually exclusive):

- Journal off: prints `The run journal is off ([general] journal = false).`, exit 0. No file: `No run journal yet (<path>).`, exit 0.
- Selects lines with `ticket == <ticket>` (and `repo == NAME` with `--repo`; an unknown repo → `Unknown repo 'NAME'.`, exit 1). None → `No journaled runs for <ticket>.`, exit 1.
- Listing (no option): one row per line sorted by `start` (file order breaks ties). Agent lines are numbered 1..n in that order, gate lines show `-`:

  ```
  #  start                what                         duration  outcome
  1  2026-10-17 12:02:11  work claude-sonnet           12m04s    done
  -  2026-10-17 12:14:20  attempt gate                 5m12s     passed
  2  2026-10-17 12:15:02  review claude-opus           3m40s     approved
  -  2026-10-17 12:31:02  merge gate                   5m12s     passed
  ```

  `what` is `<kind> <tool>` (plus ` (rerun)`) or `<stage> gate` (`rerun gate` for a rerun). `outcome` is `status`, else `class`, else `-` for agent lines, and `outcome` (plus ` flaky`) for gate lines. Duration via `journal.duration_text(seconds: float | None) -> str`: `-` for None, `<s>s` under a minute, `<m>m<ss>s` under an hour, else `<h>h<mm>m`.
- `--last` (the last agent line) and `--run N` (the Nth agent line, 1-based): N outside 1..n → `Run N not found; <ticket> has runs 1–n.` (or `<ticket> has no agent runs.`), exit 1. Otherwise prints a header (the listing row), then the log, then `Transcript: <path>` or `Transcript: none recorded`. The transcript is never opened.
- **Log-path rule:** the log is printed only when `log` is a string, `Path(log).resolve()` is inside `C.logs.resolve()` (`is_relative_to`) and is a regular file; otherwise `Log not available (<reason>).` A journal line can therefore not make `orch logs` print an arbitrary file. Content is read as UTF-8 with `errors="replace"`; characters that are neither `str.isprintable()` nor `\n`/`\t` are replaced by `?` (no terminal escapes); a file over 5 MiB prints its last 5 MiB after the line `(log truncated to the last 5 MiB)`.

**`orch metrics [--since DATE] [--csv DIR]`:**

- Journal off and no file, or no file: `No run journal yet (<path>).` (plus the off line when off), exit 0.
- `--since YYYY-MM-DD` (parsed with `date.fromisoformat` as the argparse type; invalid → exit 2) keeps lines whose `start`, converted to local time, falls on or after that date. Lines whose `start` does not parse are skipped.
- Five tables, in this order, each sorted by first start: **change** (per change or epic), **ticket**, **role**, **tool**, **day** (local start date). Columns: `runs` (agent lines), `agent` (sum of agent `duration_s`), `gate` (sum of gate `duration_s`, reused = 0), `input`, `cached`, `cache write`, `output`, `cost`, `usage`. Gate lines count only toward the change, ticket and day tables. Token columns sum the runs with `usage`; `cost` sums `cost_usd` where it is a number and prints `-` when no run of the row has one; `usage` prints `<n>/<m> runs with usage` (`n` agent lines with `usage`, `m` agent lines). A last line `Total: <m> runs, agent <t>, gate <t>, cost $<c> (<n>/<m> runs with usage)`.
- **Per-change mapping:** the group of a line's ticket is `config.root_of(tid)` when the id is hierarchical (review, plan, archive and replan tickets are children of their root, so this covers nearly all rows); otherwise the `parent` field of `beads.issue(repo, tid)` when it is a non-empty string, else the ticket itself. The `bd show` result is cached per `(repo, tid)` for the command, so each distinct ticket costs at most one call; a `bd` failure or an unknown repo maps the ticket to itself. The row label is the group id, plus ` (<folder name>)` when a `s["specs"]` record of that repo has `epic == group`.
- **`--csv DIR`:** creates `DIR` (`mkdir(parents=True, exist_ok=True)`) and writes `metrics-change.csv`, `metrics-ticket.csv`, `metrics-role.csv`, `metrics-tool.csv` and `metrics-day.csv` (overwritten, UTF-8, `newline=""`) with columns `name, runs, agent_s, gate_s, input, cached_input, cache_write, output, cost_usd, runs_with_usage, runs_total` (`cost_usd` empty when no run has a cost). A cell starting with `=`, `+`, `-` or `@` gets a leading `'`. The tables are printed as well.
- **Pure aggregation** lives in the journal module (`journal.summarize`), so it is tested in `tests/unit`; `cli` only reads, maps groups and prints.

### 7. Config key

- `[general] journal` is an optional boolean, default `true`.
- `config._check_general` rejects a non-bool: `ConfigError("orch.toml: [general] journal must be true or false, got <repr>")`, so `orch` exits 2 at start and a reload logs `config reload failed` and keeps the previous configuration.
- Readers use `journal.enabled()`, which is `C.general.get("journal", True) is True`.

### 8. The statistics script

`scripts/orch_stats.py` (developer script, not installed) reads `<data_dir>/runs.jsonl` with its own tolerant `jsonl()` reader and the same skip rules (Decision 1) before reconstructing:

- **Matching:** a reconstructed run (from a log file name) and a journal agent line are the same run when the journal line's `Path(log).name` equals the log file's name (`<db>__<tid>__<tool>__<epoch>[__rerun].log`, unique per run). The journal line wins: the reconstructed run is dropped, and the journal's start, end, usage and model names fill the script's row (`cache_read = cached_input`). Journal lines without a log (strategy failures) are added as runs of zero minutes.
- **Usage:** transcripts are matched by start time (today's `add_claude`/`add_codex`) only for runs that have no journal `usage`, so each run's tokens and cost count once.
- Gate times in the script come from journal gate lines when present; its console-log parsing stays for older periods. The column set of the snapshots in `docs/run-statistics.md` stays, so the history stays comparable.

### Non-goals

- Streaming agent output into the log while the run lasts (a later option per tool).
- Copying or rotating transcripts or the journal; budgets or cost limits that stop work.
- Journal events for plugins (`hooks` gains no event; plugins can read the file).
- ETA estimates (`beads-orch-esx`), a graph or UI (`beads-orch-fep`, `beads-orch-izs`).
- Journaling merges, send-backs or other loop steps; only agent runs and gates.

## Rejected alternatives

- **The journal in `state.json`.** It grows without bound and `save_state` rewrites and merges the whole file on every save under the lock; an append-only list would slow every save and widen the merge window of concurrent commands (Decision 1).
- **SQLite** (`sqlite3` is in the standard library, so ADR-0004 would allow it). More than an append-only log needs: schema migrations, a binary file that `grep`, `jq` and the stats script cannot read, and locking of its own beside the state lock (Decision 1).
- **Copying transcripts into `.orchestra/`.** They can be tens of MB per run and hold full prompts, code and tool output; copying would double disk use and put that content into orch's data directory. The journal records the path only, and the tool's own store stays the single copy (Decision 3).
- **Streaming output into the log during the run.** Needs per-tool output formats and changes how tools are invoked; the journal and the transcript path answer "what did it do" without it (Non-goals).
- **Usage parsing in `agents` or a separate module instead of strategy methods.** The record formats belong to the tool, like `classify` (ADR-0015); a strategy method lets a plugin strategy add its own reader without a change to orch (Decision 3).
- **Logging the gate in each caller.** Three callers would repeat the lines and could drift; the start line, the rerun and reuse are known only inside `run_gate`/`_execute_gate` (Decision 5).

## Consequences and risks

- **Transcript format changes in a tool release:** readers ignore unknown shapes and record no usage; `orch metrics` prints `n/m runs with usage`, so a drop is visible.
- **The journal grows** by about 400–700 bytes per line, some thousand lines per week. No rotation in this change; documented in `docs/architecture.md`. A user may delete or move `runs.jsonl` at any time; orch creates it again.
- **Clock changes or machine sleep:** durations come from `time.monotonic()`; `start`/`end` are wall times for display and windows only. A suspend during a run still counts into its monotonic duration on Linux (`CLOCK_MONOTONIC` stops in suspend), which is acceptable.
- **The Codex transcript match by time** can pick the wrong file when two Codex runs start within the same window in the same directory; the `cwd` check excludes runs in other worktrees, and orch runs one agent at a time today. A wrong match only mislabels usage.
- **Claude resumed sessions** get usage without cost for the continuation run (Decision 3); totals then show the run among `n/m` with usage but contribute no cost.
- **Lost lines:** a write that fails (disk full, lock timeout) loses its line, logged once per failure; the loop goes on.
- **One more lock holder:** each append holds the state lock for one write (microseconds), negligible beside `save_state`.
- **No new runtime dependency** (ADR-0004): `json`, `os`, `csv`, `datetime`, `re`, `time` only.
- **Security surfaces** (the threat model is owned by the dependent `role:security-arch` ticket of this epic):
  - **Transcripts and session files are untrusted input** (written by the agent tool, partly from model output): size limit 50 MiB per file, 1 MiB per line, known fields only, numbers type- and range-checked, model names cut; nothing from them becomes a command, argument, path to write or code. Only counts, model names and cost reach the journal.
  - **Plugin strategy methods** are contained like `classify`: exceptions caught and logged, results type-checked and filtered through `clean_usage`.
  - **The journal is local data that orch itself reads back** (`orch logs`, `orch metrics`, the stats script): every reader skips malformed lines and re-checks types; `orch logs` prints only regular files under `C.logs` and strips terminal escapes; the transcript path is printed, never opened; CSV cells are guarded against formula injection.
  - **Content:** no prompt text, no agent output, no environment values; the result `status` only as a checked word. Paths reveal the home-directory layout; the journal stays in the data directory (`.orchestra/` is git-ignored here; workspaces keep their data directory out of git as for `state.json`), is created with mode 0600 and is never sent anywhere.
  - **Subprocesses:** none new except the existing `bd show` (list arguments, through `beads.issue`) for the per-change mapping; no `shell=True`; the gate still runs only through the gate shell.

## Implementation guidance

Work packages map to `openspec/changes/run-journal/tasks.md` (2.1–6.1). Tickets that touch transcript/usage parsing (3.1), the gate (2.3), `run_agent` (2.2) or `orch logs` printing files (4.1) are `security-sensitive` (they parse untrusted tool records, change the gate path or print files named by data). The journal module, the config key, `orch metrics` and docs are not.

**`src/beads_orch/journal.py` (new; stdlib, `config`, `util`, `state.state_lock`):**

```python
SCHEMA_VERSION = 1
FILE_NAME = "runs.jsonl"
USAGE_KEYS = ("input", "cached_input", "cache_write", "output", "models", "cost_usd")


def path() -> Path: ...  # C.data / FILE_NAME
def enabled() -> bool: ...  # C.general.get("journal", True) is True
def now() -> datetime: ...  # datetime.now(UTC); patched in tests
def iso(t: datetime) -> str: ...  # t.astimezone(UTC).isoformat(timespec="seconds")
def append(entry: dict) -> bool: ...  # adds "v"; never raises; False when skipped or failed
def append_agent(
    *,
    ticket: str,
    repo: str,
    role: str | None,
    kind: str | None,
    tool: str,
    provider: str,
    model: str | None,
    attempt: int | None,
    rerun: bool,
    session: str | None,
    start: datetime,
    end: datetime,
    duration_s: float,
    exit: int | None,
    cls: str | None,
    status: str | None,
    log: str | None,
    transcript: str | None,
    usage: dict | None,
) -> bool: ...  # writes "class" from cls; omits "usage" when None
def append_gate(
    *,
    ticket: str,
    repo: str,
    stage: str,
    rerun_of: str | None,
    command: str,
    start: datetime,
    end: datetime,
    duration_s: float | None,
    outcome: str,
    flaky: bool,
) -> bool: ...
def clean_usage(u: object) -> dict | None: ...
def status_word(res: object) -> str | None: ...  # Decision 2 rule for "status"
def read(p: Path | None = None) -> list[dict]: ...  # skip rules of Decision 1; [] when missing
def duration_text(seconds: float | None) -> str: ...
def summarize(lines: list[dict], key: Callable[[dict], str | None], *, gates: bool) -> list[dict]:
    ...  # rows {name, runs, agent_s, gate_s, input, cached_input,
    #       cache_write, output, cost_usd|None, runs_with_usage, first}
```

`append_agent`/`append_gate` return `False` without writing when `enabled()` is false, cut strings per Decision 2 and build the dict in the field order of the tables.

**`state.py`:** add `@contextlib.contextmanager def state_lock() -> Iterator[None]` (mkdir `C.data`, `_acquire_lock(C.data / "state.lock")`, `try: yield finally: _release_lock`). `save_state` unchanged.

**`strategies.py`:** `transcript` and `usage` on `Strategy` (defaults `None`), `read_jsonl`, and the Claude Code and Codex implementations of Decision 3. The Claude slug helper `claude_slug(cwd: Path) -> str` is a module function so it is unit-tested alone.

**`agents.py`:**

- `_run_once` adds `start`, `end`, `duration_s`, `log` to its returned dict.
- `_strategy_call(strategy, name, tid, *args)` wraps `transcript`/`usage` with the containment of Decision 3.
- `_journal_run(db, tid, tool, strategy, role, attempt, session, cwd, run, kind, rerun)` computes the class and status (Decision 2) and calls the strategy methods and `journal.append_agent`; called after each `_classify_run`, and once in the early strategy-failure return (with a synthetic run).
- `run_agent(db, tool, prompt, cwd, tid, add_dirs=(), *, keep_role_labels=False, role=None, attempt=None)`; the return value is unchanged.

**`kinds.py`:** pass `role=` and `attempt=` at the four `run_agent` call sites (Decision 4). No other change.

**`gitops.py`:** `GateRun`, the `report` parameter of `_execute_gate`, the start/result lines and gate lines in `run_gate`, the reused gate line (Decision 5). `run_gate`'s signature and return value are unchanged, so its three callers do not change.

**`config.py`:** the `journal` check in `_check_general` (Decision 7).

**`cli.py`:** `cmd_logs(a)` and `cmd_metrics(a)` (Decision 6), registered as subparsers `logs` (positional `ticket`, `--repo`, a mutually exclusive group of `--last` and `--run N` with `type=int`) and `metrics` (`--since` with `type=date.fromisoformat`, `--csv` with `type=Path`). The group mapping helper `_change_of(repo, tid, cache, s) -> str` lives in `cli`.

**Templates:** `src/beads_orch/templates/orch.toml` and `orch-workspace.toml` get, in `[general]` below `wip_limit`:

```
# journal              = true # append each agent run and gate to <data_dir>/runs.jsonl
```

**Docs:**

- `docs/extending.md`: the `journal` key under "Global configuration"; under "Plugin strategies" the optional `transcript` and `usage` methods with signatures, the untrusted-input rules and the `clean_usage` filter.
- `docs/architecture.md`: the module row and dependency line (this ADR's ticket); task 5.2 adds `runs.jsonl` to the data-directory description, the gate lines in "Attempt gate and merge gate", and the security-model lines.
- README: `orch logs`, `orch metrics`, the `journal` key.
- `docs/run-statistics.md`, "How to update": `orch metrics` and the script's preference for journal lines.
- `changelog.d/+run-journal.added.md` (task 5.2).

**No change to:** the bundled prompts, `tests/fakes/agent` (it writes no transcript; transcript and usage readers are tested on fixture files with `HOME`, `CLAUDE_CONFIG_DIR` and `CODEX_HOME` pointed at a temporary directory), hooks/events, kinds, prompt placeholders, result-file fields.

**Proving tests (per tier, ADR-0020):**

| Tier | File | Proves |
|---|---|---|
| unit | `tests/unit/test_journal.py` | a written agent and gate line read back with the schema fields; a truncated last line, a line without `v`, `v: 2`, a non-dict and an over-long line are skipped; `append` with the journal off writes nothing; an `OSError` from `os.open` returns `False` and logs `journal: write failed: …`; `clean_usage` drops unknown keys, bools, negatives, NaN, over-long model names; `status_word`; `duration_text`; `summarize` totals and `20/22`-style counts on a prepared list |
| unit | `tests/unit/test_config.py` (existing or split) | `journal` absent → on; `false` accepted; `"yes"`, `1` raise `ConfigError` naming `journal` |
| unit | `tests/unit/test_strategies_usage.py` | `claude_slug`; Claude `transcript` `None` when missing; Claude usage from a `cost-state` row, from message usage deduplicated by id, and windowed for a resumed session; Codex `transcript` by window and `cwd`; Codex usage; invalid JSON line, negative number and a file over the limit (limit patched small) give partial or no usage without raising; generic returns `None` |
| integration | `tests/integration/test_gate.py` (existing) | with a fake gate and a patched monotonic clock: passed, failed, timeout, env each with the start line, the result line with ` in <n> s` and one gate line; failed-then-passed gives two lines, the rerun `flaky`; reused gives `outcome: "reused"`, `duration_s: null` and the unchanged skip line; journal off keeps the console lines and writes no file |
| integration | `tests/integration/test_logs_metrics.py` | `orch logs` listing order and durations on a prepared journal; `--last` prints the log and the transcript path; `--run 9` with three runs exits 1 naming `1–3`; a `log` outside `C.logs` is not printed; journal off message; `orch metrics` per-change totals and `20/22 runs with usage`, `--since` filter, no journal → message and exit 0, `--csv` writes the five files |
| integration | `tests/integration/test_orch_stats.py` | the script on a fixture data directory with journal lines and older log files counts each run once and takes usage from the journal |
| e2e | `tests/e2e/test_flow.py` | the existing loop tests pass unchanged; one implementer run with the fake agent yields one agent line with role, kind, tool, exit 0, status `done` and an existing log path, plus an attempt gate line; a fake agent that sleeps past `timeout_s` yields `class: "timeout"`; a continuation run yields a second line with `rerun: true` |

**Error paths:**

- `ConfigError` for a non-bool `journal` → exit 2.
- Journal write failures are logged and ignored; strategy method failures are logged and treated as no data.
- `orch logs` exits 1 for an unknown repo, a ticket without lines or a run number out of range; 0 when the journal is off or missing.
- `orch metrics` exits 0 without a journal; 2 for an invalid `--since`; an unwritable `--csv` directory → `Cannot write <path>: <error>`, exit 1.

## Migration

1. Nothing to migrate: the journal starts with the first run after the upgrade, and `journal` is optional with default `true`. Older `orch.toml` files load unchanged.
2. Workspaces that do not want the file set `[general] journal = false`. Workspaces should keep their data directory out of version control (as already needed for `state.json`).
3. Older runs stay visible through the stats script's reconstruction.
4. Plugin strategies need no change; they may add `transcript` and `usage`.
5. Rollback: revert the change. Older versions ignore `runs.jsonl` and reject nothing (`journal` would be an unknown `[general]` key, which older versions ignore).
6. Not BREAKING for `orch.toml` or result files.
