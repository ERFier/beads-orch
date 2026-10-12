# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0016-tool-lists-and-codex.md` with design Decisions 1–5:
  - tool lists and the selection rule;
  - staying with a ticket's tool;
  - family and model as informational keys;
  - the codex strategy without resume;
  - the codex trust model (the user's decision of 2026-10-07);
  - the rejected alternatives.

  Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0015.

## 2. Tool lists

- [ ] 2.1 Add the role key `tools` and `config.role_tools(rc)`, with the validation of design Decision 3.
  - Verify with unit tests, covering every scenario of "A role can list several tools":
    - `tool = "x"` gives `["x"]`;
    - `tool` and `tools` together, an empty list, an unknown name and a duplicate each make `orch status` exit 2 naming the role;
    - a reload with an invalid list keeps the old config.
- [ ] 2.2 Add `kinds.pick_tool` and use it in `process_work`, `process_review`, `_process_meta` and `process_answer`, and through the same rule in `loop.next_ticket` (design Decision 1). Return `meta["tool"]` from `run_agent`, and log the switch.
  - Verify with flow tests, using the fake agent under two tool names with providers `anthropic` and `openai`, covering "orch picks the first available tool", "A ticket stays with its tool while it is available" and the modified "Tickets of a paused provider wait":
    - with `anthropic` paused, a ticket runs on the second tool and the switch is logged;
    - `FAKE_FAIL: quota` on the first tool leads to the second tool in the same worktree with the attempt count unchanged;
    - after `orch unpause`, that ticket stays on the second tool while a new ticket uses the first;
    - with both providers paused, the ticket stays `open` without `needs-human`;
    - a single-tool role behaves as in part 1.
- [ ] 2.3 Pass the tool that ran to `gitops.commit_body`, and make `preflight.check` iterate every listed tool.
  - Verify:
    - a flow test where the run used the second tool has that tool's `coauthor` trailer;
    - a preflight unit test with a missing second tool names that tool and its role.
- [ ] 2.4 Document `tools` and the selection rule in `docs/extending.md` and `docs/architecture.md` ("A ticket's life"), and as a commented example in the template `orch.toml`. Add `changelog.d/+agent-tool-lists-tools.added.md`.
  - Verify: `orch init` output still loads; `towncrier build --draft --version 0.0.0` lists the fragment.

## 3. Family and model

- [ ] 3.1 Add the tool keys `family` and `model`, with `default_family` on strategies (`claude-code`: `claude`) and validation. Show them in the start log line and in a tools block of `orch status` (design Decision 2).
  - Verify with tests, covering "Tools name their model family and model":
    - the defaults for a `claude` tool;
    - `family = 3` exits 2 naming the tool and `family`;
    - `orch status` lists strategy, provider, family and model per tool, and marks paused providers.
- [ ] 3.2 Document both keys in `docs/extending.md`. Add `changelog.d/+agent-tool-lists-family.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 4. Codex

- [x] 4.1 Human task (the user runs it; it starts a real agent): run the spike of design Decision 6 in the devcontainer with the installed codex-cli. Record in the ticket's notes, per step, whether it worked and any error line:
  - the command `codex exec --dangerously-bypass-approvals-and-sandbox "<prompt>"` in a throwaway worktree;
  - with `ORCH_DB`, `ORCH_TICKET`, `ORCH_AGENT_CONFIG` and `BEADS_DIR` set;
  - a file edit, `bd list`, and `orch-agent ask --help` on `PATH`.

  Verify: the notes cover every step.
  - Done 2026-10-12 by the user, codex-cli 0.162.1, model gpt-6.1-sol, in a detached throwaway worktree with the four variables set and `<data_dir>/bin` first on `PATH`. All four steps succeeded: the README edit, `bd list --limit 3` (read the real database, 4.5 s), `orch-agent ask --help`, and `git status --short` showing ` M README.md`. Results are in the notes of `beads-orch-32o`. No change to Decisions 4–5 needed.
- [ ] 4.2 Add the `codex` strategy (provider `openai`, family `gpt`, no sessions, no patterns) and the default mapping of `codex` and `codex.exe` commands (design Decision 4). Depends on 4.1; adjust if the spike shows a problem.
  - Verify with unit and flow tests, covering the modified "Every tool has a strategy and a provider":
    - a `codex` command defaults to `codex` / `openai` / `gpt`;
    - its runs get no session flag;
    - an unfinished codex run is continued with a fresh run containing the `## Previous run` section.
- [ ] 4.3 Fix the template's `[tools.codex]` command and comment (design Decision 5). Document the minimum codex-cli version and the trust model in `docs/extending.md` and in the security model of `docs/architecture.md`. Add `changelog.d/+agent-tool-lists-codex-template.fixed.md` with the migration note for existing workspaces.
  - Verify:
    - `orch init` output contains the new command and no `--full-auto`;
    - a test asserts `--full-auto` appears nowhere in `src/beads_orch/templates`;
    - `towncrier build --draft --version 0.0.0` lists the fragment.

## 5. Integration

- [ ] 5.1 Add an end-to-end flow test in a temp workspace. A work role has `tools = [<claude-code fake>, <codex fake>]`; its first ticket hits `quota` on the first tool, and a second ticket arrives later.
  - Verify:
    - the first ticket is done on the second tool with zero attempts and that tool's trailer;
    - after `orch unpause` the second ticket runs on the first tool;
    - the full gate `ruff check . && ruff format --check . && pytest` is green.

## Workflow follow-up

- After the release, the user decides which roles in this workspace's `orch.toml` get `tools = [..., "codex"]`, on a `chore/` branch.
- Close the candidates `beads-orch-w0w` and `beads-orch-32o` with a pointer to `agent-strategies` and this change.
