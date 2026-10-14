# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0015-agent-strategies-and-failure-classes.md` with design Decisions 1–6:
  - the strategy interface and registry;
  - the classification order;
  - the sole-line rule and reset-time parsing with their REQ-6 argument;
  - the immediate free rerun;
  - the pause state;
  - `ORCH_RESULT_FILE` as an amendment of ADR-0007 Decision 2;
  - the rejected alternatives.

  Add its line to `docs/decisions.md` and a "Amended by ADR-0015" note under ADR-0007 Decision 2. Verify: the ADR follows the format of ADR-0013.

## 2. Strategy registry and tool keys

- [ ] 2.1 Add `src/beads_orch/strategies.py` with `Failure`, the base `Strategy` and the `generic` strategy (design Decision 1). Add `STRATEGIES` and the decorator `strategy(name)` to `hooks.py`, like `KINDS` and `kind`.
  - Verify with unit tests:
    - `generic.command` returns the configured command with `{prompt}` filled in, unchanged otherwise;
    - `generic.env()` is empty and `generic.classify` returns `None`;
    - a second registration under one name replaces the first.
- [ ] 2.2 Add the optional tool keys `agent` and `provider` with `config.tool_strategy` and `config.tool_provider` (design Decision 6).
  - `config.load` checks the types and the forbidden session flags of `claude-code` tools.
  - `validate_strategies()` runs after `load_plugins()` in `cli.main` and after a successful reload, and rejects unknown names.
  - Verify with unit tests, covering every scenario of the requirements "Every tool has a strategy and a provider", "Invalid tool keys stop the configuration from loading" and "Plugins can register strategies":
    - a `claude` and a `claude.exe` command default to `claude-code` / `anthropic`;
    - `opencode` defaults to `generic` with the tool's name as provider;
    - `agent = "cursor"` makes `orch status` exit 2 naming the tool and `agent`;
    - a reload with an unknown name logs `config reload failed` and keeps the old config;
    - a plugin strategy name loads.
- [ ] 2.3 Document `agent`, `provider` and plugin strategies in `docs/extending.md` and as commented lines in `src/beads_orch/templates/orch.toml`. Add `changelog.d/+agent-strategies-tool-keys.added.md`.
  - Verify: `orch init` output still loads; `towncrier build --draft --version 0.0.0` lists the fragment.

## 3. The claude-code strategy and session ids

- [ ] 3.1 Implement the `claude-code` strategy (design Decision 2): the two anchored patterns on a sole stdout line, the sanitised and capped detail, `parse_reset(when, now)`, `command` with `--session-id` / `--resume`, and `env` with `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`.
  - Verify with table-driven unit tests using the observed literals from proposal.md:
    - both limit messages → `quota` with the right UTC `until` for a fixed `now`, including a `4:20pm` already passed today, which gives tomorrow;
    - both network messages → `network`;
    - `Mars/Olympus`, a garbled time and a reset 30 days ahead → `None` or capped as specified;
    - a limit line after other output, a limit line on stderr only, and a line with `\r\n` endings;
    - a 5000-character line with a tab → a detail of at most 300 characters without a tab.
- [ ] 3.2 Use the strategy in `agents.run_agent`:
  - build the command and add the strategy's environment after the scrub and before the `ORCH_*` variables;
  - create a session id per run, return it as `meta["session"]`, and log `starting <tool> (session <uuid>)` for session strategies;
  - store `st["session"]` in `note_run`.

  Teach `tests/fakes/agent` to accept `--session-id X` and `--resume X` and to keep the prompt per session in `<tempdir>/orch-fake-sessions` (design Decision 7).
  - Verify with flow tests:
    - a fake tool with `agent = "claude-code"` receives `--session-id` and a UUID, and its environment has `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`;
    - the same tool with `agent = "generic"` receives neither;
    - `ORCH_DB` cannot be overridden by a strategy's environment (a test strategy that returns `ORCH_DB` is ignored for that key);
    - the existing flow tests pass unchanged.
- [ ] 3.3 Document the strategies, the session id and the environment variable in `docs/architecture.md` (agent contract and security model). Add `changelog.d/+agent-strategies-claude-code.changed.md`, saying that existing `claude` tools switch automatically and how to opt out.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 4. Unfinished and protocol runs get one free rerun

- [ ] 4.1 Implement the classification order and the immediate free rerun in `agents.run_agent` (design Decisions 1 and 3), with the constants `CONTINUE_MSG` and `REPAIR_MSG`. Keep the per-run log file, `ORCH_RUN_ID`, leftover scan, ticket restore and install check. Return `meta["continued"]`.
  - Teach the fake agent `FAKE_FAIL: unfinished|protocol` and `FAKE_FAIL_ALWAYS` (design Decision 7).
  - Verify with flow tests, covering every scenario of the requirements "A run that ended too early is continued once for free" and "An unreadable result file is reported as such":
    - unfinished then done via resume (`claude-code`), and via a fresh run with the `## Previous run` section (`generic`), both without an attempt;
    - twice unfinished → one attempt with "no result file";
    - an open question → no continuation;
    - a timeout with and without worktree changes, using `FAKE_SLEEP` and a short `timeout_s`;
    - protocol then repaired → no attempt;
    - twice protocol → an attempt whose history contains `result file invalid:` with line and column;
    - a review run and a plan run that are unfinished once proceed normally.
