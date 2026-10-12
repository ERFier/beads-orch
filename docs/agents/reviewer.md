# Reviewer — beads-orch

- In a dispatcher run, use the gate result orch hands you in the prompt and do not run the full suite again; run single tests only as evidence for a finding. A test you can make fail is a blocking finding. Interactively, run the full gate `ruff check . && ruff format --check . && pytest`; red is blocking.
- Check that contract changes (config keys, result fields, events, kinds, placeholders, prompt first lines) come with an ADR, `docs/extending.md`, the template `orch.toml`, the fake agent and a changelog fragment.
- Check the non-negotiables in AGENTS.md: no runtime dependency, no `shell=True`, no push, hooks cannot stop the loop.
- Check that new behaviour has an end-to-end test, not only a unit test of a helper.
