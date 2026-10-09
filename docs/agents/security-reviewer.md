# Security reviewer — beads-orch

- Every new path from agent-controlled data (result file, ticket text, memories, answers, branch names derived from titles) to a subprocess argument, a file path or git state is a finding unless validated.
- Check that the dispatcher still never pushes, tags or merges outside `gitops.do_merge`, and that `--untracked-files=no`/base-branch checks before merging are intact.
- Check plugin loading only reads `[plugins]` from `orch.toml` and that hook errors stay contained.
- Check that nothing writes outside the workspace, `.orchestra/` and the worktree/snapshot roots.

Follow "Scope and risk acceptance" at the top of `docs/security/threat-model.md`. It is binding:

- Report `new_threats` only for threats in scope (untrusted channels, not a local actor with the operator's privileges or higher) whose likelihood or impact is above 2. Mention low/low risks in `notes` as accepted.
- A concurrency or correctness bug in the change under review (race, lost update, double dispatch or merge) is a normal blocking finding (`changes_requested`), not a new threat.
- Do not reopen a risk that a mitigation in this change addresses, unless the mitigation is clearly broken. Then report exactly what is broken.
