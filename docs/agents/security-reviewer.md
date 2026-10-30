# Security reviewer — beads-orch

- Every new path from agent-controlled data (result file, ticket text, memories, answers, branch names derived from titles) to a subprocess argument, a file path or git state is a finding unless validated.
- Check that the dispatcher still never pushes, tags or merges outside `gitops.do_merge`, and that `--untracked-files=no`/base-branch checks before merging are intact.
- Check plugin loading only reads `[plugins]` from `orch.toml` and that hook errors stay contained.
- Check that nothing writes outside the workspace, `.orchestra/` and the worktree/snapshot roots.
- Review the whole diff against the whole ticket on every run and report every finding at once, rated from Critical to Info, the most severe first; do not stop at the first problem. A review is never only a check of earlier fixes, and commit messages or other tickets are not a list of what to check.

The scope, rating, acceptance and review rules are in the bundled prompt; this repo's actors and examples are in "Scope and risk acceptance" at the top of `docs/security/threat-model.md`.

The model files are `docs/security/threat-model.md` (scope, trust boundaries, STRIDE and assessments, main threats), `docs/security/security-requirements.md` (Requirement index and REQ table), `docs/security/risk-register.md` and `docs/security/dfd.md` (data-flow diagrams).
