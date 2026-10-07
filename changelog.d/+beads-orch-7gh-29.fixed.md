The build-script reproducibility test now builds into a temporary directory instead of overwriting `tests/fakes/bin/`, so `git status` stays clean after `pytest` on machines that have Go installed.
