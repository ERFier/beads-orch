#!/usr/bin/env bash
# Runs after the dev container is created, in the workspace folder (a named
# volume). Safe to rerun, e.g. after setting up GitHub credentials or to move
# orch to a newer tag: it only clones and bootstraps when nothing is there yet.
set -euo pipefail

ws="$PWD"
repo="${BEADS_ORCH_REPO:-https://github.com/tommylehmann/beads-orch.git}"
git config --global --add safe.directory "$ws"
# The named volumes keep the owner they got when they were created. When that is
# not vscode's uid (a volume created by a container whose vscode had another uid,
# e.g. before updateRemoteUserUID was turned off), vscode cannot write them and the
# clone or the gh login fails with Permission denied: give them back to vscode.
for d in /workspaces /workspaces/beads-orch "$HOME/.config/gh" "$HOME/.config/orch" "$HOME/.config/git" \
         "$HOME/.claude" "$HOME/.codex" "$HOME/.config/opencode" "$HOME/.local/share/opencode" \
         "$HOME/.local/share/containers"; do
  if [ -d "$d" ] && [ "$(stat -c %u "$d")" != "$(id -u)" ]; then
    echo "post-create: $d belongs to uid $(stat -c %u "$d"), giving it to $(id -un)" >&2
    sudo chown -R "$(id -u):$(id -g)" "$d"
  fi
done
# Rootless Podman needs subordinate ids for vscode. On a rootless host engine this
# container has its own user namespace with only the ids the host maps (often
# 65536), so give vscode every mapped id except 0 and its own; with a full map
# (rootful host engine) the usual 100000:65536. Rerun after a uid change.
subids() { # <id> <map file>
  awk -v me="$1" -v name="$(id -un)" '
    $3 > 1000000 { print name ":100000:65536"; exit }
    { s = $1; e = $1 + $3 - 1; if (s == 0) s = 1
      if (me >= s && me <= e) {
        if (me > s) print name ":" s ":" me - s
        if (me < e) print name ":" me + 1 ":" e - me
      } else if (e >= s) print name ":" s ":" e - s + 1 }' "$2"
}
subids "$(id -u)" /proc/self/uid_map | sudo tee /etc/subuid >/dev/null
subids "$(id -g)" /proc/self/gid_map | sudo tee /etc/subgid >/dev/null
podman system migrate || echo "post-create: podman system migrate failed; see docs/development.md" >&2
# Without a gh login there is nothing to clone with: stop right away with
# instructions instead of installing for minutes first. The container is still
# usable; rerunning this script after the login does the rest.
if ! gh auth status --hostname github.com >/dev/null 2>&1; then
  cat >&2 <<EOF

gh is not logged in, so the repository cannot be cloned yet. Create a
fine-grained token (see docs/development.md), then in this container:
  gh auth login --with-token    # paste the token, then Ctrl-D
  beads-orch-post-create

EOF
  exit 0
fi
# The git identity lives in the volume at ~/.config/git; say how to set it when it is missing.
if [ -z "$(git config --global --get user.email || true)" ]; then
  echo "post-create: git has no user.email; set it once with: git config --file ~/.config/git/config user.email <address> (same for user.name)" >&2
fi
# git asks gh for github.com credentials; the login lives in a volume.
gh auth setup-git --hostname github.com
# The container has no SSH key, but SSH URLs to GitHub are committed (the Beads
# sync.remote in .beads/config.yaml): send them over HTTPS, where gh answers.
git config --global --unset-all url."https://github.com/".insteadOf || true
git config --global --add url."https://github.com/".insteadOf "ssh://git@github.com/"
git config --global --add url."https://github.com/".insteadOf "git@github.com:"

# openspec is pinned to the version this repo's openspec/ directory was written
# with. The agent CLIs are not pinned: they update themselves.
npm install -g @fission-ai/openspec@1.14.1 @openai/codex opencode-ai

if [ ! -e "$ws/.git" ]; then
  echo "Cloning $repo"
  GIT_TERMINAL_PROMPT=0 git clone "$repo" "$ws"
  git -C "$ws" switch develop
fi
# Repo-local config is not cloned. bd warns without a role; this container is
# the maintainer's setup (docs/development.md), so default to that.
git -C "$ws" config beads.role >/dev/null || git -C "$ws" config beads.role maintainer

# The Beads database is not in git (only its config, metadata.json included)
# but in refs/dolt/data on the remote. Bootstrap never deletes data, so run it
# whenever there is something to clone or validate; without the ref and a local
# database it would silently create an empty one.
if [ -d "$ws/.beads/embeddeddolt" ] \
    || git -C "$ws" ls-remote --exit-code origin refs/dolt/data >/dev/null; then
  (cd "$ws" && bd bootstrap --yes)
  chmod 700 "$ws/.beads"
else
  echo "origin has no refs/dolt/data: run 'bd dolt push' on the host, then rerun beads-orch-post-create" >&2
fi

# One venv with the dev and docs tools, as test_command and the strict docs
# build expect. The code under test comes from the checkout via PYTHONPATH.
[ -x "$VIRTUAL_ENV/bin/python" ] || python -m venv "$VIRTUAL_ENV"
"$VIRTUAL_ENV/bin/pip" install --upgrade pip
python - <<'PY' | xargs "$VIRTUAL_ENV/bin/pip" install
import tomllib
extras = tomllib.load(open("pyproject.toml", "rb"))["project"]["optional-dependencies"]
print("\n".join([*extras["dev"], *extras.get("docs", [])]))
PY

# The dispatcher itself comes from a release tag, as on the host, so work in
# progress never changes the orch that runs it. ORCH_VERSION picks a tag.
tag="${ORCH_VERSION:-$(git -C "$ws" tag --list 'v*' --sort=-v:refname | head -n 1)}"
if [ -n "$tag" ]; then
  pipx install --force "beads-orch[completion] @ git+file://$ws@$tag"
else
  echo "No release tag found; orch is not installed" >&2
fi

# Serena MCP tools for interactive Claude Code sessions (not for orch's agents; see the
# script). Not fatal: the container is usable without it.
"$ws/.devcontainer/serena-setup.sh" "$ws" || echo "Serena setup failed; rerun .devcontainer/serena-setup.sh" >&2

ruff --version
go version
bd version
openspec --version
claude --version
codex --version
opencode --version
orch --version || true
