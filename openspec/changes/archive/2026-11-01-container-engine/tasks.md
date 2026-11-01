# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command. Keep these reserved ids: ADDED requirements REQ-421 to REQ-427, ADR number ADR-0083 and risks R-180 to R-182. The MODIFIED requirements "Agents run without the dispatcher's Python environment" (agent-confinement) and "The built-in opt-in features are registered" (workspace-doctor) keep their names and existing scenarios.

Where the tests go:
- **Unit:** the `[containers]` parsing, the variant classification, the inspect check of created containers, the project name, and the scrubbed variables. In-process, with the engine call stubbed.
- **Integration:** the fake engine itself; leases with a temporary git repo and the fake engine; the start clean-up; the sweep around an agent run with the fake agent; doctor with the fake engine.
- **e2e:** none. The existing end-to-end flow must keep passing without `[containers]`.

No test may call a real engine. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Ask the human for the engine environment and stop until it is answered.
  - First step of this change (user decision 2026-10-23 on `beads-orch-djv0`). Run `orch-agent ask --answerer human --blocks <this ticket>` with:
    - the question: is the container engine environment ready?
    - context: the supervisor's environment answer of 2026-10-30, which is rootless Podman 5.4 inside the devcontainer, `podman-compose` 1.3, no socket, merge `8696d3e`, and the pending rebuild with `unmask=ALL` and `/dev/net/tun`;
    - options: `A=ready: the rebuild is done and podman info reports rootless true and podman run --rm docker.io/library/alpine true succeeds as vscode`, `B=not yet: keep waiting`, `C=another engine variant: name it`.

    Then stop. Do not install an engine, change `.devcontainer` or pull images yourself.
  - On the run after the answer: write nothing when the answer is A. On B, ask again and stop. On C, raise a question with `--answerer opus` whether the change needs a replan, and stop.
  - Files: none.
  - Verify: the human's answer is A, and the gate passes in orch's environment (it reads only the local engine's status; no network).
  - Gate: `podman info --format '{{.Host.Security.Rootless}}' | grep -qx true`

- [ ] 1.2 Write `docs/adr/0083-container-engine.md` and the security docs.
  - Content:
    - design Decisions 1–9 with their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why (user decisions 2026-10-23 and 2026-10-30, merge `8696d3e`, no engine variable scrubbed today);
    - the human's environment answer of task 1.1;
    - that no saving is claimed;
    - the candidate `beads-orch-djv0`, REQ-421 to REQ-427, the two modified requirements, and the open question about gate engine access.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0083` and the areas `containers` and `security`. Do not edit `docs/decisions.md` (ADR-0074).
  - Security docs:
    - `docs/security/threat-model.md`: a trust row for the engine endpoint as a new boundary. Writers and readers: only `containers.py`. Agents: scrubbed, swept.
    - `docs/security/dfd.md`: a section with the process `containers.py`, the engine as an external element, and the flows info, lease (git show, compose up, inspect, start, down), start clean-up, snapshot and sweep. It notes that a same-uid agent can reach the engine directly (dotted flow, R-180 class).
    - `docs/security/risk-register.md`: R-180, R-181 and R-182 rated as in design Decision 9. R-180's treatment is `Accepted (human, ADR-0083)`, R-181's is avoid-by-default with the operator's opt-in, and R-182's is `Mitigate`.
    - `docs/security/security-requirements.md`: index lines in class `spec`:
      - REQ-421 to REQ-425, as `container-engine: <requirement name>`;
      - REQ-426, as `agent-confinement: orch removes engine objects an agent run leaves behind`;
      - REQ-427, as `workspace-doctor: Doctor checks the container engine`;
      - a mapping paragraph (status **planned**) naming the tests of tasks 2–7.
  - Files: `docs/adr/0083-container-engine.md`, `docs/security/threat-model.md`, `docs/security/dfd.md`, `docs/security/risk-register.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The fake engine

- [ ] 2.1 Add the fake engine CLI (design Decision 8).
  - Behaviour:
    - `tests/fakes/engine` is a Python script. It acts as `podman`, `docker`, `podman-compose` or `docker compose`, depending on the name it is called by. `tests/fakes/engine_bin(tmp_path, engine)` writes wrappers named `podman`, `docker` and `podman-compose` into a directory for `PATH`.
    - State lives in the JSON file `ORCH_FAKE_ENGINE_STATE`. Every call's argument list and its `--url`/`-H`/`CONTAINER_HOST`/`DOCKER_HOST` go to `ORCH_FAKE_ENGINE_LOG`.
    - Subcommands: `info --format json` (rootless unless `ORCH_FAKE_ENGINE_ROOTFUL=1`; failing with `ORCH_FAKE_ENGINE_DOWN=1`); `ps -a`, `pod ls`, `volume ls` and `network ls` with `--format json` and `--filter label=k[=v]`; `inspect`; `rm -f`, `pod rm -f`, `volume rm`, `network rm`; `run -d`; `volume create`.
    - Compose: `version`, `-p <name> -f <file> up --no-start`, `start` and `down [-v]`. The compose file is JSON. Every created object carries `com.docker.compose.project`, and services map bind mounts, `privileged`, `devices`, `cap_add` and `network_mode`/`pid`/`ipc` to the fields `inspect` reports.
  - Files: `tests/fakes/engine`, `tests/fakes/__init__.py` or the existing fake helper module, `tests/integration/test_fake_engine.py`.
  - Verify (integration): a round trip of compose up, inspect, start and down; `run -d` followed by `ps`; the label filter; the rootful and down switches; the call log.
  - Gate: `python -m pytest -q tests/integration/test_fake_engine.py`

## 3. Configuration and variants

- [ ] 3.1 Load `[containers]`, register the feature and classify the engine (REQ-421, REQ-422, design Decisions 1, 2 and 4).
  - Config and feature:
    - `config.py`: parse and check `[containers]` with the keys, defaults and errors of Decision 2. `endpoint` takes a string or a secret reference.
    - `containers.py` (new): `settings(cfg)`, `workspace_id(cfg)` and `EngineError`.
    - `engine_call(cfg, args, timeout)` adds `--url`/`-H` and always calls `util.sh` with an argument list in orch's temporary directory. `compose_call(cfg, args, timeout)` passes the endpoint through `extra_env` only.
    - `variant(cfg)` returns `rootless-local`, `rootful-local` or `remote`, cached per process and per configuration, and raises `EngineError` for a refused engine and for a rootful one without `allow_rootful`.
    - Register the feature `container-engine`: `keys=("containers",)`, `since` the next minor version, `docs="docs/extending.md"`, and `applies` and `configured` both meaning the table is present.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/containers.py`, `tests/unit/test_config_containers.py`, `tests/unit/test_containers.py`, `tests/integration/test_containers.py`.
  - Verify (unit): REQ-421's scenarios "Unknown engine" and "Default compose command" as `test_req421_…`; every row of Decision 1's table as `test_req422_…`, with `info` JSON stubbed for Podman and Docker. (integration): "Endpoint passed per call" and "Remote over SSH" with the fake engine and its call log.
  - Gate: `python -m pytest -q tests/unit/test_config_containers.py tests/unit/test_containers.py tests/integration/test_containers.py tests/unit/test_feature_registry.py`

## 4. Leases

- [ ] 4.1 Add `containers.lease` (REQ-423, REQ-424, design Decision 6).
  - `containers.py`:
    - `lease(repo, compose_path, base_rev, name, keep_volumes=False)` as a context manager yielding a `Lease` with `project` and `containers`.
    - Steps: project name, base-branch check with `git merge-base --is-ancestor`, `git show` into a fresh `0700` directory under orch's temporary directory, compose `up --no-start`, `inspect` check with the rules of Decision 6, `start`, and teardown in `finally` (including `KeyboardInterrupt`).
    - Refusal messages name the container (cut) and the rule. Teardown failures are logged, never raised over the caller's own exception.
    - The set of open project names is kept per process, guarded by a lock for the worker pool.
  - Files: `src/beads_orch/containers.py`, `tests/unit/test_containers.py`, `tests/integration/test_containers_lease.py`.
  - Verify (unit): the inspect check, with one case per rule, and the project name as `test_req424_…`. (integration): every scenario of REQ-423 and REQ-424 as `test_req423_…`/`test_req424_…`, with a temporary git repo whose agent branch changes the compose file.
  - Gate: `python -m pytest -q tests/unit/test_containers.py tests/integration/test_containers_lease.py`

## 5. Start clean-up

- [ ] 5.1 Remove leftover engine objects at start (REQ-425, design Decision 7).
  - `containers.cleanup(cfg)` lists containers, pods, volumes and networks by the label key `com.docker.compose.project`, keeps those whose value starts with `orch-<workspace id>-`, and removes them in the order containers, pods, volumes, networks. It logs the count and logs failures.
  - `loop.py` calls it after the instance lock and before the first pass, for both `orch run` and `orch run --once`, only with `[containers]` set.
  - Files: `src/beads_orch/containers.py`, `src/beads_orch/loop.py`, `tests/integration/test_containers_cleanup.py`.
  - Verify (integration): the scenarios of REQ-425 as `test_req425_…`, with the fake engine and a temporary workspace.
  - Gate: `python -m pytest -q tests/integration/test_containers_cleanup.py`

## 6. Agents

- [ ] 6.1 Scrub the engine variables from the agent environment (modified "Agents run without the dispatcher's Python environment", design Decision 5.1).
  - `util.py`: `SCRUBBED_VARS` gains `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `CONTAINER_SSHKEY`. The `scrub_env` docstring names ADR-0083 next to ADR-0007.
  - Files: `src/beads_orch/util.py`, `tests/unit/test_req_agent_env.py`, `tests/integration/test_req_agent_env.py`.
  - Verify (unit): `scrub_env` drops each of the seven variables and keeps `HOME`. (integration): the new scenario "Engine endpoint in orch's environment" with the fake agent's `env`; the existing scenarios still pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_req_agent_env.py tests/integration/test_req_agent_env.py`

- [ ] 6.2 Sweep engine objects after each agent run (REQ-426, design Decision 5.2).
  - `containers.py`:
    - `snapshot(cfg)` returns the id sets per kind, or `None` on failure (logged once per run).
    - `sweep(cfg, before, ticket)` finds new objects outside open leases, removes them or only reports them per `agent_objects`, logs one line per object (kind, 12-character id, name cut to 80), and returns the history line.
  - `agents.run_agent` takes the snapshot before starting the agent and sweeps right after the leftover-process step of REQ-21, on normal exit, timeout and interrupt. It adds the history line to the ticket the way `_leftover_text` does. With no `[containers]`, neither call runs any program.
  - Files: `src/beads_orch/containers.py`, `src/beads_orch/agents.py`, `tests/fakes/agent` (a branch that runs `podman run -d` from its `PATH` when its ticket asks for it), `tests/integration/test_req_agent_engine_objects.py`.
  - Verify (integration): every scenario of REQ-426 as `test_req426_…` with the fake agent and the fake engine. The fake agent's role recognition by first prompt line is unchanged.
  - Gate: `python -m pytest -q tests/integration/test_req_agent_engine_objects.py tests/integration/test_fake_agent.py`

## 7. Doctor

- [ ] 7.1 Add the doctor check `containers` (REQ-427 and modified "The built-in opt-in features are registered").
  - `doctor.py`: register a host check `containers`. It reports `skip` without `[containers]`. Otherwise it checks that the engine program resolves on `PATH`, that `containers.variant(cfg)` succeeds (a `fail` names the reason, a rootful engine with the opt-in gives `warn` and the R-181 sentence), and that the compose command answers `version`. An `ok` line names the variant. Every engine call has the 120 s timeout of Decision 3. No engine program runs when the table is missing.
  - Files: `src/beads_orch/doctor.py`, `tests/integration/test_doctor_checks.py`, `tests/unit/test_doctor_config_coverage.py`.
  - Verify (integration): the scenarios of REQ-427 as `test_req427_…` with the fake engine. (unit): the new scenario "Engine not configured" of the modified feature requirement; the existing scenarios still pass.
  - Gate: `python -m pytest -q tests/integration/test_doctor_checks.py tests/unit/test_doctor_config_coverage.py tests/unit/test_doctor_registry.py`

## 8. Docs and changelog

- [ ] 8.1 Update the docs.
  - `docs/architecture.md`:
    - the module map lists `containers.py`;
    - the security model names the engine endpoint as a trust boundary that only `containers.py` crosses;
    - the agent environment paragraph lists the seven engine variables.
  - `docs/extending.md`: a section "Container engine" covering:
    - the variants and their trade-offs (Decision 1), and `[containers]`;
    - the `lease` API with its rules (base revision only, no bind mounts, named volumes, test data through init containers or `<engine> cp`, no builds);
    - the start clean-up, the sweep, and when to use `agent_objects = "report"`.
  - `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: a commented `[containers]` example. The generated configuration reference picks it up.
  - Fragments:
    - `changelog.d/+container-engine.added.md`: "orch can reach a container engine configured in the new `[containers]` table (rootless Podman, remote engines, rootful only with `allow_rootful`), checks it in `orch doctor`, removes its own leftover containers at start, and removes engine objects an agent run leaves behind."
    - `changelog.d/+container-engine.changed.md`: "Agents no longer receive `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` or `CONTAINER_SSHKEY` from orch's environment."
  - Files: the docs, the templates and the two fragments above.
  - Verify (unit): the docs-site, docs-gates, docs-reference and workspace-template checks pass; `towncrier build --draft --version 0.0.0` after the repo's gate setup shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_gates.py tests/unit/test_docs_reference.py tests/integration/test_workspace_template.py`

## 9. Integration

- [ ] 9.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate container-engine --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–7, and that no test starts a real `podman` or `docker` (the fake engine's wrappers come first on `PATH` in every engine test).
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate container-engine --strict`

## Workflow follow-up

- After the release that ships this change and a restart of `orch run` on it, add to this workspace's `orch.toml`:

  ```toml
  [containers]
  engine = "podman"
  compose = ["podman-compose"]
  ```

  Then check that `orch doctor` reports the `containers` line `ok` with `rootless-local`, and that `config-coverage` reports no `container-engine` warning.
- With a scratch compose file committed on a throwaway base branch of a temporary repo (not this repo), open a lease once by hand with `python -c` against the real Podman. Check that:
  - podman-compose 1.3 sets `com.docker.compose.project` on the containers, the volume, the network and the pod;
  - `podman inspect` reports a bind mount, `privileged`, `cap_add` and `network_mode: host` in the fields the check reads;
  - `down -v` leaves nothing with the project label.

  Record each mismatch with the fake engine in the follow-up ticket and file a fix.
- At the first agent run after the restart, check that the agent's `env` (from a run log or a probe ticket) has no `CONTAINER_HOST` or `DOCKER_HOST`, and that the log has no `engine object` line when the agent started nothing.
- Count, over 14 days from the log, the engine objects swept after agent runs, split by kind, and record the numbers in the follow-up ticket. If agents start containers in normal work, file a candidate for the `agent-profiles` change to give them a sanctioned engine.
- If `orch candidates` still shows a pin that was set to hold this change back (supervisor note 2026-10-30), clear it with `orch candidates pin --clear`, so that `gate-services` and `agent-profiles` can be ranked.
