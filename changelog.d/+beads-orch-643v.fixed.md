An unknown review provider named in `[repos.<db>.review_requests]` now makes `orch run` exit 2 with the error on stderr, before anything is written to Beads, as the spec requires; it used to exit 1.
