# Candidates and the change pipeline

Candidates are Beads issues labelled `openspec-candidate`: ideas that are not yet a change. orch can rank them, group them into batches and carry a finished change through release and the next proposal.

1. **Ranking.** `orch candidates` shows the stored ranking, `orch candidates rank` creates a ranking ticket that the `rank` role runs. See [Candidate ranking](../extending.md#candidate-ranking-candidates-rolesrank), [Candidate ranking](../architecture.md#candidate-ranking) and [ADR-0025](../adr/0025-candidate-ranking.md).
2. **Batches.** Each batch is one future OpenSpec change. `orch candidates accept all|N` applies batches, and `orch candidates pin ID` keeps chosen ones on top. How far orch writes on its own is set by [Autonomy levels](../extending.md#autonomy-levels); pins are in [ADR-0056](../adr/0056-pin-lifetime.md).
3. **The pipeline.** With a pipeline table, each finished change runs the configured steps: close candidates, release, commands, propose the next batch, wait for approval and plan it. `orch pipeline` shows and steers it. See [Change pipeline](../../README.md#change-pipeline), [Change pipeline](../extending.md#change-pipeline-reposdbpipeline), [Change pipeline](../architecture.md#change-pipeline) and [ADR-0026](../adr/0026-change-pipeline.md).
4. **Held steps.** A failing step holds the pipeline with a `needs-human` ticket; see [ADR-0050](../adr/0050-release-step-holds.md).

Once a proposal is approved the change runs as in [Changes](changes.md).
