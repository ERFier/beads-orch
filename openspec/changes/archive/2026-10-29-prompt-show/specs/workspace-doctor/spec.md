## ADDED Requirements

### Requirement: Doctor warns about a prompts_dir copy that differs from the bundled prompt
`orch doctor` SHALL warn for each file in `prompts_dir` whose name is a bundled prompt and whose text differs from the bundled prompt of the installed orch, naming the file and orch's version and saying the copy gets no bundled changes. It SHALL not compare files without a bundled prompt of their name, and SHALL report `ok` when every copy matches or no `prompts_dir` is set.

#### Scenario: Stale copy
- **WHEN** `prompts_dir` holds a `worker.md` that differs from the bundled `worker.md`
- **THEN** the `prompts-dir` line shows `warn`, names `worker.md` and the installed version, its hint names the bundled file, and `orch doctor` still exits 0 when no check fails

#### Scenario: Matching copy and own prompt
- **WHEN** `prompts_dir` holds a `worker.md` equal to the bundled one and a `custom.md` with no bundled prompt of that name
- **THEN** the `prompts-dir` line shows `ok`

#### Scenario: Unreadable copy
- **WHEN** `prompts_dir/worker.md` is a FIFO
- **THEN** the check does not block, and its line shows `warn` naming `worker.md` as not a readable regular file
