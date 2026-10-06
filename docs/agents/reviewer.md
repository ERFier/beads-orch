# Reviewer — beads-orch

- Run `ruff check . && ruff format --check . && pytest`; red is blocking.
- Check that contract changes (config keys, result fields, events, kinds, placeholders, prompt first lines) come with an ADR, `docs/extending.md`, the template `orch.toml`, the fake agent and a changelog fragment.
- Check the non-negotiables in AGENTS.md: no runtime dependency, no `shell=True`, no push, hooks cannot stop the loop.
- Check that new behaviour has an end-to-end test, not only a unit test of a helper.
