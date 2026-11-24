# Data flow diagrams

**Gate command source (ADR-0181, beads-orch-tis1u.2).** F26 and every flow that carries a ticket's gate command carry its Beads metadata key `test` only; a description line starting with `TEST:` is ordinary ticket text (REQ-31 (g)). Diagram labels and descriptions below are updated; a remaining mention of a `TEST:` line is history from before ADR-0181.

## Data flow diagram — test-fake binaries

This refines this repo's part of the system DFD for the one flow this threat touches: how the committed native fake `bd` is built, stored, verified and executed. All data here is test-only, non-sensitive (**TLP:CLEAR**); the property that matters is **integrity** of executable code crossing into the test trust boundary, not confidentiality.

```mermaid
flowchart LR
  subgraph OOB["Out-of-band build (developer host · trusted as far as review goes)"]
    DEV[/"Fake maintainer (architect/dev)"/]
    BUILD["build.py -> go build (pinned toolchain, -trimpath)"]
  end

  subgraph REPO["Reviewed repo content (git · trusted as far as review goes)"]
    SRC[("bd-go source: main.go, go.mod")]
    BIN[("Committed binaries: tests/fakes/bin/&lt;goos&gt;-&lt;goarch&gt;/bd[.exe]")]
    MAN[("SOURCE.sha256: source hash, Go version, per-binary hashes")]
    REV[/"PR reviewer"/]
  end

  subgraph TEST["Test trust boundary (test host / agent worktree · developer rights)"]
    FIX["conftest fixture: PATH injection of bin dir"]
    EXEC["Executed fake bd (native process)"]
    FRESH["Freshness test (Python, no Go)"]
    PAR["Parity test"]
    CALLER["orch under test / fake agent / Workspace.bd"]
    DB[("BEADS_DIR/db.json (per test)")]
  end

  subgraph CIZONE["CI integrity job (Go available · REQ-3, proposed)"]
    CI["CI rebuild + byte-compare vs committed BIN/MAN"]
  end

  DEV -->|"edits source code"| SRC
  BUILD -->|"reads"| SRC
  BUILD -->|"writes executable code"| BIN
  BUILD -->|"writes hashes + Go version"| MAN

  REV -.->|"reads (readable)"| SRC
  REV -.->|"reads (opaque)"| BIN
  REV -->|"reviews per-binary hash vs source change (manual)"| MAN
  REV ==>|"REQ-2: out-of-band rebuild + byte-compare"| BIN

  FIX -->|"merged: puts bin dir on PATH"| EXEC
  CALLER -->|"merged: spawns native 'bd', sets BEADS_DIR"| EXEC
  EXEC <-->|"test DB (JSON)"| DB

  FRESH -->|"merged: recompute source hash, compare (no-op if source unchanged)"| MAN
  FRESH -. "REQ-1 (not merged): compare committed binary hash (defeated by same-commit manifest edit)" .-> BIN
  FIX -. "REQ-4 (proposed): verify binary hash vs manifest before PATH, else fall back to python" .-> MAN
  SRC -. "rebuild input" .-> CI
  CI -. "REQ-3 (proposed): CI rebuild + byte-compare (Go available)" .-> BIN
  PAR -. "designed (not merged): run + compare vs python bd" .-> EXEC
```

(Solid edges are **merged**: the `FIX`/`CALLER → EXEC` execution path and the `FRESH → MAN` source-hash check landed with beads-orch-7gh.10. Dashed edges are **not merged**: REQ-1's per-binary check and the parity test (`PAR`) are on feature branches; `CI` (REQ-3) and the `FIX → MAN` REQ-4 execution-time check are proposed. `CI` was added for REQ-3 by beads-orch-ca6; the `FIX → MAN` REQ-4 edge is added by this ticket.)

Trust-boundary crossing of interest: `BIN` is produced on a developer host, stored in git, then (now that the fixture is wired, beads-orch-7gh.10) **executed with the developer's full rights** inside the test trust boundary (the gate runs in agent worktrees on the dispatcher host). Nothing between the build and the execution re-derives the binary from its source automatically, and `conftest` injects it onto PATH without a hash check (REQ-4 proposed). For a **source-preserving** swap the `FRESH --> MAN` source-hash edge sees nothing and the `FRESH -.-> BIN` per-binary edge is defeated by a same-commit manifest edit; the integrity of `BIN` then rests entirely on the manual `REV --> MAN` review and the out-of-band `REV ==> BIN` rebuild, or — if adopted — the automated `CI -.-> BIN` rebuild (REQ-3).

## Agent-hardening trust surfaces (ADR-0007, agent-hardening)

### Data flow of an agent run

`orch run` (P1) writes the wrapper (D1) from a fixed template at start, then for each ticket: snapshots the run's ticket in Beads (D2) and its install fingerprint (D5), starts the agent (E1) with the rendered prompt (`$ORCH` = `orch-agent`) and the scrubbed environment (`ORCH_AGENT_CONFIG`, `ORCH_DB`, `ORCH_TICKET`, `BEADS_DIR`, `ORCH_RUN_ID`, `<data_dir>/bin` first on `PATH`). The agent calls back through the wrapper into `beads_orch.app.cli.agent` (P2), which reads the run's `orch.toml` (D7) and either files a question/finding in Beads (D2) or writes the result file (D3). If the agent starts `orch` itself, the refusal guard in `cli.main` (P3) decides. After the agent exits, orch scans `/proc/*/environ` (D6) for the run marker and signals matches, restores the ticket, re-checks the install, reads the result file, and appends failures to the ticket history (D4), which the next prompt contains. `orch pending`/`status` (P4) list closed tickets that still carry hold labels to the operator.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    OP[/"E2 Operator"/]
    P1["P1 orch run: render, spawn, end leftovers, restore, fingerprint, read result"]
    P4["P4 orch pending / status (orphan listing)"]
    D1[("D1 data_dir/bin/orch-agent(.cmd)")]
    D4[("D4 state.json history")]
    D5[("D5 installed beads_orch + dist metadata")]
    D7[("D7 orch.toml")]
  end
  subgraph AOZ["Agent zone (untrusted: agent output + agent input)"]
    E1[/"E1 Agent CLI and every descendant"/]
    D3[(".orch-result.json = D3, in the worktree")]
    D8[("D8 agent's cwd: worktree code and data (agent input)")]
  end
  subgraph AIZ["orch code on agent input (trusted code, untrusted arguments)"]
    P2["P2 beads_orch.app.cli.agent: ask, backlog, ids (ADR-0051), result"]
    P3["P3 cli.main refusal guard (orch started by an agent)"]
  end
  D2[("D2 Beads DB of the run's repo (written by orch and by agents)")]
  D6[("D6 /proc/PID/environ of the user's processes (Linux)")]

  P1 -->|"F1 fixed template + sys.executable + beads_orch import dir · CLEAR"| D1
  P1 -->|"F2 prompt + scrubbed env (may hold operator credentials · AMBER)"| E1
  E1 -->|"F3 args / stdin · untrusted"| D1
  D1 -->|"F3 exec py -P -m agentcli, PYTHONPATH pinned"| P2
  D8 -.->|"F20 module import from cwd (sys.path[0]) · untrusted code · removed by -P"| P2
  P2 -->|"F4 read via ORCH_AGENT_CONFIG"| D7
  P2 -->|"F5 ask/backlog as argument lists · untrusted text"| D2
  P2 -->|"F6 validated JSON, temp + os.replace"| D3
  E1 -.->|"F7 hand-written result · untrusted"| D3
  D3 -->|"F8 json.loads, known fields only"| P1
  E1 -->|"F9 bd close/claim/label (contract breach)"| D2
  P1 <-->|"F10 snapshot + restore of the run's ticket only"| D2
  P1 -->|"F11 stat-only fingerprint before/after"| D5
  E1 -->|"F12 orch run/plan/approve/... · untrusted argv"| P3
  P3 -->|"F13 samefile check"| D7
  P1 -->|"F14 read own-uid environ for ORCH_RUN_ID"| D6
  P1 -->|"F15 SIGTERM, SIGKILL after 5 s to marker matches"| E1
  P1 -->|"F16 result_error, restored, leftovers (agent-influenced text)"| D4
  D4 -->|"F17 last two entries into the next prompt"| E1
  D2 -->|"F18 bd list --all --label-any (read-only)"| P4
  P4 -->|"F19 listing"| OP
```

Trust-boundary crossings that matter: F2/F17 (orch → agent: what the agent learns), F3/F12 (agent → orch code: untrusted arguments into trusted code), F20 (agent input → orch code: under `python -m` the interpreter puts the cwd first on `sys.path`, so project modules in the agent's cwd would be imported into `agentcli`; dashed because `-P` removes the edge, beads-orch-8ft), F7/F8 (agent file → orch parser), F9/F10 (agent and orch both write the run's ticket), F14/F15 (orch reads and signals processes the agent started). Data is TLP:CLEAR except F2's inherited environment, which may carry the operator's agent-tool credentials (TLP:AMBER); the agent needs those, so their disclosure to the agent is by design, not a threat this change addresses.

## Gate-correctness trust surfaces (ADR-0011)

### Data flow of a gate run

`Config.load` (P8) reads and validates the gate keys from `orch.toml` (D7) at every command start and on every `reload_if_changed`. At start of `orch run` and `orch approve`, preflight (P7) resolves `gate_shell[0]` and probes it. For each gate, `run_gate` (P5) selects the command (attempt gate: the ticket's gate command, its metadata `test` from Beads (D2), else `test_command`; merge gate: `test_command`, else the gate command), composes the script with `gate_setup`, creates the status file (D9) with `mkstemp` in the system temp directory, and starts the gate shell (P6) as `[*gate_shell, script]` in the worktree (D8). After P6 ends, P5 reads D9 only on a non-zero exit, removes it, classifies, and writes the verdict and cause into the ticket and its history (D2, D4; existing flows F16/F17 carry the cause into the next prompt).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    OP[/"E2 Operator"/]
    D7[("D7 orch.toml: gate_setup, test_command, gate_shell")]
    P8["P8 Config.load / reload_if_changed: validate gate keys"]
    P7["P7 preflight: resolve + probe gate_shell"]
    P5["P5 app.gate.run_gate + failures.classify_gate"]
    D4[("D4 state.json history")]
  end
  subgraph RRZ["Reviewed repo content (trusted as far as review goes)"]
    E3[/"E3 Reviewed --no-ff merge into the system repo"/]
  end
  subgraph TMPZ["System temp dir (operator uid · file 0600 · writable by every gate process)"]
    D9[("D9 orch-gate-status-* (ORCH_GATE_STATUS)")]
  end
  subgraph GZ["Gate zone (untrusted command and code · operator rights · unscrubbed env)"]
    P6["P6 gate shell process: setup + command + descendants"]
    D8[("D8 worktree: code and tests under test")]
  end
  D2[("D2 Beads DB: ticket gate command (metadata test)")]

  OP -->|"F21 edits gate keys · CLEAR"| D7
  E3 -->|"F22 merged change to orch.toml · reviewed"| D7
  D7 -->|"F23 TOML -> validated list/str, else ConfigError / keep old"| P8
  P8 -->|"F24 C.gate_shell, gate_setup, test_command"| P5
  P8 -->|"F24 C.gate_shell"| P7
  P7 -->|"F25 [resolved, *gate_shell[1:], 'test -f .orch-preflight'] in temp dir"| P6
  D2 -->|"F26 gate command (metadata test) · untrusted"| P5
  P5 -->|"F27 mkstemp, close fd · CLEAR"| D9
  P5 -->|"F28 argv [*gate_shell, script], env + ORCH_GATE_STATUS (operator env · AMBER), cwd = worktree, no shell=True"| P6
  P6 <-->|"F29 runs worktree code · untrusted code"| D8
  P6 -->|"F30 setup trap writes 'setup'; the command may write anything · untrusted"| D9
  P6 -->|"F31 exit status + stdout/stderr · untrusted"| P5
  D9 -->|"F32 read ≤ 64 bytes on non-zero exit only, then unlink · untrusted"| P5
  P5 -->|"F33 verdict: pass / counted failure / env hold; cause + output tail · agent-influenced"| D2
  P5 -->|"F33 history entry"| D4
```

Trust-boundary crossings that matter: F26 (untrusted ticket text becomes the gate command, accepted), F28 (operator config and ticket text combined into one shell script), F30/F32 (an operator-created file that the untrusted gate can change is read back into a control decision), F31 (untrusted output into the classifier), F22 (reviewed repo content changes operator config while the dispatcher runs). All data is TLP:CLEAR except F28's inherited environment (TLP:AMBER, operator credentials the gate needs; exposure to the gate command is part of the accepted risk, R-221).

## Plan-integrity trust surfaces (ADR-0012)

### Data flow of plan integrity

After a plan or delta-plan run, the coverage step in `kinds._process_meta` (P9) validates every `created` id from the result (D3, flow F8) and from earlier attempts (`st["created"]`, D4), reads each accepted ticket from Beads (D2), parses its `Spec tasks:` line strictly against the snapshot's task keys (D10), and either sends the plan back with a finding (into the next prompt via D4/F17) or records the plan (D4). For a record with a `change_ticket` `C` (amended by ADR-0041), P9 also runs the tree check `outside_tree(acc, C)` on the accepted ids as strings (`== C` or starts with `C + "."`), with no further `bd` call (F522); outside ids are a gap with the finding `These tickets are not below the change ticket <C>: <ids>. …` (F40), and `record_plan` sets `rec["epic"] = C`. The labeller (P10) then adds `change:<folder name>` to the plan ticket and the accepted created ids, links created epics `related` to the plan ticket (with a change ticket these are sub-epics below `C`; records without `change_ticket` keep the planner's own epic and its `related` link, amended by ADR-0041), and, after a replan of a labelled ticket, labels its sub-tickets. The hierarchy checks (P11: `next_ticket`, `do_merge`, `sync_specs`, and `bd close` in Beads) read open issues once per database and pass and hold dispatch, merge or completion while an open descendant exists; since ADR-0041 the descendants include open review and defect-fix children of a ticket and everything below the change ticket (F528).

**Change tickets and orch-created children (amended by ADR-0041).** `propose` (P82) creates the change ticket once per run with fixed arguments (`Change <batch>`, `-t epic`, `-l change:<batch>`, no parent), stores the id from `bd create`'s output in the pipeline entry before anything else (F523), and links each kept candidate whose id passes `_ID_OK` `related` to it (F524). `plan_change` (P136) uses the `change_ticket` the pipeline passes when `bd show` reports it open, else creates `Change <folder name>`, and records it as `change_ticket` and `epic` (F525). P82, P136 and `kinds.process_work` (review and defect fix) create children through `beads.create_child` (P135): `bd create … --parent <p> --no-inherit-labels` with orch's explicit labels, a review or fix adding the ticket's `change:` label only when `change_value_ok` passes (F526). When `bd` refuses the parent, P135 logs one line naming the parent with the error cut to one line (F527), creates the ticket as before ADR-0041 (`fallback_parent` or none, inheritance as today) and adds `dep_add(new, parent, "related")`; only a fix created below its ticket skips `dep_add(tid, fix)`. A delta planner (E1) runs `bd supersede` on tickets of changed tasks (F41), which the lifecycle guard (P1, REQ-20) leaves alone because only the run's own ticket is restored.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    OP[/"E2 Operator: orch plan --change/--spec, orch approve"/]
    P9["P9 coverage step: validate created ids, strict Spec tasks parse, tree check outside_tree (ADR-0041), gap finding, record_plan"]
    P10["P10 change labeller: change:<folder>, related link of created epics (sub-epics; planner's own epic only without change_ticket)"]
    P11["P11 hierarchy checks: next_ticket hold, do_merge children hold, sync_specs completion (children incl. reviews and fixes, ADR-0041)"]
    P82["P82 pipeline propose: change ticket, candidate related links (ADR-0041)"]
    P136["P136 specs.plan_change: open change ticket or new one (ADR-0041)"]
    P135["P135 beads.create_child: --parent, --no-inherit-labels, fallback + related (ADR-0041)"]
    D32[("D32 orch log")]
    P1["P1 orch run: lifecycle guard (REQ-20)"]
    D4[("D4 state.json: specs records, st[created], history")]
  end
  subgraph RRZ["Reviewed repo content (trusted as far as review goes)"]
    D10[("D10 folder snapshot: tasks.md keys, folder name")]
  end
  subgraph AOZ["Agent zone (untrusted: agent output)"]
    E1[/"E1 Planner / replanner / delta-planner agent"/]
    D3[(".orch-result.json = D3: created, spec_tasks_*")]
  end
  D2[("D2 Beads DB of the repo: ticket text, types, labels, hierarchy")]

  OP -->|"F34 folder path · operator input · CLEAR"| P9
  E1 -->|"F35 bd create (--parent), Spec tasks: lines, types, labels · untrusted"| D2
  E1 -->|"F7 result incl. created · untrusted"| D3
  D3 -->|"F36 created ids + claims · json.loads, known fields"| P9
  D4 -->|"F37 st[created] of earlier attempts; recorded tickets of the folder"| P9
  D10 -->|"F38 task keys (the only accepted ids)"| P9
  P9 -->|"F39 bd show <accepted id> as one argument; read type, labels, Spec tasks line · untrusted"| D2
  P9 -->|"F40 gap finding: ticket ids + quoted lines (bounded) · agent-influenced"| D4
  D4 -->|"F17 finding into the next plan prompt"| E1
  P9 -->|"F40 record_plan: accepted ids, filtered task ids, epic"| D4
  P9 -->|"F42 accepted ids"| P10
  D10 -->|"F43 folder name -> change:<name> (validated)"| P10
  P10 -->|"F44 bd label add <id> change:<name>; bd dep add <epic> <plan> --type related · argument lists"| D2
  E1 -->|"F41 bd supersede <old> --with <new> (delta plans) · untrusted"| D2
  P1 <-->|"F10 snapshot + restore of the run's ticket only"| D2
  D2 -->|"F45 open_issues(db): ids + statuses, once per db and pass"| P11
  P11 -->|"F46 skip dispatch; merge hold (ready-to-merge kept, needs-human); no archive / no epic close"| D2
  P11 -->|"F47 hold log + needs-human notification naming the descendants"| OP
  D4 -->|"F522 change_ticket C of the record; accepted ids compared as strings (== C or C.) · no bd argument"| P9
  P82 -->|"F523 bd create Change <batch> -t epic -l change:<batch>; id from bd output -> e[change_ticket] · fixed argv"| D2
  P82 -->|"F524 bd dep add <candidate> <C> --type related; candidate ids via _ID_OK · agent-influenced"| D2
  P136 -->|"F525 bd show <C> (open?) or bd create Change <folder>; change_ticket + epic in the record"| D4
  P82 -->|"F529 proposal as child of C"| P135
  P136 -->|"F530 Plan:/Replan: as child of C"| P135
  P135 -->|"F526 bd create --parent <p> --no-inherit-labels -l <orch labels>; fallback: no flag, fallback_parent, dep add <new> <p> related"| D2
  P135 -->|"F527 one log line: parent, title cut, bd error one_line · agent-influenced"| D32
  D2 -->|"F528 open review / fix children of a ticket; tickets below C · Beads-assigned dotted ids"| P11
```

Trust-boundary crossings that matter: F36/F39 (agent-chosen ids become `bd` arguments and select which tickets orch reads and writes), F39/F38 → P9 (agent-written ticket text decides plan acceptance against reviewed task keys), F44 (orch writes onto tickets chosen by agent output), F35 → F45 → P11 (an agent-created child holds dispatch, merge and completion), F41 (an agent closes other tickets through `supersede`), F40 → F17 (agent-written lines return into the next prompt). Since ADR-0041 also: F35 → F36 → F522 (where the planner put its tickets decides plan acceptance), F524 (agent-influenced candidate ids become `bd` arguments), D4 → F523/F525 (a stored `change_ticket` becomes a `bd` argument), F526 (labels of an agent-writable parent would reach orch's children without `--no-inherit-labels`), F527 (`bd` error text into the log), F528 (more children hold more tickets). All data is TLP:CLEAR.

`kinds.process_work` (P29 of the send-back section) is the caller of P135 for reviews and defect fixes; it is not drawn here again.

## Gate-efficiency trust surfaces (ADR-0013)

### Data flow of gate reuse, rerun and flaky notes

`run_gate` (P5) selects the command (attempt: the gate command (metadata `test`), else `attempt_test_command`, else `test_command`; merge unchanged). With the ticket's state, the reuse check (P12) computes the tree id of the worktree (D8) and the fingerprint, and compares both with `st["gate_ok"]` (D4). On a match it logs the skip and returns "passed" without starting the gate shell (P6). Otherwise P6 runs the first gate. After a `code` failure that is neither a timeout nor a setup failure, the rerun step (P13) starts P6 once more with `gate_script(gate_setup, gate_rerun)` and a fresh status file (D9). The rerun's test runner reads what the first run (or the agent) left in ignored files (D11). On a rerun pass, the flaky recorder (P14) logs, emits `gate_flaky` to plugin handlers (E4) and appends a note to the flaky-tests ticket in Beads (D2). After a green run without rerun P5 writes `gate_ok`; at every attempt outcome it writes `last_gate` (D4). When the review run starts, `process_review` (P15) renders `$GATE_RESULT` from `last_gate` into the reviewer's prompt (E5).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    D7[("D7 orch.toml: attempt_test_command, gate_rerun, reuse_gate_results")]
    P5["P5 app.gate.run_gate: select, classify, verdict"]
    P12["P12 reuse check: gate_tree + gate_fingerprint vs gate_ok"]
    P13["P13 rerun step: one rerun of a code failure"]
    P14["P14 flaky recorder: log, emit gate_flaky, beads.flaky_note"]
    P15["P15 kinds.process_review: render GATE_RESULT"]
    D4[("D4 state.json: gate_ok, last_gate, history")]
    E4[/"E4 Plugin gate_flaky handlers"/]
  end
  subgraph TMPZ["System temp dir (operator uid · 0600)"]
    D9[("D9 orch-gate-status-* · one file per run")]
  end
  subgraph GZ["Gate zone (untrusted command and code · operator rights)"]
    P6["P6 gate shell process: first run, rerun"]
    D8[("D8 worktree: tracked + untracked non-ignored files")]
    D11[("D11 ignored files in the worktree: .pytest_cache, __pycache__, .venv")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Implementer agent (and leftover processes)"/]
    E5[/"E5 Reviewer / security-review agent"/]
  end
  D2[("D2 Beads DB: gate command (metadata test), flaky-tests ticket")]

  D7 -->|"F48 gate keys (validated str / bool)"| P5
  D2 -->|"F26 gate command (metadata test) · untrusted"| P5
  P5 -->|"F49 command, setup, gate_shell"| P12
  D8 -->|"F50 git add -A + git write-tree -> tree id · git-computed"| P12
  D4 -->|"F51 gate_ok record · orch-written"| P12
  P12 -->|"F52 match: skip + log line · no match: run"| P5
  P5 -->|"F28 argv [*gate_shell, script] · first run"| P6
  P5 -->|"F53 code failure, no timeout, no setup failure"| P13
  P13 -->|"F54 argv [*gate_shell, gate_script(setup, gate_rerun)], fresh ORCH_GATE_STATUS · operator text only"| P6
  P6 <-->|"F55 first run writes, rerun reads --lf selection · untrusted"| D11
  P6 <-->|"F29 runs worktree code"| D8
  P6 <-->|"F30/F32 status, per run"| D9
  P6 -->|"F31 exit status + output, both runs · untrusted"| P5
  P5 -->|"F56 rerun pass: command + first-run tail · untrusted tail"| P14
  P14 -->|"F57 emit(gate_flaky, db, ticket, command, output) · exceptions caught"| E4
  P14 -->|"F58 bd list (find_backlog); bd create; bd update id --append-notes text · argument lists"| D2
  P5 -->|"F59 gate_ok after a green run without rerun; last_gate on every attempt outcome · config + git output"| D4
  D4 -->|"F60 last_gate"| P15
  P15 -->|"F61 GATE_RESULT: one of three wordings, single-pass substitution"| E5
  E1 -. "F62 bd create with the flaky title (decoy) · untrusted" .-> D2
  E1 -. "F63 direct write to state.json or ignored files (contract breach) · untrusted" .-> D4
```

