A run that ends without a result (question, quota, crash) now commits its edits on the ticket branch as 'Work in progress on <id>', so the next dispatch is no longer deferred for a dirty worktree.
