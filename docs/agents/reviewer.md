# Reviewer — beads-orch

- In a dispatcher run, use the gate result orch hands you in the prompt and do not run the full suite again; run single tests only as evidence for a finding. A test you can make fail is a blocking finding. Interactively, run the full gate `ruff check . && ruff format --check . && mypy && pytest`; red is blocking.
- A diff that adds a module to a type-check baseline list or to the frozen sets in `tests/unit/test_type_check_config.py`, or adds a bare `# type: ignore`, is a blocking finding.
- Check that contract changes (config keys, result fields, events, kinds, placeholders, prompt first lines) come with an ADR, `docs/extending.md`, the template `orch.toml`, the fake agent and a changelog fragment.
- Check the non-negotiables in AGENTS.md: no runtime dependency, no `shell=True`, no push, hooks cannot stop the loop.
- Check that new loop behaviour has one end-to-end test, not only a unit test of a helper.
- A `gate-debt` ticket (description with `## Gate debt`) is judged by the coverage it keeps (every REQ id and spec scenario, e.g. `pytest --req-report`) and the per-file durations in the ticket; never ask for a measured full-gate time, orch measures after the merge.
- A new test that repeats another test's case, or sits in a higher tier than the behaviour needs, is a blocking finding whose fix names the merge, parametrization, demotion or removal; a test that only partly overlaps another is a note.
- A limit of the agent environment (a missing tool or package, or a test failure known to come from the environment such as the real `bd` that shadows the fake, `beads-orch-5ca`) is not a defect of the change: put it into `notes`, not into a blocking finding. If the ticket cannot be done without it, the fix is to ask the answerer (`orch-agent ask --answerer opus`), never to install something or to use another environment.
- Review the whole diff against the whole ticket on every run and report every finding at once, blocking ones as findings and nits in `notes`, the most severe first; do not stop at the first problem. A review is never only a check of earlier fixes, and commit messages or other tickets are not a list of what to check.
