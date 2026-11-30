# Development setup

One way to work on beads-orch: the dev container the maintainer uses. Nothing in the project depends on it, and you are free to work differently. The only requirements are those in [CONTRIBUTING.md](../CONTRIBUTING.md): Python 3.11 with the `dev` extra, and Go only to rebuild the fake `bd`.

## Dev container

`.devcontainer/` sets up everything for working on this repo: Python 3.11 with the `dev` and `docs` extras installed in the gate venv `orch.toml` expects, `orch` installed with pipx from the newest release tag (or `ORCH_VERSION`), Go pinned to `tests/fakes/bd-go/go.mod`, the real `bd` CLI, `openspec`, Claude Code, Codex and opencode. It also has its own container engines, so orch's container support can be tested against real ones:

- rootless Podman (with `podman-compose`) as `vscode`. Images and containers live in the volume `beads-orch-containers` at `~/.local/share/containers`, where Podman can use the kernel's overlay instead of fuse-overlayfs. `beads-orch-post-create` gives `vscode` its subordinate ids: on a rootless host engine every id the container's user namespace maps except 0 and `vscode`'s own (65535 with the default 65536-id host range), otherwise `100000:65536`. Pasta's network needs the device `/dev/net/tun`. Check it with `podman run --rm docker.io/library/alpine true`.
- rootful Docker (Debian's `docker.io`, with `docker compose` and `docker buildx`); `vscode` is in the group `docker`. Check it with `docker run --rm alpine true`.
- rootful nerdctl (with `nerdctl compose`, and BuildKit for `nerdctl build`) on the containerd that Docker uses too. nerdctl refuses rootful mode as non-root, so run it with `sudo nerdctl`.
- rootful Podman with `sudo podman`.

The rootful daemons (containerd, dockerd, buildkitd) need the container to run `--privileged`; on a rootless host engine that is the host user's rights, not host root. There is no systemd: `postStartCommand` runs `sudo beads-orch-engines-start` at every container start, which enables cgroup v2 nesting and starts the daemons (logs in `/var/log/beads-orch-engines/`); run it again if a daemon stopped. Their storage lives in the volumes `beads-orch-docker`, `beads-orch-containerd`, `beads-orch-buildkit` and `beads-orch-containers-root`. Every process as `vscode`, agents included, can run `podman` and `docker` and use `sudo`; keeping agents away from an engine is orch's job, not the container's. Open a checkout in VS Code and choose **Reopen in Container**, or, without VS Code:

For interactive Claude Code sessions, `beads-orch-post-create` also runs `.devcontainer/serena-setup.sh`. It installs `uv` (pipx) and the [Serena](https://github.com/oraios/serena) MCP server (`uv tool install`, pinned), configures it in `~/.serena/serena_config.yml` (tool interface, no web dashboard, no memories or onboarding, no shell tool), excludes `.serena/` from git, and registers it for `/workspaces/beads-orch` only (local scope), so orch's headless agent runs in worktrees do not start it. Rerun the script by hand after a failure.

```bash
npm install -g @devcontainers/cli
devcontainer up --workspace-folder .
devcontainer exec --workspace-folder . bash
```

With Podman instead of Docker, add `--docker-path podman` to both commands.

The source does not stay on the host drive. On first start the container clones `BEADS_ORCH_REPO` (default: the GitHub repo over HTTPS) into the named volume `beads-orch-workspace`, mounted at `/workspaces`, and runs `bd bootstrap` if the remote has `refs/dolt/data`. So push code and `bd dolt push` the tickets before you create the container. Worktrees (`/workspaces/.orch-worktrees`), git objects, the Beads database and test temp repos stay inside the container's file system, out of reach of host file scanners.

Cloning and pushing use a fine-grained GitHub token scoped to this repository. You log `gh` in once inside the container; the login lives in the volume `beads-orch-gh` and `gh` serves it to git as the credential helper. The container has no SSH key, so git there rewrites GitHub SSH URLs to HTTPS; that also covers the SSH `sync.remote` in `.beads/config.yaml`. Nothing is set on the host. Every agent in the container can read the token, so keep it narrow: open the prefilled form below, set **Repository access** to *Only select repositories* and pick this repo (the one field GitHub cannot prefill), then generate. `contents=write` covers clone, push and `bd dolt push`; `workflows=write` is needed only to push changes under `.github/workflows/`. GitHub has no API for creating fine-grained tokens, so the form is as close to the command line as it gets.

```text
https://github.com/settings/personal-access-tokens/new?name=beads-orch+devcontainer&description=Clone+and+push+beads-orch+from+the+devcontainer&target_name=tommylehmann&expires_in=90&contents=write&workflows=write
```

The first start cannot clone yet and says so. In a container terminal:

```bash
gh auth login --with-token   # paste the token, then Ctrl-D
beads-orch-post-create       # clones, bootstraps Beads, installs orch
```

When the token expires, run `gh auth login --with-token` again. Log in before you push: while `gh` is logged out, VS Code forwards your host's git credentials into the container, and those reach every repository of your account.

The installed `orch` never runs the code in progress; it is reinstalled from a tag by rerunning `beads-orch-post-create` after a release. The suite puts this checkout's `src` first on `PYTHONPATH` for every subprocess it starts (`tests/conftest.py`), so plain `pytest` tests the checkout it runs from; the in-process imports still need `PYTHONPATH="$PWD/src"` or an editable install of this checkout. VS Code's test explorer gets the same path from `.devcontainer/python.env`.

VS Code and the devcontainer CLI share the container when they open the same host folder: both find it by that folder's path. Always open the same folder; a second folder (another worktree, say) gets a second container on the same workspace volume. Closing VS Code leaves the container running (`shutdownAction` is `none`), but not the processes in its terminals, so run the dispatcher in tmux:

```bash
tmux new -s orch '. ~/.config/orch/secrets.env; orch run'   # detach with Ctrl-b d
tmux attach -t orch                                       # later, from VS Code or devcontainer exec
```

A container restart (rebuild, `podman machine stop`, a host reboot) stops `orch`; start it again and it recovers interrupted tickets.

Logins and sessions of Claude Code, Codex and opencode live in the volumes `beads-orch-claude`, `beads-orch-codex`, `beads-orch-opencode-config` and `beads-orch-opencode-data`, so they survive a rebuild. git's user settings (`user.name`, `user.email`) belong in `~/.config/git/config`, in the volume `beads-orch-git`; `~/.gitconfig` is part of the container and `beads-orch-post-create` rewrites its credential and URL settings. orch's files outside the repo live in the volume `beads-orch-config` at `~/.config/orch` (mode 700): the machine settings `machine.toml` (schedule and profiles, ADR-0045, plus the keys the catalog allows at machine scope, such as tool commands and `gate_shell`), the optional user settings `user.toml` (`ORCH_USER_CONFIG`; personal keys such as `notify.channels` and `notify.events`, and secret references, for every workspace you run, ADR-0086) and, by convention, `secrets.env`, a file of `export ORCH_SECRET_…=…` lines (mode 600) that the tmux command above sources before `orch run`, since orch reads secrets from environment variables or a keyring (ADR-0035), not from files. `machine.toml` describes this host and `user.toml` the person; both belong to the machine, not the repo, as does `secrets.env`: on a new machine the volume starts empty, so write `machine.toml` for its memory and cores, set `[host] name` to a stable name for that machine, and create `secrets.env` again. The container hostname changes on rebuild and this dev container has no machine id, so without a configured name its hashed host id changes on rebuild. The user `vscode` keeps uid 1000 on every host (`updateRemoteUserUID` is off), the owner the image gives the mount points; `beads-orch-post-create` gives any volume that belongs to another uid back to `vscode`. Removing the volumes (`docker volume rm …`) resets the container completely; uncommitted or unpushed work in `beads-orch-workspace` is lost with it.

`scripts/orch_stats.py` reads orch's run logs, the agents' transcripts and the Beads database and prints statistics per epic, day, model and run kind (duration, retries, tokens, cost, test time). Snapshots and what changed between them are kept in [run-statistics.md](run-statistics.md).

## Check the setup

After you set up the devcontainer or a host, run `orch doctor` in the checkout. It checks the programs, the gate shell, `orch.toml`, the base branch and the tool logins. `orch doctor --gate` also runs this repo's `gate_setup`, so it tells you whether the gate venv has `pytest` and `ruff`. `--live` sends one prompt per agent tool and costs tokens, so leave it for when a login is in doubt. Both flags are refused inside an agent run. `orch doctor --list` lists the checks. Shell completion requires installing the optional `beads-orch[completion]` extra. Bash, zsh and fish load it automatically where their completion directories are searched; see [Shell completion](../README.md#shell-completion) for manual setup.

### Windows

The supported way to develop on Windows is WSL2 with the checkout on the Linux file system; the devcontainer works the same way there. Native Git Bash or MSYS2 hits known pitfalls: MSYS2 `bash` before Git Bash, `~` and the working directory in MSYS2 login shells, Git Bash without `/usr/bin`, `bin/` vs `Scripts/` in venvs, a relative `PYTHONPATH` (use `$PWD/src`), a removed `codex --full-auto` flag, and a codex sandbox user without access to `bd.exe`. `orch doctor` reports them; see the Windows section of the [README](../README.md#windows).

## Running tests

The dev tools, including pytest-xdist for the parallel run, come with the `dev` extra: `pip install -e ".[dev]"`. The layout and its rules are in [ADR-0020](adr/0020-test-tiers-and-a-parallel-suite.md).

The tests sit in three tiers, one directory each. The tier marker (`unit`, `integration`, `e2e`) comes from the directory, so a test file never sets `pytestmark` for its tier.

- `tests/unit`: in-process tests that start no process. A guard fails any test that does, with the message `unit tests may not start processes; move this test to tests/integration`.
- `tests/integration`: tests that use processes, git, the fakes or locks; they may run single `orch run` passes that show one loop rule.
- `tests/e2e`: lifecycle flows over several passes, or concurrent orch processes.

`pytest` runs everything serially, including the end-to-end flow. `pytest -m "not e2e"` leaves out the e2e tier, which is the fast selection while you iterate. `--strict-markers` is on, so a misspelt marker fails collection.

To write a Cobertura coverage report for SonarQube (see `sonar-project.properties`), run `pytest --cov=beads_orch --cov-report=xml:coverage.xml`. `pytest-cov` comes with the `dev` extra.

`tests` is a package, so helpers are imported by their full path, for example `from tests.conftest import ...` or `from tests.e2e.test_flow import ...`.

A test named `test_req<n>_...` gets the marker `req("REQ-<n>")` automatically. `pytest --collect-only -q -m req --req-report` prints one line per REQ id with its test count. It is a report, not a gate.

A test that cannot share the machine with others (it holds a global lock or a fixed port, or it is sensitive to load) carries `serial`. The parallel run has two passes: `pytest -n auto -m "not serial"`, then `pytest -m serial`. Do not assert on wall-clock time below 5 seconds; parallel runs make such tests flaky. A helper process a test races against holds its state until the test releases it (for example by closing its stdin), never for a fixed time.

`Workspace.orch` in an e2e or integration test has a deadline, so a hung orch pass fails that test with a clear message instead of hanging the session and the merge gate: `ORCH_DEADLINE` (120 s) for a single command, `ORCH_RUN_DEADLINE` (900 s) for `orch run`, both in `tests/conftest.py`. Pass `timeout=` to override it for one call. On a hang the test kills orch's process group and every process that inherited the call's `BEADS_ORCH_TEST_TREE` marker, which also catches the agents, gate and `bd` calls that orch starts in sessions of their own. A test that starts `orch` on its own should use `run_with_deadline` from the same file.

The contributor gate checks formatting and types with `ruff check . && ruff format --check . && mypy`, followed by the test suite. The two mypy baseline lists are the untyped and error module lists in `pyproject.toml`'s `[[tool.mypy.overrides]]` tables. `tests/unit/test_type_check_config.py` freezes them as `UNTYPED_BASELINE` and `ERROR_BASELINE`; the lists and frozen sets may only shrink. Reviewers reject baseline growth. This repo's `orch.toml` does not run mypy yet: it is added to the gate commands after the release, once the gate environment has mypy installed.

This repo's gate commands in `orch.toml` use the same split:

- `test_command` runs ruff, then the whole suite as the two passes above; it will also run mypy after the release.
- `attempt_test_command` does the same for `(unit or integration)` only, so the e2e tier waits for the merge gate; mypy is added after the release.
- `gate_rerun` re-runs ruff and only the tests that failed last time (`pytest --lf --lfnf=none`); mypy is added after the release.

## Documentation site

The site is built with Sphinx from the Markdown in `docs/`, `README.md` and the other existing pages. Install the tools with the `docs` extra:

```bash
pip install -e ".[docs]"
```

Build it with the same command that GitHub Actions and ReadTheDocs run (the output goes to `docs/_build/html` locally):

```bash
python -m sphinx -W --keep-going -b html -c docs . docs/_build/html
```

Strict means `-W`: every warning is an error, so a broken link, a missing page or a failed check fails the build. `--keep-going` collects all warnings instead of stopping at the first one.

The Mermaid diagrams are drawn in the browser by mermaid.js, so the build itself stays offline. Viewing the diagrams loads mermaid.js from a CDN unless `docs/conf.py` sets `mermaid_version` or `mermaid_js_url` otherwise.

The CLI, configuration and prompt references are generated at build time from the code (the argument parser, the `orch.toml` keys and the bundled prompts), so they cannot drift from it. The label check compares the label reference with the labels the code uses and warns when they differ.

Until GitHub Pages is enabled, read the site locally with the build command above. `.github/workflows/docs.yml` builds the site for every pull request and for pushes to `develop` and `main`; it deploys to GitHub Pages only when the repository variable `DOCS_PAGES` is `true` and the event is a push to `main` or a manual run. `.readthedocs.yaml` builds the same site on ReadTheDocs without a `sphinx:` key.

To publish, enable Pages with **GitHub Actions** as the source, limit the `github-pages` environment to `main`, and set the repository variable `DOCS_PAGES` to `true`. The ReadTheDocs project gets no secret environment variable.
