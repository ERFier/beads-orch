## single-repo


### \[workspace\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| root | ".." | relative to this repo's directory; keep it relative (README, Security assumptions) | no |
| system_repo | $repo | this repo is the whole workspace | no |
| worktree_root | ".orch-worktrees" |  | no |
| snapshot_root | ".orch-snapshot" |  | no |
| temp_root | ".orch-tmp" | per-run temp dirs of gates and agents, outside every worktree | yes |
| prompts_dir | "orch-prompts" | optional: \`orch prompts --copy \<name\>\` copies a bundled prompt here | yes |

### \[plugins\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| modules | \[\] |  | no |
| files | \[\] |  | no |

### \[general\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| max_attempts | 2 |  | no |
| max_review_rounds | 2 |  | no |
| timeout_s | 3600 |  | no |
| poll_s | 30 |  | no |
| security_review_role | "security-review" |  | no |
| gate_shell | \["bash", "-lc"\] | argument list; the gate command is appended | yes |
| max_replans | 1 | completed replans per ticket before escalation goes to needs-human | yes |
| max_sendbacks | 3 | send-backs per ticket before it goes to needs-human | yes |
| wip_limit | 2 | new work waits while more tickets are in review or merge; 0 = off | yes |
| journal | true | append each agent run and gate to \<data_dir\>/runs.jsonl | yes |

### \[general.branch_prefixes\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| feature | "feature" |  | no |
| task | "feature" |  | no |
| bug | "fix" |  | no |
| chore | "chore" |  | no |
| docs | "docs" |  | no |

### \[notify\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| ntfy_url | "" | empty = console only; better: { secret = "ntfy-url" } (orch secret set ntfy-url) | no |
| ntfy_token | { secret = "ntfy-token" } | optional ntfy access token | yes |

### \[secrets\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| keyring_service | "beads-orch" | keyring service name; default beads-orch | yes |

### \[repos.$repo\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| path | $repo |  | no |
| level | "repo" |  | no |
| base_branch | $base_branch |  | no |
| require_approval | true |  | no |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes |
| test_command | $test_command |  | no |
| gate_setup | ". .venv/bin/activate" |  | yes |
| attempt_check_command | "ruff check . && ruff format --check ." |  | yes |
| attempt_test_command | "pytest -m 'not e2e'" |  | yes |
| reuse_gate_results | true |  | yes |
| gate_rerun | "pytest -q --lf --lfnf=none" |  | yes |
| integration_test_command | "pytest" | ticket merges into an integration branch; default test_command | yes |
| gate_target_s | 300 | file a gate-debt ticket when the median full merge gate exceeds 300 s | yes |
| gate_target_window | 10 | number of full merge gates in the median | yes |
| gate_debt_role | "test" | role of the gate-debt ticket | yes |
| test_budget_s | 30 |  | yes |
| test_budget_e2e | 5 |  | yes |
| test_budget_e2e_group | "tests/e2e" |  | yes |
| adr_dir | "docs/adr" |  | no |
| security_dir | "docs/security" |  | no |
| schemas_dir | "" |  | no |
| decisions_file | "docs/decisions.md" |  | no |
| contracts_file | "" |  | no |
| changelog_dir | "changelog.d" |  | no |
| role_notes_dir | "docs/agents" |  | no |
| openspec_archive | "openspec archive {name} --yes" |  | yes |
| openspec_validate | "openspec validate --all" |  | yes |
| notes | "" |  | no |
| name | "docs" |  | yes |
| paths | \["docs/**", "*.md"\] |  | yes |
| command | "make docs" |  | yes |
| stages | \["integration", "base"\] | optional; default attempt, integration, base | yes |

### \[repos.$repo.approval\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| threshold | 40 | a merge needs a human at or above this score | yes |
| labels | \["security-sensitive"\] | labels are set by planner agents and can be removed by any agent with bd: | yes |
| paths | \[\] | e.g. \["src/\<pkg\>/plugins/*", "prompts/*", "docs/agents/*", "AGENTS.md", "CLAUDE.md", ".gitattributes", "tests/fakes/*", ".github/*", "scripts/gate*"\] | yes |
| max_diff_lines | 400 |  | yes |

### \[tools.claude-opus\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no |
| add_dir_flag | "--add-dir" |  | no |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no |
| max_parallel | 1 | optional: agent runs of this tool at once (ADR-0046) | yes |
| agent | "claude-code" | strategy; default claude-code for a claude program, else generic | yes |
| provider | "anthropic" | tools of one provider pause together | yes |
| family | "claude" | informational, shown in the start line and \`orch status\` | yes |
| model | "opus" | informational | yes |

### \[tools.claude-opus-readonly\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Read,Glob,Grep,Write", "--disallowedTools", "Bash,Edit,NotebookEdit"\] |  | no |
| add_dir_flag | "--add-dir" |  | no |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no |

### \[tools.claude-sonnet\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "sonnet", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no |
| add_dir_flag | "--add-dir" |  | no |
| coauthor | "Claude Sonnet \<noreply@anthropic.com\>" |  | no |

### \[tools.codex\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"\] |  | no |
| coauthor | "OpenAI Codex \<noreply@openai.com\>" |  | no |

### \[roles.plan\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "plan" |  | no |
| description | "Follow-up planning after arch/security-arch tickets." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "planner.md" |  | no |
| notes | "architect" |  | no |

### \[roles.replan\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "replan" |  | no |
| tool | "claude-opus" |  | no |
| prompt | "replanner.md" |  | no |
| notes | "architect" |  | no |

### \[roles.arch\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "ADRs, schemas with examples, architecture docs." |  | no |
| tool | "claude-opus" |  | no |
| tools | \["claude-opus", "codex"\] | alternatives on the same tier, preferred first; exclusive with tool | yes |
| prompt | "architect.md" |  | no |
| reference | "none" |  | no |
| notes | "architect" |  | no |
| review_role | "" |  | no |
| run_tests | false |  | no |

### \[roles.security-arch\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "This repo's threat model, security requirements (REQ-*), risk register." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "security-architect.md" |  | no |
| reference | "none" |  | no |
| notes | "security-architect" |  | no |
| review_role | "" |  | no |
| run_tests | false |  | no |

### \[roles.impl-simple\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the relevant code pasted into the ticket, no decisions needed." |  | no |
| tool | "claude-sonnet" |  | no |
| prompt | "worker.md" |  | no |
| notes | "implementer" |  | no |
| review_role | "review" |  | no |
| escalate_to | "impl-complex" |  | no |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes |

### \[roles.impl-codex\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "Isolated modules or scripts with a clear interface." |  | no |
| tool | "codex" |  | no |
| prompt | "worker.md" |  | no |
| notes | "implementer" |  | no |
| review_role | "review" |  | no |
| escalate_to | "impl-complex" |  | no |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes |

### \[roles.impl-complex\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "Several files, refactoring, tricky logic, integration." |  | no |
| plannable | true |  | yes |
| tool | "claude-sonnet" |  | no |
| prompt | "worker.md" |  | no |
| notes | "implementer" |  | no |
| review_role | "review-opus" |  | no |
| escalate_to | "replan" |  | no |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes |

### \[roles.test\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "The security test cases of the REQs a change implements, plus edge cases and regressions. Create one after every security-sensitive implementation ticket and let it depend on it." |  | no |
| tool | "claude-sonnet" |  | no |
| prompt | "tester.md" |  | no |
| notes | "tester" |  | no |
| review_role | "review-opus" |  | no |
| escalate_to | "" |  | no |

### \[roles.review\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "review" |  | no |
| cross_family | false |  | yes |
| tool | "claude-sonnet" |  | no |
| prompt | "reviewer.md" |  | no |
| notes | "reviewer" |  | no |

### \[roles.review-opus\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "review" |  | no |
| tool | "claude-opus" |  | no |
| prompt | "reviewer.md" |  | no |
| notes | "reviewer" |  | no |

### \[roles.security-review\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "review" |  | no |
| tool | "claude-opus" |  | no |
| prompt | "security-review.md" |  | no |
| notes | "security-reviewer" |  | no |

### \[roles.answer-opus\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "answer" |  | no |
| tool | "claude-opus-readonly" |  | no |
| prompt | "answerer.md" |  | no |
| notes | "architect" |  | no |

### \[roles.summary\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "summary" |  | no |
| tool | "claude-opus-readonly" |  | no |
| prompt | "summary.md" |  | no |

### \[roles.rank\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "rank" |  | no |
| tool | "claude-opus-readonly" |  | no |
| prompt | "ranker.md" |  | no |

### \[roles.propose\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "Writes an OpenSpec change proposal from a batch of candidates." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "proposer.md" |  | no |

### \[candidates\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| role | "rank" | a \[roles.*\] with kind = "rank" and the system repo's level | yes |
| autonomy | 0 | 0 report only, 1 accept by hand, 2 batch labels and links automatically, 3 as 2 and the change pipeline takes the top batch (needs a propose step) | yes |
| on_change_merged | false | rank after every finished change | yes |

### \[repos.$repo.pipeline\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| steps | \["close-candidates", "release", "command:install", "restart-self", "propose", "approve-proposal", "plan", "follow-up"\] |  | yes |
| release_branch | "main" | used by a "release" step | yes |

### \[repos.$repo.pipeline.commands\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| install | "pipx install --force 'my-tool @ git+file://{repo}@{tag}'" |  | yes |

### \[roles.spec-archive\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "openspec-archive" |  | no |

## workspace


### \[workspace\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| root | ".." | relative to the system repo; keep it relative (README, Security assumptions) | no |
| system_repo | "my-system" | key in \[repos\] below | no |
| worktree_root | ".orch-worktrees" |  | no |
| snapshot_root | ".orch-snapshot" |  | no |
| temp_root | ".orch-tmp" | per-run temp dirs of gates and agents, outside every worktree | yes |
| prompts_dir | "orch-prompts" | optional overrides; \`orch prompts --copy \<name\>\` copies a bundled one there | yes |

### \[plugins\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| modules | \[\] |  | no |
| files | \[\] |  | no |

### \[general\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| max_attempts | 2 |  | no |
| max_review_rounds | 2 |  | no |
| timeout_s | 3600 |  | no |
| poll_s | 30 |  | no |
| security_review_role | "security-review" | replaces the review role for tickets labeled security-sensitive | no |
| max_sendbacks | 3 | send-backs per ticket before it goes to needs-human | yes |
| wip_limit | 2 | new work waits while more tickets are in review or merge; 0 = off | yes |
| journal | true | append each agent run and gate to \<data_dir\>/runs.jsonl | yes |

### \[general.branch_prefixes\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| feature | "feature" |  | no |
| task | "feature" |  | no |
| bug | "fix" |  | no |
| chore | "chore" |  | no |
| docs | "docs" |  | no |

### \[notify\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| ntfy_url | "" | empty = console only; better: { secret = "ntfy-url" } (orch secret set ntfy-url) | no |
| ntfy_token | { secret = "ntfy-token" } | optional ntfy access token | yes |

### \[secrets\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| keyring_service | "beads-orch" | keyring service name; default beads-orch | yes |

### \[repos.my-system\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| path | "my-system" |  | no |
| level | "system" |  | no |
| base_branch | "main" |  | no |
| require_approval | false |  | no |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes |
| test_command | "" |  | no |
| adr_dir | "adr" |  | no |
| security_dir | "security" |  | no |
| contracts_file | "contracts.md" |  | no |
| decisions_file | "decisions.md" |  | no |
| changelog_dir | "" |  | no |
| role_notes_dir | "" |  | no |
| notes | "System repo: system ADRs, contract registry, system DFD/threat model/requirements/risk register." |  | no |

### \[repos.my-app\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| path | "my-app" |  | no |
| level | "repo" |  | no |
| base_branch | "develop" |  | no |
| require_approval | true |  | no |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes |
| test_command | "pytest" |  | no |
| attempt_check_command | "ruff check . && ruff format --check ." |  | yes |
| integration_test_command | "pytest" | ticket merges into an integration branch; default test_command | yes |
| gate_target_s | 300 | file a gate-debt ticket when the median full merge gate exceeds 300 s | yes |
| gate_target_window | 10 | number of full merge gates in the median | yes |
| gate_debt_role | "test" | role of the gate-debt ticket | yes |
| test_budget_s | 30 |  | yes |
| test_budget_e2e | 5 |  | yes |
| test_budget_e2e_group | "tests/e2e" |  | yes |
| adr_dir | "docs/adr" |  | no |
| security_dir | "docs/security" |  | no |
| schemas_dir | "" |  | no |
| decisions_file | "docs/decisions.md" |  | no |
| changelog_dir | "changelog.d" |  | no |
| role_notes_dir | "docs/agents" |  | no |
| notes | "Application repo; consumes my-lib." |  | no |
| name | "docs" |  | yes |
| paths | \["docs/**", "*.md"\] |  | yes |
| command | "make docs" |  | yes |
| stages | \["integration", "base"\] | optional; default attempt, integration, base | yes |

### \[repos.my-app.approval\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| threshold | 40 | a merge needs a human at or above this score | yes |
| labels | \["security-sensitive"\] | labels are set by planner agents and can be removed by any agent with bd: | yes |
| paths | \[\] | e.g. \["src/\<pkg\>/plugins/*", "prompts/*", "docs/agents/*", "AGENTS.md", "CLAUDE.md", ".gitattributes", "tests/fakes/*", ".github/*", "scripts/gate*"\] | yes |
| max_diff_lines | 400 |  | yes |

### \[repos.my-lib\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| path | "my-lib" |  | no |
| level | "repo" |  | no |
| base_branch | "develop" |  | no |
| require_approval | true |  | no |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes |
| test_command | "pytest" |  | no |
| adr_dir | "docs/adr" |  | no |
| security_dir | "docs/security" |  | no |
| schemas_dir | "" |  | no |
| decisions_file | "docs/decisions.md" |  | no |
| changelog_dir | "changelog.d" |  | no |
| role_notes_dir | "docs/agents" |  | no |
| notes | "Library consumed by my-app." |  | no |

### \[repos.beads-orch\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| path | "beads-orch" |  | yes |
| level | "repo" |  | yes |
| base_branch | "develop" |  | yes |
| require_approval | true |  | yes |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes |
| test_command | "ruff check . && ruff format --check . && pytest" |  | yes |
| adr_dir | "docs/adr" |  | yes |
| security_dir | "docs/security" |  | yes |
| decisions_file | "docs/decisions.md" |  | yes |
| changelog_dir | "changelog.d" |  | yes |
| role_notes_dir | "docs/agents" |  | yes |
| notes | "The dispatcher itself (stdlib-only Python package). Install the running dispatcher from a tag, never editable from this checkout." |  | yes |

### \[tools.claude-opus\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no |
| add_dir_flag | "--add-dir" |  | no |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no |

### \[tools.claude-opus-readonly\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Read,Glob,Grep,Write", "--disallowedTools", "Bash,Edit,NotebookEdit"\] |  | no |
| add_dir_flag | "--add-dir" |  | no |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no |

### \[tools.claude-sonnet\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "sonnet", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no |
| add_dir_flag | "--add-dir" |  | no |
| coauthor | "Claude Sonnet \<noreply@anthropic.com\>" |  | no |

### \[tools.qwen\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["opencode", "run", "-m", "ollama/qwen3.8:27b", "{prompt}"\] |  | no |
| coauthor | "Qwen3.8 27B \<noreply@localhost\>" |  | no |

### \[tools.codex\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| cmd | \["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"\] |  | no |
| coauthor | "OpenAI Codex \<noreply@openai.com\>" |  | no |

### \[roles.system-plan\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "system" |  | no |
| kind | "plan" |  | no |
| description | "Plans work packages across repos from a system-level goal." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "system-planner.md" |  | no |

### \[roles.system-arch\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "system" |  | no |
| kind | "work" |  | no |
| description | "System ADRs and interchange contracts between repos." |  | no |
| tool | "claude-opus" |  | no |
| tools | \["claude-opus", "codex"\] | alternatives on the same tier, preferred first; exclusive with tool | yes |
| prompt | "system-architect.md" |  | no |
| reference | "all" |  | no |
| run_tests | false |  | no |
| review_role | "" |  | no |

### \[roles.system-security-arch\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "system" |  | no |
| kind | "work" |  | no |
| description | "The system threat model and system security requirements." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "system-security-architect.md" |  | no |
| reference | "all" |  | no |
| run_tests | false |  | no |
| review_role | "" |  | no |

### \[roles.delegate\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "system" |  | no |
| kind | "delegate" |  | no |

### \[roles.system-spec-archive\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "system" |  | no |
| kind | "openspec-archive" | no agent: runs the OpenSpec CLI, see below | no |

### \[roles.answer-system\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "system" |  | no |
| kind | "answer" |  | no |
| tool | "claude-opus-readonly" |  | no |
| prompt | "answerer.md" |  | no |

### \[roles.plan\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "plan" |  | no |
| description | "Follow-up planning after arch/security-arch tickets." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "planner.md" |  | no |
| notes | "architect" |  | no |

### \[roles.replan\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "replan" |  | no |
| tool | "claude-opus" |  | no |
| prompt | "replanner.md" |  | no |
| notes | "architect" |  | no |

### \[roles.arch\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "ADRs, schemas with examples, architecture docs." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "architect.md" |  | no |
| reference | "all" |  | no |
| notes | "architect" |  | no |
| review_role | "" |  | no |

### \[roles.security-arch\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "This repo's threat model, security requirements (REQ-*), risk register." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "security-architect.md" |  | no |
| reference | "all" |  | no |
| notes | "security-architect" |  | no |
| review_role | "" |  | no |

### \[roles.impl-simple\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the relevant code pasted into the ticket, no decisions needed." |  | no |
| tool | "qwen" |  | no |
| prompt | "worker.md" |  | no |
| notes | "implementer" |  | no |
| review_role | "review" |  | no |
| escalate_to | "impl-complex" |  | no |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes |

### \[roles.impl-codex\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "Isolated modules or scripts with a clear interface." |  | no |
| tool | "codex" |  | no |
| prompt | "worker.md" |  | no |
| notes | "implementer" |  | no |
| review_role | "review" |  | no |
| escalate_to | "impl-complex" |  | no |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes |

### \[roles.impl-complex\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "Several files, refactoring, tricky logic, integration." |  | no |
| plannable | true |  | yes |
| tool | "claude-sonnet" |  | no |
| prompt | "worker.md" |  | no |
| notes | "implementer" |  | no |
| review_role | "review-opus" | never reviewed by the model that wrote it | no |
| escalate_to | "replan" |  | no |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes |

### \[roles.test\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "work" |  | no |
| description | "The security test cases of the REQs a change implements, plus edge cases and regressions. Create one after every security-sensitive implementation ticket and let it depend on it." |  | no |
| tool | "claude-sonnet" |  | no |
| prompt | "tester.md" |  | no |
| notes | "tester" |  | no |
| review_role | "review-opus" |  | no |
| escalate_to | "" |  | no |

### \[roles.review\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "review" |  | no |
| cross_family | false |  | yes |
| tool | "claude-sonnet" |  | no |
| prompt | "reviewer.md" |  | no |
| notes | "reviewer" |  | no |

### \[roles.review-opus\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "review" |  | no |
| tool | "claude-opus" |  | no |
| prompt | "reviewer.md" |  | no |
| notes | "reviewer" |  | no |

### \[roles.security-review\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "review" |  | no |
| tool | "claude-opus" |  | no |
| prompt | "security-review.md" |  | no |
| notes | "security-reviewer" |  | no |

### \[roles.summary\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "summary" |  | no |
| tool | "claude-opus-readonly" |  | no |
| prompt | "summary.md" |  | no |

### \[roles.rank\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "system" |  | no |
| kind | "rank" |  | no |
| tool | "claude-opus-readonly" |  | no |
| prompt | "ranker.md" |  | no |

### \[roles.propose\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "system" |  | no |
| kind | "work" |  | no |
| description | "Writes an OpenSpec change proposal from a batch of candidates." |  | no |
| tool | "claude-opus" |  | no |
| prompt | "proposer.md" |  | no |

### \[candidates\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| role | "rank" | a \[roles.*\] with kind = "rank" and the system repo's level | yes |
| autonomy | 0 | 0 report only, 1 accept by hand, 2 batch labels and links automatically, 3 as 2 and the change pipeline takes the top batch (needs a propose step) | yes |
| on_change_merged | false | rank after every finished change | yes |

### \[repos.my-system.pipeline\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| steps | \["close-candidates", "release", "command:install", "restart-self", "propose", "approve-proposal", "plan", "follow-up"\] |  | yes |
| release_branch | "main" | used by a "release" step | yes |

### \[repos.my-system.pipeline.commands\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| install | "pipx install --force 'my-tool @ git+file://{repo}@{tag}'" |  | yes |

### \[roles.spec-archive\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "openspec-archive" | archives a finished OpenSpec change with the CLI | no |

### \[roles.answer-opus\]

| Key | Default or example | Comment | Optional |
| --- | --- | --- | --- |
| level | "repo" |  | no |
| kind | "answer" |  | no |
| tool | "claude-opus-readonly" |  | no |
| prompt | "answerer.md" |  | no |
| notes | "architect" |  | no |
