Merges no longer run git commands with the main checkout as the working directory (only `git worktree list` does); reference lookups and the compare-and-swap ref update run from the git directory.
