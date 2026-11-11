Plugins import orch's modules from their new layer packages (ADR-0168, phase 2). The old paths are gone; there is no compatibility layer. Change the imports of a plugin:

- `beads_orch.hooks`, `beads_orch.config`, `beads_orch.secrets`, `beads_orch.util`, `beads_orch.journal` → `beads_orch.platform.<name>` (for example `from beads_orch.platform import hooks`).
- `beads_orch.strategies` (`Strategy`), `beads_orch.gatebackends` (`LocalBackend`, `RemoteBackend`), `beads_orch.notify` → `beads_orch.adapters.<name>`.
- `beads_orch.reviewreq` (`Provider`, `http_json`) → `beads_orch.adapters.reviewreq`.

docs/extending.md shows the new imports. orch.toml and the result file do not change.
