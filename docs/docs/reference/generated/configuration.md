## single-repo


### \[workspace\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| root | ".." | relative to this repo's directory; keep it relative (README, Security assumptions) | no | workspace | - |
| system_repo | $repo | this repo is the whole workspace | no | workspace | - |
| worktree_root | ".orch-worktrees" |  | no | workspace | - |
| snapshot_root | ".orch-snapshot" |  | no | workspace | - |
| temp_root | ".orch-tmp" | per-run temp dirs of gates and agents, outside every worktree | yes | workspace | - |
| prompts_dir | "orch-prompts" | optional: \`orch prompts --copy \<name\>\` copies a bundled prompt here | yes | workspace | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| skills_dir | "skills" | optional: \<name\>/SKILL.md here replaces or extends a bundled skill | yes | workspace | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |

### \[plugins\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| modules | \[\] |  | no | workspace | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| files | \[\] |  | no | workspace | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |

### \[general\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| max_attempts | 2 |  | no | team, workspace | [Retries and replans](/docs/guide/how/retries.md) |
| max_review_rounds | 2 |  | no | team, workspace | [Review](/docs/guide/how/review.md) |
| timeout_s | 3600 |  | no | team, workspace | [Retries and replans](/docs/guide/how/retries.md) |
| poll_s | 30 |  | no | team, workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| security_review_role | "security-review" |  | no | workspace | [Threat modelling](/docs/guide/how/threat-modelling.md) |
| gate_hang_idle_s | 600 | stop a local gate whose processes use no CPU this many seconds (0 = off, else 60 to 86400) | yes | machine, workspace | [The gate](/docs/guide/how/gate.md) |
| gate_hang_factor | 2 | ... once it ran this many times its usual duration (1 to 100) | yes | machine, workspace | [The gate](/docs/guide/how/gate.md) |
| gate_shell | \["bash", "-lc"\] | argument list; the gate command is appended | yes | machine, workspace | [The gate](/docs/guide/how/gate.md) |
| max_replans | 1 | completed replans per ticket before escalation goes to needs-human | yes | team, workspace | [Retries and replans](/docs/guide/how/retries.md) |
| max_sendbacks | 3 | send-backs per ticket before it goes to needs-human | yes | team, workspace | [Retries and replans](/docs/guide/how/retries.md) |
| prompt_share_pct | 10 | share of a tool's context_tokens for the start prompt (1 to 50; ADR-0107) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| wip_limit | 2 | new work waits while more tickets are in review or merge; 0 = off | yes | team, workspace | [Dispatch order](/docs/guide/how/dispatch-order.md) |
| question_wait_minutes | 60 | log an open question for an answer agent waiting longer than this; 0 = off | yes | team, workspace | [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| journal | true | append each agent run and gate to \<data_dir\>/runs.jsonl | yes | team, workspace | [Run journal](/docs/guide/how/run-journal.md) |

### \[general.branch_prefixes\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| feature | "feature" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| task | "feature" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| bug | "fix" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| chore | "chore" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| docs | "docs" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |

### \[notify\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| ntfy_url | "" | empty = console only; better: { secret = "ntfy-url" } (orch secret set ntfy-url) | no | user, machine, workspace | [Notifications](/docs/guide/how/notifications.md) |
| ntfy_token | { secret = "ntfy-token" } | optional ntfy access token | yes | user, machine, workspace | [Notifications](/docs/guide/how/notifications.md) |
| channels | \["ntfy"\] | channels for every event: ntfy, hook or a plugin channel | yes | team, user, machine, workspace | [Notifications](/docs/guide/how/notifications.md) |

### \[notify.events.info\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| enabled | false | uncomment to keep orch silent about it | yes | team, user, machine, workspace | [Notifications](/docs/guide/how/notifications.md) |

### \[secrets\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| keyring_service | "beads-orch" | keyring service name; default beads-orch | yes | user, machine, workspace | [Secrets](/docs/guide/how/secrets.md) |

### \[repos.$repo\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| path | $repo |  | no | workspace | - |
| level | "repo" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| base_branch | $base_branch |  | no | workspace | - |
| require_approval | true |  | no | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| test_command | $test_command |  | no | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| gate_setup | ". .venv/bin/activate" |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| attempt_check_command | "ruff check . && ruff format --check ." |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| attempt_test_command | "pytest -m 'not e2e'" |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| reuse_gate_results | true |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| gate_rerun | "pytest -q --lf --lfnf=none" |  | yes | workspace, repo | [Flaky tests](/docs/guide/how/flaky-tests.md) |
| integration_test_command | "pytest" | ticket merges into an integration branch; default test_command | yes | workspace, repo | [Integration branches](/docs/guide/how/integration-branches.md) |
| gate_target_s | 300 | file a gate-debt ticket when the median full merge gate exceeds 300 s | yes | workspace, repo | [Gate debt](/docs/guide/how/gate-debt.md) |
| gate_target_window | 10 | number of full merge gates in the median | yes | workspace, repo | [Gate debt](/docs/guide/how/gate-debt.md) |
| gate_debt_role | "test" | role of the gate-debt ticket | yes | workspace | [Gate debt](/docs/guide/how/gate-debt.md) |
| flaky_debt_threshold | 3 | file a fix ticket for a test that passed only on its rerun 3 times | yes | workspace, repo | [Flaky debt](/docs/guide/how/flaky-debt.md) |
| flaky_debt_window_days | 7 | days of reruns that count | yes | workspace, repo | [Flaky debt](/docs/guide/how/flaky-debt.md) |
| flaky_debt_role | "impl-complex" | role of the flaky-debt ticket | yes | workspace | [Flaky debt](/docs/guide/how/flaky-debt.md) |
| test_budget_s | 30 |  | yes | workspace, repo | [Test budget](/docs/guide/how/test-budget.md) |
| test_budget_e2e | 5 |  | yes | workspace, repo | [Test budget](/docs/guide/how/test-budget.md) |
| test_budget_e2e_group | "tests/e2e" |  | yes | workspace, repo | [Test budget](/docs/guide/how/test-budget.md) |
| adr_dir | "docs/adr" |  | no | workspace | [Decision records](/docs/guide/how/decision-records.md) |
| security_dir | "docs/security" |  | no | workspace | [Threat modelling](/docs/guide/how/threat-modelling.md) |
| schemas_dir | "" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| contracts_file | "" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| changelog_dir | "changelog.d" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| role_notes_dir | "docs/agents" |  | no | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| openspec_archive | "openspec archive {name} --yes" |  | yes | machine, workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| openspec_validate | "openspec validate --all" |  | yes | machine, workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| notes | "" |  | no | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| name | "docs" |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| paths | \["docs/**", "*.md"\] |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| command | "make docs" |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| stages | \["integration", "base"\] | optional; default attempt, integration, base | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |

### \[repos.$repo.gate_backends\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| base | \["shell", "my-backend"\] |  | yes | machine, workspace | [The gate](/docs/guide/how/gate.md) |

### \[repos.$repo.gate_backend_options.my-backend\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| definition | \["ci/**"\] | changes to these paths need approval with require_approval = "policy" | yes | machine, workspace | [The gate](/docs/guide/how/gate.md) |
| rerun | true |  | yes | machine, workspace | [The gate](/docs/guide/how/gate.md) |

### \[repos.$repo.review_requests\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| provider | "github" | or "gitlab", or a plugin's name | yes | workspace | [Review requests](/docs/guide/how/review-requests.md) |
| project | "acme/app" | GitHub owner/name; GitLab path or numeric id | yes | workspace | [Review requests](/docs/guide/how/review-requests.md) |
| remote | "origin" | the git remote orch pushes to | yes | workspace | [Review requests](/docs/guide/how/review-requests.md) |
| token | { secret = "github-app" } | a secret reference only, never the token itself | yes | user, machine, workspace | [Review requests](/docs/guide/how/review-requests.md) |
| approvers | \["alice"\] | logins whose approval counts; empty = only orch approve | yes | workspace | [Review requests](/docs/guide/how/review-requests.md) |

### \[repos.$repo.approval\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| threshold | 40 | a merge needs a human at or above this score | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| labels | \["security-sensitive"\] | labels are set by planner agents and can be removed by any agent with bd: | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| paths | \[\] | e.g. \["src/\<pkg\>/plugins/*", "prompts/*", "docs/agents/*", "AGENTS.md", "CLAUDE.md", ".claude/skills/**", ".agents/skills/**", "\<skills_dir\>/**", ".gitattributes", "tests/fakes/*", ".github/*", "scripts/gate*"\] | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| max_diff_lines | 400 |  | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |

### \[tools.claude-opus\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| add_dir_flag | "--add-dir" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| context_tokens | 200000 | the tool's context window; default 128000 (8000 to 10000000) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |
| max_parallel | 1 | optional: agent runs of this tool at once (ADR-0046) | yes | machine, workspace | [Dispatch](/docs/guide/how/dispatch.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| agent | "claude-code" | strategy; default claude-code for a claude program, else generic | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| provider | "anthropic" | tools of one provider pause together | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Pauses](/docs/guide/how/pauses.md) |
| family | "claude" | informational, shown in the start line and \`orch status\` | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| model | "opus" | informational | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[tools.claude-opus-readonly\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Read,Glob,Grep,Write", "--disallowedTools", "Bash,Edit,NotebookEdit"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| add_dir_flag | "--add-dir" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |
| capabilities | \["read-only"\] | must describe the cmd; orch does not check it | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[tools.claude-sonnet\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "sonnet", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| add_dir_flag | "--add-dir" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "Claude Sonnet \<noreply@anthropic.com\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "standard" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |

### \[tools.codex\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "OpenAI Codex \<noreply@openai.com\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |

### \[roles.plan\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "plan" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Follow-up planning after arch/security-arch tickets." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "planner.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.replan\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "replan" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "replanner.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.arch\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "ADRs, schemas with examples, architecture docs." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tools | \["claude-opus", "codex"\] | alternatives on the same tier, preferred first; exclusive with tool | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "frontier" | or: derive the tools from the tier (listed tools come first) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |
| needs | \[\] | capability tokens every matching tool must declare (tool \`capabilities\`) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "architect.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| reference | "none" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| run_tests | false |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.security-arch\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "This repo's threat model, security requirements (REQ-*), risk register." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "security-architect.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| reference | "none" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "security-architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| run_tests | false |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.impl-simple\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the relevant code pasted into the ticket, no decisions needed." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-sonnet" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "worker.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "implementer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| escalate_to | "impl-complex" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.impl-codex\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Isolated modules or scripts with a clear interface." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "codex" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "worker.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "implementer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| escalate_to | "impl-complex" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.impl-complex\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Several files, refactoring, tricky logic, integration." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| plannable | true |  | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-sonnet" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "worker.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "implementer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "review-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| escalate_to | "replan" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.test\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "The security test cases of the REQs a change implements, plus edge cases and regressions. Create one after every security-sensitive implementation ticket and let it depend on it." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-sonnet" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "tester.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "tester" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "review-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| escalate_to | "" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |

### \[roles.review\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| cross_family | false |  | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| tool | "claude-sonnet" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "reviewer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "reviewer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.review-opus\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "reviewer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "reviewer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.security-review\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "security-review.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "security-reviewer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.answer-opus\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "answer" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus-readonly" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "answerer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.summary\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "summary" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus-readonly" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "summary.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.rank\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Candidates](/docs/guide/how/candidates.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "rank" |  | no | workspace | [Candidates](/docs/guide/how/candidates.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus-readonly" |  | no | workspace | [Candidates](/docs/guide/how/candidates.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "ranker.md" |  | no | workspace | [Candidates](/docs/guide/how/candidates.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.propose\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Writes an OpenSpec change proposal from a batch of candidates." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "proposer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[candidates\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| role | "rank" | a \[roles.*\] with kind = "rank" and the system repo's level | yes | team, workspace | [Candidates](/docs/guide/how/candidates.md) |
| autonomy | 0 | 0 report only, 1 accept by hand, 2 batch labels and links automatically, 3 as 2 and the change pipeline takes the top batch (needs a propose step) | yes | team, workspace | [Candidates](/docs/guide/how/candidates.md) |
| on_change_merged | false | rank after every finished change | yes | team, workspace | [Candidates](/docs/guide/how/candidates.md) |

### \[repos.$repo.pipeline\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| steps | \["close-candidates", "follow-up", "trigger-release", "propose", "approve-proposal", "plan"\] |  | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md), [Change pipeline](/docs/guide/how/change-pipeline.md) |

### \[repos.$repo.release\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| steps | \["release", "command:install", "restart-self", "follow-up"\] |  | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| release_branch | "main" |  | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |

### \[repos.$repo.release.commands\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| install | "pipx install --force 'my-tool @ git+file://{repo}@{tag}'" |  | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |

### \[containers\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| engine | "podman" | "podman" or "docker" | yes | machine, workspace | [Container engine](/docs/guide/how/container-engine.md) |
| compose | \["podman-compose"\] | argument list; \["docker", "compose"\] for docker | yes | machine, workspace | [Container engine](/docs/guide/how/container-engine.md) |
| endpoint | "" | "", "unix://...", "ssh://user@host", "tcp://host:2376" (docker, with tls_dir); or { secret = "..." } | yes | user, machine, workspace | [Container engine](/docs/guide/how/container-engine.md) |
| allow_rootful | false | a rootful local engine is used only with true | yes | workspace | [Container engine](/docs/guide/how/container-engine.md) |
| agent_objects | "remove" | "report" where the engine is shared with interactive use | yes | workspace | [Container engine](/docs/guide/how/container-engine.md) |

### \[repos.$repo.bd_gc\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| every_h | 24 | hours between collections; absent = off | yes | workspace | [Beads store maintenance](/docs/guide/how/bd-maintenance.md) |

### \[roles.spec-archive\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "openspec-archive" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

## workspace


### \[workspace\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| root | ".." | relative to the system repo; keep it relative (README, Security assumptions) | no | workspace | - |
| system_repo | "my-system" | key in \[repos\] below | no | workspace | - |
| worktree_root | ".orch-worktrees" |  | no | workspace | - |
| snapshot_root | ".orch-snapshot" |  | no | workspace | - |
| temp_root | ".orch-tmp" | per-run temp dirs of gates and agents, outside every worktree | yes | workspace | - |
| prompts_dir | "orch-prompts" | optional overrides; \`orch prompts --copy \<name\>\` copies a bundled one there | yes | workspace | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| skills_dir | "skills" | optional: \<name\>/SKILL.md here replaces or extends a bundled skill | yes | workspace | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |

### \[plugins\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| modules | \[\] |  | no | workspace | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| files | \[\] |  | no | workspace | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |

### \[general\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| max_attempts | 2 |  | no | team, workspace | [Retries and replans](/docs/guide/how/retries.md) |
| max_review_rounds | 2 |  | no | team, workspace | [Review](/docs/guide/how/review.md) |
| timeout_s | 3600 |  | no | team, workspace | [Retries and replans](/docs/guide/how/retries.md) |
| poll_s | 30 |  | no | team, workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| security_review_role | "security-review" | replaces the review role for tickets labeled security-sensitive | no | workspace | [Threat modelling](/docs/guide/how/threat-modelling.md) |
| prompt_share_pct | 10 | share of a tool's context_tokens for the start prompt (1 to 50; ADR-0107) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| gate_hang_idle_s | 600 | stop a local gate whose processes use no CPU this many seconds (0 = off, else 60 to 86400) | yes | machine, workspace | [The gate](/docs/guide/how/gate.md) |
| gate_hang_factor | 2 | ... once it ran this many times its usual duration (1 to 100) | yes | machine, workspace | [The gate](/docs/guide/how/gate.md) |
| max_sendbacks | 3 | send-backs per ticket before it goes to needs-human | yes | team, workspace | [Retries and replans](/docs/guide/how/retries.md) |
| wip_limit | 2 | new work waits while more tickets are in review or merge; 0 = off | yes | team, workspace | [Dispatch order](/docs/guide/how/dispatch-order.md) |
| question_wait_minutes | 60 | log an open question for an answer agent waiting longer than this; 0 = off | yes | team, workspace | [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| journal | true | append each agent run and gate to \<data_dir\>/runs.jsonl | yes | team, workspace | [Run journal](/docs/guide/how/run-journal.md) |

### \[general.branch_prefixes\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| feature | "feature" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| task | "feature" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| bug | "fix" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| chore | "chore" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |
| docs | "docs" |  | no | workspace | [Dispatch](/docs/guide/how/dispatch.md) |

### \[notify\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| ntfy_url | "" | empty = console only; better: { secret = "ntfy-url" } (orch secret set ntfy-url) | no | user, machine, workspace | [Notifications](/docs/guide/how/notifications.md) |
| ntfy_token | { secret = "ntfy-token" } | optional ntfy access token | yes | user, machine, workspace | [Notifications](/docs/guide/how/notifications.md) |
| channels | \["ntfy"\] | channels for every event: ntfy, hook or a plugin channel | yes | team, user, machine, workspace | [Notifications](/docs/guide/how/notifications.md) |

### \[notify.events.info\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| enabled | false | uncomment to keep orch silent about it | yes | team, user, machine, workspace | [Notifications](/docs/guide/how/notifications.md) |

### \[secrets\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| keyring_service | "beads-orch" | keyring service name; default beads-orch | yes | user, machine, workspace | [Secrets](/docs/guide/how/secrets.md) |

### \[repos.my-system\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| path | "my-system" |  | no | workspace | - |
| level | "system" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| base_branch | "main" |  | no | workspace | - |
| require_approval | false |  | no | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| test_command | "" |  | no | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| adr_dir | "adr" |  | no | workspace | [Decision records](/docs/guide/how/decision-records.md) |
| security_dir | "security" |  | no | workspace | [Threat modelling](/docs/guide/how/threat-modelling.md) |
| contracts_file | "contracts.md" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| changelog_dir | "" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| role_notes_dir | "" |  | no | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| notes | "System repo: system ADRs, contract registry, system DFD/threat model/requirements/risk register." |  | no | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |

### \[repos.my-app\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| path | "my-app" |  | no | workspace | - |
| level | "repo" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| base_branch | "develop" |  | no | workspace | - |
| require_approval | true |  | no | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| test_command | "pytest" |  | no | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| attempt_check_command | "ruff check . && ruff format --check ." |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| integration_test_command | "pytest" | ticket merges into an integration branch; default test_command | yes | workspace, repo | [Integration branches](/docs/guide/how/integration-branches.md) |
| gate_target_s | 300 | file a gate-debt ticket when the median full merge gate exceeds 300 s | yes | workspace, repo | [Gate debt](/docs/guide/how/gate-debt.md) |
| gate_target_window | 10 | number of full merge gates in the median | yes | workspace, repo | [Gate debt](/docs/guide/how/gate-debt.md) |
| gate_debt_role | "test" | role of the gate-debt ticket | yes | workspace | [Gate debt](/docs/guide/how/gate-debt.md) |
| flaky_debt_threshold | 3 | file a fix ticket for a test that passed only on its rerun 3 times | yes | workspace, repo | [Flaky debt](/docs/guide/how/flaky-debt.md) |
| flaky_debt_window_days | 7 | days of reruns that count | yes | workspace, repo | [Flaky debt](/docs/guide/how/flaky-debt.md) |
| flaky_debt_role | "impl-complex" | role of the flaky-debt ticket | yes | workspace | [Flaky debt](/docs/guide/how/flaky-debt.md) |
| test_budget_s | 30 |  | yes | workspace, repo | [Test budget](/docs/guide/how/test-budget.md) |
| test_budget_e2e | 5 |  | yes | workspace, repo | [Test budget](/docs/guide/how/test-budget.md) |
| test_budget_e2e_group | "tests/e2e" |  | yes | workspace, repo | [Test budget](/docs/guide/how/test-budget.md) |
| adr_dir | "docs/adr" |  | no | workspace | [Decision records](/docs/guide/how/decision-records.md) |
| security_dir | "docs/security" |  | no | workspace | [Threat modelling](/docs/guide/how/threat-modelling.md) |
| schemas_dir | "" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| changelog_dir | "changelog.d" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| role_notes_dir | "docs/agents" |  | no | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| notes | "Application repo; consumes my-lib." |  | no | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| name | "docs" |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| paths | \["docs/**", "*.md"\] |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| command | "make docs" |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| stages | \["integration", "base"\] | optional; default attempt, integration, base | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |

### \[repos.my-app.review_requests\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| provider | "github" | or "gitlab", or a plugin's name | yes | workspace | [Review requests](/docs/guide/how/review-requests.md) |
| project | "acme/app" | GitHub owner/name; GitLab path or numeric id | yes | workspace | [Review requests](/docs/guide/how/review-requests.md) |
| remote | "origin" | the git remote orch pushes to | yes | workspace | [Review requests](/docs/guide/how/review-requests.md) |
| token | { secret = "github-app" } | a secret reference only, never the token itself | yes | user, machine, workspace | [Review requests](/docs/guide/how/review-requests.md) |
| approvers | \["alice"\] | logins whose approval counts; empty = only orch approve | yes | workspace | [Review requests](/docs/guide/how/review-requests.md) |

### \[repos.my-app.approval\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| threshold | 40 | a merge needs a human at or above this score | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| labels | \["security-sensitive"\] | labels are set by planner agents and can be removed by any agent with bd: | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| paths | \[\] | e.g. \["src/\<pkg\>/plugins/*", "prompts/*", "docs/agents/*", "AGENTS.md", "CLAUDE.md", ".gitattributes", "tests/fakes/*", ".github/*", "scripts/gate*"\] | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| max_diff_lines | 400 |  | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |

### \[repos.my-lib\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| path | "my-lib" |  | no | workspace | - |
| level | "repo" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| base_branch | "develop" |  | no | workspace | - |
| require_approval | true |  | no | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| test_command | "go test ./..." |  | no | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| adr_dir | "docs/adr" |  | no | workspace | [Decision records](/docs/guide/how/decision-records.md) |
| security_dir | "docs/security" |  | no | workspace | [Threat modelling](/docs/guide/how/threat-modelling.md) |
| schemas_dir | "" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| changelog_dir | "changelog.d" |  | no | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| role_notes_dir | "docs/agents" |  | no | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| notes | "Library consumed by my-app." |  | no | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |

### \[repos.beads-orch\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| path | "beads-orch" |  | yes | workspace | - |
| level | "repo" |  | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| base_branch | "develop" |  | yes | workspace | - |
| require_approval | true |  | yes | workspace | [Merge approval](/docs/guide/how/merge-approval.md) |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace | [Integration branches](/docs/guide/how/integration-branches.md) |
| test_command | "ruff check . && ruff format --check . && pytest" |  | yes | workspace, repo | [The gate](/docs/guide/how/gate.md) |
| adr_dir | "docs/adr" |  | yes | workspace | [Decision records](/docs/guide/how/decision-records.md) |
| security_dir | "docs/security" |  | yes | workspace | [Threat modelling](/docs/guide/how/threat-modelling.md) |
| changelog_dir | "changelog.d" |  | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |
| role_notes_dir | "docs/agents" |  | yes | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |
| notes | "The dispatcher itself (stdlib-only Python package). Install the running dispatcher from a tag, never editable from this checkout." |  | yes | team, workspace, repo | [Prompts and plugins](/docs/guide/how/prompts-and-plugins.md) |

### \[tools.claude-opus\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| add_dir_flag | "--add-dir" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| context_tokens | 200000 | the tool's context window; default 128000 (8000 to 10000000) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |

### \[tools.claude-opus-readonly\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Read,Glob,Grep,Write", "--disallowedTools", "Bash,Edit,NotebookEdit"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| add_dir_flag | "--add-dir" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |
| capabilities | \["read-only"\] | must describe the cmd; orch does not check it | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[tools.claude-sonnet\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "sonnet", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| add_dir_flag | "--add-dir" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "Claude Sonnet \<noreply@anthropic.com\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "standard" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |

### \[tools.qwen\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["opencode", "run", "-m", "ollama/qwen3.8:27b", "{prompt}"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "Qwen3.8 27B \<noreply@localhost\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "small" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |

### \[tools.codex\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| cmd | \["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"\] |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| coauthor | "OpenAI Codex \<noreply@openai.com\>" |  | no | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |

### \[roles.system-plan\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "plan" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Plans work packages across repos from a system-level goal." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "system-planner.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.system-arch\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "System ADRs and interchange contracts between repos." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tools | \["claude-opus", "codex"\] | alternatives on the same tier, preferred first; exclusive with tool | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tier | "frontier" | or: derive the tools from the tier (listed tools come first) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Model tiers](/docs/guide/how/model-tiers.md) |
| needs | \[\] | capability tokens every matching tool must declare (tool \`capabilities\`) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "system-architect.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| reference | "all" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| run_tests | false |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |

### \[roles.system-security-arch\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "The system threat model and system security requirements." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "system-security-architect.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| reference | "all" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| run_tests | false |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |

### \[roles.delegate\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "delegate" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.system-spec-archive\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "openspec-archive" | no agent: runs the OpenSpec CLI, see below | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.answer-system\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "answer" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus-readonly" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "answerer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.plan\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "plan" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Follow-up planning after arch/security-arch tickets." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "planner.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.replan\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "replan" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "replanner.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.arch\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "ADRs, schemas with examples, architecture docs." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "architect.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| reference | "all" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |

### \[roles.security-arch\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "This repo's threat model, security requirements (REQ-*), risk register." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "security-architect.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| reference | "all" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "security-architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |

### \[roles.impl-simple\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the relevant code pasted into the ticket, no decisions needed." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "qwen" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "worker.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "implementer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| escalate_to | "impl-complex" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.impl-codex\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Isolated modules or scripts with a clear interface." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "codex" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "worker.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "implementer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| escalate_to | "impl-complex" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.impl-complex\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Several files, refactoring, tricky logic, integration." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| plannable | true |  | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-sonnet" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "worker.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "implementer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "review-opus" | never reviewed by the model that wrote it | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| escalate_to | "replan" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.test\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "The security test cases of the REQs a change implements, plus edge cases and regressions. Create one after every security-sensitive implementation ticket and let it depend on it." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-sonnet" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "tester.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "tester" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| review_role | "review-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| escalate_to | "" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Questions and answers](/docs/guide/how/questions-and-answers.md) |

### \[roles.review\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| cross_family | false |  | yes | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md), [Review](/docs/guide/how/review.md) |
| tool | "claude-sonnet" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "reviewer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "reviewer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.review-opus\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "reviewer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "reviewer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.security-review\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "review" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "security-review.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "security-reviewer" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.summary\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "summary" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus-readonly" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "summary.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.rank\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace | [Candidates](/docs/guide/how/candidates.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "rank" |  | no | workspace | [Candidates](/docs/guide/how/candidates.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus-readonly" |  | no | workspace | [Candidates](/docs/guide/how/candidates.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "ranker.md" |  | no | workspace | [Candidates](/docs/guide/how/candidates.md), [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.propose\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "work" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| description | "Writes an OpenSpec change proposal from a batch of candidates." |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "proposer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[candidates\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| role | "rank" | a \[roles.*\] with kind = "rank" and the system repo's level | yes | team, workspace | [Candidates](/docs/guide/how/candidates.md) |
| autonomy | 0 | 0 report only, 1 accept by hand, 2 batch labels and links automatically, 3 as 2 and the change pipeline takes the top batch (needs a propose step) | yes | team, workspace | [Candidates](/docs/guide/how/candidates.md) |
| on_change_merged | false | rank after every finished change | yes | team, workspace | [Candidates](/docs/guide/how/candidates.md) |

### \[repos.my-system.pipeline\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| steps | \["close-candidates", "release", "command:install", "restart-self", "propose", "approve-proposal", "plan", "follow-up"\] |  | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md), [Change pipeline](/docs/guide/how/change-pipeline.md) |
| release_branch | "main" | used by a "release" step | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |

### \[repos.my-system.pipeline.commands\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| install | "pipx install --force 'my-tool @ git+file://{repo}@{tag}'" |  | yes | workspace | [Change pipeline](/docs/guide/how/change-pipeline.md) |

### \[containers\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| engine | "podman" | "podman" or "docker" | yes | machine, workspace | [Container engine](/docs/guide/how/container-engine.md) |
| compose | \["podman-compose"\] | argument list; \["docker", "compose"\] for docker | yes | machine, workspace | [Container engine](/docs/guide/how/container-engine.md) |
| endpoint | "" | "", "unix://...", "ssh://user@host", "tcp://host:2376" (docker, with tls_dir); or { secret = "..." } | yes | user, machine, workspace | [Container engine](/docs/guide/how/container-engine.md) |
| allow_rootful | false | a rootful local engine is used only with true | yes | workspace | [Container engine](/docs/guide/how/container-engine.md) |
| agent_objects | "remove" | "report" where the engine is shared with interactive use | yes | workspace | [Container engine](/docs/guide/how/container-engine.md) |

### \[roles.spec-archive\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "openspec-archive" | archives a finished OpenSpec change with the CLI | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |

### \[roles.answer-opus\]

| Key | Default or example | Comment | Optional | Scopes | Guide |
| --- | --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| kind | "answer" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| tool | "claude-opus-readonly" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| prompt | "answerer.md" |  | no | workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
| notes | "architect" |  | no | team, workspace | [Roles and tools](/docs/guide/how/roles-and-tools.md) |
