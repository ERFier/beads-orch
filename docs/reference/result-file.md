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

## `new_threats`

A security review may report threats as strings or objects:

```json
{"status": "done", "summary": "…",
 "new_threats": [{"threat": "…", "system": false, "pre_existing": false}]}
```

- `threat`: threat description text.
- `system`: optional boolean; `true` routes the threat to the system repo with `role:system-security-arch` in a multi-repo workspace.
- `pre_existing`: optional boolean; only JSON `true` marks the threat as pre-existing. Such threats are not routed below an integration change's epic.

A non-system, non-pre-existing threat from a review of a ticket in an integration change whose merge has not started is filed below that change's epic and merged with the change. It holds the change merge until the threat ticket is closed. Other threat tickets are filed at the top level on the base branch.

## `test_commands`

A `plan` or `replan` result may carry the gate commands of the tickets it created (ADR-0082):

```json
{"status": "done", "summary": "…",
 "test_commands": {"x-12": "python -m pytest -q tests/unit/test_x.py"}}
```

- The field is optional: an object from a created ticket id to its command. A non-object is ignored.
- Each entry is checked: the key must be a ticket the run created and orch accepted, and the value a string of 1 to 2000 characters with no line break or other control character. A bad entry is skipped and logged without its value; the plan still counts.
- orch writes a good entry to the ticket's metadata key `test` ([Gate command field](../beads.md#gate-command-field)).
