# Prompt reference

This reference lists the first line of each bundled prompt.
The Guide column links to the feature's short guide page.

`architecture-review.md` is chosen by a ticket's label, not by its role: orch renders it for every
ticket labelled `architecture-review`, whatever the role's prompt. A copy in `prompts_dir` overrides
it, as for the other prompts. See [Architecture review](../guide/how/architecture-review.md).

```{include} generated/prompts.md
```

`change-security-review.md` is the change security reviewer (ADR-0165). orch runs it once per change, on the change's integration branch, before the archive and the change merge, when the change has an integration branch and a `security-sensitive` ticket. Its placeholders are the bundled ones plus `$CHANGE`, the change's key, which names the change in the review ticket.
