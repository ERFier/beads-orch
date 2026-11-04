# ADR-0100: The codex out-of-credits line classifies as quota

Status: Accepted · Date: 2026-11-02 · Amends ADR-0016 Decision 4 (the `codex` strategy's classify) · Builds on ADR-0015 (strategies, providers, pauses) and ADR-0016 (Decision 4 "no message patterns" until a literal is observed)

## Context

On 2026-11-02 from about 05:24 UTC the OpenAI workspace ran out of credits. `codex exec` printed `ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to continue.` and exited without a result file. The `codex` strategy had no `classify`, so orch counted every run as an `agent` failure. Ticket `pgif.5` escalated from `impl-simple` to `impl-complex`, and reviews `r32a.3`, `pgif.5.1` and `g6he.1` (cross-family, so codex only) went to needs-human. With the review cap held, orch sat idle for more than 40 minutes and gave no notice of the real cause.

ADR-0016 Decision 4 gave codex no message patterns because no codex limit had been observed. Its risks section says that patterns are added with their observed literals. This is the first observed codex limit literal.

## Decision

1. **`Codex.classify` returns `Failure("quota", detail)` for one observed literal and `None` for every other input.** The table `CODEX_QUOTA_LITERALS` in `strategies.py` holds one entry: `ERROR: Your workspace is out of credits. Ask your workspace owner to refill in order to continue.` After removing a trailing CR from each line, only full hook-trace lines of the form `hook: <Event>` or `hook: <Event> Completed` (Event letters only) are ignored (amended by beads-orch-79b0: codex prints them before the error); the remaining non-empty lines must all be the same line, one copy or repeated, and equal a table entry with `==`. Any other remaining line, or two different lines, gives `None`. Classification runs only when the run left no readable result file. The detail is `sanitise(line)`. `reset` is `None`, so the provider's default pause applies (ADR-0015).
2. **Both streams.** The check runs on the remaining non-empty line(s) of stdout and, separately, of stderr, with the same literal and the same rules. Neither stream is read any other way.
3. **Usage and rate-limit lines are not added.** Their exact wording has not been observed, and ADR-0016 allows only observed literals. `ERROR: You've hit your usage limit` stays `None`. Its wording is a follow-up ticket.
4. **Session and resume rules are unchanged.** `Codex` keeps `sessions = False`, `env() == {}` and the command rules of REQ-74 (f). No id is read from codex output.

## Consequences and risks

- **A steered run can pause its own provider.** A codex run that prints the literal pauses `openai` for the default time. It can pause only `openai`, and no value from the output becomes an argument or reaches the terminal. The same narrow risk is already accepted for `claude-code` (REQ-65, REQ-66). Threat AT12 is updated to match.
- **Linear time.** The check is an `==` on one line (REQ-66).
- **Other codex limits still count as attempts** until their literal is observed.

## Rejected alternatives

- **Keep codex without patterns and rely on the generic order.** The 2026-11-02 outage showed the cost: real reviews failed, the cap held all work and the cause was never shown.
- **A regular expression for "out of credits".** A pattern would match wording that codex has not printed. An exact literal can be checked against the observed text.

## Implementation guidance

- `src/beads_orch/strategies.py`: `CODEX_QUOTA_LITERALS` and `Codex.classify`.
- Tests: `tests/unit/test_strategies.py` (exact line, negatives, REQ-90 (b) literals) and the e2e acceptance in `tests/e2e/test_flow.py`.
- Docs: `docs/security/security-requirements.md` (REQ-74 (f)), `docs/security/threat-model.md` (AT12), `docs/security/dfd.md` (F110), `docs/extending.md`.

## Migration

None. No `orch.toml` key and no result field changes. A codex run that printed this literal before this release is now a quota pause rather than an attempt.
