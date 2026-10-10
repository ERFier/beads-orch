A Ctrl+C or Ctrl+Break while orch runs a `bd` or `git` call no longer kills that call and crashes orch; the interrupt reaches only orch, which stops gracefully.
