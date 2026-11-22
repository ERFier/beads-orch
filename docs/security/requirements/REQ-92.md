# REQ-92: (template codex command and trust model — *agent-strategies*, ADR-0016 D5)

- Class: security
- Risks: R-48, R-51
- Blocks release: yes

## Requirement

`[tools.codex] cmd` in `templates/orch.toml` and `templates/orch-workspace.toml` MUST equal
`["codex", "exec", "--dangerously-bypass-approvals-and-sandbox", "{prompt}"]`. Its comment MUST name
the minimum codex-cli version 0.160 and the trust model: no codex sandbox; isolation is the
worktree, the scrubbed environment and the container or VM. `--full-auto`, `resume` and `--last`
MUST appear nowhere in `src/beads_orch/templates`. The security model in `docs/architecture.md` and
`docs/extending.md` MUST state the same trust model.

Offline, `tests/test_init.py`:

Yes

## Security test cases

- (a) both templates parsed with `tomllib` → `cmd` equals the list;
- (b) no file under `src/beads_orch/templates` contains `--full-auto`, and no `cmd` there has an
      element `resume` or `--last`;
- (c) `orch init` output loads and its `codex` tool resolves to `codex`/`openai`;
- (d) the comment above `cmd` contains `0.160` and `container`, and `docs/architecture.md` contains
      `--dangerously-bypass-approvals-and-sandbox`.
