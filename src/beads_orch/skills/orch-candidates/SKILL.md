---
name: orch-candidates
description: Capture, refine, pin, rank and propose OpenSpec candidates with the label openspec-candidate.
---

# orch-candidates

A candidate is a Beads ticket for an idea that is not yet an OpenSpec change. It carries the label `openspec-candidate` and no other routing label: no `role:` label, so orch never dispatches it.

## The label rule

- Use only `openspec-candidate` for candidates.
- Keep the label `backlog` for `orch backlog --from <ticket> --title <title>`: it files out-of-scope findings found during a run, linked with `discovered-from`. Never add it to a candidate and never use it to park an idea.

## Steps

1. **Capture.** Create the ticket with `bd create` and the label `openspec-candidate`; write the problem, the wanted outcome and what it touches. List candidates with `bd list --label openspec-candidate`.
2. **Refine.** Add detail to the ticket text, or ask the human. Do not invent scope or priority; those are the human's call.
3. **Pin.** `orch candidates pin <candidate>` puts the batches of a candidate first; `orch candidates pin --clear` removes a pin.
4. **Rank.** `orch candidates` shows the stored ranking; `orch candidates rank` creates a ranking ticket that the `rank` role runs.
5. **Propose.** `orch candidates accept <N>` applies the shown rows (or `all`). How far orch goes alone is set by `[candidates] autonomy`; at level 0 `accept` is refused. Then the change runs through the pipeline: `orch pipeline`.

Do not write or merge OpenSpec proposals by hand; the pipeline does it from the accepted candidates.

See docs/guide/candidates.md.
