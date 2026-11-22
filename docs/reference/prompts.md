# Prompt reference

This reference lists the first line of each bundled prompt.
The Guide column links to the feature's short guide page.

`architecture-review.md` is chosen by a ticket's label, not by its role: orch renders it for every
ticket labelled `architecture-review`, whatever the role's prompt. A copy in `prompts_dir` overrides
it, as for the other prompts. See [Architecture review](../guide/how/architecture-review.md).

```{include} generated/prompts.md
```

`change-security-review.md` is the change security reviewer (ADR-0165). orch runs it once per change, on the change's integration branch, before the archive and the change merge, when the change has an integration branch and a `security-sensitive` ticket. Its placeholders are the bundled ones plus `$CHANGE`, the change's key, which names the change in the review ticket.

## Code review: checklist, earlier findings and late findings

`reviewer.md` asks for a per-item `checklist` before the decision (every acceptance criterion, spec scenario, requirement id and changed file, `ok` or the id of the covering finding). From round 2 on, orch appends the section `## Findings of the previous review round` to this prompt: the previous round's findings as data in a code fence longer than any backtick run inside them, control characters replaced by `?`, and the commit that review looked at, so the reviewer can compare it with `HEAD`. A new finding on code unchanged since that commit is marked `"late": true` in the result. The section is a prompt part of kind `findings`: it counts against the prompt budget and is cut like the other findings parts (ADR-0168). The security reviews do not get it and stay round-independent (ADR-0178). The result fields are described in the [result file](result-file.md).

## `$SECURITY_REQS`

orch renders `$SECURITY_REQS` for each repo's prompts from the layout it finds below `security_dir`. In the folder layout (`<security_dir>/requirements/README.md` exists) it names the register `<security_dir>/requirements/README.md` and the files `<security_dir>/requirements/REQ-<n>.md`. Otherwise it names `<security_dir>/security-requirements.md`. `tester.md`, `planner.md` and `security-architect.md` use it. In the folder layout `security-architect.md` adds a requirement as one file plus one register line, tied to an `R-` id, with notes in `requirements/notes/<ticket>.md`. The recorded source of the variable is `orch.toml [repos.<db>] security_dir`, with the layout found.
