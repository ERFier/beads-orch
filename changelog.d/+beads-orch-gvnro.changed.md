Plugins import orch's modules from their new layer packages (ADR-0168, phase 2). The old paths are gone; there is no compatibility layer. Change the imports of a plugin:

- `beads_orch.hooks`, `beads_orch.config`, `beads_orch.secrets`, `beads_orch.util`, `beads_orch.journal` → `beads_orch.platform.<name>` (for example `from beads_orch.platform import hooks`).
- `beads_orch.strategies` (`Strategy`), `beads_orch.gatebackends` (`LocalBackend`, `RemoteBackend`), `beads_orch.notify` → `beads_orch.adapters.<name>`.
- `beads_orch.reviewreq` (`Provider`, `http_json`) → `beads_orch.adapters.reviewreq`.
- `beads_orch.beads` (`bd_close` and the other `bd` wrappers) → `beads_orch.adapters.beads.bd`.
- `beads_orch.agents` → `beads_orch.app.agents` (`run_agent`, prompts, ticket context) and `beads_orch.adapters.agents` (the process side of a run); `beads_orch.agentcli` → `beads_orch.app.cli.agent`.
- `beads_orch.doctor` (custom checks: `register`, `Check`, `Result`) → `beads_orch.app.doctor`; `beads_orch.approval`, `candidates`, `archive`, `pool`, `preflight`, `graph` → `beads_orch.app.<name>`; `beads_orch.progress` → `beads_orch.platform.progress`.
- `beads_orch.kinds` → the package `beads_orch.app.kinds`, one module per kind; shared helpers such as `needs_human` are in `beads_orch.app.kinds.common`.
- `beads_orch.pipeline` (step plugins: `Outcome`, `StepContext`) → `beads_orch.app.pipeline.run`; the built-in steps are in `beads_orch.app.pipeline.human`, `.release` and `.propose`.
- `beads_orch.loop` → the package `beads_orch.app.loop` (`run.run` is the loop).
- `beads_orch.cli` → the package `beads_orch.app.cli` (one module per command group); the `orch` script runs `beads_orch.app.cli.main:main`, and `orch-agent` runs `beads_orch.app.cli.agent`. Reinstall orch (`pip install -e .`) so the `orch` script points at the new entry point.
- `beads_orch.gitops` → `beads_orch.app.gitops` (holds, merges, `needs_human`) and `beads_orch.adapters.git.ops` (git mechanics such as `push_review_branch`).

docs/extending.md shows the new imports. orch.toml and the result file do not change.
