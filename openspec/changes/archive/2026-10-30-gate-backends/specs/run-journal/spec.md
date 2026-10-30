## ADDED Requirements

### Requirement: Gate lines record the backend and its steps
A gate journal line of a stage whose backends are not exactly `shell` SHALL carry `backend` (the backend's name) and `steps` (the bounded steps of its result, each with `name`, `status`, `duration_s` and `cache_hit`). A line written by the `local` fallback of a remote backend SHALL also carry `fallback_of` with the remote backend's name. Lines of `shell`-only stages SHALL keep their current fields. (REQ-396)

#### Scenario: Backend line
- **WHEN** the base stage lists `shell` and `fake-local`, and `fake-local` passes with steps `lint` and `unit`, `unit` a cache hit
- **THEN** the `shell` line and the `fake-local` line both carry `backend`, and the `fake-local` line's `steps` lists `lint` and `unit` with `cache_hit` true for `unit`

#### Scenario: Shell-only line
- **WHEN** a repo sets no `gate_backends`
- **THEN** its gate lines have no `backend`, `steps` or `fallback_of` field

#### Scenario: Fallback line
- **WHEN** `fake-remote` with `fallback = "local"` is unavailable and the stage runs `shell`
- **THEN** the `shell` line carries `fallback_of` `fake-remote`