- [ ] 4.2 Document the classes `unfinished` and `protocol` with the continuation in `docs/architecture.md` ("A ticket's life" and the failure section). Add `changelog.d/+agent-strategies-free-rerun.changed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 5. Provider pauses

- [ ] 5.1 Add `kinds.handle_unavailable` and call it in `process_work`, `process_review`, `_process_meta` and `process_answer` right after the run (design Decision 4).
  - It writes `s["paused"]`, sets the ticket `open`, logs once, notifies once, and emits `provider_paused`.
  - It resets a provider's network steps after a run with a readable result.
  - Add `provider_paused` and `provider_resumed` to `hooks.EVENTS`.
  - Teach the fake agent `FAKE_FAIL: quota|network`.
  - Verify with flow tests, covering every scenario of "Usage limits pause the provider without an attempt" and "Network failures pause the provider with backoff":
    - quota in a work, review, plan and answer run → ticket `open`, attempts, role and history unchanged, no `needs-human`, and the answer not handed to a human;
    - two network failures → pauses of 1 and 2 minutes;
    - a successful run resets the steps;
    - a raising `provider_paused` handler is logged and the pause still holds.
- [ ] 5.2 Make `loop.next_ticket` skip tickets whose role's provider is paused, and log `waiting for <provider> until <time>` once per pause. At the start of each loop pass, expire pauses: log `<provider> available again` and emit `provider_resumed`.
  - Verify with flow tests, covering "Tickets of a paused provider wait" and "Pauses survive a restart and are visible":
    - with `anthropic` paused, a ticket of a role with a `qwen`-provider fake tool is dispatched and an `anthropic` one is not;
    - after the pause's `until` passes (set in the state file), the waiting ticket is dispatched;
    - a restart keeps the pause;
    - a state file without `paused` loads.
- [ ] 5.3 Add a `Paused providers:` block to `orch status`, and the command `orch unpause [<provider>]`, which joins the refusal guard for agent runs.
  - Verify, covering "A human can end a pause early":
    - `orch status` shows provider, class, end time and detail;
    - `orch unpause anthropic` ends that pause, and without an argument it ends all;
    - with nothing paused it exits 0;
    - inside an agent run (`ORCH_AGENT_CONFIG` set to the config) it is refused with exit 2;
    - an unpause between two loop saves is not lost.
- [ ] 5.4 Document pauses, `orch unpause`, the two hook events and the Windows `tzdata` note in `README.md` (commands), `docs/architecture.md` and `docs/extending.md`. Add `changelog.d/+agent-strategies-pause.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 6. Result target

- [ ] 6.1 Pass `ORCH_RESULT_FILE` from `agents.run_agent`, and use it in `agentcli.result_target` with the checks of design Decision 5. Remove `cd "$SNAPSHOT" &&` from the bundled prompts, keeping every first line. Update the agent environment table in `docs/architecture.md`.
  - Verify with tests, covering every scenario of "orch-agent result writes a valid result file":
    - a plan run whose fake agent `cd`s into a repo copy before `orch-agent result` is processed as done;
    - relative, wrongly named and missing-directory values exit non-zero and write nothing;
    - without the variable the git top-level rule still applies;
    - `grep -rn 'cd "\$SNAPSHOT"' src/beads_orch/prompts` finds nothing.
- [ ] 6.2 Add `changelog.d/+agent-strategies-result-target.fixed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 7. Integration

- [ ] 7.1 Add an end-to-end flow test in a temp workspace with the fakes and a `claude-code` fake tool. One ticket hits `quota`, one is `unfinished` once, one writes an invalid result once, and one runs on a second provider during the pause.
  - Verify:
    - the second provider's ticket merges while `anthropic` is paused;
    - after `orch unpause` the quota ticket is done without a counted attempt;
    - the unfinished and protocol tickets are done with zero attempts;
    - `orch status` showed the pause;
    - the full gate `ruff check . && ruff format --check . && pytest` is green.

## Workflow follow-up

- After merge, the user checks one real `claude -p` run per strategy feature: the session id appears in the log, `--resume` continues a session, and background Bash is off. Real agent runs are the user's call (AGENTS.md must-do 6).
- Close the candidate `beads-orch-u2x` with a pointer to this change. `beads-orch-w0w` and `beads-orch-32o` stay open for part 2.