Trust-boundary crossings that matter: F50 → F52 (git's view of agent-written files decides that no gate runs), F51 (a stored verdict replaces a run, also at merge), F55 → F54 (untrusted ignored files decide what the operator's rerun command selects), F56 → F58 / F57 (untrusted gate output into another ticket's notes and a plugin argument), F62 (agent-created issues decide which ticket orch writes to), F60 → F61 (stored state into a reviewer's prompt), F63 (the contract breach the record's trust argument rests on). All data is TLP:CLEAR, except gate output that prints parts of the inherited environment (TLP:AMBER at most; it already reaches the ticket history, G31).

## Attempt-check and type-check surfaces (ADR-0040)

### Data flow of an attempt gate with a check

`Config.load` (P8) validates `attempt_check_command` with the other gate keys (F510). At an attempt gate `run_gate` (P5) reads the check through `attempt_check(db)` (F511) and the attempt command through `test_cmd` (the ticket's metadata `test` from Beads, F26). It composes the script from setup, check and command, creates the status file when setup or check is set (F27), and starts the gate shell (P6, F512). P6 runs the setup block, the check block (which runs `ruff`/`mypy` from the gate PATH, F515, against the worktree, F29, using `.mypy_cache/`, F516) and then the command. A failing guard writes its word into the status file (F513). P5 reads it on a non-zero exit (F514), classifies, and writes the verdict, the composed command text and the failure text into `last_gate`, the journal, the history and the ticket (F517, F518). The reuse check (P12) fingerprints the composed text. The rerun step (P13) never follows a check failure (F519). `orch doctor --gate` (P54) probes the first program of the key in a temporary directory (F520). The type-checker configuration lives in the worktree (F521) and reaches the base branch only through review.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    D7[("D7 orch.toml: gate_setup, attempt_check_command, attempt_test_command, test_command, gate_rerun")]
    P8["P8 Config.load / reload_if_changed: _check_gate_keys"]
    P5["P5 app.gate.run_gate / _execute_gate: attempt_check, test_cmd, gate_script, classify"]
    P12["P12 reuse check: fingerprint over the composed text"]
    P13["P13 rerun step: gate_script(setup, gate_rerun), no check"]
    P54["P54 orch doctor --gate: _GATE_FIELDS, probe_gate"]
    D4[("D4 state.json: gate_ok, last_gate, history")]
    D23[("D23 runs.jsonl: gate line command")]
    E17[/"E17 Gate-PATH tools: ruff, mypy, Sphinx with MyST-Parser and Furo (gate venv, installed by the human; Sphinx amended by ADR-0058)"/]
  end
  subgraph TMPZ["System temp dir (operator uid · 0600 · writable by every gate process)"]
    D9[("D9 orch-gate-status-* · 'setup' or 'check'")]
  end
  subgraph GZ["Gate zone (untrusted command and code · operator rights)"]
    P6["P6 gate shell: setup block, check block, command"]
    D8[("D8 worktree: code, tests, pyproject.toml [tool.mypy], .gitignore")]
    D11[("D11 ignored files: .mypy_cache, .pytest_cache, __pycache__")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Implementer agent"/]
  end
  D2[("D2 Beads DB: gate command (metadata test), ticket history")]

  D7 -->|"F510 attempt_check_command: str, else ConfigError / keep old · CLEAR"| P8
  P8 -->|"F511 C.repos[db] attempt_check_command · attempt gates only"| P5
  D2 -->|"F26 gate command (metadata test) · untrusted"| P5
  P5 -->|"F512 argv [*gate_shell, gate_script(setup, command, check)], ORCH_GATE_STATUS when setup or check · no shell=True"| P6
  P6 -->|"F513 guards write 'setup' / 'check'; any gate process may write anything · untrusted"| D9
  D9 -->|"F514 read on non-zero exit only, exact word, then unlink · untrusted"| P5
  P6 <-->|"F515 runs ruff / mypy resolved by the gate PATH"| E17
  P6 <-->|"F29 reads worktree code and config"| D8
  P6 <-->|"F516 mypy cache read/write · untrusted, not in gate_tree"| D11
  P5 -->|"F517 composed '<check> && <command>' into last_gate, journal, log"| D4
  P5 -->|"F517"| D23
  P5 -->|"F517 fingerprint input"| P12
  P5 -->|"F518 'Attempt check failed (<check>). Reproduce with: <check>.' + 2500-char tail · agent-influenced tail"| D2
  P5 -->|"F519 code failure of the command only, never of the check"| P13
  D7 -->|"F520 first program of attempt_check_command, temp dir, output dropped"| P54
  E1 -->|"F521 edits [tool.mypy], baselines, tests · reviewed before merge"| D8
```

Trust-boundary crossings that matter: F511 + F26 → F512 (operator config and ticket text in one script, as F28), F513 → F514 (a file the untrusted gate can write decides the failure text and the rerun), F518 (untrusted check output into the history and the next prompt), F516 (an ignored, untrusted cache that the reuse tree id does not cover), F521 (agent output shapes what the check enforces). All data is TLP:CLEAR, except the inherited environment on F512 (TLP:AMBER, as F28) and check output that prints parts of it.

## Single-repo-mode trust surfaces (ADR-0014)

### Data flow of single-repo routing

At start and on every mtime change, `Config.load` (P8) parses `orch.toml` (D7), runs the gate-key check (REQ-32) and then the new workspace-structure check against the parsed `[repos]` table. At start a `ConfigError` ends `cli.main` and `orch-agent` with exit 2 before any `bd` call. On reload, `reload_if_changed` builds a fresh `Config` and copies it into `C` only when the whole load succeeded; otherwise it logs `config reload failed: …` and `C` stays as it was. With the loaded config the level router (P16, the eight sites) chooses role and target database for tickets orch creates: `cmd_plan`, `cmd_ask` (P2, also reached through `orch-agent ask`), `_plan_mitigations`, `_file_new_threats`, `add_pending_decision`, and the answer attribution. It reads agent result fields (F69) and agent arguments (F66) as untrusted input and writes tickets to D2 (F67, F70). `process_delegate` (P17) reads the `repo:` label (F71) and creates the epic and its plan ticket only in a valid repo-level target (F72). `reference_dirs` (P18) turns a role's `reference` (F73) into snapshot refreshes (F74) and read-only directories for the agent (F75). `next_ticket` (P19) matches every ticket's `role:` label (F76) against `[roles]` by level.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml, orch plan, orch ask"/]
    D7[("D7 orch.toml: system_repo, repos.*.level, roles.*")]
    P8["P8 Config.load / reload_if_changed: gate keys + workspace structure"]
    P16["P16 level router: is_system_level at the eight sites"]
    P17["P17 kinds.process_delegate: repo: target check"]
    P18["P18 gitops.reference_dirs + refresh_snapshot"]
    P19["P19 loop.next_ticket: role level == repo level"]
    D4[("D4 state.json: wps")]
    D13[("D13 data_dir/questions/*.json: answerer, asked_for, triage_role, reused_from, mirror")]
    D12[("D12 snapshot_root/db: detached base-branch worktrees")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI (planner, security reviewer, answerer, any role)"/]
    P2["P2 beads_orch.app.cli.agent ask (runs cli.cmd_ask)"]
    D3[(".orch-result.json = D3")]
  end
  D2[("D2 Beads DB of each repo in [repos]")]

  E2 -->|"F64 orch.toml text · operator, maybe mid-write"| D7
  D7 -->|"F65 parsed TOML -> fresh Config; ConfigError -> exit 2 / keep previous C"| P8
  P8 -->|"F78 C.repos, C.roles, C.system (only after a full load)"| P16
  E1 -->|"F66 orch-agent ask --answerer opus|human|system --db --blocks · untrusted argv"| P2
  P2 -->|"F67 bd create question + role:answer-opus / answer:human (single-repo); role:TRIAGE_ROLE instead of answer:human when the blocked ticket's role sets question_triage (ADR-0037); no dependency or label other than question for a literal repeat; mirror only in multi-repo"| D2
  P2 -->|"F68 q_save: answerer, asked_for, triage_role, reused_from, mirror"| D13
  D3 -->|"F69 new_threats[].system, new_threats[].pre_existing, new_mitigations, general · untrusted"| P16
  P16 -->|"F70 bd create follow-up: role:plan / security-arch / arch in the ticket's repo (single-repo); a member threat ticket below the change's epic with its change: label, from orch's change record (ADR-0084)"| D2
  D2 -->|"F71 repo: label of a delegate ticket · untrusted"| P17
  P17 -->|"F72 bd create epic + role:plan in a repo-level target in [repos]; else needs-human"| D2
  P17 -->|"F79 wps record"| D4
  D7 -->|"F73 roles.*.reference"| P18
  P18 -->|"F74 git worktree add / checkout -f / clean -fd under snapshot_root · argument lists"| D12
  D12 -->|"F75 read-only reference dirs (add_dir_flag)"| E1
  D2 -->|"F76 role: labels, incl. legacy role:system-* · untrusted"| P19
  E1 -. "F77 bd create with any role: / repo: label (F9, contract breach) · untrusted" .-> D2
```

Trust-boundary crossings that matter: F64 → F65 (an operator file that may be torn or mixed decides the mode of a running dispatcher), F66 (agent-chosen answerer and database into the code that creates tickets), F69 → F70 (agent result fields choose the database and role of a follow-up ticket; since ADR-0084 `new_threats[].pre_existing`, compared with `true`, only selects the top-level target over the parent epic and `change:` label of a member threat ticket, which come from orch's change record, never from the result file), F71 → F72 (an agent-written label chooses the database orch creates an epic in), F73 → F74 (config decides which repos get a forced checkout under `snapshot_root`), F76/F77 (agent-written role labels decide what is dispatched). All data is TLP:CLEAR: labels, role names, repo names and question text that already lives in Beads.

## Agent-strategies trust surfaces (ADR-0015)

### Data flow of an agent run with classification and free rerun

At start and on every reload, `Config.load` (P8) checks the tool keys from `orch.toml` (D7, F80). The strategy check (P20) runs after `load_plugins()` and as a `POST_LOAD_CHECKS` entry before a reloaded config replaces `C`. For each run, `run_agent` (P1) asks the tool's strategy (P20) for argv and environment (F81): `{prompt}` filled in, `--session-id <uuid>` for `claude-code`, and the environment `strategy.env() | bd_env | ORCH_*` with `ORCH_RESULT_FILE`. P1 starts the agent (E1, F82; the scrubbed environment of F2). The agent may write its session store (D15, F89) and call `orch-agent result` (P2, F90), which writes the checked path (D3, F91). After the run, P1 does what it does today (leftovers, restore, install check, REQ-21). The classifier (P21) then reads the result file (F8). Only without a readable result does it hand stdout and stderr to `classify` (F84). `classify` may resolve a zone name in the tz database (D14, F85) and returns a `Failure` (F86). On a timeout P21 asks git whether the worktree changed (F87). On `protocol` or `unfinished` P1 starts exactly one rerun with a constant message and `--resume` of the same uuid (F88). The last run's `meta` goes to `kinds.handle_unavailable` (P22, F92). On `quota` or `network` P22 writes `s["paused"]` (D4, F93), sets the ticket `open`, notifies once (E4, F95) and emits `provider_paused` (E3, F94). At every pass the loop's pause gate (P23) reads `s["paused"]` (F96), skips tickets of active providers, expires old entries and emits `provider_resumed` (F97). `orch status` and `orch unpause` (P24) read and delete entries for the operator (F98, F99). An agent that starts `orch unpause` is refused by P3 (F12).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: orch status, orch unpause"/]
    E3[/"E3 Plugin hook handlers: provider_paused, provider_resumed, notify"/]
    D7[("D7 orch.toml: tools.*.cmd, agent, provider")]
    P8["P8 Config.load / reload_if_changed: tool-key checks + POST_LOAD_CHECKS"]
    P20["P20 strategies: command, env, classify, parse_reset (registry hooks.STRATEGIES)"]
    P1["P1 agents.run_agent: spawn, per-run hygiene, one free rerun"]
    P21["P21 failures.classify_agent: seven-step order + worktree check"]
    P22["P22 kinds.handle_unavailable"]
    P23["P23 loop: next_ticket(paused) + _expire_pauses"]
    P24["P24 cli: orch status / orch unpause"]
    P3["P3 cli.main refusal guard (unpause joins)"]
    D4[("D4 state.json: paused, tickets.*.session")]
    D14[("D14 tz database: zoneinfo TZPATH / tzdata")]
  end
  subgraph AOZ["Agent zone (untrusted: agent output + agent input)"]
    E1[/"E1 Agent CLI and every descendant"/]
    D3[(".orch-result.json = D3, at ORCH_RESULT_FILE")]
    D8[("D8 run's cwd: ticket worktree or snapshot root")]
    D15[("D15 agent tool session store")]
  end
  subgraph AIZ["orch code on agent input (trusted code, untrusted arguments)"]
    P2["P2 beads_orch.app.cli.agent result"]
  end
  E4[/"E4 Notification channel (ntfy URL or notify hook)"/]

  D7 -->|"F80 tool keys · operator · ConfigError -> exit 2 / keep previous C"| P8
  P8 -->|"F78 C.tools after a full load incl. validate_strategies"| P20
  P20 -->|"F81 argv (+ --session-id uuid) and fixed env · CLEAR"| P1
  P1 -->|"F82 argv + env: scrub, strategy env, then BEADS_DIR / ORCH_* incl. ORCH_RESULT_FILE"| E1
  E1 -->|"F89 transcript under session uuid"| D15
  D15 -.->|"F89 reloaded on --resume (same call only)"| E1
  E1 -->|"F90 orch-agent result · untrusted JSON, env ORCH_RESULT_FILE"| P2
  P2 -->|"F91 checked path: absolute, name, parent exists, then temp + os.replace"| D3
  D3 -->|"F8 json.loads, known fields only"| P21
  E1 -->|"F83 stdout/stderr, exit, timeout · untrusted"| P21
  P21 -->|"F84 stdout/stderr, only without a readable result"| P20
  P20 -->|"F85 zone name after ^[A-Za-z_]+(/[A-Za-z_+-]+){0,2}$"| D14
  P20 -->|"F86 Failure(cls, detail ≤ 300 sanitised, until ≤ now + 8 d)"| P21
  P21 -->|"F87 git rev-parse --show-toplevel, git status --porcelain · argument lists, timeout only"| D8
  P1 -->|"F88 rerun: CONTINUE_MSG / REPAIR_MSG(parser error) + --resume same uuid"| E1
  P21 -->|"F92 meta: kind, detail, until, provider, session, continued"| P22
  P22 -->|"F93 s.paused[provider], st.session, ticket open"| D4
  P22 -->|"F94 emit provider_paused(provider, cls, until, detail, db, ticket)"| E3
  P22 -->|"F95 notify 'provider paused until …: detail' (once per pause)"| E4
  D4 -->|"F96 active pauses, malformed -> expired"| P23
  P23 -->|"F97 emit provider_resumed(provider, cls)"| E3
  E2 -->|"F98 orch unpause [provider] / orch status"| P24
  P24 <-->|"F99 read / delete entries (per-provider merge)"| D4
  E1 -. "F12 orch unpause · refused (exit 2)" .-> P3
```

Trust-boundary crossings that matter:

- **F83 → F84 → F86 (agent output → verdict).** Untrusted text becomes a pause of a whole provider. The sole-line rule, the anchors and the readable-result-first order bound it (REQ-65); the detail is sanitised and capped (REQ-67).
- **F85 (agent text → file read).** An agent-printed zone name reaches `zoneinfo`, which reads files. The character check keeps every read inside the tz database (REQ-68).
- **F87 (orch → agent-written tree).** orch runs git in a directory the agent wrote. Argument lists are used, the call runs only after a timeout, and only the emptiness of the output is used (REQ-73).
- **F88 / F89 (orch → agent, second run).** Only a constant message and the same call's session cross (REQ-70, REQ-74).
- **F90 / F91 (agent env → write path).** The variable is checked before any write (REQ-77).
- **F93 → F94 / F95 / F96 (agent-influenced state → operator channels and the loop).** The detail is data only (REQ-67, REQ-68). Malformed entries do not crash or stall the loop (REQ-78), and hooks cannot undo or block anything (REQ-80).
- **F80 (config → strategy choice).** The configuration fails closed (REQ-75, REQ-81).

Data classes: everything is TLP:CLEAR. The detail is a vendor status message, the session id is a random uuid without authority, and the paths are the run's own. F82 inherits F2's TLP:AMBER environment (the operator's agent-tool credentials), which this change does not widen: the strategy adds only fixed values. F95 leaves the host when an ntfy URL is configured; it carries only the provider name, the end time and the ≤ 300-character sanitised detail, so at most 300 characters of agent-steered text reach the operator's own channel.

## Agent-tool-lists trust surfaces (ADR-0016)

### Data flow of tool selection and switching

At start and on every reload, `Config.load` (P8) checks the role lists and the tool keys (D7, F100). Preflight (P26) resolves the program of every listed tool before the loop starts (F101). At every pass, the loop's pause gate (P23) passes the active providers (D4, F102) to the tool selection (P25, `choose_tool`). P25 decides whether a ready ticket waits. For a dispatched ticket the processor calls `pick_tool`, which also reads the ticket's own `st["session"]["tool"]` (F103) and returns a listed tool name or `None` (F104). With `None` the ticket goes back to `open` without an attempt. With a name that differs from the last tool, the processor logs the switch and calls `run_agent` (P1). P1 asks that tool's strategy (P20, now with `codex`) for argv and environment (F105) and starts the agent (E1, F106). For codex the argv is the configured command with `{prompt}` filled in, with no session flag. Codex writes its own session (D16, F107). A human's interactive codex session may write to the same store (E6, F108). orch never sends anything from D16 back into a run (F109, refused). Codex output reaches the classifier as in ADR-0015 (F110), but the codex strategy returns `quota` only for its one observed out-of-credits literal and `None` for every other output (ADR-0100). After the run, P1 returns `meta["tool"]` (F111). `note_run` stores `{"tool", "id"}` in D4, and the trailer of the commit in the worktree (D8) comes from the same name (F112). The start line and `orch status` show family and model to the operator (E2, F113). A `quota` or `network` run pauses its provider (P22 → D4, F93). The next pass then picks the next listed tool (F102 → F104).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: log, orch status"/]
    D7[("D7 orch.toml: roles.*.tools / tool, tools.*.family, model, cmd")]
    P8["P8 Config.load / reload: _check_role_tools, _check_tool_keys"]
    P26["P26 preflight.check: every listed tool"]
    P23["P23 loop: next_ticket(paused)"]
    P25["P25 kinds.choose_tool / pick_tool"]
    P1["P1 agents.run_agent"]
    P20["P20 strategies incl. codex: command, env, classify"]
    P22["P22 kinds.handle_unavailable"]
    D4[("D4 state.json: paused, tickets.*.session.tool")]
  end
  subgraph AOZ["Agent zone (untrusted: agent output + agent input)"]
    E1[/"E1 Agent CLI (claude or codex) and every descendant"/]
    D8[("D8 ticket worktree: commit with trailer")]
  end
  subgraph HOZ["Shared $HOME of the container (operator data, written by agent tools)"]
    D16[("D16 agent tool session store: ~/.codex/sessions, ~/.claude")]
    E6[/"E6 Human's interactive codex / claude session"/]
  end

  D7 -->|"F100 tools list, family, model · operator · ConfigError -> exit 2 / keep previous C"| P8
  P8 -->|"F101 role_tools of every role -> cmd[0] of each listed tool"| P26
  D4 -->|"F102 active providers (s.paused)"| P23
  P23 -->|"F102 choose_tool(role_tools, paused) is None -> wait"| P25
  D4 -->|"F103 st.session.tool of the run's own ticket · membership test only"| P25
  P25 -->|"F104 listed tool name or None · switch logged"| P1
  P1 -->|"F105 tool name"| P20
  P20 -->|"F105 argv: cmd with {prompt}; codex: no session flag, no resume"| P1
  P1 -->|"F106 argv + scrubbed env (same for every tool)"| E1
  E1 -->|"F107 codex session written by codex"| D16
  E6 -->|"F108 interactive sessions"| D16
  D16 -. "F109 never resumed by orch (no resume, no --last, no parsed id)" .-> P1
  E1 -->|"F110 stdout incl. 'session id: …' · untrusted · codex.classify -> quota for one literal, else None"| P20
  P1 -->|"F111 meta.tool = the name orch chose -> note_run"| D4
  P1 -->|"F112 trailer from meta.tool"| D8
  P1 -->|"F113 start line [family/model] · orch status Tools block"| E2
  P22 -->|"F93 s.paused[provider] (ADR-0015)"| D4
```

Trust-boundary crossings that matter:

- **F110 (agent output → quota or nothing).** Codex output crosses into P20. Only the last meaningful line of stdout or of stderr (hook-trace lines `hook: <Event>[ Completed]` and the exact `tokens used` + count footer skipped; nothing before it read) equal to the observed out-of-credits literal becomes `quota` (ADR-0100, amended by beads-orch-vo030); everything else is dropped: no other pattern, no id (REQ-90). Generic rules (REQ-6) still apply.
- **F83 → F93 → F102 → F104 (agent output → tool choice).** The only agent lever on the tool choice is the existing forged pause (AS1). With a list, it no longer makes the ticket wait but moves it to the next listed provider (R-49).
- **F103 (agent-influenceable state → tool choice).** Only a name that is in the role's list can be returned (REQ-85).
- **F107/F108/F109 (shared session store ↔ run).** orch never reads D16 and never asks codex to resume, so neither a human's session nor another ticket's crosses into a run through orch (REQ-90, REQ-91). An agent's own shell can still read D16 (R-48).
- **F100 (config → choice and display).** It fails closed (REQ-83, REQ-84), and family and model never reach a decision (REQ-89).

Data classes: the prompt, the worktree and ticket text are TLP:AMBER project data. They already leave the host to the first tool's vendor. After a switch, **one ticket's data may go to two vendors** (Anthropic, then OpenAI). The operator agrees to that by listing both tools (R-49). D16 holds TLP:AMBER (the human's interactive conversations); no flow carries it into a run. Tool names, family, model and session uuids are TLP:CLEAR. F106 inherits F2's TLP:AMBER environment (agent-tool credentials), which ADR-0016 does not widen: the codex strategy adds no environment.

## Result-without-shell surfaces (ADR-0017)

### Data flow of the result path

At each agent-run call site, the render step (P27) gets `result_path(cwd)` from `run_agent`'s module (P1) for the same `cwd` it later passes to `run_agent` (F114) and fills `$RESULT_PATH` into the role prompt. Only then are the ticket context, and for answers the question and the blocked ticket, read from Beads (D2) and appended (F115); they are never substituted. The call site hands the prompt to P1, which unlinks the path, passes it as `ORCH_RESULT_FILE` and starts the agent (F2). The agent writes the result through `orch-agent result` (F90/F91) or directly with its file tool (F7, now naming `$RESULT_PATH`). P1 reads exactly that path (F8). On `unfinished` or `protocol` the one free rerun carries `CONTINUE_MSG` or `REPAIR_MSG`, formatted with the same path and, for a repair, the parser message of REQ-18 (F116). An agent that writes elsewhere (F117) changes nothing orch reads.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    P27["P27 kinds: render call sites (work, review, answer, plan/replan)"]
    P1["P1 agents.run_agent / _run_once: result_path(cwd), unlink, env, read, one free rerun"]
    D2[("D2 Beads: ticket text, question, blocked ticket")]
  end
  subgraph AOZ["Agent zone (untrusted: agent output + agent input)"]
    E1[/"E1 Agent CLI (with or without a shell)"/]
    D3[(".orch-result.json = D3, at result_path(cwd)")]
    D17[("D17 any other path the agent can write (/tmp copies, wrong dir)")]
  end
  subgraph AIZ["orch code on agent input (trusted code, untrusted arguments)"]
    P2["P2 beads_orch.app.cli.agent result"]
  end

  P1 -->|"F114 RESULT_PATH = str(result_path(cwd)) · CLEAR"| P27
  D2 -->|"F115 ticket context, appended after substitution · AMBER · never substituted"| P27
  P27 -->|"F114 prompt with the absolute path, then ticket context"| P1
  P1 -->|"F2 prompt + env ORCH_RESULT_FILE = the same string"| E1
  E1 -->|"F90 orch-agent result"| P2
  P2 -->|"F91 checked path, validated JSON"| D3
  E1 -.->|"F7 file tool to $RESULT_PATH · unchecked JSON · untrusted"| D3
  D3 -->|"F8 json.loads, known fields only (REQ-18)"| P1
  P1 -->|"F116 rerun: CONTINUE_MSG / REPAIR_MSG(error = parser msg, path = result_path(cwd))"| E1
  E1 -.->|"F117 result or copies written elsewhere · never read by orch"| D17
```

Trust-boundary crossings that matter:

- **F115 (ticket text → prompt).** Agent-input text enters the prompt after substitution, so a `$RESULT_PATH` in it stays literal and cannot change the path in the finish section, the messages, the environment or the read (REQ-94 (c)).
- **F7 → F8 (agent file tool → orch).** Unchanged boundary: the same parse as for every result file (REQ-18). Only the `orch-agent` pre-check (REQ-17) is skipped.
- **F116 (orch → agent, rerun).** Only orch's constants, orch's path and the parser message cross (REQ-70).

Data classes: the path is TLP:CLEAR (a directory layout and a ticket id, both already known to the agent, which runs there). It leaves the host to the tool's vendor inside the prompt, as the prompt's other TLP:AMBER content already does. D3 keeps its classes from F7/F8. D17 may hold a copy of an answer or a summary (TLP:AMBER project data) under the same uid in the same container.

## Send-back-integrity surfaces (ADR-0018)

### Data flow of base sync, send-backs and named gate failures

At the start of a work attempt, the base-sync step (P28) merges the base (D18, F118) into the clean worktree (D8). On a conflict it leaves the merge in progress (F119) and puts the conflict finding with the unmerged paths at the top of the findings (D4, F120), which reach the agent's prompt (F17). The agent (E1) resolves, ignores, stages, commits or aborts the merge (F121). After a `done` run, the post-run checks (P29) read the merge state (F122). On an unresolved merge they fail the attempt (F123). Otherwise they run `commit_all`, compare `HEAD^{tree}` and the base commit with `st["sent_back"]` (F124), and fail an unchanged run (F123). Then they call `ensure_base` (F125). P5 runs the gate (P6). The test-id extractor (P31) reads the failing run's whole output, and on a timeout the output read so far (F126). It returns at most 10 ids (F127), which `run_gate` writes with the output tail into the finding and the history (F123/F128). On a rerun pass, the flaky recorder (P14) writes the ids into the log, the history, the `tests` keyword (E4, F129) and the first line of the flaky note (D2, F130). Before a review run, `process_review` (P15) calls `ensure_base` on the implementer's worktree (F131); the reviewer then runs on that branch (E5, F137). Before the merge gate, `do_merge` (P32) does the same (F132). A conflict in P29, P15 or P32 goes to the send-back helper (P30, F133). P30 counts the send-back against one of two bounds (D7, F134, ADR-0157): a base conflict in `conflict_sendbacks` against `max_conflict_sendbacks` (int ≥ 1, not `bool`, default 3), a red or timed-out merge gate in `sendbacks` against `max_sendbacks`; the counter follows orch's own `ensure_base` result and the merge result's fixed kind. Replans and escalations reset nothing; a human release (`needs-human` removed) renews a counter that has reached its bound. It writes the counter, `sent_back`, the finding and `Sent back: <300>` (D4, F135). At the limit it removes `ready-to-merge` and adds `needs-human` with `send-back limit reached: <first line>` or, at the conflict limit, `conflict send-back limit reached: <first line>` (D2, F136).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    D7[("D7 orch.toml: max_sendbacks, max_conflict_sendbacks (int ≥ 1, default 3)")]
    P5["P5 app.gate.run_gate / _execute_gate: verdict, finding, timeout tail"]
    P14["P14 flaky recorder: log, emit gate_flaky(tests=), flaky_note"]
    P15["P15 kinds.process_review: ensure_base before the reviewer"]
    P28["P28 gitops.sync_with_base(leave_conflict) / ensure_base"]
    P29["P29 kinds.process_work post-run: unresolved merge, commit_all, no-change check"]
    P30["P30 gitops.send_back + needs_human: count, bound, sent_back"]
    P31["P31 services.gate.gate_test_ids: anchored match, charset, ≤ 10"]
    P32["P32 gitops.do_merge: ensure_base before the merge gate"]
    D4[("D4 state.json: sendbacks, sent_back, findings, history")]
    D18[("D18 base branch ref in the shared .git")]
    E4[/"E4 Plugin gate_flaky handlers"/]
  end
  subgraph GZ["Gate zone (untrusted command and code · operator rights)"]
    P6["P6 gate shell process"]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Implementer agent"/]
    E5[/"E5 Reviewer agent"/]
    D8[("D8 worktree: files, index stages, MERGE_HEAD, conflict markers")]
  end
  D2[("D2 Beads DB: ticket labels, flaky-tests ticket")]

  D18 -->|"F118 git merge --no-edit base · merge-base --is-ancestor · CLEAR"| P28
  P28 -->|"F119 conflict left in progress (start of attempt only)"| D8
  P28 -->|"F120 conflict finding: base + unmerged paths · paths untrusted text"| D4
  E1 <-->|"F121 resolve / ignore / git add / commit / abort · untrusted"| D8
  D8 -->|"F122 git ls-files -u; git diff --check HEAD (marker lines only) · untrusted names"| P29
  P29 -->|"F123 fail: base merge not resolved: paths / no change after send-back / gate finding"| D4
  D4 -->|"F124 sent_back {tree, base} · orch-written"| P29
  P29 -->|"F125 ensure_base after commit_all"| P28
  P6 -->|"F126 whole output; on timeout the output read so far · untrusted"| P31
  P31 -->|"F127 ≤ 10 ids, charset-checked · display only"| P5
  P5 -->|"F128 Acceptance gate failed/timed out (cmd). Failing tests: ids. Reproduce with: cmd + tail ≤ 2500"| D4
  P14 -->|"F129 emit(gate_flaky, db, ticket, command, output, tests) · exceptions caught"| E4
  P14 -->|"F130 bd update id --append-notes note (first line ids) · one argv element"| D2
  P15 -->|"F131 ensure_base(implementer worktree) before the reviewer starts"| P28
  P32 -->|"F132 ensure_base before reuse check and merge gate"| P28
  P28 -->|"F133 conflict + paths -> send-back"| P30
  D7 -->|"F134 max_sendbacks, max_conflict_sendbacks · validated int"| P30
  P30 -->|"F135 sendbacks += 1, sent_back, findings, Sent back: why[:300]"| D4
  P30 -->|"F136 at the limit: -ready-to-merge, +needs-human, notify"| D2
  P15 -->|"F137 reviewer runs on a branch that contains the base"| E5
```

Trust-boundary crossings that matter:

- **F121 → F122 (agent-controlled merge state → orch's decision to commit).** Whether orch commits, gates and reviews depends on git's view of a worktree the agent controls (REQ-97).
- **F121 → F122 → P33 (agent-controlled ancestry → the base's history).** The agent can point `MERGE_HEAD` or its branch at another unit's commits; orch's commit and the later merge then carry them as ancestors, which no tree diff shows (R-213, REQ-106 (j), (k)).
- **F124 (stored state replaces a gate).** An orch-written record decides that no gate runs (REQ-100). This is the mirror of ADR-0013's `gate_ok` reuse, and it fails closed: a match means "failed", not "passed".
- **F126 → F127 → F128/F129/F130 (untrusted gate output → text in orch's records).** The ids cross into the finding, the history, the next prompt, the log, a plugin argument and another ticket's notes (REQ-95, REQ-51, REQ-52).
- **F120/F123 (agent-chosen file names → the next prompt).** Path names cross as text.
- **F133 → F135/F136 (send-back → bound).** Every path that sends a ticket back must cross P30, or the bound is void (REQ-99).

Data classes: ids, paths, the base name and the send-back count are TLP:CLEAR (project file and test names). The timeout tail is gate output and may hold parts of the inherited environment (TLP:AMBER at most). That output already reaches the history on a failure (G31). It now also reaches it on a timeout.

## Change-integration surfaces (ADR-0019)

### Data flow of merges, integration branches and the change merge

The naming step (P34) reads the folder name (D10, F138) and the keys (D7, F139). It writes the integration fields of the record (D4, F140), creates the integration branch from the base (D19, F141), or blocks the change with `needs-human` on the epic (D2, F142). Since beads-orch-cx32s.4, P34 also reads the current bd parent chain and the `change:` label of an open ticket (D2, F627) and records the ticket as a member of the change they name (D4, F140); `ticket_base` and `do_merge` take the ticket's branch base and merge target from that membership. Before a member's worktree, before a member's merge and before the change merge, `sync_integration` (P35) checks whether the base (D18) is contained (F143). If not, it merges the base in the temporary worktree (D21, F144) and publishes the result through P33 (F145). On a conflict it aborts and writes `rec["conflict"]` (D4, F146) and `needs-human` with the paths on the epic (D2, F147). The loop (P37) reads `conflict`/`blocked` (F148) and skips members in dispatch and merge. To merge, P33 (`adapters.git.GitVcs` in `adapters/git.py`, the single mover of branch refs) reads the head and the tree of the branch to merge (D22 or D19, F149), creates the merge commit, reads the checkouts of the target (D20, F151), and moves the target ref by compare-and-swap (D18 or D19, F150) or by a clean fast-forward of that checkout (D20, F152). For the change merge, the operator approves the epic (E2, F153; `require_approval` from D7, F156). P36 runs the full merge gate on the pinned integration head in D21 through P5/P6 (F154), merges through P33, then deletes the integration branch and closes the epic (F155).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: orch approve epic, manual base merge into feature/x"/]
    D7[("D7 orch.toml: integration_branches, branch_prefixes.feature, require_approval")]
    D4[("D4 state.json: s.specs records — integration, integration_branch, conflict, blocked, change_merge")]
    D18[("D18 refs/heads/base in the shared .git")]
    D19[("D19 refs/heads/prefix/name — integration branch (content reviewed, not approved)")]
    D20[("D20 Human working copies: main checkout, other worktrees (not owned by orch)")]
    D21[("D21 wt_root/db/_change-name — orch-owned detached worktree")]
    P5["P5 app.gate.run_gate(merge=True)"]
    P33["P33 adapters.git.GitVcs.merge_into / move_branch / checkouts / movable"]
    P34["P34 gitops.integration_branch / ensure_integration / change_of / ticket_base / adopt_member / reconcile_members"]
    P35["P35 gitops.sync_integration / check_changes"]
    P36["P36 change merge: specs.sync_specs trigger, merge_or_hold, do_merge(epic), route_merge_failure"]
    P37["P37 loop.next_ticket / _merge_pending_ready: hold and wait kinds"]
  end
  subgraph RRZ["Reviewed repo content (trusted as far as review goes)"]
    D10[("D10 change folder: last path component")]
  end
  subgraph GZ["Gate zone (untrusted command and code · operator rights)"]
    P6["P6 gate shell process"]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    D22[("D22 ticket branch ref and tree (agent commits, reviewed, gated)")]
  end
  D2[("D2 Beads DB: epic labels, notes, close reason; ticket parent and change: label (agent-writable)")]

  D10 -->|"F138 folder name · reviewed text · CLEAR"| P34
  D7 -->|"F139 integration_branches (bool), feature prefix"| P34
  P34 -->|"F140 integration, integration_branch, blocked"| D4
  D2 -->|"F627 bd parent chain (bd show per hop, ≤ 256) and change: label of an open ticket → record tickets (D4) and merge target · untrusted ids and label text · CLEAR"| P34
  P34 -->|"F141 git branch name refs/heads/base (after check-ref-format, no leading -)"| D19
  P34 -->|"F142 invalid / foreign name → needs-human on epic"| D2
  D18 -->|"F143 merge-base --is-ancestor refs/heads/base refs/heads/name"| P35
  P35 <-->|"F144 worktree add --detach; merge --no-edit refs/heads/base; merge --abort; worktree remove"| D21
  P35 -->|"F145 move_branch(name, new, old)"| P33
  P35 -->|"F146 rec.conflict = paths · untrusted names as text"| D4
  P35 -->|"F147 needs-human on epic with paths · notify"| D2
  D4 -->|"F148 conflict / blocked / change_merge → skip members, wait kind change"| P37
  D22 -->|"F149 rev-parse refs/heads/branch, ^{tree} · AMBER code"| P33
  P33 -->|"F150 commit-tree; update-ref refs/heads/target new old (CAS) · base or integration only"| D18
  P33 -->|"F150 update-ref (CAS)"| D19
  D20 -->|"F151 worktree list --porcelain; status --porcelain --untracked-files=no (read)"| P33
  P33 -->|"F152 merge --ff-only new · only the one clean checkout of the target"| D20
  E2 -->|"F153 orch approve epic"| P36
  D7 -->|"F156 require_approval"| P36
  P36 -->|"F154 full merge gate on the pinned integration head in D21"| P5
  P5 --> P6
  P36 -->|"F155 git branch -D name after success; close epic: Change merged into base"| D2
  P36 -->|"merge_into(integration, base)"| P33
```

Trust-boundary crossings that matter:

- **F149 → F150 (agent-written branch content → a base or integration ref).** Only after review and the merge gate; into the base only under the approval rules (REQ-101, REQ-106).
- **F151/F152 (orch → the human's working copies).** The only write into a working copy orch does not own is the clean fast-forward (REQ-103).
- **F138 → F141 (reviewed folder name → a git argument and a path).** Checked before any git call that names it (REQ-104).
- **F146/F147 (git conflict paths → state, labels and the notification channel).** Text only (REQ-105; R-55 class).
- **F148 (state → dispatch and merge decisions).** The hold must cover every member path (REQ-105).
- **F627 (agent-writable bd parent chain and `change:` label → change membership; beads-orch-cx32s.4, assessed by beads-orch-cx32s.7).** `gitops.adopt_member` (called from `ticket_base` and, for every open ticket, from `reconcile_members` in `sync_specs`) walks the current bd parent chain of a ticket with one `bd show` per hop up to the nearest change epic (else reads a `change:<name>` label) and moves the ticket into that record's `tickets` (D4, through F140's writer), removing it from the record that listed it before; `do_merge` recomputes a member's merge target from it. Any agent with `bd` can set both fields on any open ticket, so this crossing decides the merge target and the approval skip of REQ-106 from untrusted D2 data. Ids are compared as strings and never become arguments other than the one `bd show <id>` argv element (REQ-38); the base branch is reached only through the change merge under the approval rules (REQ-106) on a decision that reads every record ticket (REQ-131 (c)); a ticket that carries another open change's commits is refused at review and merge (REQ-106 (j)). STRIDE CI24, CI25; risk R-220.
- **D2 → P36 (a keyed Beads row → the change record's security review; ADR-0165, beads-orch-gu8ff.19).** `specs.sync_specs` files the change security review and its fix-planning ticket with `ensure_ticket`, whose orch-keys (`security-review:<db>:<key>:<round>`, `security-fixes:<db>:<key>:<round>`) are predictable; a row found by the key is agent-writable D2 data, so its status, parent, title and labels are checked before the record stores it (R-214, REQ-248 (f)). No new id: the flow is P36's existing read of D2.

Data classes: ref names, folder names, commit ids and conflict paths are TLP:CLEAR. The trees that are merged and gated are project code (TLP:AMBER at most), as for every merge today. The notification carries paths only.

## Flow-order surfaces (ADR-0021)

### Data flow of dispatch order, expedite and the status report

The operator (E2) runs `orch expedite` or `unexpedite` with a ticket id or a change name (F157). The expedite command (P38) checks the argument. For a ticket it reads the ticket with `bd show <id>` (D2, F158). For a change it checks that the folder (D10, F159) is a directory inside the repo's `openspec/changes`. Only then does it load and save `s["expedited"]` under the state lock (D4, F160). At the start of a pass, the prune step (P40) reads the open rows of databases with a ticket mark and the folders of change marks (F165), then saves the kept marks only when one was removed (F166). The dispatcher's order step (P39) reads the dispatchable rows (D2, F161), the stage and mark inputs from state (D4, F162) and `wip_limit` (D7, F163). It returns one row and logs a WIP hold once (E2, F164). The config check (P42) validates `wip_limit` at load and reload (D7, F169). The status report (P41) reads questions, reviews, work packages, the running marker and the marks from state (F167), plus titles, labels and `updated_at` from Beads (F168). It prints them to the operator's terminal (F170). Agents (E1) write titles and labels with `bd` (F171) and question text through `orch-agent ask` (F172). Their shell can also run `orch expedite` or write `state.json` (F173, the R-35 class).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: orch expedite / unexpedite, orch status, terminal"/]
    D7[("D7 orch.toml: [general] wip_limit")]
    D4[("D4 state.json: expedited, tickets (attempts, review_rounds, sendbacks, branch), specs, reviews, wps, questions, runs")]
    P38["P38 cli.cmd_expedite / cmd_unexpedite: id and change-name checks, find_db"]
    P39["P39 loop.next_ticket (reads runs of D4): dispatchable → flow.order (expedite_rank, stage, wip)"]
    P40["P40 loop.run: flow.prune after check_changes"]
    P41["P41 cli.cmd_status: pipeline, WIP, expedited, waiting sections, flow.one_line"]
    P42["P42 config._check_general: wip_limit (load and reload)"]
  end
  subgraph RRZ["Reviewed repo content (trusted as far as review goes)"]
    D10[("D10 openspec/changes/name folder")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI with a shell (operator uid)"/]
  end
  D2[("D2 Beads DB: ready rows, open issues, labels, titles, parent, updated_at")]

  E2 -->|"F157 ticket id / --change NAME / --repo · operator input, may be copied from agent text · CLEAR"| P38
  P38 -->|"F158 bd show id (read only, one argv element, after the id check)"| D2
  P38 -->|"F159 is_dir + resolve() parent == openspec/changes (read)"| D10
  P38 <-->|"F160 load_state / save_state(expedited) under state.lock · nothing on a failed check"| D4
  D2 -->|"F161 bd ready rows, open_issues, labels · titles untrusted"| P39
  D4 -->|"F162 stage inputs and marks · orch-written · .get() only"| P39
  D7 -->|"F163 wip_limit · validated int ≥ 0"| P39
  P39 -->|"F164 log: new work waits: <w> in review or merge, <n> new running, wip_limit <l> (once per set)"| E2
  D2 -->|"F165 open_issues of dbs with a ticket mark; folder exists"| P40
  P40 -->|"F166 kept marks; save only when one was removed; log per removed mark"| D4
  D4 -->|"F167 questions (agent text), reviews, wps, runs, expedited"| P41
  D2 -->|"F168 titles (agent text), labels, updated_at"| P41
  D7 -->|"F169 wip_limit raw value → ConfigError, exit 2 / reload keeps old"| P42
  P41 -->|"F170 terminal lines; agent text via one_line (first line, non-printables → ?, ≤ 80)"| E2
  E1 -->|"F171 bd create/update: titles, labels, children · untrusted"| D2
  E1 -->|"F172 orch-agent ask: question text, blocks · untrusted"| D4
  E1 -. "F173 contract breach: orch expedite from the agent's shell, or a direct state.json write (R-35 class)" .-> D4
```

Trust-boundary crossings that matter:

- **F157 → F158/F159 (text copied from agent output → a `bd` argument and a path).** Checked before any `bd` call or filesystem access, and nothing is stored on failure (REQ-107).
- **F160/F166 (orch → its own state only).** Expedite, prune, order and status never write to Beads (REQ-108).
- **F161/F162 → P39 (agent-writable rows and orch's state → dispatch order).** The order only reorders rows that passed every filter (REQ-108 (d)).
- **F167/F168 → F170 (agent text → the operator's terminal).** Text only, one line, printable (REQ-110).
- **F169 (config → loop availability).** An invalid `wip_limit` fails closed before any `bd` write (REQ-109).

Data classes: ticket ids, change names, question ids, answerers, counts and ages are TLP:CLEAR. Titles and question text are project text (TLP:CLEAR to AMBER at most), as in `orch questions` today.

## Run-journal surfaces (ADR-0022)

### Data flow of the run journal, usage capture and the read commands

After each `_run_once` (P1, `agents.run_agent`), orch passes the session id, `cwd` and the run window (F175) to the usage step (P44: `agents._strategy_call` → the strategy's `transcript`/`usage`). The agent tool (E1) has written its records to D16 (F174), and a human's interactive sessions may share it (F108). P44 names the file (F176) and reads it through `read_jsonl` (F177). A plugin strategy (E7) may supply both methods (F178). P44 hands a checked path and the `clean_usage` dict (F179) to the journal writer (P43), together with orch's run metadata (F180). The gate step (P45, `run_gate`'s `report`) hands one gate line per execution to P43 (F181) and prints the console lines (F182). P43 appends one line to D23 under the state lock (F183). `orch logs` (P46) reads D23 (F184), prints one log file of D24 after the path check (F187), and shows the listing, the log text and the transcript path on the terminal (F188). `orch metrics` (P47) reads D23 (F185). For non-hierarchical ids it calls `bd show` (D2, F189; amended by ADR-0039: one `bd list --all --limit 0 --json` per repo, ids only looked up in the map) and reads `s["specs"]` labels (D4, F190). It prints tables (F191) and writes CSV files into D25 (F192), which a spreadsheet (E8) opens (F193). The stats script (P49) reads D23 (F186). The config check (P48) validates `journal` (D7, F194). The operator gives the command arguments (F196). Agents can also write D23 and D24 directly from their shell (F195, a contract breach of the R-35 class).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: orch logs, orch metrics, console, terminal"/]
    E7[/"E7 Plugin strategy (operator-installed, hooks.STRATEGIES)"/]
    E8[/"E8 Spreadsheet application opening metrics-*.csv"/]
    D4[("D4 state.json + state.lock: specs records (folder, epic)")]
    D7[("D7 orch.toml: [general] journal, tools, roles, test_command, gate_rerun")]
    D23[("D23 data_dir/runs.jsonl: agent and gate lines, mode 0600")]
    D24[("D24 data_dir/logs/*.log: final stdout/stderr per run")]
    D25[("D25 --csv DIR: metrics-{change,ticket,role,tool,day}.csv")]
    P1["P1 agents.run_agent / _run_once"]
    P43["P43 journal.append / append_agent / append_gate: ASCII JSON, state_lock, O_APPEND, one write"]
    P44["P44 agents._strategy_call → Strategy.transcript / usage → read_jsonl → journal.clean_usage"]
    P45["P45 app.gate.run_gate report callback (GateRun)"]
    P46["P46 cli.cmd_logs: listing, log-path rule, printable filter"]
    P47["P47 cli.cmd_metrics: summarize, _change_of, CSV writer"]
    P48["P48 config._check_general: journal (bool)"]
    P49["P49 scripts/orch_stats.py (developer script)"]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI with a shell (operator uid)"/]
    E6[/"E6 Human's interactive agent sessions"/]
    D16[("D16 agent tool session store: ~/.claude/projects/slug/session.jsonl, ~/.codex/sessions/YYYY/MM/DD/*.jsonl")]
  end
  D2[("D2 Beads DB: parent of a ticket")]

  E1 -->|"F174 transcript / session records, partly model output; planted files, FIFOs, symlinks · untrusted · AMBER"| D16
  E6 -->|"F108 interactive sessions · AMBER"| D16
  P1 -->|"F175 session id, cwd, start/end window · orch-owned"| P44
  D16 -->|"F176 transcript(): Claude path by slug + is_file; Codex first line of files in ≤ 4 date dirs · untrusted names and timestamps"| P44
  D16 -->|"F177 usage(): read_jsonl ≤ 50 MiB, ≤ 1 MiB per line, known fields only · untrusted"| P44
  E7 <-->|"F178 plugin transcript()/usage(): Path / dict or an exception · contained"| P44
  P44 -->|"F179 checked Path or None; clean_usage dict (6 keys, ints ≥ 0, ≤ 10 models ≤ 100 chars) · CLEAR"| P43
  P1 -->|"F180 ids, role, kind, tool, times, exit, class, status word, log path · AMBER (paths)"| P43
  P45 -->|"F181 stage, command ≤ 2000 chars (gate command, agent-influenced), times, outcome, flaky · AMBER"| P43
  P45 -->|"F182 console: gate started / passed in n s"| E2
  P43 -->|"F183 one ASCII JSON line under state.lock, O_APPEND, one os.write · never raises"| D23
  D23 -->|"F184 read: skip rules, fields re-checked"| P46
  D23 -->|"F185 read: skip rules, fields re-checked"| P47
  D23 -->|"F186 read: skip rules, match by log file name"| P49
  D24 -->|"F187 log text after resolve() inside C.logs, regular file, last 5 MiB · untrusted agent output"| P46
  P46 -->|"F188 listing, log text, Transcript: path · non-printables → ?"| E2
  P47 -->|"F189 bd list --all per repo, fixed args (ADR-0039; read only, after id and repo checks, one per repo)"| D2
  D4 -->|"F190 specs records: folder label of an epic"| P47
  P47 -->|"F191 tables and Total line · names via printable filter"| E2
  P47 -->|"F192 five fixed file names, overwritten, formula guard"| D25
  D25 -->|"F193 CSV cells · formula-guarded"| E8
  D7 -->|"F194 journal raw value → ConfigError, exit 2 / reload keeps old"| P48
  E2 -->|"F196 ticket, --repo, --last / --run N, --since, --csv DIR · operator"| P46
  E2 -->|"F196"| P47
  E1 -. "F195 contract breach: direct write of runs.jsonl or files in logs/ from the agent's shell (R-35 class)" .-> D23
  E1 -. "F195" .-> D24
```

Trust-boundary crossings that matter:

- **F174 → F176/F177 (agent zone → orch's process).** Bounded, regular-file-only, exception-free reads. Only counts, model names and a path cross (REQ-114, REQ-113).
- **F178 (plugin code → the loop).** Exceptions are caught and results type-checked. Neither the run's outcome nor the loop depends on them (REQ-113).
- **F180/F181 → F183 (untrusted words and the gate command → a file orch reads back).** One ASCII line each. No prompt, output or environment value is written (REQ-111). Nothing read back becomes a command or a decision (REQ-112).
- **F184/F187 → F188 and F185 → F191 (journal fields and agent output → the operator's terminal).** Paths are confined to `C.logs`, and text is printable only (REQ-115, REQ-116).
- **F185 → F189 (journal strings → a `bd` argument)** and **F192 → F193 (journal strings → spreadsheet formulas).** Ids are checked before any `bd` call, and cells are guarded (REQ-117). (amended by ADR-0039) F189 no longer carries a journal string: `specs.change_group` runs one `bd list --all --limit 0 --json` with fixed arguments per configured repo, the first time an undotted, checked id of that repo needs it, and only looks journal ids up in the resulting ticket → parent map. The id check decides which ids are looked up; the repo only selects a configured database. The map lives for one invocation (REQ-117, REQ-234, REQ-235).

Data classes: usage counts, durations, outcomes, ticket ids, tool and role names are TLP:CLEAR. The journal as a whole is **TLP:AMBER** (internal): it holds home-directory paths and gate commands, which may carry whatever the operator put into `test_command`. Transcripts and log content are TLP:AMBER (full prompts, code and tool output, a human's interactive sessions). orch never copies them into the journal.

## Orch-doctor trust surfaces (ADR-0023)

### Data flow of `orch doctor`, preflight and completion

The operator (E2) starts `orch doctor` (P56, F197). P56 loads `orch.toml` (D7), the plugins and the strategies (F198) and applies the agent-run refusal for `--gate`/`--live`. It hands the context to the registry (P50, F200). P50 calls each check and plugin checks (E10, F199), and prints cleaned lines (F201). The install check (P51) walks `PATH` and reads files in D26 (F202), and runs `orch --version` of the candidates (E9, F203). The program and tool probes (P52) run fixed argument lists against E9 (F204). The repo checks (P53) run `git rev-parse` against the repos (D18, F205) and `bd list --limit 1` against each Beads database (D2, F206). With `--gate`, P54 reads the gate keys (F208) and starts the gate shell (P6) in a fresh temporary directory (D27, F207, F212), and gets back only an exit code and the setup flag (F209). With `--live`, P55 starts each agent tool (E1) with the constant prompt in a fresh temporary directory (F210, F212), and reads only the exit code, `OK` and a class word back (F211). An agent's shell can run `orch doctor` too (F226). Preflight (P7, at `orch run` and `orch approve`) runs only `programs` and `gate-shell` through P50 (F213) and prints its failures and exits 2 (F214).

`orch completion bash` (P57, F215) prints the completion script, which the operator's bash (E11) sources (F216). On Tab, the argcomplete loader functions (P59, inside E11) run `orch` with `_ARGCOMPLETE` set, and the completer of the argument under the cursor (P58, F217, ADR-0077) answers. P58 finds `orch.toml` through `$ORCH_CONFIG` or the upward search, which may hit an agent worktree's copy (D30, F218). It reads question ids (D13, F219), pause entries (D4, F220), `ready-to-merge` ids through `bd list` (D2, F221), change folder names (D29, F222), and reads or writes one cache file per `bd`-backed kind (D28, F223). It returns candidates that pass the word rule (F224). argcomplete escapes them for the shell and puts them onto the command line (F225); zsh and fish also show a cleaned title. Agents write ticket ids and questions by design, and can write question files, the cache and their worktree's `orch.toml` from their shell (F227, F228).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: orch doctor, orch completion bash, orch run / approve"/]
    E9[/"E9 Programs on PATH: git, bd, openspec, claude, codex, orch candidates (operator-installed, untrusted output shape)"/]
    E10[/"E10 Plugin check (operator-installed, doctor.register)"/]
    E11[/"E11 Operator's interactive bash (sourced completion script)"/]
    D7[("D7 orch.toml: gate_setup, gate commands, gate_shell, tools, roles, repos, plugins")]
    D18[("D18 repo checkouts and base branch refs")]
    D26[("D26 PATH directories: orch candidates, shebang lines, bin/../lib/python3*/site-packages/beads_orch-*.dist-info/direct_url.json")]
    D27[("D27 system temp dirs: orch-doctor-gate-*, orch-doctor-live-*, gate-shell probe dir (mkdtemp 0700, removed)")]
    D29[("D29 repo_path/openspec/changes/ folder names")]
    P6["P6 gate shell (gate_shell, default bash -lc) via adapters.gate.stage_run"]
    P7["P7 preflight.check / shell_check: only programs, gate-shell"]
    P50["P50 doctor.run: registry, containment, _clean (non-printables → ?, cut 300/200)"]
    P51["P51 install check: PATH walk, orch --version, shebang, direct_url_editable"]
    P52["P52 git / bd / openspec / tool probes: fixed argv, version_of, fixed words"]
    P53["P53 repo / beads-db / roots / config / python / windows-path checks"]
    P54["P54 gate check (--gate): _first_program, adapters.gate.probe_gate"]
    P55["P55 live check (--live): LIVE_PROMPT, s.command, classify"]
    P56["P56 cli.cmd_doctor: load, agent-run refusal, --list / --only, print, exit 0/1/2"]
    P57["P57 cli.cmd_completion (orch completion bash|zsh|fish): static loader"]
    P58["P58 argcomplete completers (cli.py, one per argument kind): read-only sources, word rule, silent"]
    P59["P59 argcomplete loader functions (bash, zsh, fish): static, run only orch, no eval of a value"]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI (claude, codex) with a shell (operator uid)"/]
    D2[("D2 Beads DBs: ticket ids, labels, titles (agent-written)")]
    D4[("D4 state.json: paused entries")]
    D13[("D13 data_dir/questions/*.json: question ids")]
    D28[("D28 data_dir/completion-<kind>.json (per-kind caches: v, config, time, ids ≤ 1000)")]
    D30[("D30 an agent worktree's orch.toml (self-hosted repo)")]
  end

  E2 -->|"F197 doctor flags, --only NAME, --config · operator"| P56
  D7 -->|"F198 C.load, load_plugins, validate_strategies → Context or config_error"| P56
  P56 -->|"F200 run(ctx, only, deep, live, report)"| P50
  E10 <-->|"F199 fn(ctx) → list[Result] or an exception · contained"| P50
  P50 -->|"F201 status label message — hint · printable, cut; summary; exit 1 on fail · AMBER (paths)"| E2
  P50 --> P51
  P50 --> P52
  P50 --> P53
  P50 --> P54
  P50 --> P55
  D26 -->|"F202 ≤ 20 absolute candidates; shebang ≤ 512 B; direct_url.json ≤ 10 × 64 KiB · parsed as data"| P51
  P51 <-->|"F203 [candidate, --version] ≤ 6 runs, 10 s, cwd tmp → ^orch (\\S{1,60})$ only"| E9
  P52 <-->|"F204 git --version, bd version, openspec --version, [path, *version_argv], [path, --help], [path, *login_argv] · 10 s → exit code, version, fixed word"| E9
  P53 <-->|"F205 git rev-parse (work tree, refs/heads/base) · read only"| D18
  P53 <-->|"F206 bd list --limit 1 --json · shape only; titles never printed"| D2
  D7 -->|"F208 gate_setup, test_command, attempt_test_command, gate_rerun, gate_shell · operator"| P54
  P54 -->|"F207 gate_script(gate_setup, command -v 'prog' >/dev/null) · prog from orch.toml, pattern + shlex.quote"| P6
  P6 -->|"F209 (rc or None, setup_failed); output dropped"| P54
  P55 -->|"F210 s.command(cmd, 'Reply with OK.', uuid4, resume=False), user env, 120 s, group kill · costs tokens"| E1
  E1 -->|"F211 exit code, stdout ≤ 64 KiB → \\bOK\\b, classify → quota / network · never printed · untrusted"| P55
  P54 -->|"F212 mkdtemp, removed afterwards"| D27
  P55 -->|"F212"| D27
  P6 --- D27
  E2 -->|"F213 orch run / approve"| P7
  P7 -->|"F213 only=(programs, gate-shell)"| P50
  P7 -->|"F214 preflight: msg (fail lines), exit 2"| E2
  E2 -->|"F215 orch completion bash|zsh|fish"| P57
  P57 -->|"F216 argcomplete loader: no eval of a value; static words ^-{0,2}[A-Za-z0-9][A-Za-z0-9_.-]*$"| E11
  E11 --- P59
  P59 -->|"F217 orch with _ARGCOMPLETE set (Tab); the completer of the argument under the cursor; cwd = shell's cwd"| P58
  D7 -->|"F218 find_config: $ORCH_CONFIG or upward search · no plugins"| P58
  D30 -->|"F218 the same search inside an agent worktree · untrusted"| P58
  D13 -->|"F219 open question ids"| P58
  D4 -->|"F220 paused providers"| P58
  D2 -->|"F221 bd list per repo → ticket ids (per-kind cache miss only)"| P58
  D29 -->|"F222 folder names, ADR-0021 name rule"| P58
  P58 <-->|"F223 per-kind cache completion-<kind>.json: read ≤ 1 MiB, checked; write O_EXCL 0600 tmp + os.replace, existing dir only"| D28
  P58 -->|"F224 candidates (word rule; titles cleaned): str, ≤ 200 chars, printable · agent-influenced ids · CLEAR"| P59
  P59 -->|"F225 argcomplete output: values escaped for the shell, ids only → the command line"| E11
  E1 -. "F226 agent's shell runs orch doctor (plain allowed; --gate / --live refused)" .-> P56
  E1 -. "F227 ticket ids (by design); question files and the cache from the shell (R-35 class)" .-> D2
  E1 -. "F227" .-> D13
  E1 -. "F227" .-> D28
  E1 -. "F228 edits its worktree's orch.toml" .-> D30
```

Trust-boundary crossings that matter:

- **F203, F204, F206 (program output → orch's process).** Only an exit code, a bounded version match, a fixed word or a JSON shape crosses. Nothing is printed, stored or passed on (REQ-120).
- **F199 (plugin code → the registry) and F213 (registry → `orch run`).** Exceptions and malformed results become `fail` lines. Plugin checks never run in preflight, and preflight fails closed (REQ-118, REQ-119).
- **F207 (configuration → the gate shell).** Only commands from `orch.toml`, only their first program, quoted, in a temporary checkout of the base branch, never a ticket's gate command (REQ-121).
- **F210/F211 (constant → agent tool → orch).** No untrusted text goes into the prompt, and no answer text comes out (REQ-122).
- **F219–F225 (agent-influenced ids → the operator's interactive shell).** Values are filtered, printed literally, never evaluated and escaped by argcomplete (REQ-124, REQ-125).
- **F218 (an agent worktree's `orch.toml` → the completers).** No plugin load, no gate shell, no tool, only `bd list` (REQ-125 (a), (e)).

Data classes: versions, check names, ticket and question ids, provider and change names are TLP:CLEAR. Doctor's output is **TLP:AMBER** (internal): it shows paths of the home directory, worktree and snapshot roots, tool paths and login state. Login-status and `--help` output may hold an account name or e-mail (TLP:AMBER). It is never printed or stored. `--live` answers are TLP:CLEAR by construction (a constant prompt in an empty directory) and are never printed either.

## Approval-policy surfaces (ADR-0024)

### Data flow of the approval decision and the review summary

The operator (E2) edits `orch.toml` (D7). Config load and reload (P8) validate the mode, the table and the summary role (F229) and stop with exit 2 before any `bd` write, or keep the previous configuration on reload (F230). `merge_or_hold` (P63) builds the unit from orch's own records (F232) and calls `evaluate` (P62). In mode `true` or `false` P62 returns at once. Under `"policy"` P62 reads the policy only from the loaded configuration through P60 (F231). If the unit has no valid stored decision for the current fingerprint (D4, F238), P62 calls `inputs` (P61). P61 resolves the tip of the unit's branch (D22 or D19) and the base (D18) to commit ids and reads `git diff --numstat` between them (F233, F234). It reads the labels of the unit's tickets from Beads (D2, F235) and the counters from state (D4, F236). P62 decides (F237), stores the decision (F238) and returns it to P63 (F239). For "human", P63 adds `ready-to-merge` (D2, F240), logs (D32, F258) and marks the summary `pending` (D4, F243), or notifies at once (E4, F251). For "automatic", P63 calls `do_merge` (P32), which gates and merges the head through `merge_into` (P33) into the base (D18, F241). The loop's `_merge_pending_ready` (P64) reads waiting units and stored decisions (F242), skips sticky "human" units, and decides the rest through P63. The summary step (P65) reads pending entries (F244), creates the detached summary clone (D31, F245), runs the summary tool (E1) with the bundled prompt and the untrusted diff (F246), and reads back `status` and `summary` from the result file (D3, F247, F248). It stores the outcome (D4, F249), adds the Beads comment (D2, F250) and sends the notification (E4, F251). `orch status` and `orch pending` (P66) read the decision and the summary from D4 and print them cleaned (F252). `orch approve` (E2, F253) merges a held unit through P32. Agents can change labels with `bd` (F254), which the run guard (P1) restores only on the run's own ticket (F255). They can commit to their branch, including an `orch.toml` there (F257), and an agent's shell can write `state.json` (F256, R-35 class). The flaky recorder (P14) increments `flaky_gates` (F259). Under `"policy"`, orch copies the configured labels it reads from Beads into the ticket entry's `policy_labels_seen` (ADR-0024 amendment A1, A2): the run guard (P1) after each successful snapshot of the run's own ticket (F260), and `evaluate` (P62) for every ticket of the unit after `inputs` succeeded (F261). P61 reads these lists back for every ticket of the unit, shape-checked, and adds them to the Beads labels (F262).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml, orch status, orch pending, orch approve"/]
    E4[/"E4 Notification channel (ntfy URL or notify hook) · external service"/]
    D7[("D7 loaded orch.toml: require_approval, repos.db.approval, adr_dir, security_dir, schemas_dir, roles.summary")]
    D4[("D4 state.json ticket entries: approval, approval_summary, flaky_gates, review_rounds, sendbacks, branch, policy_labels_seen")]
    D18[("D18 refs/heads/base in the shared .git")]
    D19[("D19 integration branch ref (content reviewed, not approved)")]
    D32[("D32 orch log: decision, merged automatically, summary lines")]
    P1["P1 agents.run_agent: guarded_state snapshot and restore (incl. policy labels), approval.note_seen"]
    P8["P8 Config.load / reload_if_changed: _check_approval, _check_summary_role"]
    P14["P14 app.gate.record_flaky: flaky_gates += 1"]
    P32["P32 gitops.do_merge / _merge_change: ensure_base, gate, pin head"]
    P33["P33 adapters.git.GitVcs.merge_into / move_branch"]
    P60["P60 approval.mode / policy: from C only"]
    P61["P61 approval.inputs / _numstat: rev-parse, merge-base, diff --numstat -z, labels, counters"]
    P62["P62 approval.evaluate / decide / fingerprint / stored: pure decision, sticky human, fail closed"]
    P63["P63 gitops.merge_unit / hold_for_approval / merge_or_hold"]
    P64["P64 loop._merge_pending_ready: sticky skip, decide undecided units"]
    P65["P65 loop._summarize_waiting / kinds.summarize / gitops.summary_worktree / beads.comment_add"]
    P66["P66 cli._inflight_lines / cmd_pending / notification text: decision_text, clean"]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI: summary tool (read-only by template); planners, workers, reviewers with bd"/]
    D2[("D2 Beads DB: labels (agent-writable), ready-to-merge, review summary comment")]
    D22[("D22 ticket branch ref and tree (agent commits, reviewed, gated)")]
    D31[("D31 wt_root/db/_summary-tid: detached throwaway clone of the decided tip (shared objects, own refs, no remote), removed after the run")]
    D3[("D3 .orch-result.json in D31: status, summary")]
  end

  E2 -->|"F229 orch.toml edit · operator"| D7
  D7 -->|"F229 require_approval, approval table, roles.summary"| P8
  P8 -->|"F230 ConfigError → exit 2 before any bd write; reload keeps the old config"| E2
  P8 -->|"F231 validated mode and Policy"| P60
  P60 --> P62
  P63 -->|"F232 Unit: db, id, kind, branch, tickets (orch records only)"| P62
  D22 -->|"F233 rev-parse refs/heads/branch^{commit}; diff --numstat -z --no-renames mb tip · paths as data · CLEAR"| P61
  D19 -->|"F233 the same for a change"| P61
  D18 -->|"F234 rev-parse refs/heads/base; merge-base"| P61
  D2 -->|"F235 labels of the unit's tickets (issue, all_issues) · agent-influenced"| P61
  D4 -->|"F236 review_rounds, sendbacks, flaky_gates · orch-written ints"| P61
  P61 -->|"F237 Inputs or InputsError"| P62
  P62 <-->|"F238 approval entry: read (v 1, shape-checked), write on a new decision"| D4
  P62 -->|"F239 Decision: human, score, rules, contributions"| P63
  P63 -->|"F240 ready-to-merge"| D2
  P63 -->|"F241 automatic: do_merge, head bound to the decided tip"| P32
  P32 --> P33
  P33 -->|"F241 update-ref CAS"| D18
  D4 <-->|"F242 stored decision, sticky human"| P64
  D2 -->|"F242 open ready-to-merge units"| P64
  P64 -->|"F242 undecided units"| P63
  P63 -->|"F243 approval_summary pending, tip"| D4
  D4 -->|"F244 pending entries; unit still waiting, same tip"| P65
  P65 <-->|"F245 clone --shared --no-checkout; remote remove origin; checkout --detach tip; fetch refs/heads/* into the clone only; rmtree"| D31
  P65 -->|"F246 summary.md with DIFF, DIFF_STAT, UNIT_TICKETS (untrusted) and DECISION · AMBER code"| E1
  E1 -->|"F247 writes the result file"| D3
  D3 -->|"F248 status, summary only · untrusted · clean, cut 4000"| P65
  P65 -->|"F249 approval_summary done, failed or skipped with reason"| D4
  P65 -->|"F250 bd comments add tid body (argv, fixed prefix)"| D2
  P65 -->|"F251 title, decision line, 3 summary lines x 200 chars · AMBER to an external service"| E4
  P63 -->|"F251 skipped summary: notify at the hold"| E4
  D4 -->|"F252 decision and summary"| P66
  P66 -->|"F252 cleaned, labelled agent-written"| E2
  E2 -->|"F253 orch approve unit (overrides the policy)"| P32
  E1 -. "F254 bd label add / remove on any ticket of its database" .-> D2
  P1 <-->|"F255 snapshot and restore of the run's own ticket"| D2
  E1 -. "F256 same-uid write of state.json (R-35 class)" .-> D4
  E1 -. "F257 commits, incl. an orch.toml in the branch (data in the diff only)" .-> D22
  P62 -->|"F258 waiting line, merged automatically line"| D32
  P65 -->|"F258 summary done, failed, skipped"| D32
  P14 -->|"F259 flaky_gates += 1"| D4
  P1 -->|"F260 note_seen: configured policy labels of the snapshot · agent-influenced names, orch-written · CLEAR"| D4
  P62 -->|"F261 note_seen for every unit ticket in Inputs.observed, after inputs succeeded · CLEAR"| D4
  D4 -->|"F262 policy_labels_seen of the unit tickets, _seen shape check (invalid → empty) · CLEAR"| P61
```

Trust-boundary crossings that matter:

- **F233, F235 (agent-shaped diff and agent-writable labels → the decision).** Only paths, counts and label names cross, as data. No other agent text reaches `Inputs` (REQ-127, REQ-128, REQ-131).
- **F254 → F260, F261 → F262 (agent-writable labels → orch's state → the decision).** Only configured label names that orch read from Beads are copied, by orch, and the list only grows. Read back, it can only add rules; a malformed value reads as empty and the Beads labels still count (REQ-131 (c)).
- **F238, F242 (state → the decision).** A stored entry can only keep a unit waiting. It never makes a merge automatic without a fresh decision on the same tip (REQ-129).
- **F241 (decision → merge).** The head that `merge_into` merges is the decided tip, or that tip plus orch's own base merge (REQ-130).
- **F246 → F248 (untrusted diff → summary agent → result file → orch).** Only `status` and a cleaned, cut `summary` string cross back, and nothing reads them into a decision (REQ-132, REQ-133).
- **F250–F252 (summary → Beads, notification, terminal).** Cleaned, cut, labelled text; never an option, a command, a URL or a path (REQ-132 (d), REQ-134).
- **F229–F231 (configuration → mode).** Only `true`, `false` and `"policy"` load, and only the loaded workspace file is read (REQ-126, REQ-127 (c)).

Data classes: ticket ids, labels (also the copies in `policy_labels_seen`), rule strings, scores, commit ids and paths are TLP:CLEAR. The diff in the summary prompt is project code (TLP:AMBER, as for every agent run). The summary text describes that code (TLP:AMBER). It goes to the Beads database, to the operator's terminal and, as three lines, to the notification channel, which may be an external ntfy server (R-94).

## Candidate-ranking surfaces (ADR-0025)

### Data flow of a ranking, its triggers and its Beads writes

The operator (E2) edits `orch.toml` (D7); config load and reload (P8) validate `[candidates]` and the rank role (F263) and pass the validated level, role and triggers on (F264). The loop's trigger step (P68) reads the finished spec records and the entry's `at`, `requested_at` and `done_seen` (D4, F266) and, when due, calls `request` (P67, F267); `orch candidates rank` (P75) calls it too (F265, F267). P67 checks the open ranking ticket by its state id and Beads status and otherwise creates one ticket with only `role:<role>` (D2, F268), and records `open` and `requested_at` (D4, F269). The loop dispatches it like any new ticket (F270) to `process_rank` (P70), which closes a superseded ticket or adopts itself, sets the status and later closes it or adds `needs-human` (F271). P70 asks `build_input` (P69), which reads the candidates, their links and recently closed candidates from every database (D2, F272), the expedite marks, pins, previous ranking and spec records (D4, F273) and four journal totals (D23, F274), and returns one escaped JSON document (F275). P70 renders `ranker.md` with it and runs the rank tool (E1) in the snapshot (F276), which reads the read-only repo copies (D12, F277) and writes the result file (D3, F278). `validate` (P71) reads only `status`, `batches` and `housekeeping` (F279) and returns the kept ranking and drop messages (F280); `store` (P72) writes the entry and the diff lines (D4, F281; D32, F292). At level 2 P70 hands the automatic keys to `apply` (P73, F282); `orch candidates accept` (P75) hands it the keys resolved through `shown` (F283). P73 re-checks every id live and writes labels, links, closes, notes and new candidates (D2, F284), records the applied keys (D4, F285) and logs each outcome (D32, F286). `orch candidates` (P74) reads the entry and the marks, prints the table or JSON and writes `shown` (D4, F287; E2, F288). `pin` writes `pinned` (D4, F289). Agents with `bd` write candidate text and labels (F290), and an agent's shell can write `state.json` (F291, R-35 class).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml, orch candidates, rank, accept, pin"/]
    D7[("D7 loaded orch.toml: candidates table, roles.rank")]
    D4[("D4 state.json: candidates entry (ranking, previous, pinned, applied, shown, open, requested_at, done_seen), expedited, specs")]
    D23[("D23 data_dir/runs.jsonl: journal")]
    D32[("D32 orch log: stored, diff, drop, applied, failed, trigger lines")]
    P8["P8 Config.load / reload_if_changed: _check_candidates, _check_rank_roles"]
    P67["P67 candidates.request / open_ticket: one ranking ticket, role label only"]
    P68["P68 loop._rank_triggers / candidates.due: on_change_merged, every_h"]
    P69["P69 candidates.build_input / input_text: caps, clean, JSON ensure_ascii, backtick escaped"]
    P70["P70 kinds.process_rank: supersede, run_agent in snapshot, failure to needs-human, level-2 step, close"]
    P71["P71 candidates.validate (pure): known fields, open candidates, names, sizes, types, parts, limits"]
    P72["P72 candidates.store / entry / diff"]
    P73["P73 candidates.apply / _add_label / _create_candidate / beads.notes_append: live re-check, per-level writes"]
    P74["P74 cmd_candidates display / candidates.rows: expedited, pinned, rest; clean; writes shown"]
    P75["P75 cmd_candidates rank / accept / pin: refused in agent runs, shown binding"]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI: rank tool (read-only by template); other agents with bd"/]
    D2[("D2 Beads DBs: candidates (text, labels, links), the ranking ticket")]
    D12[("D12 snapshot_root: read-only copies of all repos")]
    D3[("D3 .orch-result.json in the snapshot: status, batches, housekeeping")]
  end

  E2 -->|"F263 orch.toml edit"| D7
  D7 -->|"F263 candidates table, rank role"| P8
  P8 -->|"F264 validated autonomy 0..2, role, triggers; ConfigError exit 2, reload keeps old"| P68
  P8 -->|"F264 autonomy"| P73
  E2 -->|"F265 orch candidates rank, accept N, pin NAME (refused in agent runs)"| P75
  D4 -->|"F266 done spec keys, at, requested_at, done_seen"| P68
  P68 -->|"F267 trigger text"| P67
  P75 -->|"F267 requested"| P67
  P67 <-->|"F268 bd show open ticket status; bd create title fixed, labels role:rank only, P0 chore · CLEAR"| D2
  P67 -->|"F269 open, requested_at"| D4
  D2 -->|"F270 role:rank ticket dispatched (stage new, WIP limit)"| P70
  P70 -->|"F271 superseded close; in_progress; needs-human fixed reason; close Ranked n, m"| D2
  D2 -->|"F272 all_issues, issue: titles, descriptions, notes, links, close reasons · untrusted · AMBER"| P69
  D4 -->|"F273 expedited, pinned, previous ranking, spec records"| P69
  D23 -->|"F274 runs, agent_s, gate_s, cost_usd per change only"| P69
  P69 -->|"F275 RankInput, one escaped JSON doc ≤ 200000 chars"| P70
  P70 -->|"F276 ranker.md with RANK_INPUT (data, not instructions), cwd snapshot · AMBER to the provider"| E1
  D12 -->|"F277 read-only repo copies"| E1
  E1 -->|"F278 writes the result file"| D3
  D3 -->|"F279 status, batches, housekeeping only · untrusted"| P71
  P71 -->|"F280 Ranking or None, drop messages one_line clean 80"| P72
  P72 <-->|"F281 store: previous, batches, housekeeping, where, applied reset; entry read never raises"| D4
  P70 -->|"F282 level 2 only: auto_keys (batch labels, stale batch removal, link)"| P73
  P75 -->|"F283 accept: keys from shown.keys, bound to the shown ranking"| P73
  P73 <-->|"F284 re-check issue; label add/remove batch:*; dep add --type related; close --reason fixed prefix; update --append-notes Merged from; create labels openspec-candidate only · argv"| D2
  P73 -->|"F285 applied keys"| D4
  P73 -->|"F286 applied, failed, skipped per key"| D32
  D4 -->|"F287 entry, expedited marks; shown written back"| P74
  P74 -->|"F288 table or JSON, cleaned"| E2
  P75 -->|"F289 pinned (names in the ranking)"| D4
  E1 -. "F290 bd edits of candidate text and labels (openspec-candidate, role:rank, batch:*) by any agent with bd" .-> D2
  E1 -. "F291 same-uid write of state.json (R-35 class)" .-> D4
  P72 -->|"F292 stored, moved, new, gone, missing pin; trigger and created lines"| D32
```

Trust-boundary crossings that matter:

- **F272 → F275 → F276 (untrusted candidate text → the ranker).** Text crosses as escaped JSON under a heading that calls it data; caps bound it; nothing from the journal but four numbers (REQ-137).
- **F278 → F279 → F280 (ranker → orch).** Only `status`, `batches`, `housekeeping`; every id must be an open candidate of the input, names, sizes, types and part titles fit fixed rules, text is cleaned and cut (REQ-139).
- **F282, F283 → F284 (orch → Beads).** Only the four action types and `batch:` labels, only on ids that are still open candidates when written, only at the levels of REQ-140, through argument lists with fixed text first, never a `role:` label (REQ-140, REQ-141, REQ-142).
- **F265, F283 (human → accept).** Numbers resolve through what was shown; a changed ranking refuses (REQ-143).
- **F273, F287 (human order → shown order).** Pins and expedite marks come only from state written by the operator's commands; the result cannot touch them (REQ-144).
- **F266 → F268 (triggers → Beads).** At most one open ranking ticket, created only by orch with fixed text (REQ-145).

Data classes: ids, batch names, labels, sizes, trigger texts are TLP:CLEAR. Candidate titles, descriptions, notes and close reasons are internal backlog text (TLP:AMBER); they go to the rank tool's model provider (F276), as every agent run's ticket text does, and back into Beads only as notes or descriptions of the same database (`merge`, `split`). Journal totals (runs, seconds, cost) are TLP:AMBER (internal).

## Change-pipeline surfaces (ADR-0026)

### Data flow of a pipeline run, its commands, the release, the restart and the proposal

The operator (E2) edits `orch.toml` (D7). Config load and reload (P76) validate the pipeline table and `autonomy` (F293). After `load_plugins()`, `check_steps` resolves every step against built-in and plugin step kinds (E13, F294). The loop's step `tick` (P77) reads finished spec records, its entry and the requests (D4, F295). It starts a run, applies requests and calls one step function per repo per pass (F296), and writes the entry back (F297). `orch pipeline` (P85) reads the entry and prints it (F298, F299), and its writing actions only add request entries (F300).

`close-candidates` (P84) takes ids from the entry's `proposed` record or from the `Candidates:` line of the change's `proposal.md` at the record's commit (D18, F301). It re-checks each id live and closes it with a fixed reason (D2, F302).

`command:<name>` (P79) builds the values from the entry (F303), renders the operator template and runs it through the gate shell (P6) in a throwaway clone (D33, F304, F305). It writes the output to a 0600 log file (D37, F306) and one journal line (D23, F307), and compares the install fingerprint (D5, F308) before and after.

`release` (P80) reads the towncrier configuration, the fragment names and the tags at the run's commit (D18, D36, F309). In a linked worktree (D34, F310) it runs the full gate and `towncrier build` through the gate shell (P6, F311) and commits there. It moves the release branch through `release_movable` + `merge_into` (P33, D35, F312), creates the tag (D36, F313) and merges back into the base through `movable` + `merge_into` (P33, D18, F314).

`restart-self` (P81) saves the advanced entry (F297), releases the lock (D38, F315) and re-executes orch from the installed package (D5, F316).

What F316 executes is whatever D5 holds after P79, including any write to D5 that landed while the command step ran: the step's after-fingerprint (F308) cannot tell the operator command's install from an agent's (E1 → D5, R-8). Assessment beads-orch-n854 (R-200): no agent run may overlap a `command:` step (REQ-154 (i)), so every other write to D5 is caught by an agent run's own REQ-19 check, and the excuse of beads-orch-f2z3 was removed by beads-orch-78uk.1 (the in-process hold state `pipeline._agent_hold`/`_agent_step`/`_install_changed`, read by the scheduler, adds no flow), so nothing hides such a write. The same holds for an agent's earlier write to D5 that survives the step's install and so is part of F308's after-fingerprint (assessment beads-orch-8s4d, R-200). No new element, flow or trust boundary.

`propose` (P82) reads the batch's candidates (D2, F317) and creates the proposal ticket (D2, F318). It sets `human_approval` (D4, F319). The loop dispatches the ticket to the proposer agent (E1, F320), which writes the change folder on its branch (D22, F321). The attempt gate, the review and the merge gate run as for every ticket (P5, P63, F322). The forced hold makes the merge wait for `orch approve` (E2, F323). `plan` (P83) creates the plan ticket and appends a note to each candidate (D2, F324).

A failed step makes `_hold` (P78) create a hold ticket with the output tail (D2, F325). A closed hold or human-task ticket resumes the run (D2, F326). Agents with `bd` write candidate text and ticket statuses (F327), and an agent's shell can write `state.json` (F328, R-35 class).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml, orch pipeline, orch approve, closes human tasks"/]
    E13[/"E13 Plugin step kinds (operator-installed, hooks.step_kind)"/]
    D7[("D7 loaded orch.toml: repos.db.pipeline, candidates autonomy, roles.propose")]
    D4[("D4 state.json: pipeline entry, pipeline_requests, specs, candidates, human_approval")]
    D5[("D5 installed beads_orch + dist metadata")]
    D23[("D23 data_dir/runs.jsonl: pipeline lines")]
    D32[("D32 orch log: pipeline lines")]
    D37[("D37 C.logs/pipeline-db-step-ts.log, mode 0600")]
    D38[("D38 data_dir/orch.lock (flock / msvcrt)")]
    P76["P76 config._check_pipelines / pipeline.check_steps (+ POST_LOAD_CHECKS)"]
    P77["P77 pipeline.tick / entry / start / _apply_requests / run_step (wrapped, one step per repo per pass)"]
    P78["P78 pipeline._hold / human: step / follow-up step (fixed labels, clean, tail, quoted section)"]
    P79["P79 pipeline.values / _command / adapters.gate.run_command (orch values only, fixed char rules)"]
    P80["P80 pipeline._release: version, release_worktree, gate, towncrier, commit, release_movable, create_tag"]
    P81["P81 restart-self / loop.run restart: save, release lock, execv / Popen"]
    P82["P82 pipeline.next_batch / _propose / approve-proposal; approval.forced; flow.stage"]
    P83["P83 pipeline plan: specs.plan_change, notes_append"]
    P84["P84 pipeline close-candidates / change_candidates (is_candidate live check)"]
    P85["P85 cli.cmd_pipeline: display (clean, JSON) and request writes (refused in agent runs)"]
    P6["P6 gate shell process: gate_setup + command + descendants"]
    P33["P33 adapters.git.GitVcs.merge_into / move_branch (CAS) / movable / release_movable"]
  end
  subgraph REPOZ["Reviewed repo content (git; trusted as far as review goes)"]
    D18[("D18 base branch ref and tree: change folders, towncrier config, fragments")]
    D35[("D35 refs/heads/release_branch and refs/heads/chore/release-v")]
    D36[("D36 refs/tags/vX.Y.Z (annotated, created only)")]
    D33[("D33 wt_root/db/_pipeline-arg: detached throwaway clone, no remote, removed after")]
    D34[("D34 wt_root/db/_release-version: orch-owned linked worktree, removed after")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI: proposer (role propose, kind work); other agents with bd"/]
    D2[("D2 Beads DB: candidates, proposal, plan, hold and human-task tickets")]
    D22[("D22 proposal branch docs/tid-propose-batch (agent commits)")]
  end

  E2 -->|"F293 orch.toml edit"| D7
  D7 -->|"F293 pipeline table, autonomy"| P76
  E13 -->|"F294 registered step kinds (built-ins reserved)"| P76
  P76 -->|"F294 validated table; ConfigError exit 2; unknown step exit 2; reload keeps old"| P77
  D4 -->|"F295 done spec keys, entry, requests (shape-checked)"| P77
  P77 -->|"F296 StepContext; Outcome done/wait/fail; exceptions wrapped"| P78
  P77 -->|"F296"| P79
  P77 -->|"F296"| P80
  P77 -->|"F296"| P81
  P77 -->|"F296"| P82
  P77 -->|"F296"| P83
  P77 -->|"F296"| P84
  P77 -->|"F297 entry write (index, state, hold, release, proposal), applied requests removed"| D4
  D4 -->|"F298 entry, queue, requests, ranking"| P85
  P85 -->|"F299 table or JSON, cleaned"| E2
  E2 -->|"F300 start BATCH, pause, resume, skip STEP (refused in agent runs)"| P85
  P85 -->|"F300 new pipeline_requests key only"| D4
  D18 -->|"F301 git show rec.commit:folder/proposal.md Candidates: line · fixed pattern"| P84
  P84 <-->|"F302 bd show (open, openspec-candidate, no role); bd close fixed reason · argv"| D2
  D4 -->|"F303 version, tag, name, repo path from entry and config"| P79
  P79 -->|"F304 rendered operator command via gate shell, timeout, group kill · AMBER"| P6
  P6 <-->|"F305 runs in clone at entry.commit or release.main_merge"| D33
  P79 -->|"F306 output · may hold secrets · AMBER/RED"| D37
  P79 -->|"F307 pipeline line: run, step, outcome, rendered command, exit"| D23
  D5 -->|"F308 install_fingerprint before/after"| P79
  D18 -->|"F309 towncrier config, fragment names, tags merged into base"| P80
  D36 -->|"F309 existing tags"| P80
  P80 <-->|"F310 worktree add -b chore/release-v at entry.commit; add, commit; remove"| D34
  P80 -->|"F311 test_command, towncrier build --version --date via gate shell"| P6
  P80 -->|"F312 release_movable then merge_into(chore/release-v -> release_branch)"| P33
  P33 -->|"F312 CAS move"| D35
  P80 -->|"F313 tag -a vX.Y.Z on release.main_merge (absence checked twice, never -f)"| D36
  P80 -->|"F314 movable(base) then merge_into(release_branch -> base)"| P33
  P33 -->|"F314 CAS move"| D18
  P81 -->|"F315 release() before exec; reacquire on failed exec"| D38
  P81 -->|"F316 exec sys.executable -m beads_orch argv[1:], same env"| D5
  D2 -->|"F317 batch candidates: title, description, notes · untrusted · AMBER"| P82
  P82 -->|"F318 bd create Propose batch, role:propose + branch:docs, metadata test = validate_command, JSON data block"| D2
  P82 -->|"F319 human_approval = approve-proposal; proposed record"| D4
  D2 -->|"F320 proposal ticket dispatched (stage 3) to proposer.md · AMBER to the provider"| E1
  E1 -->|"F321 writes the change folder, commits on its branch"| D22
  D22 -->|"F322 attempt gate (metadata test), review, merge gate"| P33
  E2 -->|"F323 orch approve tid (forced hold)"| P33
  P83 -->|"F324 bd create Plan ticket; notes_append Planned in folder · argv"| D2
  P78 <-->|"F325 bd create hold ticket needs-human + human-task, cleaned tail; human: ticket; follow-up ticket (quoted section, related link)"| D2
  D2 -->|"F326 hold / human-task / proposal status (closed = resume / done)"| P77
  P77 -->|"F329 step, waiting, held, finished, restart lines"| D32
  E1 -. "F327 bd edits of candidate text, labels, ticket status and descriptions" .-> D2
  E1 -. "F328 same-uid write of state.json (R-35 class)" .-> D4
```

Trust-boundary crossings that matter:

- **F303 → F304 (orch values → operator command → shell).** Only the four placeholders, with values from orch's state, re-checked against fixed character rules at render time, and rendered without attribute, index or format-spec access (REQ-150). The gate shell is the only shell (REQ-151).
- **F317 → F318 → F320 (untrusted candidate text → the proposer).** Escaped JSON data below orch's own text; the gate command is the ticket's metadata `test`, written by orch with read-back (REQ-155, REQ-150 (g), as amended by ADR-0181; before ADR-0181 orch's own `TEST:` line, which no JSON line could imitate).
- **F321 → F322 → F323 (proposer output → the base).** Only through the attempt gate, the review, the merge gate and, by default, `orch approve`. Paths outside the change folder hold the merge (REQ-156).
- **F310 → F312 → F313 → F314 (release → git refs).** Only the configured release branch and the base, by compare-and-swap, from tips orch recorded. Only a new annotated tag. No push. The release commit touches only the changelog (REQ-153). (amended by ADR-0050) The merge back of a moved base also touches only changelog output: the diff of the merged result against the base commit it merged may only delete fragments and change the changelog file, else orch resets its release branch and holds (REQ-285, REQ-153 (j)).
- **F315 → F316 (restart).** A fixed `argv` and the process's own environment (REQ-154).
- **F301 → F302, F324 (proposal text / state → Beads writes).** Only ids that are still open candidates of the repo, fixed reasons and notes, never a `role:` label (REQ-157).
- **F306, F325 (command output → logs and Beads).** A cleaned and redacted tail of at most 2000 characters, in a ticket that is never dispatched (REQ-158).
- **F300, F326 (humans and agents → the run).** Requests are refused inside agent runs (REQ-159). A closed hold ticket only retries the step. A closed human task advances the run (R-118). (ADR-0047, implemented) F326 also carries `closed_at` of the same `bd show` row; a close that `agents.ran_during` places within an agent run of this process (one-second margin, a running run open-ended), before the process start, or a missing or unparsable value sets `close_check` to `unconfirmed`, and the run waits until a human runs `orch pipeline resume` outside an agent run (REQ-159, REQ-277, REQ-278). No new flow or data class: `closed_at` is a Beads field like `status`.

Data classes: step names, run ids, versions, tags, branch names, exit codes and batch names are TLP:CLEAR. Operator command strings are TLP:AMBER (internal URLs and paths; they must not hold secrets, REQ-152 (c)). Command and gate output is TLP:AMBER and may be TLP:RED when a tool prints a credential. It goes to a 0600 log file and, as a redacted tail, into a Beads hold ticket (F325), and Beads syncs to the git remote (`refs/dolt/data`). Candidate text is TLP:AMBER. It goes to the proposer's model provider (F320), as every agent run's ticket text does (R-104 class).

## Role-routing surfaces (ADR-0027)

### Data flow of the role catalog, the review tool choice, the review note and the merge trailer

The operator (E2) edits `orch.toml` (D7, F330). Config load and reload (P86) validate the role keys and `coauthor` (F331); a failing reload keeps the previous configuration (F332). When a planner or replanner prompt (D39, F333) uses `$ROLES`, `agents.role_catalog` (P87) selects roles from the validated config, tests each tool's program for existence on `PATH` (E9, F334) and substitutes the catalog once into the prompt that goes to the planner agent (E1, F335). The planner creates tickets with `role:` labels in Beads (D2, F336).

For a review ticket, `process_review` (P89) asks the choice (P88) for a tool. P88 reads the implementation ticket's and the review ticket's `session.tool`, the `reviews` map and the paused set from state (D4, F337) and the role's list, families and providers from the config (F331). It returns a listed tool and logs a switch or a fallback (D32, F339). P89 runs the reviewer (E5, F340) and reads its result (F341). After a valid result it appends the note (D2, F342) and sets or pops `review_tool` (D4, F343). The work kind and `send_back` also pop it (F343).

At the ticket merge, `review_trailers` (P90) reads `review_tool` (D4) and the tool's `coauthor` (D7, F344) and passes at most one trailer to `merge_into` (P33, F345), which writes the merge commit with the trailer and moves the base or integration branch by compare-and-swap (D18, D19, F346). The change merge and the release merges pass no trailer (F347).

`orch doctor` (P91) reads `ctx.cfg` (F348) and prints `ok`/`warn` lines (E2, F349). Agents with `bd` write ticket, review and note text (F350), which none of P87, P88 and P90 read.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml, runs orch doctor"/]
    E9[/"E9 Programs on PATH (existence test only)"/]
    D7[("D7 loaded orch.toml: roles description, plannable, cross_family; tools coauthor, family, model, cmd; pipeline propose_role")]
    D39[("D39 prompts: bundled planner.md / replanner.md + DEFAULT_DESCRIPTIONS, or prompts_dir override")]
    D4[("D4 state.json: tickets.session.tool, review_tool, reviews, paused")]
    D32[("D32 orch log: switching, fallback, dropped trailer, note failure lines")]
    P86["P86 config._check_role_keys / _check_tool_keys (coauthor) / _bad_chars (load and reload)"]
    P87["P87 agents.role_catalog / render $ROLES; config.catalog_roles, role_description, propose_roles; util.program_path"]
    P88["P88 kinds.review_avoid_family / choose_tool / pick_tool / _select_tool (avoid_family); strategies.effective_family"]
    P89["P89 kinds.process_review: review_note, notes_append, review_tool set/pop; work kind and send_back pop"]
    P90["P90 gitops.review_trailers / do_merge"]
    P33["P33 adapters.git.GitVcs.merge_into(trailers) / move_branch (CAS)"]
    P91["P91 doctor role-escalation / role-catalog (host, ok/warn, ctx.cfg only)"]
  end
  subgraph REPOZ["Reviewed repo content (git; trusted as far as review goes)"]
    D22[("D22 ticket branch ref and tree")]
    D18[("D18 base branch ref")]
    D19[("D19 integration branch ref")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI: planner, replanner; other agents with bd"/]
    E5[/"E5 Reviewer / security-review agent"/]
    D2[("D2 Beads DB: tickets, review tickets, notes, labels")]
  end

  E2 -->|"F330 orch.toml edit"| D7
  D7 -->|"F331 role and tool keys"| P86
  P86 -->|"F331 validated Config; ConfigError exit 2"| P87
  P86 -->|"F331"| P88
  P86 -->|"F331"| P90
  P86 -->|"F332 reload failed: previous config kept"| D32
  D39 -->|"F333 template using ROLES"| P87
  E9 -->|"F334 exists / executable (never run)"| P87
  P87 -->|"F335 prompt with one catalog line per role · CLEAR/AMBER to the provider"| E1
  E1 -->|"F336 bd create with role: labels (any role, F77 class) · untrusted"| D2
  D4 -->|"F337 impl and review session.tool, reviews map, paused set (membership-checked)"| P88
  P88 -->|"F338 chosen listed tool"| P89
  P88 -->|"F339 switching / no tool outside family f lines"| D32
  P89 -->|"F340 review run with the chosen tool · AMBER to that provider"| E5
  E5 -->|"F341 result status approved / changes_requested · untrusted"| P89
  P89 -->|"F342 bd update rid --append-notes Reviewed with tool (family, model) · argv"| D2
  P89 -->|"F343 review_tool set on approval; pop on changes_requested, new review, send_back"| D4
  D4 -->|"F344 review_tool (str, in C.tools)"| P90
  D7 -->|"F344 coauthor of that tool"| P90
  P90 -->|"F345 merge_into(branch, target, trailers=(Reviewed-by: coauthor,))"| P33
  D22 -->|"F345 reviewed branch tip"| P33
  P33 -->|"F346 commit-tree -m subject -m trailer; CAS move"| D18
  P33 -->|"F346"| D19
  P33 -->|"F347 change merge and release merges: no trailers"| D18
  D7 -->|"F348 ctx.cfg"| P91
  P91 -->|"F349 ok / warn lines, cleaned; exit 0"| E2
  E1 -. "F350 ticket, review and note text incl. Reviewed-by:, tool names · never read by P87, P88, P90" .-> D2
```

Trust-boundary crossings that matter:

- **F333 → F335 (operator text → the planner's provider).** One line per listed role, built only from configuration and the defaults, substituted once (REQ-162). A description can hold no line break, so it cannot start a heading or a fence (REQ-161; a `TEST:` line is plain text since ADR-0181).
- **F337 → F338 (state → the review tool).** Only names that pass a membership test; the result is always a tool of the role's list (REQ-164).
- **F341 → F343 → F344 → F346 (reviewer result → the merge commit).** The result only decides approve or not; the tool name comes from orch's choice and the trailer text from `orch.toml`; line breaks are refused twice (REQ-161, REQ-166).
- **F342 (orch → Beads).** One fixed-format line from configuration values, as an argument list (REQ-165).
- **F336, F350 (agents → Beads).** Untouched by this change: the catalog is advice (R-122), and no text they write reaches P87, P88 or P90.

Data classes: role names, descriptions, tool names, families, models and `coauthor` values are TLP:CLEAR (they are in the committed `orch.toml` of this repo; a workspace may treat internal model or host names as TLP:AMBER). The catalog goes to the planner's provider (F335) with the rest of the prompt. With `cross_family = true` the reviewed diff and ticket text (TLP:AMBER) also go to the second family's provider (F340), as every multi-vendor tool list already allows (R-49 class, R-123).

## Gate-scope surfaces (ADR-0028)

### Data flow of a scoped merge gate, its data files, the report summary, the metrics and the debt ticket

The operator (E2) edits the four keys in `orch.toml` (D7, F351). Config load and reload (P98) validate them (F352). A failing reload keeps the previous configuration and logs it (D32, F353).

At a ticket merge, `do_merge` and the scope choice (P92) read the change record, the merge target and the `gate_ok` record from state (D4, F354). The ticket's gate command (metadata `test`, D2, F355) is read only as today's fallback for an empty command. P92 hands `run_gate` (P5) the scope, the scope's command, `changed_base = refs/heads/<target>` and the scope's fingerprint (F356). The change merge and `release_gate` always hand over `full`.

P5 calls `gate_files` (P93). P93 runs `git diff` as an argument list in the gate's worktree (E9, F357), which reads the target ref and the merged tree (D18/D19, D22, F358). It gets the NUL-separated names back (F359) and writes them, `*` or nothing into a `mkstemp` file (D40, F360). It also creates the report directory (D41, F361). P5 starts the gate shell (P6) with `[*gate_shell, script]` and the gate variables (F362). P6 runs worktree code (D8, F363), may read D40 (F364; this repo's selector P97 does), and may write JUnit XML into D41 (F365). Its exit status and output return to P5 (F366) and alone decide the verdict.

After the first run, `junit_summary` (P94) reads D41 within its limits (F367) and returns the summary or a problem text (F368). P5 writes the gate line with `scope` and `tests` through the journal writer (P43, F369) into `runs.jsonl` (D23, F370). It logs one `gate report:` line (D32, F371), records `gate_ok` with the scope's fingerprint on a pass (D4, F372) and removes D40 and D41 in `finally` (F373).

`orch metrics` (P95) reads D23 (F374) and prints the `scope` table or the `--tests` tables (E2, F375). It writes their CSV files to D25 (F376), which a spreadsheet opens (E8, F377).

After each merge pass, `_gate_debt` (P96) reads D23 (F378) and its `gate_debt` entry in D4 (F379). It lists the repo's open issues and their labels (D2, F380), creates at most one debt ticket by `bd create` as an argument list (D2, F381) and records `gate_debt` (D4, F379). Failures go to the log (D32, F382). A `role:<gate_debt_role>` agent (E1) later works the ticket (F383). Any agent with `bd` can create, edit or close tickets with the `gate-debt` label (F384). `orch doctor` (P99) reads D7 (F385), probes `integration_test_command` like the other gate commands and prints `ok`/`warn` (E2, F386).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml, runs orch metrics, orch doctor"/]
    E8[/"E8 Spreadsheet application opening metrics-*.csv"/]
    E9[/"E9 git (operator-installed; argv list, untrusted output)"/]
    D7[("D7 orch.toml: test_command, integration_test_command, gate_target_s, gate_target_window, gate_debt_role")]
    D4[("D4 state.json: change records, gate_ok (tree, fingerprint), gate_debt")]
    D23[("D23 data_dir/runs.jsonl: gate lines with scope and tests, mode 0600")]
    D25[("D25 --csv DIR: metrics-scope.csv, metrics-{tests,files,groups,trend}.csv")]
    D32[("D32 orch log: config reload failed, gate report, file removal, gate debt lines")]
    P98["P98 config._check_gate_keys (integration_test_command) / _check_gate_target (load and reload)"]
    P92["P92 scope choice: do_merge / _merge_change / release_gate → test_cmd(scope), gate_fingerprint(scope)"]
    P5["P5 app.gate.run_gate / _execute_gate / _gate_once(env) + classify_gate"]
    P93["P93 adapters.gate.gate_files / remove_gate_files (git diff argv, mkstemp, mkdtemp)"]
    P94["P94 journal.junit_summary (pure, bounded, never raises)"]
    P43["P43 journal.append_gate(scope, tests): ASCII JSON, allow_nan=False"]
    P95["P95 cli.cmd_metrics scope table / --tests; journal.gate_scope, test_tables"]
    P96["P96 loop._gate_debt / gate_debt_text; journal.debt_window; beads.bd_create"]
    P99["P99 doctor gate (integration_test_command) / gate-target (warn only)"]
  end
  subgraph REPOZ["Reviewed repo content (git; trusted as far as review goes)"]
    D18[("D18 base branch ref")]
    D19[("D19 integration branch ref")]
    D22[("D22 ticket branch tree / change worktree tree (agent-written names)")]
  end
  subgraph TMPZ["System temp dir (operator uid · 0600 / 0700 · writable by every gate process)"]
    D40[("D40 orch-gate-changed-*: NUL-separated paths, * or empty")]
    D41[("D41 orch-gate-report-*/: *.xml written by the gate")]
  end
  subgraph GZ["Gate zone (untrusted command and code · operator rights · unscrubbed env)"]
    P6["P6 gate shell process: setup + command + descendants"]
    P97["P97 tests/affected.py + conftest --orch-affected (this repo's selector, inside P6)"]
    D8[("D8 worktree: code and tests under test")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI: the gate-debt role's agent; any agent with bd"/]
    D2[("D2 Beads DB: tickets, gate commands (metadata test), gate-debt tickets")]
  end

  E2 -->|"F351 edits the four keys · CLEAR"| D7
  D7 -->|"F352 TOML → validated Config, else ConfigError exit 2"| P98
  P98 -->|"F353 reload failed: previous config kept"| D32
  P98 -->|"F352 validated keys"| P92
  D4 -->|"F354 change record, merge target, gate_ok (orch-written)"| P92
  D2 -->|"F355 gate command (metadata test), only when the scope's command and test_command are empty · untrusted"| P92
  P92 -->|"F356 scope, command, changed_base refs/heads/target, fingerprint(scope)"| P5
  P5 -->|"F357 gate_files(path, scope, changed, changed_base, report)"| P93
  P93 -->|"F357 git diff --name-only -z --no-renames --no-ext-diff base...HEAD -- · argv"| E9
  D18 -->|"F358 target ref"| E9
  D19 -->|"F358"| E9
  D22 -->|"F358 merged tree: agent-chosen path names"| E9
  E9 -->|"F359 NUL-separated names (errors=replace) or failure · untrusted"| P93
  P93 -->|"F360 names / * / empty, mkstemp 0600"| D40
  P93 -->|"F361 mkdtemp (merge and release first run only)"| D41
  P5 -->|"F362 argv [*gate_shell, script]; env ORCH_GATE_SCOPE, ORCH_GATE_CHANGED, ORCH_GATE_REPORT (+STATUS) · paths, never contents"| P6
  P6 <-->|"F363 runs worktree code · untrusted code"| D8
  D40 -->|"F364 read as data (may also be rewritten by gate code)"| P6
  P6 --- P97
  D8 -->|"F364 module sources, ast.parse only"| P97
  P6 -->|"F365 JUnit XML, symlinks, FIFOs, huge files · untrusted"| D41
  P6 -->|"F366 exit status (verdict) + output tail · untrusted"| P5
  D41 -->|"F367 ≤ 16 regular *.xml ≤ 8 MiB, O_NOFOLLOW, no NUL, UTF-8, no DOCTYPE"| P94
  P94 -->|"F368 tests dict (bounded, cleaned) or None + fixed-word problem text"| P5
  P5 -->|"F369 gate line: scope, tests"| P43
  P43 -->|"F370 one line under state.lock · never raises"| D23
  P5 -->|"F371 ticket: gate report: problem (fixed words)"| D32
  P5 -->|"F372 gate_ok tree + fingerprint(scope) on a pass"| D4
  P93 -->|"F373 unlink / rmtree in finally, no link followed"| D40
  P93 -->|"F373"| D41
  D23 -->|"F374 read: skip rules, gate_scope, entry shapes re-checked"| P95
  P95 -->|"F375 tables via one_line(…, 300)"| E2
  P95 -->|"F376 fixed file names, _csv_cell"| D25
  D25 -->|"F377 CSV cells · formula-guarded"| E8
  D23 -->|"F378 debt_window: merge, full, passed, newer than filed"| P96
  D4 <-->|"F379 gate_debt ticket, filed"| P96
  D2 -->|"F380 open issues and labels (bd list, has_label)"| P96
  P96 -->|"F381 bd create title -d fixed text + json.dumps block -l gate-debt,role:r · argv · AMBER"| D2
  P96 -->|"F382 filed / failed / malformed lines"| D32
  D2 -->|"F383 debt ticket text (test names inside escaped JSON) · AMBER to the provider"| E1
  E1 -. "F384 bd create / update / close with label gate-debt · untrusted" .-> D2
  D7 -->|"F385 ctx.cfg"| P99
  P99 -->|"F386 ok / warn lines, cleaned"| E2
```

Trust-boundary crossings that matter:

- **F354/F355 → F356 (state and ticket → the merge gate's command).** The scope comes only from orch's change record and target. Ticket text keeps only its existing, accepted role as the last fallback (REQ-169).
- **F358 → F359 → F360 → F364 (agent-written tree → the gate).** Agent-chosen names cross into orch as git output and leave only as file bytes. The command string and every argv stay orch's or the operator's (REQ-170).
- **F365 → F367 → F368 → F370 (gate code → the journal).** Agent-written files are parsed by orch with limits. Only bounded, cleaned, finite values reach the journal (REQ-171, REQ-172).
- **F374 → F375/F376 (journal → terminal and spreadsheet).** Agent-influenced strings are printed through `one_line` and written through `_csv_cell` (REQ-173).
- **F378 → F381 → F383 (journal → Beads → an agent prompt).** Agent-written test names go into a ticket that another agent reads. Before ADR-0181 a `TEST:` line in it would have run; since ADR-0181 only metadata `test` is a gate command, and orch never writes it on this ticket (REQ-174 as amended, REQ-31 (g)). Escaped JSON keeps the names out of headings and fences. The prompt-injection part is accepted (R-135).
- **F366 (gate → verdict).** Unchanged: exit status only. The report never feeds it (REQ-172 (a)).

Data classes: changed path names, test names, file names and durations are project data, TLP:AMBER in a private workspace and TLP:CLEAR in this public repo. They stay local (D23, D25, D40, D41) except in the debt ticket (D2), which reaches the Beads sync remote and the debt agent's provider like any ticket text (F381, F383). The gate environment is TLP:AMBER as before (F362). The new variables only name files.

## Test-budget surfaces (ADR-0029)

### Data flow of the test rules, the budget measurement, the candidate and the budget table

The operator (E2) edits the three keys in `orch.toml` (D7, F387). Config load and reload (P100) validate them (F388). A failing reload keeps the previous configuration and logs it (D32, F389).

The bundled prompts (D39) give every implementer, planner, tester, reviewer and proposer run (E1) the test rules (F408). The agents write tests into the worktree (D8, F409). Earlier merge gates (P5) have written their gate lines, with the gate's measured `duration_s` and the bounded `tests` summary, into the journal (D23, existing F369/F370).

At a change merge, `_merge_change` (P32) merges, sets `change_merge`, removes the hold labels and calls the budget check (P102) once, before `bd_close` (F390). P102 reads `"test_budget" in rec` and returns when it is present or the journal is off (D4, F391). Otherwise it reads the journal (D23, F392), passes the lines to the measurement (P101) and gets G, R and the result back (F393). It reads the budgets and the e2e group from the loaded configuration (D7, F394) and stores the result or `{}` in the record (D4, F391). Over budget, it appends the one-line epic note (D2, F395). It lists the repo's open issues and their labels (D2, F396). Without an open `test-debt` ticket it creates the candidate by `bd create` as an argument list (D2, F397), else it appends the note with the same data block to the open one (D2, F398). Every step logs a fixed-word line or a cut failure line (D32, F399).

With ADR-0034, `_merge_change` passes the state `s` (F390). The measurement (P101) also returns `est_s` from the two `tests` summaries and G's `duration_s`, and `noise_s` from up to ten earlier counting gates of other tickets (F393); "over" is decided on `est_s` and `added_e2e` only. After the result is stored, the candidate lookup (P127, own guard) reads the pipeline's `proposed` records and the record's `commit` from state (D4, F474), reads the first `Candidates:` line of the proposal at that commit with `git show` as an argument list when no `proposed` record names the change (D18, F475), and returns the set `own` of validated ids, or the empty set on any exception (F476). When `own` is not empty, P102 lists the repo's open issues and picks the rows in `own` that carry `test-debt` (D2, F477). With such a row it appends the `Test debt measured` note to the epic, within budget too (D2, F478). Over budget, the open-ticket choice (F396) skips rows in `own`. The lookup logs a fixed-word line or a cut failure line (D32, F479); the note logs `test debt measured for <ids>` or a cut failure line like the other steps (D32, F399).

The ranking run (P69 → P70, ADR-0025) later reads the candidate with its notes as escaped data and gives it to the rank agent (E1, F400). At autonomy 3 the change pipeline's proposal step (P82, ADR-0026) can pick it the same way. Any agent with `bd` can create, edit, close or label tickets with `test-debt` (F401).

`orch metrics --tests` (P103) reads the whole journal as `history` and the `--since` window (D23, F402) and each repo's e2e group (D7, F403). It prints the `budget` table, with the ADR-0034 columns `noise_s` and `est_s` (E2, F404), and writes `metrics-budget.csv` (D25, F405), which a spreadsheet opens (E8, existing F377). `orch doctor` (P104) reads `ctx.cfg` (D7, F406) and prints `ok`/`warn` (E2, F407).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml, runs orch metrics --tests, orch doctor"/]
    E8[/"E8 Spreadsheet application opening metrics-budget.csv"/]
    D7[("D7 orch.toml: test_budget_s, test_budget_e2e, test_budget_e2e_group")]
    D4[("D4 state.json: specs record (change_merge, done, test_budget)")]
    D23[("D23 data_dir/runs.jsonl: gate lines (duration_s, scope, tests), mode 0600")]
    D25[("D25 --csv DIR: metrics-budget.csv")]
    D32[("D32 orch log: test budget, filed, noted, check failed lines")]
    P100["P100 config._check_test_budget (Config.load, reload_if_changed)"]
    P32["P32 gitops._merge_change: gate, merge_into, change_merge, labels, bd_close, merged"]
    P5["P5 app.gate.run_gate: earlier merge gates (G and R lines)"]
    P101["P101 journal.budget_gates / test_budget / _estimate / _noise (pure, never raises)"]
    P102["P102 gitops._test_budget / test_debt_text (five guarded steps, ADR-0034)"]
    P127["P127 gitops.change_candidate_ids / change_candidates / parse_candidates_line (own guard)"]
    P103["P103 cli.cmd_metrics --tests: test_tables(history, e2e_group), _metrics_tests"]
    P104["P104 doctor._test_budget (warn only)"]
    P69["P69/P70 candidate ranking input and run (ADR-0025)"]
    P82["P82 change pipeline proposal (ADR-0026)"]
  end
  subgraph REPOZ["Reviewed repo content (trusted as far as review goes)"]
    D39[("D39 bundled prompts: worker, planner, tester, reviewer, proposer")]
    D18[("D18 merged proposal.md / spec.md at rec.commit: Candidates: line")]
  end
  subgraph GZ["Gate zone (untrusted code · operator rights)"]
    D8[("D8 worktree: tests written under the rules")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI: implementer, tester, reviewer, proposer, rank agent; any agent with bd"/]
    D2[("D2 Beads DB: epic, test-debt candidate, lookalike test-debt tickets")]
  end

  E2 -->|"F387 edits the three keys · CLEAR"| D7
  D7 -->|"F388 TOML → validated Config, else ConfigError exit 2"| P100
  P100 -->|"F389 config reload failed: previous config kept"| D32
  D39 -->|"F408 test rules: tester step 1, check 4, tier block · CLEAR"| E1
  E1 -->|"F409 tests (fewer, security cases kept) · untrusted"| D8
  P5 -->|"F369/F370 gate line: orch's duration_s + bounded tests"| D23
  P32 -->|"F390 _test_budget(db, tid, k, rec, s=s) once, after merge, before bd_close"| P102
  D4 <-->|"F391 test_budget in rec? then result or {} stored first"| P102
  D23 -->|"F392 journal.read (malformed lines skipped)"| P102
  P102 <-->|"F393 lines, {tid}, group → (G, R), result with est_s, noise_s, or None"| P101
  P102 -->|"F476 s, db, k → own: set of _ID_OK ids, or set() on exception"| P127
  D4 -->|"F474 pipeline proposed records, specs k commit · plain state"| P127
  D18 -->|"F475 git show OID:folder/proposal.md · argv · first Candidates: line, _ID_OK ids"| P127
  D2 -->|"F477 open issues and labels: rows in own with test-debt (only when own is not empty)"| P102
  P102 -->|"F478 Test debt measured epic note: numbers, _ID_OK ids or ?, json.dumps block · argv · AMBER"| D2
  P127 -->|"F479 candidate ids unreadable / dropped from the Candidates line: fixed words, cut text"| D32
  D7 -->|"F394 C.repos[db] budgets and group"| P102
  P102 -->|"F395 epic note: numbers and budgets only · argv"| D2
  D2 -->|"F396 open issues and labels (test-debt)"| P102
  P102 -->|"F397 bd create Pay test debt of change name · fixed text + json.dumps block · labels openspec-candidate,test-debt · argv · AMBER"| D2
  P102 -->|"F398 notes_append on the open test-debt ticket · fixed text + json.dumps block · argv · AMBER"| D2
  P102 -->|"F399 fixed words, numbers, filtered name, ids; failure type + 200 chars"| D32
  D2 -->|"F400 candidate text and notes as escaped JSON data · AMBER to the provider"| P69
  D2 -->|"F400"| P82
  P69 -->|"F400 RANK_INPUT (data, not instructions)"| E1
  E1 -. "F401 bd create / update / close / label test-debt · untrusted" .-> D2
  D23 -->|"F402 history (whole journal) and the --since window"| P103
  D7 -->|"F403 e2e_group per repo"| P103
  P103 -->|"F404 budget grid via one_line"| E2
  P103 -->|"F405 fixed file name, _csv_cell, numbers as numbers"| D25
  D25 -->|"F377 CSV cells · formula-guarded"| E8
  D7 -->|"F406 ctx.cfg"| P104
  P104 -->|"F407 ok / warn, writes nothing"| E2
```

Trust-boundary crossings that matter:

- **F392 → F393 → F397/F398 (journal → Beads → an agent prompt).** Agent-written test names and groups go into a ticket that the rank agent and possibly a proposer read (before ADR-0181 a `TEST:` line in it would have run if it were ever dispatched; since ADR-0181 no description line is a gate command and orch writes no metadata `test` on it). Escaped JSON keeps them out of any line start, and the missing role keeps it from being dispatched (REQ-177). The prompt-injection part is accepted (R-139).
- **D4 key `k` → F397 (agent-chosen folder name → title and text).** Only `[A-Za-z0-9._-]` of the folder name, cut to 60, crosses (REQ-177 (b)).
- **F396 (Beads → the filing decision).** Any agent decides whether an open `test-debt` ticket exists. That can only redirect the data into a note, never change a gate or a merge (REQ-178; R-139).
- **F390 (the budget check → the merge).** The merge's outcome never depends on the check (REQ-179).
- **D39 → F408 → F409 (prompts → tests).** The security test cases stay a separate, named duty of the tester (REQ-183); fewer tests is accepted (R-140).
- **F402 → F404/F405 (journal → terminal and spreadsheet).** Change names are printed through `one_line` and written through `_csv_cell` (REQ-181).
- **F392 → F393 → F478 (journal → the epic's notes; ADR-0034).** Agent-influenced group names reach the epic only inside the escaped JSON block, journal ticket ids only when they fullmatch `_ID_OK` (REQ-177 (e)).
- **D18/D4 → F475/F474 → F476 (reviewed proposal text and proposer-fed records → the choice of the Beads ticket that receives journal data; ADR-0034).** Only validated ids cross, and they are only compared (REQ-178 (d)); steering by a reviewed proposal is accepted (R-154).

Data classes: test names, group names, durations and counts are project data, TLP:AMBER in a private workspace and TLP:CLEAR in this public repo. The candidate and the notes (F395, F397, F398) reach the Beads sync remote and, through the ranking (F400), the rank agent's provider, like any candidate text. The data block carries at most 30 groups and 20 slowest tests of G. The `Test debt measured` note (F478) is AMBER like the candidate: it reaches the Beads sync remote and carries at most 30 groups of G and 30 of R, no slowest tests. With ADR-0034 the candidate text no longer carries the configured `gate_setup` and `test_command` (surface (f)), so less operator configuration reaches the remote and the rank agent's provider. The candidate ids (F474–F476) are orch ids, TLP:CLEAR. The keys, the doctor output and the prompts are TLP:CLEAR.

## Short-command and pause surfaces (ADR-0030)

### Data flow of approvals, the approved merge, pauses and the dispatch hold

The operator (E2) runs `orch approve <id>` (F410). The refusal guard (P117) checks `ORCH_AGENT_CONFIG` before `load_plugins()` and any write (F411). `cmd_approve` (P105) loads state (D4, F412), finds the ticket and its labels in Beads (D2, F413) and asks `approval_tip` (P106) for the tip (F414). P106 builds the branch from the ticket entry or `branch_name` and runs one `git rev-parse refs/heads/<branch>^{commit}` as an argument list on the ticket branch (D22) or, for a pending change merge, the integration branch (D19) (F415). P105 stores the entry through `save_state` (P116, F416), then removes `needs-human` of a held merge (D2, F417), and prints one line per id (E2, F418).

On each pass, `loop.run` (P107) runs `_merge_pending_ready`. Its approved pass reads the open `ready-to-merge` rows (D2, F419) and the `approvals` section (D4, F420) through `valid_approval`/`approval_of` (P109). It removes malformed, stale and unknown-repo entries and logs them (D32, F421). For each approved unit it calls `do_merge(..., decided=tip, approved=True)` (P32, F422), which syncs the base, runs the full merge gate (P5) and, only when the pinned head is the tip or orch's own base merge on it, calls `merge_into` (P33, F423) on the base branch (D18) or the integration branch. P107 consumes, keeps or re-binds the entry through `rebound_tip` (P106, F424) and saves (P116, F416). An `approval-moved` result logs a line (D32, F425) and sends one notification (E4, F426).

The operator runs `orch pause <provider> | --all [--for | --until] [--reason]` (F427). After the refusal guard (F411), `cmd_pause` (P108) checks the provider against the configured tools (D7, F428), computes the end with `pause_end` and cleans the reason with `clean_reason` (P109, F429), writes a `manual` entry in `paused` or the field `dispatch_pause` (P116 → D4, F430) and prints `paused …` (E2, F418).

At each pass, `loop.run` reads `pause_entries` and `dispatch_pause` (P109 ← D4, F431). The dispatch hold (P111) makes `next_ticket` return nothing and `_summarize_waiting` return at once, so no agent (E1) starts (F432); it logs `dispatch paused …` and `dispatch resumed` once per transition (D32, F433). `_expire_pauses` ends a manual entry with an end and emits `provider_resumed` with `cls = "manual"` to plugin handlers (E14, F434). When an agent run (E1) ends with a quota or network failure, `handle_unavailable` (P110) reads its failure metadata (F435) and the pause entries (D4, F436); during an active manual pause it only reopens the ticket and logs (D32, F437).

`orch unpause [provider]` (P112, after F411) deletes entries and, without an argument, `dispatch_pause` (D4, F438), and prints what it ended (E2, F418). `orch status` and `orch pending` (P113) read the three state fields (D4, F439) and print them cleaned (E2, F440). The short-command guard (P114) parses the package source (D42, F441) and `build_parser()` and fails on a forbidden path. `orch doctor` (P115) may run a gate probe and live checks but writes no state, ref or Beads change (F442).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: orch approve, orch pause, orch unpause, orch status, orch pending, orch doctor"/]
    E4[/"E4 Notification channel (ntfy URL or notify hook) · external service"/]
    E14[/"E14 Plugin provider_resumed handlers (operator-installed)"/]
    D4[("D4 state.json: approvals, paused (manual: by, since, until or null), dispatch_pause, tickets, specs")]
    D7[("D7 orch.toml: tools → providers, require_approval")]
    D32[("D32 orch log: approval, pause, dispatch hold lines")]
    P117["P117 cli.main refusal guard: REFUSED_IN_AGENT_RUN (+ pause)"]
    P105["P105 cli.cmd_approve: record, save, then label_rm needs-human"]
    P106["P106 gitops.approval_branch / approval_tip / rebound_tip (read-only)"]
    P107["P107 loop._merge_pending_ready: clean-up and approved pass"]
    P32["P32 gitops.do_merge / _merge_change (decided=tip, approved=True)"]
    P5["P5 app.gate.run_gate: full merge gate"]
    P33["P33 adapters.git.GitVcs.merge_into / move_branch (CAS)"]
    P108["P108 cli.cmd_pause: provider check, end, reason"]
    P109["P109 state readers: valid_approval, approval_of, OID_RE, pause_end, clean_reason, pause_entries, dispatch_pause"]
    P110["P110 kinds.handle_unavailable: manual rule"]
    P111["P111 loop.run dispatch hold: next_ticket(held), _summarize_waiting(held), _DISPATCH_HELD"]
    P112["P112 cli.cmd_unpause"]
    P113["P113 cli status / pending / _inflight_lines / _changes_lines / completion"]
    P115["P115 cli.cmd_doctor (long, writes nothing)"]
    P116["P116 state.save_state: per-entry merge (approvals, paused), per-key top level"]
  end
  subgraph REPOZ["Reviewed repo content (trusted as far as review goes)"]
    D42[("D42 src/beads_orch/*.py source")]
    P114["P114 tests/unit/test_short_commands.py: call graph from build_parser handlers"]
  end
  subgraph GITZ["Shared .git (refs moved by orch; agent commits on ticket branches)"]
    D18[("D18 base branch ref")]
    D19[("D19 integration branch ref")]
    D22[("D22 ticket branch ref and tree (agent commits)")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI and every descendant (any agent with bd)"/]
    D2[("D2 Beads DB: ready-to-merge, needs-human labels")]
  end

  E2 -->|"F410 orch approve ids · CLEAR"| P117
  E2 -->|"F427 orch pause provider or --all, --for or --until, --reason · CLEAR"| P117
  E1 -. "F411 orch approve / pause / unpause from an agent run → exit 2 before any write" .-> P117
  P117 -->|"F411 allowed"| P105
  P117 -->|"F411 allowed"| P108
  P117 -->|"F411 allowed"| P112
  D4 -->|"F412 load_state"| P105
  D2 -->|"F413 labels of the id (ready-to-merge, needs-human)"| P105
  P105 <-->|"F414 db, tid, issue, state → tip or None"| P106
  D22 -->|"F415 git rev-parse refs/heads/branch^{commit} · argv · output must fullmatch OID_RE"| P106
  D19 -->|"F415"| P106
  P105 -->|"F416 approvals[db:id] = {by, at, tip}"| P116
  P116 <-->|"F416 locked read-merge-write"| D4
  P105 -->|"F417 label_rm needs-human, after the save · argv"| D2
  P105 -->|"F418 one line per id: by, at via one_line"| E2
  D2 -->|"F419 open ready-to-merge rows"| P107
  D4 -->|"F420 approvals via valid_approval / approval_of"| P109
  P109 --> P107
  P107 -->|"F421 removed malformed / stale / unknown repo · ids via one_line"| D32
  P107 -->|"F422 do_merge(decided=tip, approved=True)"| P32
  P32 -->|"F422 full merge gate"| P5
  P32 -->|"F423 merge_into only for tip or orch's base merge on tip"| P33
  P33 -->|"F423 CAS ref update"| D18
  P33 -->|"F423"| D19
  P107 <-->|"F424 rebound_tip on a non-approval wait"| P106
  P107 -->|"F425 approval void / merged (approved by …) lines"| D32
  P107 -->|"F426 one notification on approval-moved: tid, db"| E4
  D7 -->|"F428 configured providers"| P108
  P108 <-->|"F429 pause_end, clean_reason"| P109
  P108 -->|"F430 paused[p] = manual entry or dispatch_pause"| P116
  D4 -->|"F431 paused, dispatch_pause"| P109
  P109 -->|"F431 active set, held"| P111
  P111 -. "F432 no new ticket, no agent run, no summary run" .-> E1
  P111 -->|"F433 dispatch paused / resumed, once per transition · cleaned"| D32
  P111 -->|"F434 provider_resumed cls=manual (guarded emit)"| E14
  E1 -->|"F435 failure metadata: provider, kind, detail · untrusted"| P110
  D4 -->|"F436 pause_entries"| P110
  P110 -->|"F437 cls provider during a manual pause — detail (one_line)"| D32
  P112 -->|"F438 delete entries, pop dispatch_pause"| P116
  D4 -->|"F439 approvals, paused, dispatch_pause"| P113
  P113 -->|"F440 status / pending lines via one_line, clean_reason"| E2
  D42 -->|"F441 ast.parse, build_parser handlers"| P114
  P115 -. "F442 no write to D4, refs or D2" .-> E2
```

Trust-boundary crossings that matter:

- **E1 → F411 → P117 (agent → dispatcher commands).** An agent that runs `orch approve`, `orch pause` or `orch unpause` in its own workspace is refused before plugins load and before any write (REQ-13, REQ-79, **REQ-187** (a)). Without this, an agent could approve its own merge or stop the workspace.
- **D22/D19 → F415 → D4 (agent-written branch → the approval).** The tip comes from a ref orch names itself and must be one full object id; nothing else of the git output is stored (**REQ-184** (b)).
- **D4 → F420 → F422 → F423 (approval → base branch).** Only the stored tip, or orch's own base merge on it, reaches `merge_into` under the human's approval (**REQ-185** (a)). An agent commit after the approval is never merged under it.
- **D2 → F413/F419 (labels → the approved pass).** Labels select candidates; they never stand in for an approval (**REQ-185** (c), (d)).
- **E1 → F435 → P110 (agent failure text → pause state).** A forged or real limit line cannot replace or clear a manual pause (**REQ-188** (b)).
- **D4 → F439/F433 → E2/D32 (hand-editable state → terminal and log).** Every field is cleaned and cut (**REQ-190** (a)).
- **D42 → P114 (source → guard).** The short-command rule is enforced at test time, not at run time (**REQ-186**, **R-147**).

Data classes: approvals, pause entries and the dispatch pause hold a user name, times, a commit id, provider names and a free-text reason: operator data, TLP:AMBER in a private workspace and TLP:CLEAR in this public repo. They stay local in `state.json` and the orch log. The approval-void notification (F426) carries only the ticket id and the repo name to the configured channel, like the existing `Approval needed` notification. No flow adds secrets.

## Shared gate-failure surfaces (ADR-0033)

### Data flow of the empty-branch close, the shared-failure hold, the merge wait, `depends_on` and question routing

An agent (E1) ends a work run with `done` (D3, F443) and leaves its ticket branch (D22). After the attempt gate (P5) passed (F445), the close (P118) runs two `git rev-parse` calls as argument lists: `HEAD^{tree}` in the worktree and `refs/heads/<target>^{tree}` on the integration branch (D19) or the base branch (D18) (F444). On equal non-empty trees it closes the ticket in Beads with the cleaned reason (D2, F446), removes the worktree and deletes its own branch (D22, F447), writes the history (D4, F448) and a log line (D32, F449), and emits `closed_unchanged` to plugin handlers (E15, F450).

When a member's merge gate fails, `do_merge` (P32) returns kind `gate` and the finding to `route_merge_failure` (P120, F451). P120 reads the changed paths with one `git diff --name-only --no-renames -z refs/heads/<target>...refs/heads/<branch> --` (D19, D22, F453), the open members of the change, `bd ready` order and dependency rows through the Beads helpers (P121 ← D2, F454), and asks the pure matcher (P119, F452). On a match it adds `blocks` from the ticket to the fix and keeps `ready-to-merge` (D2, F455), and writes the history and log lines (D4, D32, F456). Otherwise it sends back as today.

On each pass, the merge wait (P122) reads the open blockers of each `ready-to-merge` unit (D2, F457), logs a wait once per blocking set (D32, F458), and lets only unblocked units reach `do_merge` from `_merge_pending_ready` (P107, F459).

A replan's prompt (bundled `replanner.md`, D39) gets the section `## Open tickets of this change` from `ticket_context` (P123 ← D2, F460 → E1). The replan writes `depends_on` through `orch-agent result` (P2, F461) into the result file (D3). `_replan_depends_on` (P124) reads it (F462), checks each id against Beads and adds accepted dependencies (D2, F463), and writes history and log lines (D4, D32, F464). The replan branch stores `questions_at_replan` (D4, F473).

An agent's `orch-agent ask` (F465) runs `cmd_ask` with the deferral (P125). P125 reads `state.json` read-only (D4, F466), writes the question file with `notify_deferred` and the question ticket and dependency as today (D13, D2, F467), and notifies the human at once unless deferred (E4, F468). After the run, `route_questions` (P126) reads the open questions (D13, F469). On a route it answers them as `orch` with a fixed text, which closes the question tickets (D13, D2, F470), moves the role and resets counters (D2, D4, F471). Otherwise it sends each deferred notification once (E4, F472); `notify_human_tasks` does the same at the start of each pass.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E4[/"E4 Notification channel (ntfy URL or notify hook) · external service"/]
    E15[/"E15 Plugin closed_unchanged handlers (operator-installed)"/]
    D4[("D4 state.json: tickets (history, branch, questions_at_replan)")]
    D13[("D13 data_dir/questions/*.json: answerer, answer, notify_deferred")]
    D32[("D32 orch log: closed without review, held behind, merge waits, depends_on, routed to replan")]
    P5["P5 app.gate.run_gate: attempt gate / merge gate"]
    P32["P32 gitops.do_merge: merge gate → kind gate, why"]
    P107["P107 loop._merge_pending_ready / _merge_approved"]
    P118["P118 kinds.process_work empty-branch close: _head x2, bd_close, remove_worktree, emit"]
    P119["P119 gitops pure matcher: finding_test_ids, path_tokens, files_paths, test_line, id_order, shared_failure_fix (no I/O)"]
    P120["P120 gitops._shared_fix + route_merge_failure hold branch"]
    P121["P121 beads helpers: change_members, related, blocks_ids, open_blockers, depends_transitively (read-only)"]
    P122["P122 loop._merge_blocked / _MERGE_BLOCKED"]
    P123["P123 agents.ticket_context(change_tickets=True)"]
    P124["P124 kinds._replan_depends_on + specs.clean_ids(field=depends_on)"]
    P126["P126 kinds.route_questions / _replan_role / notify_deferred; loop.notify_human_tasks"]
  end
  subgraph REPOZ["Reviewed repo content (trusted as far as review goes)"]
    D39[("D39 prompts: bundled replanner.md and nine other prompts with the ask rule")]
  end
  subgraph GITZ["Shared .git (refs moved by orch; agent commits on ticket branches)"]
    D18[("D18 base branch ref")]
    D19[("D19 integration branch ref")]
    D22[("D22 ticket branch ref and tree (agent commits) + worktree")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI and every descendant (any agent with bd)"/]
    P2["P2 beads_orch.app.cli.agent result (depends_on type check)"]
    P125["P125 cli.cmd_ask deferral (runs in the agent's process via orch-agent ask)"]
    D2[("D2 Beads DB: gate commands (metadata test), Files: text, titles, blocks dependencies, labels, close reasons")]
    D3[(".orch-result.json = D3: status, summary, depends_on")]
  end

  E1 -->|"F443 commits or none · done result"| D22
  E1 -->|"F443"| D3
  P5 -->|"F445 attempt gate passed (precondition)"| P118
  D22 -->|"F444 git rev-parse HEAD^{tree} · argv"| P118
  D19 -->|"F444 git rev-parse refs/heads/target^{tree} · argv"| P118
  D18 -->|"F444"| P118
  P118 -->|"F446 bd close: no change: already on target — clean_reason(summary)"| D2
  P118 -->|"F447 worktree remove, branch -D own ticket branch only"| D22
  P118 -->|"F448 history line, branch = None"| D4
  P118 -->|"F449 closed without review"| D32
  P118 -->|"F450 closed_unchanged(db, ticket, target) · guarded emit"| E15
  P32 -->|"F451 kind gate, why (first line: Failing tests: ids)"| P120
  D22 -->|"F453 git diff --name-only --no-renames -z refs/heads/t...refs/heads/b -- · argv"| P120
  D19 -->|"F453"| P120
  D2 -->|"F454 open members of change:v, bd ready order, dependency rows"| P121
  P121 --> P120
  P120 <-->|"F452 failing ids, changed paths, candidates (gate command, Files: text) → fix id or None"| P119
  P120 -->|"F455 dep add tid fix --type blocks · argv; label ready-to-merge"| D2
  P120 -->|"F456 Held behind fix: merge gate failed in files"| D4
  P120 -->|"F456"| D32
  D2 -->|"F457 open blocks rows of ready-to-merge units"| P122
  P122 -->|"F458 merge waits (blocked by ids), once per set"| D32
  P122 -->|"F459 only unblocked units reach do_merge"| P107
  P107 --> P32
  D2 -->|"F460 other open members: id, title, gate command, Files:"| P123
  D39 -->|"F460 replanner.md"| P123
  P123 -->|"F460 ## Open tickets of this change · one_line, ≤ 20 lines · AMBER to the provider"| E1
  E1 -->|"F461 orch-agent result {depends_on: [...]}"| P2
  P2 -->|"F461 written only when a list of strings"| D3
  D3 -->|"F462 depends_on · untrusted"| P124
  P124 <-->|"F463 bd show x, depends_transitively, dep add tid x --type blocks · argv"| D2
  P124 -->|"F464 Replan: waits for ids; rejected lines via one_line"| D32
  P124 -->|"F464 / F473 history, questions_at_replan = question_total"| D4
  E1 -->|"F465 orch-agent ask (stdin JSON)"| P125
  D4 -->|"F466 load_state, read-only"| P125
  P125 -->|"F467 question file + notify_deferred; question ticket + dependency"| D13
  P125 -->|"F467"| D2
  P125 -->|"F468 notify now (not deferred)"| E4
  D13 -->|"F469 q_open_for / q_all"| P126
  P126 -->|"F470 record_answer(fixed text, by=orch) · closes question ticket"| D13
  P126 -->|"F470 / F471 close question, set role → replan"| D2
  P126 -->|"F471 attempts, review_rounds, questions_at_replan"| D4
  P126 -->|"F472 deferred notification, once"| E4
```

Trust-boundary crossings that matter:

- **D22 → F444 → P118 → F446/F447 (agent branch → ticket close and branch deletion).** An agent-written tree decides a close. It is only compared with the tree of an orch-built ref, after a passed attempt gate. The close deletes only the ticket's own branch (**REQ-101** (g), (h)); the lazy close is **R-149**.
- **D2 → F454 → P119/P120 → F455 (other tickets' text → a dependency).** Agent-written gate commands (metadata `test`) and `Files:` text and failing ids are only compared; the chosen id reaches `bd` as one list argument (**REQ-95** (h)–(j)). A false hold costs delay (**R-150**).
- **D2 → F457 → P122 (agent-writable dependencies → the merge pass).** A dependency can only delay a merge; the unit merges later through the unchanged path (**REQ-106** (g), (h), **R-151**).
- **D3 → F462 → P124 → F463 (agent output → Beads).** `depends_on` is checked before any `bd` write and only makes the replanned ticket wait (**REQ-38** (f)–(h), **R-152**).
- **D2 → F460 → E1 (other tickets' text → a replan prompt).** Display data, labelled, cleaned and cut (**REQ-38** (i)); prompt injection through ticket text is the existing class ("Main threats": "Prompt injection via memories or ticket text").
- **E1 → F465 → P125 → D4/D13 (agent process → orch state).** `cmd_ask` reads `state.json` and writes only the question file (**REQ-14** (e)). Steered routing is **R-153**.

Data classes: tree and commit ids, branch names, test ids, path names, ticket ids and titles, gate commands and `Files:` lines and question counts: TLP:CLEAR in this public repo, TLP:AMBER in a private workspace. F460 sends ticket titles and lines of other tickets of the same change to the agent's provider, which already receives the ticket's own text (AMBER, the existing prompt flow). F468 and F472 carry the existing `New question for you` notification. No flow adds secrets.

## Secret-reference surfaces (ADR-0035)

### Data flow of secret references, resolution, `orch secret`, the doctor check, ntfy and child environments

The operator (E2) writes references into `orch.toml` (D7, F480), exports variables for the orch process (D44, F481), and stores values with `orch secret set` (P132, F482), which reads the value from a hidden prompt or the first stdin line, never from argv. P132 first passes the refusal guard (P117, F483). It then writes or deletes the keyring entry (D43, F484), or asks the resolver for a source (P129, F485), and prints names, sources and places only (F486).

`Config.load` and `reload_if_changed` (P128) read `orch.toml` (F487), check every secret key and `[secrets]`, keep the tables and read no secret. A failing reload is logged with the check's text (D32, F488). At import, `config` binds the loaded tables to `secrets` (F489).

The resolver (P129) reads exactly one variable from orch's environment (D44, F490). If that gives nothing, it imports `keyring` lazily (E16, F492) and calls `get_password` (D43, F491). It does this at every use. `notify` (P130) resolves the URL and the token per send (F493), checks scheme and token, POSTs from orch's own process (E4, F494), and logs only names, types and status codes, or the text when it does not send (D32, F495). With a plugin `notify` hook it hands only `text` and `title` to the plugin (E4, F508).

At start, `loop.run` (P134) asks `source` for each reference (F496) and logs one line per unresolved one (D32, F497). `orch doctor` (P133) does the same (F498) and prints `ok`/`fail`/`warn` lines (E2, F499), except in an agent run against the same `orch.toml`.

Every child process starts through `util.sh` (P131). It copies orch's environment (D44, F500), applies `scrub_env` for agents and `extra_env`, removes `child_env_drop`, applies `unset`, and starts the agent (E1, F501), the gate shell with `gate_setup`, gate commands (metadata `test`) and `command:` steps (P6, F502), or `bd`, `git` and tool probes (E9, F503). A login gate shell and an agent's own shell re-read the operator's startup files (D45, F504). An agent process with the operator's uid can read orch's environment through `/proc` (D6, F505) and call the keyring itself (D43, F506). A direct `orch secret` against its own workspace is refused (P117, F507). Output of agents and steps reaches run logs and, cut and redacted, hold tickets as today (D24, D2, F509). No flow from P129 or P130 reaches D2, D4, D23 or D39.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml, exports variables, orch secret, orch doctor, orch run"/]
    E9[/"E9 Programs on PATH: bd, git, tool probes"/]
    D7[("D7 loaded orch.toml: notify ntfy_url, ntfy_token (string or reference table), secrets keyring_service")]
    D44[("D44 orch process environment: ORCH_SECRET_*, reference env names")]
    D45[("D45 shell startup files: ~/.profile, ~/.bashrc (read by bash -lc and agent shells)")]
    D32[("D32 orch log: ntfy not sent, ntfy failed Type, start lines, config reload failed")]
    D24[("D24 data_dir/logs/*.log: run and step output")]
    P117["P117 cli.main refusal guard: REFUSED_IN_AGENT_RUN (+ secret)"]
    P128["P128 Config.load / reload_if_changed: secrets.check_tables, parse_ref, keyring_service; bind once at import"]
    P129["P129 secrets.resolve / source / _lookup / _keyring (env, then keyring; no cache)"]
    P130["P130 notify.notify: resolve per send, scheme check, token check, urllib POST, _log_text"]
    P131["P131 util.sh + secrets.child_env_drop (after scrub_env and extra_env, before unset)"]
    P132["P132 cli.cmd_secret: set, check, list, rm; secrets.store / remove"]
    P133["P133 doctor._check_secrets (host check secrets)"]
    P134["P134 loop.run start lines: secrets.unresolved after preflight.check"]
  end
  subgraph HOSTZ["Per-user host services (same uid; outside orch's control)"]
    D43[("D43 OS keyring: Secret Service via D-Bus, macOS Keychain, Windows Credential Locker")]
    D6[("D6 /proc/PID/environ of the user's processes (Linux)")]
  end
  subgraph SUPZ["Third-party code (optional extra, installed on request)"]
    E16[/"E16 keyring package and its dependencies: SecretStorage, jeepney, cryptography"/]
  end
  subgraph NETZ["Network (untrusted)"]
    E4[/"E4 Notification channel: ntfy server, or the plugin notify hook"/]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI and every descendant (operator uid)"/]
    P6["P6 gate shell process: gate_setup, gate command, command: steps"]
    D2[("D2 Beads DB: hold tickets with redacted output tails")]
  end

  E2 -->|"F480 references, env names, keyring_service"| D7
  E2 -->|"F481 export ORCH_SECRET_* for the orch process · value TLP:RED"| D44
  E2 -->|"F482 orch secret set name · value from getpass or stdin line 1, never argv · TLP:RED"| P132
  P132 -->|"F483 refusal check before any read"| P117
  P132 -->|"F484 set_password / get_password + delete_password · TLP:RED"| D43
  P132 -->|"F485 source(ref) for check, list, rm note"| P129
  P132 -->|"F486 stored, removed, name: source, missing (places) · no value"| E2
  D7 -->|"F487 tables only; no secret read at load"| P128
  P128 -->|"F488 config reload failed: text without the bad name or value"| D32
  P128 -->|"F489 bind(provider): reference env names for the drop"| P131
  D44 -->|"F490 os.environ.get(one variable) · TLP:RED"| P129
  D43 -->|"F491 get_password(service, name) · may block on unlock · TLP:RED"| P129
  E16 -->|"F492 lazy import in _keyring only"| P129
  P130 <-->|"F493 resolve(ntfy_url), then resolve(ntfy_token) · value in a local variable"| P129
  P130 -->|"F494 HTTPS POST: URL with topic, Authorization Bearer token, text, Title · TLP:RED + AMBER"| E4
  P130 -->|"F495 ntfy not sent, ntfy failed Type (HTTP code), scheme line, NOTIFY text"| D32
  P130 -->|"F508 notify hook: text, title only"| E4
  P134 -->|"F496 source per reference"| P129
  P134 -->|"F497 secret name for key does not resolve: places"| D32
  P133 -->|"F498 source per reference (skipped in an agent run)"| P129
  P133 -->|"F499 ok source, fail hint, warn literal · no value"| E2
  D44 -->|"F500 os.environ copy"| P131
  P131 -->|"F501 agent env without ORCH_SECRET_* and env names"| E1
  P131 -->|"F502 gate env without ORCH_SECRET_* and env names"| P6
  P131 -->|"F503 bd, git, probes env without them"| E9
  D45 -->|"F504 login shell / agent shell re-reads startup files"| P6
  D45 -->|"F504"| E1
  E1 -.->|"F505 read /proc/orch-pid/environ (same uid) · R-155"| D6
  E1 -.->|"F506 keyring call of its own (python -c, secret-tool) · R-155"| D43
  E1 -->|"F507 orch secret check / list / set / rm against its own orch.toml → refused"| P117
  P6 -->|"F509 output → run logs; redacted tail → hold tickets"| D24
  P6 -->|"F509"| D2
```

Trust-boundary crossings that matter:

- **D7 → F487 → P128 (operator or reviewed configuration → names used by orch).** Names and `env` are fullmatched and checked against the reserved list before they become a variable name, a keyring argument or a drop entry; texts never echo them (**REQ-196**, **REQ-197**).
- **D44/D43 → F490/F491 → P129 (secret stores → orch's process).** One variable, then one keyring entry, at use, no cache; backend errors by type only (**REQ-198**, **REQ-199**); a blocking backend is **R-156**.
- **E16 → F492 (third-party code → orch's process).** Only on request, bounded, one lazy importer (**REQ-200**, **R-160**).
- **P130 → F494 → E4 (a value → the network).** Only from orch's process, the token restricted to visible ASCII (**REQ-207**); the response only by type and status (**REQ-204** (a)); transport limits are **R-161**; the committed topic is **R-158**.
- **P131 → F501/F502/F503 (orch's environment → every child).** Secret variables removed after `extra_env` (**REQ-205**, **REQ-12** (d)); undone by startup files (**R-159**); a surprised operator is **R-157**.
- **E1 → F505/F506 (agent process → per-user stores).** Not controllable by orch (**R-155**); the orch paths are refused or skipped (**REQ-13** (f), **REQ-203** (e)).
- **E2/E1 → F482/F507 → P132 (command input → the keyring).** Value never from argv, never printed; refused in the run's own workspace (**REQ-201**, **REQ-202**, **REQ-13** (f)).

Data classes: secret values (the ntfy URL with its topic, the ntfy token) are TLP:RED on F481, F482, F484, F490, F491, F493 and F494. Reference names, `env` names, the keyring service, sources and places are TLP:CLEAR in this public repo and TLP:AMBER in a private workspace. Notification text and titles on F494 and F508 are the existing TLP:AMBER flow. No flow carries a value into D2, D4, D23, D24, D32 or D39.

## Needs-human-triage surfaces (ADR-0048)

```mermaid
flowchart LR
  subgraph AOZ2["Agent zone (untrusted)"]
    E1[/"E1 work agent, reviewer (writes findings, failure text)"/]
    E1A[/"E1 answerer (read-only answer tool)"/]
    D3A[(".orch-result.json of the answer run = D3")]
  end
  subgraph OZ2["Orch zone (operator)"]
    P145["P145 kinds.triage_stop (from kinds.escalate)"]
    P146["P146 kinds.process_answer, stop path"]
    D4[("D4 state.json: attempts, review_rounds, findings, history")]
    D13[("D13 questions/*.json: stop, context, triage_role")]
    D7[("D7 orch.toml: roles.*.needs_human_triage, question_triage")]
  end
  D2[("D2 Beads DB")]
  E4[/"E4 human (notification, orch status, log)"/]

  E1 -->|"F558 findings / history entries · untrusted, TLP:CLEAR"| D4
  D7 -->|"F559 needs_human_triage, question_triage · operator"| P145
  D4 -->|"F560 findings or last two history entries, cut to 4000 · untrusted"| P145
  P145 -->|"F561 question ticket (question, role:<triage>, blocks tid) · argument lists"| D2
  P145 -->|"F562 question file: fixed question, context, stop = cause · orch-written"| D13
  D13 -->|"F563 q_format: question, context, Before needs-human line · untrusted context"| P146
  P146 -->|"F564 answer prompt (data, not instructions)"| E1A
  D3A -->|"F565 escalate, option, answer, reason · untrusted"| P146
  P146 -->|"F566 reset attempts or review_rounds of blocks to 0"| D4
  P146 -->|"F567 needs-human label + reason (one_line 200), or close question"| D2
  P146 -->|"F568 log, Ticket needs you, needs_human / answered hook, orch status · cleaned"| E4
```

## Office-hours surfaces (ADR-0045)

### Data flow of the machine settings file, the active profile and its effects

The operator (E2) writes D-MS (F531) and may point orch at another file through `ORCH_MACHINE_CONFIG` in orch's environment (D44, F532). P137 resolves the path (F532), reads the file at `orch run` start and on every change of mtime or size (F533), and hands the checked `Settings` to P138 (F534). A broken file at start goes to stderr with exit 2; a broken file on reload is logged once per version (D32, F538) and the last valid settings stay. P138 applies the pass's `Active` to the loop's hold points (F535), to the priority of the child process group started by `util.sh` (P131, F536) and to the gate environment (P6, F537). `orch status` and `orch doctor` (P139) read D-MS on their own (F539) and print the schedule text to the operator (E2, F540). An agent (E1) running as the same user can, outside its confinement, write D-MS (F541); that is the accepted threat R-174.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: writes machine.toml, sets ORCH_MACHINE_CONFIG, reads orch status / orch doctor"/]
    D44[("D44 orch process environment: ORCH_MACHINE_CONFIG, XDG_CONFIG_HOME, APPDATA")]
    DMS[("D-MS machine settings file: [schedule], [schedule.windows.*], [profiles.*] (per user and machine, outside the workspace)")]
    D32[("D32 orch log: schedule switch and hold lines, schedule reload failed")]
    P137["P137 schedule.settings_path / load / reload_if_changed: fixed sets, integers, unknown keys rejected, ScheduleError"]
    P138["P138 schedule.update / current (loop only): Active of the pass, held kinds"]
    P139["P139 cmd_status schedule block, doctor check machine-settings (read-only)"]
    P131["P131 util.sh group=True: Popen, then os.setpriority(PRIO_PGRP, pid, nice)"]
    LOOP["loop.run hold points: next_ticket held, _merge_pending_ready skipped, pipeline.tick no step start"]
  end
  subgraph GZ["Gate / agent process groups (run the gate command and agent tools with the operator's rights)"]
    P6["P6 gate shell: gate_setup + command, env ORCH_GATE_WORKERS"]
    E1[/"E1 Coding agent (A1), same uid"/]
  end
  E2 -->|"F531 write file · schedule times, zone, limits · TLP:AMBER"| DMS
  D44 -->|"F532 path from ORCH_MACHINE_CONFIG / XDG / APPDATA · TLP:AMBER (user name in path)"| P137
  DMS -->|"F533 TOML bytes (mtime, size) · TLP:AMBER"| P137
  P137 -->|"F534 Settings: names, times, kinds, integers · TLP:AMBER"| P138
  P138 -->|"F535 held kinds of the pass · TLP:CLEAR"| LOOP
  P138 -->|"F536 nice 0..19 · TLP:CLEAR"| P131
  P131 -->|"F536 setpriority on the new process group"| P6
  P131 -->|"F536"| E1
  P138 -->|"F537 ORCH_GATE_WORKERS=str(int) in extra_env · TLP:CLEAR"| P6
  P137 -->|"F538 switch, hold and reload-failed lines · TLP:AMBER"| D32
  DMS -->|"F539 TOML bytes · TLP:AMBER"| P139
  P139 -->|"F540 Schedule block, machine-settings line · TLP:AMBER"| E2
  E1 -.->|"F541 write outside confinement (threat, R-174)"| DMS
```

Data classes: the schedule (working hours, time zone, skip dates) and the file path (with the user name) are personal operator data, TLP:AMBER; they stay on the machine, are never committed, never reach an agent prompt and go only to the log and the operator's terminal. `ORCH_GATE_WORKERS`, the held kinds and the niceness are TLP:CLEAR.

**Trust zone of D-MS.** D-MS is operator configuration like `orch.toml` (D7) and sits in the operator zone; the list of operator inputs in "Trust boundaries" names it. It adds no new trust-boundary crossing and no new class of untrusted input: its only untrusted writer is an agent with the operator's uid acting outside its confinement (F541), the same reach an agent has to `orch.toml`, `state.json` or the operator's shell startup files (D45), and it gains less there (OH1).

Four properties matter:

- **Nothing in the file is run, opened as a path or shown to an agent.** The file holds names, times, kinds from fixed sets and integers; every value is checked before use; `ORCH_GATE_WORKERS` is an integer orch formats itself; `nice` only lowers the priority. The ticket's gate command (metadata `test`, ADR-0181) stays the only command taken from a ticket (ADR-0045 Invariants).
- **A hold only skips a pass.** A held kind delays ticket starts, merges or pipeline steps; it never merges, never skips an approval, never moves a branch and writes no state (ADR-0030 and ADR-0019 invariants unchanged).
- **The reuse fingerprint does not change.** `ORCH_GATE_WORKERS` reaches the gate only through the environment, like the temp dirs of ADR-0042, so a gate that passed with 12 workers is not repeated with 2, and the variable cannot make a failing tree count as passed.
- **A broken file never stops a running loop.** On reload the last valid settings stay; at `orch run` start exit 2 is intended, like a `ConfigError` of `orch.toml`.

**Implementation status (checked against the code on this branch, 2026-10-26).** Implemented. `src/beads_orch/platform/schedule.py` is the one reader of D-MS (`settings_path`, `load`, `active`, `describe`, `start`, `reload_if_changed`, `update`, `current`, `now`); it imports only the standard library, `flow` and `util`. `loop.run` calls `schedule.start()` at startup (exit 2 on `ScheduleError`) and `schedule.reload_if_changed()` and `schedule.update(...)` right after `C.reload_if_changed()` in every pass, joins `tickets` to the dispatch hold and skips `_merge_pending_ready` and `pipeline.tick` for `merges` and `pipeline`. `adapters.gate.stage_run` adds `ORCH_GATE_WORKERS` and passes `nice` from `schedule.current()` unless called with `profile=False` (only `probe_gate`); `agents.run_agent` passes `nice` and no worker count; `util.sh(..., group=True, nice=...)` calls `os.setpriority(os.PRIO_PGRP, p.pid, nice)` after `Popen` and logs an `OSError`. `cli.cmd_status` and the doctor check `machine-settings` load the file read-only. `cli`, `doctor`, `gitops` and `agents` import `schedule` only inside functions, so `orch-agent` (`agentcli`) never loads it. The OH7 defect is fixed: `ScheduleError` replaces non-printable characters of the whole message (path, key and problem) with `?`, and `describe` cleans the path, the zone name and the error text, so the start error, the `schedule reload failed` line and the `orch status` block print no raw control character. The controls below are the design of ADR-0045 and the spec requirements REQ-255 to REQ-262 (class `spec`), with the tests listed in the mapping below. Their Requirement index lines are in the index; `tests/unit/test_req_index.py` resolves `spec` lines against living specs and the specs of open changes, so the `test_req255_…` … `test_req262_…` tests pass before the change is archived. No `security` REQ is derived here: no surface adds a new trust-boundary crossing or a new class of untrusted input (see "Trust zone of D-MS").

## Parallel-dispatch surfaces (ADR-0046)

### Data flow of jobs, limits, readings and the status block

The operator (E2) sets the profile limits in D-MS (F542) and tool limits in D7 (F543); P137 and the config check hand them to the scheduler and to admission. P140 records each job in `runs` (F544) and recovers left entries at startup (F545). Inside a job, P142 reads D46 (F546) and the estimates from D23 (F549) before each start and writes the waiting reasons to D-pool (F550). P143 measures the agent's or gate's process group (F547) and P141 journals the numbers (F548). A reader run leases a snapshot slot in D12 (F553); an agent run there writes its result into its slot and P141 reads it from there (F554). P144 reads D4 and D-pool (F551) and prints the block to the operator (F552). The second interrupt kills the registered groups (F557). An agent (E1) can, outside its confinement, raise limits (F555, R-175), and inside its run it controls what its own processes allocate and whether they stay in the group (F556).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted): one orch run process"]
    E2[/"E2 Operator: writes machine.toml and orch.toml, reads orch status"/]
    DMS[("D-MS machine.toml: max_parallel, max_gates, memory_reserve_mb, cpu_target")]
    D7[("D7 orch.toml: [tools.<name>] max_parallel")]
    D4[("D4 state.json: runs (job id → kind, db, tid, pid, started, merging)")]
    DPOOL[("D-pool data_dir/pool.json: waiting starts and reasons")]
    D23[("D23 data_dir/runs.jsonl: peak_rss_mb, cpu_s")]
    D12[("D12 snapshot_root/repo and snapshot_root/.slot-k/repo")]
    P140["P140 scheduler: keys in memory, max_parallel, recovery, stop flag"]
    P141["P141 worker jobs: merge, summary, pipeline, ticket"]
    P142["P142 pool.admit / estimate: counts, memory, swap, CPU"]
    P143["P143 util.sh group registry, RSS sampler, os.wait4 reaper"]
    P144["P144 cmd_status Jobs block (read-only)"]
  end
  subgraph KZ["Kernel (trusted source, values shaped by running processes)"]
    D46[("D46 /proc/meminfo, /proc/pid/stat, statm, getloadavg, cpu_count, wait4 rusage")]
  end
  subgraph GZ["Gate / agent process groups (operator's uid)"]
    E1[/"E1 Coding agent (A1) and gate processes"/]
  end
  E2 -->|"F542 profile limits · TLP:CLEAR"| DMS
  E2 -->|"F543 tool limits · TLP:CLEAR"| D7
  DMS -->|"F542 checked integers"| P140
  D7 -->|"F543 checked integer"| P142
  P140 -->|"F544 add / remove runs entry via save_state · TLP:CLEAR"| D4
  D4 -->|"F545 runs at startup (recovery)"| P140
  P140 --> P141
  P141 --> P142
  D46 -->|"F546 MemAvailable, swap, load, cpus · TLP:CLEAR"| P142
  D46 -->|"F547 RSS and CPU of the group · TLP:CLEAR"| P143
  P143 -->|"F548 peak_rss_mb, cpu_s (numbers) · TLP:CLEAR"| D23
  D23 -->|"F549 last ten lines per (work, repo, tool)"| P142
  P142 -->|"F550 waiting reasons (orch-formatted) · TLP:CLEAR"| DPOOL
  DPOOL -->|"F551"| P144
  D4 -->|"F551 runs"| P144
  P144 -->|"F552 Jobs block · TLP:CLEAR"| E2
  P141 -->|"F553 lease and reset slot k"| D12
  E1 -->|"F554 result file in its slot (untrusted)"| D12
  P143 -->|"F557 killpg on second interrupt"| E1
  E1 -.->|"F555 edit limits outside confinement (threat, R-175)"| DMS
  E1 -.->|"F556 own allocation, CPU, setsid escape (PD2)"| D46
```

Data classes: limits, counts, job ids, ticket ids, tool and role names, the readings and the waiting reasons are TLP:CLEAR operational data; nothing new leaves the machine. The result file in a slot (F554) is agent output and stays untrusted as before (REQ-17).

**Trust zones.** The scheduler, the workers, the pool, the registry and the locks share orch's process and its zone; threads add no trust boundary. D-pool is written only by orch and read only by `orch status`; like D4, its only untrusted writer is an agent acting outside its confinement with the operator's uid. D46 is the kernel's view of processes that include the agent's: the numbers are shaped by what the agent runs but are measured by orch, never parsed from agent text (ADR-0046 Invariants). No surface adds a new trust-boundary crossing or a new class of untrusted input, so no `security` REQ is derived; the controls are the spec requirements REQ-263 to REQ-274 (class `spec`). (amended by ADR-0052) Claims and wanted keys live in the pool's memory inside the claiming job; they are not written to `runs` or D-pool, and their keys come from configured repo and branch names, never from agent output, so they add no element, flow or crossing (REQ-292). (amended by ADR-0057) `<data>/activity.json` is written only by `orch run` (atomic rewrite at phase start and end, emptied at start, removed at end), read only by `orch status` while the pid it names is alive, and holds no ticket or agent text (subjects are checked ids, repo, step, stage, tool names and versions).

Three properties matter:

- **No agent output reaches admission.** Estimates come from `peak_rss_mb` and `cpu_s`, which orch measures and rounds itself; no result-file field, ticket text or agent log line is read by P142. The ticket's gate command (metadata `test`, ADR-0181) stays the only command taken from a ticket; the new readings are file reads and `os` calls, no new subprocess and no `shell=True`.
- **Branches still move only through `merge_into`.** The per-`(repo, branch)` lock only orders orch's own threads; the compare-and-swap still rejects a moved target, and approval and the merge gate still come before the move (ADR-0019, ADR-0026 unchanged).
- **The serial default stays.** Without a settings file or with `max_parallel = 1` only slot 0 exists and one job runs at a time, in today's order.

**Implementation status: implemented** (checked against the code on this branch, 2026-10-27). `src/beads_orch/pool.py` holds the pool (`Pool`, `Job`, the job keys), the estimates (`estimate`, `Estimates`), the readings (`read_readings`), admission (`Admission`, `admit`) with the waiting list `<data>/pool.json` (`write_waiting`, `read_waiting`) and the snapshot slots (`lease_snapshot_slot`, `slot_root`, `slot0_leased`). `loop.run` is the scheduler: it offers `merge`, `summary`, `pipeline` and `ticket` jobs, recovers `runs` entries and an old `running` marker at startup, and handles the two interrupts, the release restart and job failures. `schedule.load` accepts the four profile keys, `config` checks `[tools.<name>] max_parallel`, `util.sh(..., group=True)` registers, samples and reaps process groups, `beads.bd` holds a lock per database, `merge_into` and `sync_integration` hold a lock per `(repo, branch)`, and `cmd_status` prints the Jobs block. Only ticket jobs write `runs` entries; merge, summary and pipeline jobs are held in the pool's memory only, so `orch status` does not list them and they leave nothing to recover (an interrupted merge or pipeline step has moved no branch and runs again). The three defects found in the plan are resolved:

- **`runs` is a per-entry section of `save_state`** (PD8): `runs` is in `state._DICT_SECTIONS`. Tests: `tests/unit/test_state.py::test_req264_runs_entries_of_two_state_copies_are_both_kept` and `::test_req264_tickets_entries_of_two_state_copies_are_both_kept_and_runs_end_empty`.
- **Every reader run uses its slot, not `C.snap`** (PD4): the answerer, the ranker, the planner kinds and the system roles run in their leased slot with its result path, and `_run_once` deletes only its own result file. Tests: `tests/integration/test_gitops.py::test_req269_two_readers_at_once`, `::test_req269_plan_reads_its_own_slot`, `tests/integration/test_snapshot_slots.py::test_req269_answer_and_rank_at_once_use_their_own_slot` and `::test_req269_run_once_deletes_only_its_own_result`.
- **The Jobs block cleans every printed field** (PD9): `cli._job_lines` prints every value from `runs`, an old `running` marker and `pool.json` through `core.text.one_line`. Test: `tests/integration/test_req_status_text.py::test_req274_no_raw_control_characters`.

## Id-allocation assessment (ADR-0051)

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    OP[/"E2 Operator"/]
    D4[("D4 state.json: ids section")]
    D7[("D7 orch.toml: repos, adr_dir, security_dir")]
    D18[("D18 base branch ref and tree")]
  end
  subgraph AOZ["Agent zone (untrusted: agent output + agent input)"]
    E1[/"E1 Agent CLI and every descendant"/]
    D19[("D19 integration branches: content agent-written, reviewed")]
    D22[("D22 ticket, docs/, release branches: agent commits, unreviewed")]
  end
  subgraph AIZ["orch code on agent input (trusted code, untrusted arguments)"]
    P2["P2 beads_orch.app.cli.agent: ask, backlog, ids, result"]
    P147["P147 cli.cmd_ids: check, scan, reserve"]
  end

  E1 -->|"F569 orch-agent ids PREFIX --count N; env ORCH_DB, ORCH_TICKET · untrusted argv · CLEAR"| P2
  OP -->|"F570 orch ids PREFIX --count N --repo DB · operator argv (an agent shell can run it too) · CLEAR"| P147
  P2 -->|"F571 cmd_ids(prefix, count, repo=ORCH_DB, owner=ORCH_TICKET)"| P147
  D7 -->|"F575 configured paths and repos · trusted config"| P147
  D18 -->|"F572 git for-each-ref + git grep -o -E -e CSI?WORD*PREFIX[0-9]+WORD* refs -- paths · boundary-filtered integers of 1–6 digits only · CLEAR (ADR-0051 amended by beads-orch-xz53)"| P147
  D19 -->|"F572"| P147
  D22 -->|"F572 untrusted branch content"| P147
  P147 <-->|"F573 under state_lock: read ids, prune, choose, write ids entries only · CLEAR"| D4
  P147 -->|"F574 stdout PREFIX+n lines; stderr fixed text, git stderr one_line(clean())"| E1
  P147 -->|"F574"| OP
```

## Runtime-visibility assessment (ADR-0057)

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted): orch run, orch status, orch queue"]
    E2[/"E2 Operator: console, orch status, orch queue"/]
    P140["P140 scheduler (collect calls progress.beat)"]
    P141["P141 worker jobs: gates, agent runs, pipeline steps, release sub-steps"]
    P148["P148 progress: phase registry, beat, estimate, activity writer"]
    DACT[("D-activity data_dir/activity.json: v, pid, phases")]
    D23[("D23 data_dir/runs.jsonl")]
    D4[("D4 state.json")]
    D13[("D13 data_dir/questions/*.json")]
    P80["P80 pipeline._release_steps"]
    P144["P144 cmd_status Jobs and Activity blocks (read-only)"]
    P149["P149 cmd_queue: dispatch_order quiet, skipped reasons (read-only)"]
  end
  subgraph AOZ["Agent-writable data (untrusted)"]
    D2[("D2 Beads DB: ids, status, labels, dependencies")]
  end
  subgraph NZ["Network / notify hook"]
    E4[/"E4 Notification channel (ntfy URL or notify hook)"/]
  end
  P140 --> P148
  P141 --> P148
  P148 -->|"F576 atomic rewrite at phase start and end · checked ids, names, versions · TLP:CLEAR"| DACT
  DACT -->|"F577 read_activity, pid alive"| P144
  P144 -->|"F552 Activity block, one_line · TLP:CLEAR"| E2
  D23 -->|"F578 last ten matching lines, duration_s"| P148
  P148 -->|"F579 start lines and heartbeats, one_line · TLP:CLEAR"| E2
  D2 -->|"F580 bd ready, bd list, bd show of a dependency (reads only)"| P149
  D4 -->|"F580 state, pauses, runs, reviews"| P149
  D13 -->|"F580 open questions"| P149
  P149 -->|"F581 order and reasons, text one_line or json.dumps · TLP:CLEAR"| E2
  P80 -->|"F582 pipeline db: release version started · TLP:CLEAR"| E4
```

## Container-engine surfaces (ADR-0083)

### Data flow of engine settings, classification, leases, start clean-up, snapshot and sweep

The operator (E2) writes `[containers]` into D7; P128 checks it and hands the settings, with the endpoint resolved from a secret reference where one is used, to P150 (F583). P150 `adapters/containers.py` is the only process that starts engine or compose programs. It classifies the engine with `info --format json` through the endpoint (F584). A lease checks that `base_rev` is on the base branch and writes the compose file from `git show <base_rev>:<path>` of the main checkout into a fresh `0700` directory below orch's temporary directory (F585), creates the project without starting it (F586), inspects every container of the project and every named volume a container mounts (F587; the volume's `Driver` and `Options`, because a `local` volume with `driver_opts` `o: bind` is a host path that container `inspect` reports as `Type: volume`, REQ-423 (b)), starts it only when the check passes (F588) and tears it down on every exit (F589). At `orch run` start, after the instance lock, P40 has P150 remove this workspace's leftover objects (F590). Around every agent run P1 has P150 take a snapshot of the engine's object ids (F591) and sweep new ones afterwards (F592); the log and the ticket's history get one line per object and one summary line (F593). Doctor's `containers` check (P50) calls P150 and prints the variant (F594). P1 starts the agent without the seven engine variables (F595). A same-uid agent (E1) can still reach the engine directly, outside every designed flow (F596; the R-180 class, and R-181 for an opted-in rootful engine). (added by beads-orch-0uek.23) During F586 the compose program itself can read operator host files and orch's environment (D47) when the compose file names an absolute or `../` path in `env_file`, `label_file`, `build`, `extends` or `include`, or interpolates `${VAR}`; F597 is that threat path, not a designed flow (R-188), closed by the amended REQ-423. (beads-orch-0uek.47) A YAML tag (`!!binary` of the key name, decoded by docker compose) hides such a key from the word rule; REQ-423 (e) refuses any `!` in the compose text as well.

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted): one orch run process"]
    E2[/"E2 Operator: writes orch.toml, reads orch doctor and the log"/]
    D7[("D7 orch.toml: [containers] engine, endpoint, compose, tls_dir, allow_rootful, agent_objects")]
    P128["P128 Config.load: check [containers], resolve endpoint secret"]
    P150["P150 containers.py: settings, variant, lease, cleanup, snapshot, sweep (util.sh argument lists, timeouts, endpoint per call)"]
    P40["P40 loop.run start: after the instance lock, before the first pass"]
    P1["P1 agents.run_agent: scrub_env, snapshot before, sweep after the leftover-process step"]
    P50["P50 doctor.run: host check containers"]
    D32[("D32 orch log: variant, refusals, removed or reported engine objects, failures")]
    TMP[("orch temporary directory: fresh 0700 lease directory with one compose file")]
    D47[("D47 operator host files and orch's environment: credentials, other repos' .env, home directory, exported secrets")]
  end
  subgraph RRZ["Reviewed repo content (trusted as far as review goes)"]
    D18[("D18 base branch ref and tree: compose file at base_rev")]
  end
  subgraph AOZ["Agent zone (untrusted: agent output + agent input)"]
    E1[/"E1 Coding agent (A1, A2 through A1), same uid"/]
    D2[("D2 Beads DB: ticket history")]
  end
  subgraph EEZ["Engine endpoint (new boundary): rootless-local, remote, or rootful-local with allow_rootful"]
    E18[/"E18 Container engine: podman or docker CLI and its service; containers, pods, volumes, networks"/]
  end
  E2 -->|"F583 write [containers] · TLP:AMBER (endpoint may hold a user name)"| D7
  D7 -->|"F583 table · checked types, values, keys"| P128
  P128 -->|"F583 settings, resolved endpoint · TLP:AMBER"| P150
  P150 <-->|"F584 info --format json via --url or -H; rootless flag, scheme decides remote · untrusted JSON"| E18
  D18 -->|"F585 git merge-base --is-ancestor, git show base_rev:path (main checkout, never a worktree) · TLP:CLEAR"| P150
  P150 -->|"F585 write compose file"| TMP
  TMP -->|"F586 compose -p project -f file up --no-start; endpoint in extra_env only"| E18
  P150 <-->|"F587 inspect JSON of the project's containers: mounts, Privileged, devices, CapAdd, SecurityOpt, network/PID/IPC/UTS/user/cgroup namespace mode, Rootfs, labels; volume inspect of each mounted named volume: Driver, Options · untrusted"| E18
  P150 -->|"F588 compose start, only after the check passed"| E18
  P150 -->|"F589 teardown: compose down (-v), rm -f / pod rm -f / volume rm / network rm by project label"| E18
  P40 -->|"F590 cleanup(cfg)"| P150
  P150 <-->|"F590 list by label com.docker.compose.project prefix orch-workspace id-, remove in order"| E18
  P1 -->|"F591 snapshot() before the run"| P150
  P150 <-->|"F591 ps -a, pod ls, volume ls, network ls ids · untrusted JSON"| E18
  P1 -->|"F592 sweep(before, ticket) after the run"| P150
  P150 <-->|"F592 list again; remove new objects outside open leases, or report only"| E18
  P150 -->|"F593 one line per object: kind, id cut to 12, name cut to 80 · TLP:CLEAR"| D32
  P150 -->|"F593 history line: Removed n engine object(s) the agent run left"| D2
  P50 -->|"F594 variant(cfg), compose version"| P150
  P50 -->|"F594 containers line: ok variant, warn rootful opt-in, fail reason, skip"| E2
  P1 -->|"F595 agent environment without DOCKER_HOST, DOCKER_CONTEXT, DOCKER_CERT_PATH, DOCKER_TLS_VERIFY, CONTAINER_HOST, CONTAINER_CONNECTION, CONTAINER_SSHKEY"| E1
  E1 -.->|"F596 direct engine CLI call with the operator's uid (threat, R-180; R-181 when rootful)"| E18
  D47 -.->|"F597 compose reads env_file, label_file, build context, extends, include paths outside the lease directory and interpolates ${VAR} into container env, labels, images · TLP:RED (threat, R-188; refused by REQ-423)"| E18
```

Data classes: the endpoint is operator configuration and may carry a user name (`ssh://user@host`), TLP:AMBER; it reaches only the engine child processes (argument or `extra_env`), never orch's own environment, a prompt or an agent. The compose file is reviewed repo content of the base revision, TLP:CLEAR. Engine listings and `inspect` JSON are untrusted data: parsed as JSON, only known fields used, ids and names passed back only as single argument-list elements and cut in log and history lines. Object ids and names in the log and history are TLP:CLEAR. D47 holds operator credentials and other repos' secrets, TLP:RED; it is in the operator zone and must not cross to E18: with the amended REQ-423 the lease refuses compose files that name host files and gives compose an allow-listed environment, so F597 carries nothing.

**Trust zone of E18.** The engine endpoint is a new boundary (trust row "Engine endpoint" in [threat-model.md](threat-model.md#trust-boundaries)). Only P150 crosses it by design (F584..F592). F596 is not a designed flow: the scrub (F595) removes endpoints inherited from the operator's shell, but a process of the operator's uid can still run the engine CLI against the default local endpoint, so only OS isolation (`beads-orch-yjj`, R-35) separates agents from the engine. Gate processes (P6) keep orch's environment and are not drawn here: whether gates get engine access is the open question ADR-0083 leaves to `gate-services`.

**Implementation status (2026-10-31).** Planned. `containers.py` does not exist yet; the flows are the design of ADR-0083 and the spec requirements REQ-421..REQ-427 (class `spec`), with the tests listed in the mapping paragraph after the Requirement index in `security-requirements.md`. STRIDE rows CE1..CE9 are in the "Container-engine assessment (ADR-0083)" of `threat-model.md`, CE10 (D47, F597) with the "Compose host-file assessment (beads-orch-0uek.23)".

## Review-requests surfaces (ADR-0090)

### Data flow of the review-branch push, the pull or merge request, the approval read-back and the doctor check

Only for a repo with `[repos.<db>.review_requests]`; without the table none of these flows exists. At each pass, after `_summarize_waiting` and before `_merge_pending_ready`, `loop._sync_review_requests` hands each open `ready-to-merge` unit that merges into the base branch to `reviewreq.sync_unit` (P151). P151 reads the checked table from `orch.toml` (D7, F598) and the unit's branch, tip, decision entry, summary and ticket title from orch's state and Beads (D4, D2, F599). It resolves the provider token through the secret resolver (P129, F600) at each use. When the tip differs from `pushed_tip`, it calls `gitops.push_review_branch` (P152, F601). P152 applies the branch rule, asks the remote for its base branch with `git ls-remote` (E19, F602), checks that the local base's merge base is contained in that oid, and runs the single fixed `git push` (F603); the `git` child authenticates with the operator's credential helper or SSH key (D48, F604). P151 then finds, opens or updates the one request through the provider's `Ctx.call` and `http_json` (E19, F605), and with `approvers` set reads the request's head and reviews or approvals (F606). It writes the validated `review_request` record and, under REQ-465's rule, an approval record `{"by": "<provider>:<login>", "at", "tip"}` (D4, F607), which the existing merge path (P64, P63, P32, P33 of the approval-policy and short-command sections) uses at the next pass. Log lines and the once-per-reason notification go to the orch log and the notification channel (D32, E4, F608). `orch doctor` (P50) runs the `review-requests` check (P153): locally it checks the provider, `git remote get-url`, the token's source and `approvers`; with `--live` it also runs `git ls-remote` and `provider.access` against the host (E19, F609), and prints fixed lines (E2, F610).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: orch.toml, orch doctor, orch status, orch pending, orch approve"/]
    D7[("D7 loaded orch.toml: repos.db.review_requests (provider, project, remote, api_url, approvers: policy; token reference: secret)")]
    D4[("D4 state.json: review_request record, approvals, approval_summary, decision entry")]
    D32[("D32 orch log")]
    D48[("D48 operator git credentials: credential helper, SSH key")]
    P129["P129 secrets.resolve (env, then keyring; no cache)"]
    P50["P50 doctor registry"]
    P64["P64 loop._merge_pending_ready (existing merge path)"]
    P151["P151 adapters/reviewreq.py: http_json, GitHub and GitLab providers; app/reviewreq.py: sync_unit, read_approval (provider plugins run here, contained)"]
    P152["P152 gitops.push_review_branch: branch rule, published-base check, the only git push"]
    P153["P153 doctor check review-requests (local; network only with --live)"]
  end
  subgraph AOZ["Agent-writable data (untrusted)"]
    D2[("D2 Beads DB: ticket title, branch: label")]
    D19[("D19 unit branch: integration or ticket branch, agent-written commits")]
  end
  subgraph NETZ["Network (untrusted)"]
    E4[/"E4 Notification channel (ntfy URL or notify hook)"/]
  end
  subgraph GHZ["Git host (untrusted, ADR-0090): crossed only by P151, P152, P153"]
    E19[/"E19 Git host: provider API (api_url) and git remote (remote)"/]
  end

  D7 -->|"F598 checked table; token as a reference only · TLP:CLEAR (AMBER in a private workspace)"| P151
  D4 -->|"F599 unit, tip, pushed_tip, body_sha, decision entry, cleaned summary (agent-written)"| P151
  D2 -->|"F599 ticket title (agent-written) · untrusted"| P151
  P151 <-->|"F600 resolve(token) per use · value in a local variable · TLP:RED"| P129
  P151 -->|"F601 push_review_branch(db, unit_branch, tip)"| P152
  D19 -->|"F601 tip oid of the unit branch"| P152
  P152 <-->|"F602 git ls-remote --heads remote refs/heads/base · 60 s, GIT_TERMINAL_PROMPT=0 · remote oid untrusted"| E19
  P152 -->|"F603 git push --porcelain --no-follow-tags --no-verify remote tip:refs/heads/branch · 120 s · unit commits and agent-written code · TLP of the repo"| E19
  D48 -->|"F604 credentials to the git child only, never the provider token · TLP:RED"| P152
  P151 -->|"F605 HTTPS find, open, update: Authorization Bearer token, title, body (orch header, fenced agent-written summary, decision, tip) · TLP:RED + repo TLP"| E19
  E19 -->|"F606 answers: number, URL, head, review states, logins · ≤ 1 MiB JSON, no redirect to another origin · untrusted"| P151
  P151 -->|"F607 review_request (validated fields, fixed error reasons); approval record by provider:login at tip"| D4
  D4 -->|"approvals (existing flow)"| P64
  P151 -->|"F608 log: repo, unit, provider, method, path template, status, fixed reason · no body, no token"| D32
  P151 -->|"F608 one notification per unit and reason; one info on a recorded approval"| E4
  P50 --> P153
  P153 <-->|"F609 --live only: git ls-remote --heads remote; provider.access GET project permissions · token TLP:RED"| E19
  P153 -->|"F610 ok / warn / fail / skip lines: reference name and places, project, remote · never a value"| E2
```

Trust-boundary crossings that matter:

- **P152 → F602/F603 → E19 (local repo → the git host).** One function, one fixed argument list, the branch rule, the published-base check, fast-forward only, no tag (**REQ-463**, **R-195**). The commits published are the unit's own, by the operator's choice per repo (R-195 notes).
- **P151 → F605 → E19 (token and agent-written text → the git host).** The token only in the `Authorization` header to the origin of `api_url` (**REQ-462**, derived (b), **R-196**); text not written by orch fenced and inert (**REQ-464** derived (b), **R-194**), and every line of it starts with orch's fixed prefix so no line starts with `/` or a fence, whatever code-block rule the host's quick-action parser uses (**REQ-464** derived (c), assessment beads-orch-o5mg.31, **R-194**).
- **E19 → F606 → P151 → F607 → D4 (host answers → orch's state).** Untrusted data, validated fields only, never an argument or a ref (**REQ-466**); an approval only from a listed login at the pushed tip (**REQ-465**, **R-194**), and where the answer names no approved commit (GitLab `approved_by`) only when given after the tip was pushed, against a baseline stored per pushed tip (derived **REQ-465 (b)**, assessment beads-orch-o5mg.23); failures contained (**REQ-467**).
- **P153 → F609 → E19 (doctor → the git host).** Only with `--live`, no push, no request opened (**REQ-468**).
- **P129 → F600 and P131 (the token).** Resolved per use; `secrets.references` yields the token so `child_env_drop` removes its variable from the agent, gate and tool environments of the Secret-reference section (F501..F503).

Data classes: the provider token is TLP:RED on F600, F605 and F609; the git credentials on F604. The pushed commits, the description and the request metadata take the repo's TLP (TLP:CLEAR for this public repo, TLP:AMBER for a private workspace); publishing them to the configured host is the purpose of the feature. Log lines and doctor lines are TLP:CLEAR here and TLP:AMBER in a private workspace.

## Gate-selection surfaces (ADR-0175)

### Data flow of the standalone scope, the attempt gate's changed-paths file and the base gate

This section refines the [gate-scope surfaces](#gate-scope-surfaces-adr-0028); the elements P5, P6, P43, P92, P93, P97, P98, D2, D4, D7, D8, D18, D23, D32, D40, E1, E2 and E9 are the ones defined there and in the main diagram. New are the base gate job (P154), its worktree (D49) and the flows F611–F626.

The operator (E2) sets `standalone_test_command` and `base_gate_every` in `orch.toml` (D7). Config load and reload (P98) validate both and hand them to the scope choice (P92) and the base gate job (P154) (F611). At a ticket merge P92 builds the scope from orch's merge spec only: kind `TICKET_INTO_BASE` and a non-empty `standalone_test_command` give `standalone`. It hands `run_gate` (P5) the scope, `standalone_test_command`, `changed_base = refs/heads/<base>` and the fingerprint with the suffix `standalone` (F612). After a passed standalone merge P92 counts it in `base_gate.<db>` in state (D4, F613); a full gate on the base tip (change merge, release, base gate) resets the count.

Attempt gates now also get the changed-paths file: P5 calls `gate_files` (P93) with scope `attempt` and `changed_base = refs/heads/<ticket_base>` (the integration branch of a member, else the base branch) and no report directory (F626). P93 then runs the same argv-list `git diff` (F357–F359) and writes D40 (F360), `*` on a failure; P6 reads it as data (F364), and this repo's selector (P97) narrows the `attempt`, `integration` and `standalone` scopes by component, never `full`. Since ADR-0185 P97 also reads each integration and e2e test module's home marker `component(<name>)` from D8 by `ast` only, never executing it, and keeps the tests whose home is a changed component or cannot be read, the direct importers and the `contract` tests of the changed components (REQ-175 (g)); it no longer keeps every test that starts `orch`.

When the count reaches `base_gate_every`, the loop's pass after the merge pass starts P154. It reads the count, the counted ticket ids and the commit of the last full gate from D4 (F614). It creates a worktree detached at `refs/heads/<base>` under orch's worktree root by `git worktree add --detach` as an argument list (E9, F615), which checks out the base tip (D18 → D49, F616). It asks P5 for one gate with scope `full`, `test_command`, `changed_base` = the recorded commit (else `*`), a report directory, stage `base` and ticket `base:<db>`, admitted like a merge gate (F617). P5 runs the gate shell (P6) on the base-tip code in D49 (F618) and journals the line through P43 into D23 (F369, F370). The outcome and output tail come back to P154 (F619). P154 resets the count and records the gated commit in D4 (F620). On a code failure or timeout it lists the repo's open issues with the label `base-gate` (D2, F621); if there is none, it creates one P1 `bug` by `bd create` as an argument list, the test ids from `gate_test_ids` and the counted ticket ids only inside an escaped JSON block (D2, F622). It logs every outcome and every exception (D32, F623) and removes the worktree in `finally` (E9, F615). Bug triage later hands the bug to an agent (E1, F624). Any agent with `bd` can create, edit or close issues labelled `base-gate` (F625).

```mermaid
flowchart LR
  subgraph OPZ["Operator zone (trusted)"]
    E2[/"E2 Operator: edits orch.toml"/]
    E9[/"E9 git (operator-installed; argv list, untrusted output)"/]
    D7[("D7 orch.toml: standalone_test_command, base_gate_every, test_command")]
    D4[("D4 state.json: gate_ok (fingerprint with scope suffix), base_gate.db: count, since, last full commit")]
    D23[("D23 runs.jsonl: gate lines, scope standalone, stage base")]
    D32[("D32 orch log: base gate lines")]
    P98["P98 config load and reload: both keys checked"]
    P92["P92 scope choice from orch's merge spec: integration / standalone / full; base_gate counter"]
    P5["P5 app.gate composition: run_gate, classify_gate, gate_test_ids"]
    P93["P93 gate_files / remove_gate_files (git diff argv, mkstemp)"]
    P43["P43 journal.append_gate"]
    P154["P154 app/basegate.py base gate job: trigger, detached worktree, bug filing (every exception caught)"]
  end
  subgraph REPOZ["Reviewed repo content (git; trusted as far as review goes)"]
    D18[("D18 base branch ref refs/heads/base")]
    D49[("D49 wt_root/db base-gate worktree: detached at the base tip, orch-owned, removed after the run")]
  end
  subgraph TMPZ["Gate temp dir (operator uid · 0600 · writable by the gate)"]
    D40[("D40 orch-gate-changed-*: NUL-separated paths or *")]
  end
  subgraph GZ["Gate zone (untrusted command and code · operator rights)"]
    P6["P6 gate shell process"]
    P97["P97 tests/affected.py --orch-affected: by home component (ADR-0185), attempt / integration / standalone only"]
    D8[("D8 attempt or merge worktree: agent-written code and tests")]
  end
  subgraph AOZ["Agent zone (untrusted)"]
    E1[/"E1 Agent CLI: bug triage and fix agents; any agent with bd"/]
    D2[("D2 Beads DB: base-gate bugs, tickets")]
  end

  E2 -->|"edits keys · CLEAR"| D7
  D7 -->|"F611 standalone_test_command (str), base_gate_every (int ≥ 1) · validated, else ConfigError / old config kept"| P98
  P98 -->|"F611 validated keys"| P92
  P98 -->|"F611"| P154
  P92 -->|"F612 scope standalone, standalone_test_command, refs/heads/base, fingerprint(+standalone)"| P5
  P92 -->|"F613 count + 1, since += ticket id (orch's merge spec); reset on a full base gate"| D4
  P5 -->|"F626 attempt: gate_files(scope attempt, refs/heads/ticket_base), no report dir"| P93
  P93 -->|"F357 git diff --name-only -z ... base...HEAD -- · argv"| E9
  P93 -->|"F360 names or *"| D40
  D40 -->|"F364 read as data"| P6
  P6 --- P97
  D8 -->|"F364 sources and component / contract markers, ast.parse only, never executed; tests/components.py"| P97
  D4 -->|"F614 count, since, last full commit (orch-written)"| P154
  P154 <-->|"F615 git worktree add --detach path refs/heads/base; rev-parse; worktree remove · argv"| E9
  D18 -->|"F616 base tip checked out"| D49
  P154 -->|"F617 gate: scope full, test_command, changed_base = recorded commit or *, stage base, ticket base:db"| P5
  P5 <-->|"F618 argv [*gate_shell, script] in D49 · runs reviewed base code"| P6
  P6 <-->|"F618"| D49
  P5 -->|"F369 gate line stage base, scope full"| P43
  P43 -->|"F370"| D23
  P5 -->|"F619 outcome, output tail → gate_test_ids (≤ 10 checked ids) · untrusted"| P154
  P154 -->|"F620 reset count and since, record gated commit"| D4
  D2 -->|"F621 bd list: open issues labelled base-gate · argv"| P154
  P154 -->|"F622 bd create title -t bug -p 1 -l base-gate -d fixed text + json.dumps block · argv · AMBER"| D2
  P154 -->|"F623 started, filed, failed again; open bug id, env reason, exception (cut)"| D32
  D2 -->|"F624 bug text (ids inside escaped JSON) · AMBER to the provider"| E1
  E1 -. "F625 bd create / update / close with label base-gate · untrusted" .-> D2
```

Trust-boundary crossings that matter:

- **F612 (state and merge spec → the merge gate's command).** The `standalone` scope comes only from orch's merge spec and the operator's key; ticket text, labels and agent output never choose it, and the fingerprint suffix keeps a standalone pass from standing in for a full gate (REQ-169 (a)–(e), R-130).
- **F626 → F357 → F360 → F364 (agent-written tree → the attempt gate).** The attempt gate gets the same data file as merge gates: agent-chosen names cross into orch as git output and leave only as file bytes, never in the command string or an argv (REQ-170 (g)). Gate code may rewrite the file; that only narrows its own attempt gate, whose pass never stands in for a merge gate.
- **D18 → F616 → D49 → F618 (reviewed base code → the gate zone).** The base gate runs code already on the base branch, the release gate's class, in a checkout orch creates and removes (ADR-0019); it moves no ref (REQ-169 (g)).
- **F619 → F622 → F624 (gate output → Beads → an agent prompt).** Test ids from the output and ticket ids from state reach the bug only as checked ids inside escaped JSON, so no `TEST:` line or option forms (REQ-95 (k)). Prompt injection through test names is the accepted R-135 class.
- **F625 → F621 (agent → the dedupe check).** An open decoy issue labelled `base-gate` suppresses a second bug; the log, the journal and the next full gates still show the failure (R-215 residual, accepted in the band).

Data classes: test ids, ticket ids, commit ids and path names are project data, TLP:AMBER in a private workspace and TLP:CLEAR in this public repo. They stay local (D4, D23, D32, D40) except in the base-gate bug (D2), which reaches the Beads sync remote and the agent's provider like any ticket text (F622, F624). The gate environment is TLP:AMBER as before (F617, F618).
