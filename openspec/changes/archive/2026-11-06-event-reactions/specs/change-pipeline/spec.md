## REMOVED Requirements

### Requirement: The follow-up step creates the Workflow follow-up after the release
**Reason**: The follow-up is requested by the subscriber `follow-up` at the change merge, keyed to the merge commit, and filed by each pass independent of the run (REQ-603, REQ-604). The run's `commit` was the base head at the run's start, so a late run versioned it with the wrong tag.
**Migration**: None for workspaces: a pipeline that lists `follow-up` keeps getting follow-ups; the step is done at once (REQ-606). A follow-up that fails to file no longer holds the run; it is retried at the next pass.

### Requirement: A release versions the unreleased follow-ups
**Reason**: Replaced by REQ-605: a `released` run event marks the recorded follow-ups, and each pass versions those the tag contains.
**Migration**: The pipeline entry's `unreleased` records move into `follow_ups` at the first start (REQ-606).

### Requirement: A follow-up names the release that already contains its change
**Reason**: Kept by REQ-604 with the change merge commit instead of the run's commit (REQ-520).
**Migration**: None.
