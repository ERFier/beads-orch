# Result file

An agent hands its answer to orch in one file, `.orch-result.json`, and nothing else. orch reads it as untrusted JSON and uses only the known fields.

- Write it with `orch-agent result`, which checks the JSON and writes to the path orch gave the run. See [orch-agent result](../extending.md#orch-agent-result).
- The fields, who reads them and what a missing or unparsable file means are in the [Agent contract](../architecture.md#agent-contract).
- The environment variable `ORCH_RESULT_FILE` holds the path; see [Agent environment](../extending.md#agent-environment).
- Which bundled prompt asks for which shape: [Prompt reference](prompts.md).
