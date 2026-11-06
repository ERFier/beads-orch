Change, bug-batch and mini-change state in `state.json` is read and written through typed records with explicit states; each written entry gains `version` and `schema`, which an older orch keeps.
