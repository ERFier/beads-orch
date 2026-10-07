# Tasks

## 1. Decision: scope of "standard library only"

- [ ] 1.1 Write `docs/adr/0004-stdlib-only-applies-to-the-runtime-package.md` (design Decision 2). It should:
  - state that "no runtime dependencies" means the installed `beads_orch` package
  - allow non-Python development tools pinned in their own manifest (Go for test fakes)
  - list the rejected alternatives from design Decision 1
  - reference ADR-0001 as clarified, not superseded

  Verify: the ADR follows the format of `docs/adr/0001-*.md` (Status, Context, Decision, Rejected alternatives, Consequences), and ADR-0001 gets a one-line "Clarified by ADR-0004" note under its status.
- [ ] 1.2 Align the policy wording with ADR-0004:
  - `AGENTS.md` ("stdlib-only" in the summary, and the "No runtime dependencies" non-negotiable)
  - `README.md`
  - `CONTRIBUTING.md` (add: Go is needed only to change `tests/fakes/bd-go`, plus the build command)
  - `docs/agents/architect.md` and `docs/agents/implementer.md`

  Verify: `grep -rn -i "standard library only\|stdlib" AGENTS.md README.md CONTRIBUTING.md docs/agents` shows only wording that limits the rule to the runtime package. `pyproject.toml` still has `dependencies = []`.

## 2. Native fake bd and its build

- [ ] 2.1 Create the Go module `tests/fakes/bd-go/` (`go.mod` with `go` and `toolchain` lines, no requirements) and `main.go`, implementing the behaviour in design Decision 5: ordered issue map, field order, `ensure_ascii`-style escaping, exit codes. Verify with `go vet ./...` and `go build ./...` in `tests/fakes/bd-go`. Then, in a temp dir with `BEADS_DIR` set, check `bd create "A" -p 1 --json` → id `<prefix>-001`, and `bd show nope` → exit 1.
- [ ] 2.2 Add `tests/fakes/bd-go/build.py` (stdlib only, passes ruff). It should:
  - build the four targets from design Decision 6 into `tests/fakes/bin/<goos>-<goarch>/`
  - write `tests/fakes/bin/SOURCE.sha256` with the source hash, the Go version and the per-binary hashes
  - exit non-zero with a clear message when `go` is missing

  Verify: running it twice in a row produces byte-identical binaries and manifest.
- [ ] 2.3 Add `tests/fakes/bin/** binary` to `.gitattributes`. Commit the built binaries, with mode `100755` for the linux and darwin ones. Verify: `git ls-files -s tests/fakes/bin` shows `100755` for the three non-Windows binaries, and `git check-attr -a tests/fakes/bin/linux-amd64/bd` shows `binary`.
- [ ] 2.4 Add a freshness test in `tests/test_fake_bd.py`. It computes the source hash as in design Decision 6 and compares it with `SOURCE.sha256`. On a mismatch it fails and names `python tests/fakes/bd-go/build.py`. Verify: it passes after 2.2, and fails after a whitespace-only edit to `main.go` until `build.py` is rerun.

## 3. Behaviour parity

- [ ] 3.1 Add the parity test to `tests/test_fake_bd.py` (design Decision 7). It runs one command sequence against the Python fake (`sys.executable tests/fakes/bd`) and the native binary in separate `BEADS_DIR`s, covering every scenario in the `test-harness` spec requirement "Both fakes behave identically". It compares exit codes, parsed outputs, the parsed `db.json` and the issue key order. It is skipped only when no binary exists for the platform. Verify: it passes, and it fails when `main.go` is temporarily changed to sort `list` output by id.
- [ ] 3.2 Update `docs/agents/tester.md`: the fake `bd` exists twice (`tests/fakes/bd` is the reference, `tests/fakes/bd-go` is native); extend both together, rebuild with `build.py`, and the parity test enforces it. Verify: the note names both paths and the build command.

## 4. Fixture uses the native fake

- [ ] 4.1 Change `tests/conftest.py`:
  - `install_fakes` wraps only the regular files `agent` and `openspec`, plus `bd` when the fallback is active
  - add the platform mapping and `ORCH_TEST_FAKE_BD=python` handling from design Decision 4
  - the `workspace` fixture puts the per-test launcher directory first and the native `bin` directory second on PATH

  Verify: `pytest` passes, and `shutil.which("bd")` inside a `workspace` test resolves into `tests/fakes/bin/`.
- [ ] 4.2 Verify the fallback: `ORCH_TEST_FAKE_BD=python pytest` passes, and in that run `shutil.which("bd")` resolves to the per-test launcher directory. Mention `ORCH_TEST_FAKE_BD` in `CONTRIBUTING.md` next to the build command from 1.2. Verify: the documented command runs as written.

## 5. Integration check

- [ ] 5.1 On the Windows development machine, time `pytest tests/test_flow.py --durations=5` and the full suite with the native fake, and with `ORCH_TEST_FAKE_BD=python` for comparison. The baseline before this change was 176–214 s for `test_flow.py` and 10m41s for the suite. Verify: `test_flow.py` takes under 50 s with the native fake. Record both timings in the ticket's close reason.
- [ ] 5.2 Run the gate `ruff check . && ruff format --check . && pytest` on Linux, or in WSL2 if no Linux machine is at hand, from a fresh clone without Go installed. Verify: it passes, and `bd` resolves to `tests/fakes/bin/linux-amd64/bd`.

## Workflow follow-up

- Plan with `orch plan --change native-fake-bd`. Design Decision 2 leads the planner to create an `arch` ticket for ADR-0004 first.
- Archive the change after the review and merge, creating the main spec `openspec/specs/test-harness/spec.md`.
