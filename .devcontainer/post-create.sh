#!/usr/bin/env bash
# Runs after the dev container is created, in the workspace folder (a named
# volume). Safe to rerun, e.g. after setting up GitHub credentials or to move
# orch to a newer tag: it only clones and bootstraps when nothing is there yet.
set -euo pipefail

ws="$PWD"
git config --global --add safe.directory "$ws"
# git asks gh for github.com credentials. gh refuses until someone has run
# `gh auth login` in the container; the clone below then says what to do.
gh auth setup-git --hostname github.com || true

# openspec is pinned to the version this repo's openspec/ directory was written
# with. The agent CLIs are not pinned: they update themselves.
npm install -g @fission-ai/openspec@1.14.1 @openai/codex opencode-ai

if [ ! -e "$ws/.git" ]; then
  echo "Cloning $BEADS_ORCH_REPO"
  if ! GIT_TERMINAL_PROMPT=0 git clone "$BEADS_ORCH_REPO" "$ws"; then
    cat >&2 <<EOF

Cloning failed: gh is not logged in. Create a token (see CONTRIBUTING.md), then:
  gh auth login --with-token    # paste the token, then Ctrl-D
  beads-orch-post-create
EOF
    exit 0
  fi
  git -C "$ws" switch develop
fi

# The Beads database is not in git but in refs/dolt/data on the remote.
# Without that ref, bootstrap would silently create an empty database.
if [ ! -e "$ws/.beads/metadata.json" ]; then
  if git -C "$ws" ls-remote --exit-code origin refs/dolt/data >/dev/null; then
    (cd "$ws" && bd bootstrap --yes)
  else
    echo "origin has no refs/dolt/data: run 'bd dolt push' on the host, then rerun beads-orch-post-create" >&2
  fi
fi

# One venv with the dev tools only, as test_command in orch.toml expects. The
# code under test comes from the checkout via PYTHONPATH, never from the venv.
[ -x "$VIRTUAL_ENV/bin/python" ] || python -m venv "$VIRTUAL_ENV"
"$VIRTUAL_ENV/bin/pip" install --upgrade pip
python - <<'PY' | xargs "$VIRTUAL_ENV/bin/pip" install
import tomllib
print("\n".join(tomllib.load(open("pyproject.toml", "rb"))["project"]["optional-dependencies"]["dev"]))
PY

# The dispatcher itself comes from a release tag, as on the host, so work in
# progress never changes the orch that runs it. ORCH_VERSION picks a tag.
tag="${ORCH_VERSION:-$(git -C "$ws" tag --list 'v*' --sort=-v:refname | head -n 1)}"
if [ -n "$tag" ]; then
  pipx install --force "beads-orch @ git+file://$ws@$tag"
else
  echo "No release tag found; orch is not installed" >&2
fi

ruff --version
go version
bd version
openspec --version
claude --version
codex --version
opencode --version
orch --version || true
