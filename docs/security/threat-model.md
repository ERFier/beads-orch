# Threat model (initial)

Status: Draft · to be completed by the security architect as DFD, STRIDE table, requirements and risk register.

## Trust boundaries

| Zone | Contents | Trust |
|---|---|---|
| Operator | `orch.toml`, plugins, the installed package, `bd`, git | trusted |
| Reviewed repo content | bundled prompts, role notes, ADRs, AGENTS.md (merged after review) | trusted as far as review goes |
| Agent output | result files, ticket text written by agents, `bd remember` entries, answers by agents | **untrusted** |
| Agent input | everything agents read: code, issues, untrusted project data | **untrusted** |

## Main threats and current controls

| Threat | Control | Residual risk |
|---|---|---|
| A manipulated agent writes a result that makes the dispatcher do something harmful | the result file is JSON data, only known fields are used, values never become code or arguments | low |
| A `TEST:` line in an agent-written ticket runs an arbitrary command in the dispatcher's context | **accepted**: the gate is a shell command by design. Mitigated by running the dispatcher in a container/VM, by planners being the strongest model, and by the gate running in the ticket's worktree | medium — accepted, documented in the README of every workspace |
| Prompt injection via memories or ticket text | memories are injected as labelled, subordinate notes; reviewers never change code (reset after review); merges need approval | medium |
| Unreviewed code reaches a base branch | `--no-ff` merge only after review and, where configured, `orch approve`; the gate runs again after merging the base branch | low |
| Something gets published | the dispatcher never pushes or tags; agents are told so in every prompt | low |
| A plugin breaks or subverts the loop | plugins are operator-owned configuration; hook failures are caught | accepted (trusted zone) |
| Agents use the Bash tool to do anything the user can | run the dispatcher in a container or VM with only the workspace mounted | depends on the deployment |
