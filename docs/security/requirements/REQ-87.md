# REQ-87: (the tool that ran is orch's choice — *tool-selection*, ADR-0016 D1, D2)

- Class: security
- Risks: R-49
- Blocks release: yes

## Requirement

`meta["tool"]` MUST be the name orch passed to `run_agent` for the last actual run, never a value
from the result file or output. `note_run` MUST store
`st["session"] = {"tool": meta["tool"], "id": meta.get("session")}` whenever `meta["tool"]` is set.
Both commit sites of `process_work` MUST use `commit_body(tid, res, meta["tool"])`. Result fields
such as `tool` or `coauthor` MUST be ignored.

Offline flow:

Yes

## Security test cases

- (a) a run on the second listed tool → the commit carries that tool's `coauthor` trailer, not the
      first's;
- (b) the fake running as `t-codex` writes a result with
      `"tool": "t-claude", "coauthor": "Evil <e@x>"` → trailer of `t-codex`,
      `st["session"]["tool"] == "t-codex"`, no `Evil` in `git log`;
- (c) a codex run → `st["session"] == {"tool": "t-codex", "id": None}`.
