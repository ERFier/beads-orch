# Result file

An agent hands its answer to orch in one file, `.orch-result.json`, and nothing else. orch reads it as untrusted JSON and uses only the known fields.

- Write it with `orch-agent result`, which checks the JSON and writes to the path orch gave the run. See [orch-agent result](../extending.md#orch-agent-result).
- The fields, who reads them and what a missing or unparsable file means are in the [Agent contract](../architecture.md#agent-contract).
- The environment variable `ORCH_RESULT_FILE` holds the path; see [Agent environment](../extending.md#agent-environment).
- Which bundled prompt asks for which shape: [Prompt reference](prompts.md).

## `decision`

An architect's result may carry one decision (ADR-0074):

```json
{"status": "done", "summary": "…",
 "decision": {"text": "One line.", "adr": "ADR-0074", "areas": ["docs"], "supersedes": ["beads-orch-abc"]}}
```

- `text`: required string. orch removes control characters and trims it; what is left must not be empty, must be one line of at most 600 characters and must not start with `-`.
- `adr`: optional, matches `ADR-[0-9]{4,6}`, for example `ADR-0074`.
- `areas`: optional list of at most 5 distinct names, each matching `[a-z0-9][a-z0-9-]{0,39}`.
- `supersedes`: optional list of at most 5 distinct ids of registered, not yet superseded decisions of the same repo.

A result with a wrong `decision` is rejected as a failed run with the reason (`decision: …`). Without the field nothing changes. orch only validates the field and keeps the text with the ticket's commit. The record is created during the merge, before the ticket merges, and registered and closed after the merge succeeds, so a ticket awaiting review has no record yet; see [Decision records](../extending.md#decision-records-adr-0074).
