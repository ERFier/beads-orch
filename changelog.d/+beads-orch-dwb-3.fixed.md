An empty or leftover `orch.lock` no longer blocks `orch run`; the instance lock is now an OS file lock that the kernel releases when the dispatcher exits.
