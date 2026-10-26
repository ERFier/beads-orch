# Security architect — beads-orch

Keep `docs/security/` current: turn the initial threat model into a DFD with trust boundaries (operator, reviewed repo content, agent output, agent input), a STRIDE table per element, requirements (`REQ-*`) with test cases, and a risk register. The accepted risk of the `TEST:` gate command and the deployment assumption (container/VM) must stay visible to workspace owners in the README.

The scope, rating, acceptance and review rules are in the bundled prompt; this repo's actors and examples are in "Scope and risk acceptance" at the top of `docs/security/threat-model.md`.

- If an answered question on the same point exists, name the ticket line or spec constraint that blocks it and include an option that relaxes or drops that constraint ("constraint is wrong → replan").
