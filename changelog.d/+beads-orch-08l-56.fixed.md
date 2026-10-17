Pressing Ctrl+C while `orch run` was writing its log no longer crashes it with a "reentrant call" error; the first interrupt now stops it gracefully as documented.
