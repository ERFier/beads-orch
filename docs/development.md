# Development setup

One way to work on beads-orch: the dev container the maintainer uses. Nothing in the project depends on it, and you are free to work differently. The only requirements are those in [CONTRIBUTING.md](../CONTRIBUTING.md): Python 3.11 with the `dev` extra, and Go only to rebuild the fake `bd`.

## Dev container

`.devcontainer/` sets up everything for working on this repo: Python 3.11 with the dev tools in the gate venv `orch.toml` expects, `orch` installed with pipx from the newest release tag (or `ORCH_VERSION`), Go pinned to `tests/fakes/bd-go/go.mod`, the real `bd` CLI, `openspec`, Claude Code, Codex and opencode. Open a checkout in VS Code and choose **Reopen in Container**, or, without VS Code:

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
tmux new -s orch 'orch run'   # detach with Ctrl-b d
tmux attach -t orch           # later, from VS Code or devcontainer exec
```

A container restart (rebuild, `podman machine stop`, a host reboot) stops `orch`; start it again and it recovers interrupted tickets.

Logins and sessions of Claude Code, Codex and opencode live in the volumes `beads-orch-claude`, `beads-orch-codex`, `beads-orch-opencode-config` and `beads-orch-opencode-data`, so they survive a rebuild. Removing the volumes (`docker volume rm …`) resets the container completely; uncommitted or unpushed work in `beads-orch-workspace` is lost with it.

`scripts/orch_stats.py` reads orch's run logs, the agents' transcripts and the Beads database and prints statistics per epic, day, model and run kind (duration, retries, tokens, cost, test time). Snapshots and what changed between them are kept in [run-statistics.md](run-statistics.md).

## Running tests

`pytest` runs everything, including the end-to-end flow. `pytest -m "not e2e"` leaves out the tests that start orch against a temp workspace and run loop passes, which is the fast selection while you iterate. A module whose tests drive `Workspace.cycle`, call `orch run` or start concurrent orch processes sets `pytestmark = pytest.mark.e2e` at module level, so every test in it is covered; new modules of that kind do the same. `--strict-markers` is on, so a misspelt marker fails collection.
