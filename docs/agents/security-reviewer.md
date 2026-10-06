# Security reviewer — beads-orch

- Every new path from agent-controlled data (result file, ticket text, memories, answers, branch names derived from titles) to a subprocess argument, a file path or git state is a finding unless validated.
- Check that the dispatcher still never pushes, tags or merges outside `gitops.do_merge`, and that `--untracked-files=no`/base-branch checks before merging are intact.
- Check plugin loading only reads `[plugins]` from `orch.toml` and that hook errors stay contained.
- Check that nothing writes outside the workspace, `.orchestra/` and the worktree/snapshot roots.
