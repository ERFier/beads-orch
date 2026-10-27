A ticket merged into the base during a release no longer holds the pipeline at the merge back unless it conflicts.
A change without changelog fragments passes `release`, `command:` steps that use `{version}` or `{tag}` and `restart-self` without a hold.
`orch pipeline skip release` keeps a tag the release already created.
