## single-repo


### \[workspace\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| root | ".." | relative to this repo's directory; keep it relative (README, Security assumptions) | no | workspace |
| system_repo | $repo | this repo is the whole workspace | no | workspace |
| worktree_root | ".orch-worktrees" |  | no | workspace |
| snapshot_root | ".orch-snapshot" |  | no | workspace |
| temp_root | ".orch-tmp" | per-run temp dirs of gates and agents, outside every worktree | yes | workspace |
| prompts_dir | "orch-prompts" | optional: \`orch prompts --copy \<name\>\` copies a bundled prompt here | yes | workspace |
| skills_dir | "skills" | optional: \<name\>/SKILL.md here replaces or extends a bundled skill | yes | workspace |

### \[plugins\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| modules | \[\] |  | no | workspace |
| files | \[\] |  | no | workspace |

### \[general\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| max_attempts | 2 |  | no | team, workspace |
| max_review_rounds | 2 |  | no | team, workspace |
| timeout_s | 3600 |  | no | team, workspace |
| poll_s | 30 |  | no | team, workspace |
| security_review_role | "security-review" |  | no | workspace |
| gate_shell | \["bash", "-lc"\] | argument list; the gate command is appended | yes | machine, workspace |
| max_replans | 1 | completed replans per ticket before escalation goes to needs-human | yes | team, workspace |
| max_sendbacks | 3 | send-backs per ticket before it goes to needs-human | yes | team, workspace |
| wip_limit | 2 | new work waits while more tickets are in review or merge; 0 = off | yes | team, workspace |
| question_wait_minutes | 60 | log an open question for an answer agent waiting longer than this; 0 = off | yes | team, workspace |
| journal | true | append each agent run and gate to \<data_dir\>/runs.jsonl | yes | team, workspace |

### \[general.branch_prefixes\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| feature | "feature" |  | no | workspace |
| task | "feature" |  | no | workspace |
| bug | "fix" |  | no | workspace |
| chore | "chore" |  | no | workspace |
| docs | "docs" |  | no | workspace |

### \[notify\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| ntfy_url | "" | empty = console only; better: { secret = "ntfy-url" } (orch secret set ntfy-url) | no | user, machine, workspace |
| ntfy_token | { secret = "ntfy-token" } | optional ntfy access token | yes | user, machine, workspace |
| channels | \["ntfy"\] | channels for every event: ntfy, hook or a plugin channel | yes | team, user, machine, workspace |

### \[notify.events.info\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| enabled | false | uncomment to keep orch silent about it | yes | team, user, machine, workspace |

### \[secrets\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| keyring_service | "beads-orch" | keyring service name; default beads-orch | yes | user, machine, workspace |

### \[repos.$repo\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| path | $repo |  | no | workspace |
| level | "repo" |  | no | workspace |
| base_branch | $base_branch |  | no | workspace |
| require_approval | true |  | no | workspace |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace |
| test_command | $test_command |  | no | workspace, repo |
| gate_setup | ". .venv/bin/activate" |  | yes | workspace, repo |
| attempt_check_command | "ruff check . && ruff format --check ." |  | yes | workspace, repo |
| attempt_test_command | "pytest -m 'not e2e'" |  | yes | workspace, repo |
| reuse_gate_results | true |  | yes | workspace, repo |
| gate_rerun | "pytest -q --lf --lfnf=none" |  | yes | workspace, repo |
| integration_test_command | "pytest" | ticket merges into an integration branch; default test_command | yes | workspace, repo |
| gate_target_s | 300 | file a gate-debt ticket when the median full merge gate exceeds 300 s | yes | workspace, repo |
| gate_target_window | 10 | number of full merge gates in the median | yes | workspace, repo |
| gate_debt_role | "test" | role of the gate-debt ticket | yes | workspace |
| test_budget_s | 30 |  | yes | workspace, repo |
| test_budget_e2e | 5 |  | yes | workspace, repo |
| test_budget_e2e_group | "tests/e2e" |  | yes | workspace, repo |
| adr_dir | "docs/adr" |  | no | workspace |
| security_dir | "docs/security" |  | no | workspace |
| schemas_dir | "" |  | no | workspace |
| contracts_file | "" |  | no | workspace |
| changelog_dir | "changelog.d" |  | no | workspace |
| role_notes_dir | "docs/agents" |  | no | team, workspace, repo |
| openspec_archive | "openspec archive {name} --yes" |  | yes | machine, workspace |
| openspec_validate | "openspec validate --all" |  | yes | machine, workspace |
| notes | "" |  | no | team, workspace, repo |
| name | "docs" |  | yes | workspace, repo |
| paths | \["docs/**", "*.md"\] |  | yes | workspace, repo |
| command | "make docs" |  | yes | workspace, repo |
| stages | \["integration", "base"\] | optional; default attempt, integration, base | yes | workspace, repo |

### \[repos.$repo.gate_backends\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| base | \["shell", "my-backend"\] |  | yes | machine, workspace |

### \[repos.$repo.gate_backend_options.my-backend\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| definition | \["ci/**"\] | changes to these paths need approval with require_approval = "policy" | yes | machine, workspace |
| rerun | true |  | yes | machine, workspace |

### \[repos.$repo.review_requests\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| provider | "github" | or "gitlab", or a plugin's name | yes | workspace |
| project | "acme/app" | GitHub owner/name; GitLab path or numeric id | yes | workspace |
| remote | "origin" | the git remote orch pushes to | yes | workspace |
| token | { secret = "github-app" } | a secret reference only, never the token itself | yes | user, machine, workspace |
| approvers | \["alice"\] | logins whose approval counts; empty = only orch approve | yes | workspace |

### \[repos.$repo.approval\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| threshold | 40 | a merge needs a human at or above this score | yes | workspace |
| labels | \["security-sensitive"\] | labels are set by planner agents and can be removed by any agent with bd: | yes | workspace |
| paths | \[\] | e.g. \["src/\<pkg\>/plugins/*", "prompts/*", "docs/agents/*", "AGENTS.md", "CLAUDE.md", ".gitattributes", "tests/fakes/*", ".github/*", "scripts/gate*"\] | yes | workspace |
| max_diff_lines | 400 |  | yes | workspace |

### \[tools.claude-opus\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no | machine, workspace |
| add_dir_flag | "--add-dir" |  | no | machine, workspace |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no | machine, workspace |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |
| max_parallel | 1 | optional: agent runs of this tool at once (ADR-0046) | yes | machine, workspace |
| agent | "claude-code" | strategy; default claude-code for a claude program, else generic | yes | machine, workspace |
| provider | "anthropic" | tools of one provider pause together | yes | machine, workspace |
| family | "claude" | informational, shown in the start line and \`orch status\` | yes | machine, workspace |
| model | "opus" | informational | yes | machine, workspace |

### \[tools.claude-opus-readonly\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Read,Glob,Grep,Write", "--disallowedTools", "Bash,Edit,NotebookEdit"\] |  | no | machine, workspace |
| add_dir_flag | "--add-dir" |  | no | machine, workspace |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no | machine, workspace |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |
| capabilities | \["read-only"\] | must describe the cmd; orch does not check it | yes | machine, workspace |

### \[tools.claude-sonnet\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "sonnet", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no | machine, workspace |
| add_dir_flag | "--add-dir" |  | no | machine, workspace |
| coauthor | "Claude Sonnet \<noreply@anthropic.com\>" |  | no | machine, workspace |
| tier | "standard" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |

### \[tools.codex\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"\] |  | no | machine, workspace |
| coauthor | "OpenAI Codex \<noreply@openai.com\>" |  | no | machine, workspace |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |

### \[roles.plan\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "plan" |  | no | workspace |
| description | "Follow-up planning after arch/security-arch tickets." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "planner.md" |  | no | workspace |
| notes | "architect" |  | no | team, workspace |

### \[roles.replan\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "replan" |  | no | workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "replanner.md" |  | no | workspace |
| notes | "architect" |  | no | team, workspace |

### \[roles.arch\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "ADRs, schemas with examples, architecture docs." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| tools | \["claude-opus", "codex"\] | alternatives on the same tier, preferred first; exclusive with tool | yes | workspace |
| tier | "frontier" | or: derive the tools from the tier (listed tools come first) | yes | workspace |
| needs | \[\] | capability tokens every matching tool must declare (tool \`capabilities\`) | yes | workspace |
| prompt | "architect.md" |  | no | workspace |
| reference | "none" |  | no | workspace |
| notes | "architect" |  | no | team, workspace |
| review_role | "" |  | no | workspace |
| run_tests | false |  | no | workspace |

### \[roles.security-arch\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "This repo's threat model, security requirements (REQ-*), risk register." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "security-architect.md" |  | no | workspace |
| reference | "none" |  | no | workspace |
| notes | "security-architect" |  | no | team, workspace |
| review_role | "" |  | no | workspace |
| run_tests | false |  | no | workspace |

### \[roles.impl-simple\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the relevant code pasted into the ticket, no decisions needed." |  | no | team, workspace |
| tool | "claude-sonnet" |  | no | workspace |
| prompt | "worker.md" |  | no | workspace |
| notes | "implementer" |  | no | team, workspace |
| review_role | "review" |  | no | workspace |
| escalate_to | "impl-complex" |  | no | workspace |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace |

### \[roles.impl-codex\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "Isolated modules or scripts with a clear interface." |  | no | team, workspace |
| tool | "codex" |  | no | workspace |
| prompt | "worker.md" |  | no | workspace |
| notes | "implementer" |  | no | team, workspace |
| review_role | "review" |  | no | workspace |
| escalate_to | "impl-complex" |  | no | workspace |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace |

### \[roles.impl-complex\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "Several files, refactoring, tricky logic, integration." |  | no | team, workspace |
| plannable | true |  | yes | workspace |
| tool | "claude-sonnet" |  | no | workspace |
| prompt | "worker.md" |  | no | workspace |
| notes | "implementer" |  | no | team, workspace |
| review_role | "review-opus" |  | no | workspace |
| escalate_to | "replan" |  | no | workspace |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace |

### \[roles.test\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "The security test cases of the REQs a change implements, plus edge cases and regressions. Create one after every security-sensitive implementation ticket and let it depend on it." |  | no | team, workspace |
| tool | "claude-sonnet" |  | no | workspace |
| prompt | "tester.md" |  | no | workspace |
| notes | "tester" |  | no | team, workspace |
| review_role | "review-opus" |  | no | workspace |
| escalate_to | "" |  | no | workspace |

### \[roles.review\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "review" |  | no | workspace |
| cross_family | false |  | yes | workspace |
| tool | "claude-sonnet" |  | no | workspace |
| prompt | "reviewer.md" |  | no | workspace |
| notes | "reviewer" |  | no | team, workspace |

### \[roles.review-opus\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "review" |  | no | workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "reviewer.md" |  | no | workspace |
| notes | "reviewer" |  | no | team, workspace |

### \[roles.security-review\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "review" |  | no | workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "security-review.md" |  | no | workspace |
| notes | "security-reviewer" |  | no | team, workspace |

### \[roles.answer-opus\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "answer" |  | no | workspace |
| tool | "claude-opus-readonly" |  | no | workspace |
| prompt | "answerer.md" |  | no | workspace |
| notes | "architect" |  | no | team, workspace |

### \[roles.summary\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "summary" |  | no | workspace |
| tool | "claude-opus-readonly" |  | no | workspace |
| prompt | "summary.md" |  | no | workspace |

### \[roles.rank\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "rank" |  | no | workspace |
| tool | "claude-opus-readonly" |  | no | workspace |
| prompt | "ranker.md" |  | no | workspace |

### \[roles.propose\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "Writes an OpenSpec change proposal from a batch of candidates." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "proposer.md" |  | no | workspace |

### \[candidates\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| role | "rank" | a \[roles.*\] with kind = "rank" and the system repo's level | yes | team, workspace |
| autonomy | 0 | 0 report only, 1 accept by hand, 2 batch labels and links automatically, 3 as 2 and the change pipeline takes the top batch (needs a propose step) | yes | team, workspace |
| on_change_merged | false | rank after every finished change | yes | team, workspace |

### \[repos.$repo.pipeline\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| steps | \["close-candidates", "follow-up", "trigger-release", "propose", "approve-proposal", "plan"\] |  | yes | workspace |

### \[repos.$repo.release\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| steps | \["release", "command:install", "restart-self", "follow-up"\] |  | yes | workspace |
| release_branch | "main" |  | yes | workspace |

### \[repos.$repo.release.commands\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| install | "pipx install --force 'my-tool @ git+file://{repo}@{tag}'" |  | yes | workspace |

### \[containers\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| engine | "podman" | "podman" or "docker" | yes | machine, workspace |
| compose | \["podman-compose"\] | argument list; \["docker", "compose"\] for docker | yes | machine, workspace |
| endpoint | "" | "", "unix://...", "ssh://user@host", "tcp://host:2376" (docker, with tls_dir); or { secret = "..." } | yes | user, machine, workspace |
| allow_rootful | false | a rootful local engine is used only with true | yes | workspace |
| agent_objects | "remove" | "report" where the engine is shared with interactive use | yes | workspace |

### \[roles.spec-archive\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "openspec-archive" |  | no | workspace |

## workspace


### \[workspace\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| root | ".." | relative to the system repo; keep it relative (README, Security assumptions) | no | workspace |
| system_repo | "my-system" | key in \[repos\] below | no | workspace |
| worktree_root | ".orch-worktrees" |  | no | workspace |
| snapshot_root | ".orch-snapshot" |  | no | workspace |
| temp_root | ".orch-tmp" | per-run temp dirs of gates and agents, outside every worktree | yes | workspace |
| prompts_dir | "orch-prompts" | optional overrides; \`orch prompts --copy \<name\>\` copies a bundled one there | yes | workspace |
| skills_dir | "skills" | optional: \<name\>/SKILL.md here replaces or extends a bundled skill | yes | workspace |

### \[plugins\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| modules | \[\] |  | no | workspace |
| files | \[\] |  | no | workspace |

### \[general\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| max_attempts | 2 |  | no | team, workspace |
| max_review_rounds | 2 |  | no | team, workspace |
| timeout_s | 3600 |  | no | team, workspace |
| poll_s | 30 |  | no | team, workspace |
| security_review_role | "security-review" | replaces the review role for tickets labeled security-sensitive | no | workspace |
| max_sendbacks | 3 | send-backs per ticket before it goes to needs-human | yes | team, workspace |
| wip_limit | 2 | new work waits while more tickets are in review or merge; 0 = off | yes | team, workspace |
| question_wait_minutes | 60 | log an open question for an answer agent waiting longer than this; 0 = off | yes | team, workspace |
| journal | true | append each agent run and gate to \<data_dir\>/runs.jsonl | yes | team, workspace |

### \[general.branch_prefixes\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| feature | "feature" |  | no | workspace |
| task | "feature" |  | no | workspace |
| bug | "fix" |  | no | workspace |
| chore | "chore" |  | no | workspace |
| docs | "docs" |  | no | workspace |

### \[notify\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| ntfy_url | "" | empty = console only; better: { secret = "ntfy-url" } (orch secret set ntfy-url) | no | user, machine, workspace |
| ntfy_token | { secret = "ntfy-token" } | optional ntfy access token | yes | user, machine, workspace |
| channels | \["ntfy"\] | channels for every event: ntfy, hook or a plugin channel | yes | team, user, machine, workspace |

### \[notify.events.info\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| enabled | false | uncomment to keep orch silent about it | yes | team, user, machine, workspace |

### \[secrets\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| keyring_service | "beads-orch" | keyring service name; default beads-orch | yes | user, machine, workspace |

### \[repos.my-system\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| path | "my-system" |  | no | workspace |
| level | "system" |  | no | workspace |
| base_branch | "main" |  | no | workspace |
| require_approval | false |  | no | workspace |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace |
| test_command | "" |  | no | workspace, repo |
| adr_dir | "adr" |  | no | workspace |
| security_dir | "security" |  | no | workspace |
| contracts_file | "contracts.md" |  | no | workspace |
| changelog_dir | "" |  | no | workspace |
| role_notes_dir | "" |  | no | team, workspace, repo |
| notes | "System repo: system ADRs, contract registry, system DFD/threat model/requirements/risk register." |  | no | team, workspace, repo |

### \[repos.my-app\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| path | "my-app" |  | no | workspace |
| level | "repo" |  | no | workspace |
| base_branch | "develop" |  | no | workspace |
| require_approval | true |  | no | workspace |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace |
| test_command | "pytest" |  | no | workspace, repo |
| attempt_check_command | "ruff check . && ruff format --check ." |  | yes | workspace, repo |
| integration_test_command | "pytest" | ticket merges into an integration branch; default test_command | yes | workspace, repo |
| gate_target_s | 300 | file a gate-debt ticket when the median full merge gate exceeds 300 s | yes | workspace, repo |
| gate_target_window | 10 | number of full merge gates in the median | yes | workspace, repo |
| gate_debt_role | "test" | role of the gate-debt ticket | yes | workspace |
| test_budget_s | 30 |  | yes | workspace, repo |
| test_budget_e2e | 5 |  | yes | workspace, repo |
| test_budget_e2e_group | "tests/e2e" |  | yes | workspace, repo |
| adr_dir | "docs/adr" |  | no | workspace |
| security_dir | "docs/security" |  | no | workspace |
| schemas_dir | "" |  | no | workspace |
| changelog_dir | "changelog.d" |  | no | workspace |
| role_notes_dir | "docs/agents" |  | no | team, workspace, repo |
| notes | "Application repo; consumes my-lib." |  | no | team, workspace, repo |
| name | "docs" |  | yes | workspace, repo |
| paths | \["docs/**", "*.md"\] |  | yes | workspace, repo |
| command | "make docs" |  | yes | workspace, repo |
| stages | \["integration", "base"\] | optional; default attempt, integration, base | yes | workspace, repo |

### \[repos.my-app.review_requests\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| provider | "github" | or "gitlab", or a plugin's name | yes | workspace |
| project | "acme/app" | GitHub owner/name; GitLab path or numeric id | yes | workspace |
| remote | "origin" | the git remote orch pushes to | yes | workspace |
| token | { secret = "github-app" } | a secret reference only, never the token itself | yes | user, machine, workspace |
| approvers | \["alice"\] | logins whose approval counts; empty = only orch approve | yes | workspace |

### \[repos.my-app.approval\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| threshold | 40 | a merge needs a human at or above this score | yes | workspace |
| labels | \["security-sensitive"\] | labels are set by planner agents and can be removed by any agent with bd: | yes | workspace |
| paths | \[\] | e.g. \["src/\<pkg\>/plugins/*", "prompts/*", "docs/agents/*", "AGENTS.md", "CLAUDE.md", ".gitattributes", "tests/fakes/*", ".github/*", "scripts/gate*"\] | yes | workspace |
| max_diff_lines | 400 |  | yes | workspace |

### \[repos.my-lib\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| path | "my-lib" |  | no | workspace |
| level | "repo" |  | no | workspace |
| base_branch | "develop" |  | no | workspace |
| require_approval | true |  | no | workspace |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace |
| test_command | "go test ./..." |  | no | workspace, repo |
| adr_dir | "docs/adr" |  | no | workspace |
| security_dir | "docs/security" |  | no | workspace |
| schemas_dir | "" |  | no | workspace |
| changelog_dir | "changelog.d" |  | no | workspace |
| role_notes_dir | "docs/agents" |  | no | team, workspace, repo |
| notes | "Library consumed by my-app." |  | no | team, workspace, repo |

### \[repos.beads-orch\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| path | "beads-orch" |  | yes | workspace |
| level | "repo" |  | yes | workspace |
| base_branch | "develop" |  | yes | workspace |
| require_approval | true |  | yes | workspace |
| integration_branches | false | true: one feature/\<change\> branch per planned change, one change merge | yes | workspace |
| integration_conflict_role | "" | work role that resolves a base-branch conflict on an integration branch; empty = merge by hand | yes | workspace |
| test_command | "ruff check . && ruff format --check . && pytest" |  | yes | workspace, repo |
| adr_dir | "docs/adr" |  | yes | workspace |
| security_dir | "docs/security" |  | yes | workspace |
| changelog_dir | "changelog.d" |  | yes | workspace |
| role_notes_dir | "docs/agents" |  | yes | team, workspace, repo |
| notes | "The dispatcher itself (stdlib-only Python package). Install the running dispatcher from a tag, never editable from this checkout." |  | yes | team, workspace, repo |

### \[tools.claude-opus\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no | machine, workspace |
| add_dir_flag | "--add-dir" |  | no | machine, workspace |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no | machine, workspace |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |

### \[tools.claude-opus-readonly\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "opus", "--permission-mode", "acceptEdits", "--allowedTools", "Read,Glob,Grep,Write", "--disallowedTools", "Bash,Edit,NotebookEdit"\] |  | no | machine, workspace |
| add_dir_flag | "--add-dir" |  | no | machine, workspace |
| coauthor | "Claude Opus \<noreply@anthropic.com\>" |  | no | machine, workspace |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |
| capabilities | \["read-only"\] | must describe the cmd; orch does not check it | yes | machine, workspace |

### \[tools.claude-sonnet\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["claude", "-p", "{prompt}", "--model", "sonnet", "--permission-mode", "acceptEdits", "--allowedTools", "Bash,Read,Edit,Write,Glob,Grep"\] |  | no | machine, workspace |
| add_dir_flag | "--add-dir" |  | no | machine, workspace |
| coauthor | "Claude Sonnet \<noreply@anthropic.com\>" |  | no | machine, workspace |
| tier | "standard" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |

### \[tools.qwen\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["opencode", "run", "-m", "ollama/qwen3.8:27b", "{prompt}"\] |  | no | machine, workspace |
| coauthor | "Qwen3.8 27B \<noreply@localhost\>" |  | no | machine, workspace |
| tier | "small" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |

### \[tools.codex\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| cmd | \["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"\] |  | no | machine, workspace |
| coauthor | "OpenAI Codex \<noreply@openai.com\>" |  | no | machine, workspace |
| tier | "frontier" | small \| standard \| frontier; roles can then ask for a tier (ADR-0088) | yes | machine, workspace |

### \[roles.system-plan\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace |
| kind | "plan" |  | no | workspace |
| description | "Plans work packages across repos from a system-level goal." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "system-planner.md" |  | no | workspace |

### \[roles.system-arch\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "System ADRs and interchange contracts between repos." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| tools | \["claude-opus", "codex"\] | alternatives on the same tier, preferred first; exclusive with tool | yes | workspace |
| tier | "frontier" | or: derive the tools from the tier (listed tools come first) | yes | workspace |
| needs | \[\] | capability tokens every matching tool must declare (tool \`capabilities\`) | yes | workspace |
| prompt | "system-architect.md" |  | no | workspace |
| reference | "all" |  | no | workspace |
| run_tests | false |  | no | workspace |
| review_role | "" |  | no | workspace |

### \[roles.system-security-arch\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "The system threat model and system security requirements." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "system-security-architect.md" |  | no | workspace |
| reference | "all" |  | no | workspace |
| run_tests | false |  | no | workspace |
| review_role | "" |  | no | workspace |

### \[roles.delegate\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace |
| kind | "delegate" |  | no | workspace |

### \[roles.system-spec-archive\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace |
| kind | "openspec-archive" | no agent: runs the OpenSpec CLI, see below | no | workspace |

### \[roles.answer-system\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace |
| kind | "answer" |  | no | workspace |
| tool | "claude-opus-readonly" |  | no | workspace |
| prompt | "answerer.md" |  | no | workspace |

### \[roles.plan\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "plan" |  | no | workspace |
| description | "Follow-up planning after arch/security-arch tickets." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "planner.md" |  | no | workspace |
| notes | "architect" |  | no | team, workspace |

### \[roles.replan\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "replan" |  | no | workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "replanner.md" |  | no | workspace |
| notes | "architect" |  | no | team, workspace |

### \[roles.arch\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "ADRs, schemas with examples, architecture docs." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "architect.md" |  | no | workspace |
| reference | "all" |  | no | workspace |
| notes | "architect" |  | no | team, workspace |
| review_role | "" |  | no | workspace |

### \[roles.security-arch\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "This repo's threat model, security requirements (REQ-*), risk register." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "security-architect.md" |  | no | workspace |
| reference | "all" |  | no | workspace |
| notes | "security-architect" |  | no | team, workspace |
| review_role | "" |  | no | workspace |

### \[roles.impl-simple\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the relevant code pasted into the ticket, no decisions needed." |  | no | team, workspace |
| tool | "qwen" |  | no | workspace |
| prompt | "worker.md" |  | no | workspace |
| notes | "implementer" |  | no | team, workspace |
| review_role | "review" |  | no | workspace |
| escalate_to | "impl-complex" |  | no | workspace |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace |

### \[roles.impl-codex\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "Isolated modules or scripts with a clear interface." |  | no | team, workspace |
| tool | "codex" |  | no | workspace |
| prompt | "worker.md" |  | no | workspace |
| notes | "implementer" |  | no | team, workspace |
| review_role | "review" |  | no | workspace |
| escalate_to | "impl-complex" |  | no | workspace |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace |

### \[roles.impl-complex\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "Several files, refactoring, tricky logic, integration." |  | no | team, workspace |
| plannable | true |  | yes | workspace |
| tool | "claude-sonnet" |  | no | workspace |
| prompt | "worker.md" |  | no | workspace |
| notes | "implementer" |  | no | team, workspace |
| review_role | "review-opus" | never reviewed by the model that wrote it | no | workspace |
| escalate_to | "replan" |  | no | workspace |
| question_triage | "answer-opus" | answer human questions with this role first (ADR-0037) | yes | workspace |
| needs_human_triage | true | limit stops go to the question_triage role first (ADR-0048) | yes | workspace |

### \[roles.test\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "The security test cases of the REQs a change implements, plus edge cases and regressions. Create one after every security-sensitive implementation ticket and let it depend on it." |  | no | team, workspace |
| tool | "claude-sonnet" |  | no | workspace |
| prompt | "tester.md" |  | no | workspace |
| notes | "tester" |  | no | team, workspace |
| review_role | "review-opus" |  | no | workspace |
| escalate_to | "" |  | no | workspace |

### \[roles.review\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "review" |  | no | workspace |
| cross_family | false |  | yes | workspace |
| tool | "claude-sonnet" |  | no | workspace |
| prompt | "reviewer.md" |  | no | workspace |
| notes | "reviewer" |  | no | team, workspace |

### \[roles.review-opus\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "review" |  | no | workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "reviewer.md" |  | no | workspace |
| notes | "reviewer" |  | no | team, workspace |

### \[roles.security-review\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "review" |  | no | workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "security-review.md" |  | no | workspace |
| notes | "security-reviewer" |  | no | team, workspace |

### \[roles.summary\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "summary" |  | no | workspace |
| tool | "claude-opus-readonly" |  | no | workspace |
| prompt | "summary.md" |  | no | workspace |

### \[roles.rank\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace |
| kind | "rank" |  | no | workspace |
| tool | "claude-opus-readonly" |  | no | workspace |
| prompt | "ranker.md" |  | no | workspace |

### \[roles.propose\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "system" |  | no | workspace |
| kind | "work" |  | no | workspace |
| description | "Writes an OpenSpec change proposal from a batch of candidates." |  | no | team, workspace |
| tool | "claude-opus" |  | no | workspace |
| prompt | "proposer.md" |  | no | workspace |

### \[candidates\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| role | "rank" | a \[roles.*\] with kind = "rank" and the system repo's level | yes | team, workspace |
| autonomy | 0 | 0 report only, 1 accept by hand, 2 batch labels and links automatically, 3 as 2 and the change pipeline takes the top batch (needs a propose step) | yes | team, workspace |
| on_change_merged | false | rank after every finished change | yes | team, workspace |

### \[repos.my-system.pipeline\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| steps | \["close-candidates", "release", "command:install", "restart-self", "propose", "approve-proposal", "plan", "follow-up"\] |  | yes | workspace |
| release_branch | "main" | used by a "release" step | yes | workspace |

### \[repos.my-system.pipeline.commands\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| install | "pipx install --force 'my-tool @ git+file://{repo}@{tag}'" |  | yes | workspace |

### \[containers\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| engine | "podman" | "podman" or "docker" | yes | machine, workspace |
| compose | \["podman-compose"\] | argument list; \["docker", "compose"\] for docker | yes | machine, workspace |
| endpoint | "" | "", "unix://...", "ssh://user@host", "tcp://host:2376" (docker, with tls_dir); or { secret = "..." } | yes | user, machine, workspace |
| allow_rootful | false | a rootful local engine is used only with true | yes | workspace |
| agent_objects | "remove" | "report" where the engine is shared with interactive use | yes | workspace |

### \[roles.spec-archive\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "openspec-archive" | archives a finished OpenSpec change with the CLI | no | workspace |

### \[roles.answer-opus\]

| Key | Default or example | Comment | Optional | Scopes |
| --- | --- | --- | --- | --- |
| level | "repo" |  | no | workspace |
| kind | "answer" |  | no | workspace |
| tool | "claude-opus-readonly" |  | no | workspace |
| prompt | "answerer.md" |  | no | workspace |
| notes | "architect" |  | no | team, workspace |
