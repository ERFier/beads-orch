#!/usr/bin/env bash
# Serena (an MCP server with language-server tools: find_symbol, find_referencing_symbols,
# replace_symbol_body, ...) for interactive Claude Code sessions in this container.
# Run by post-create.sh; safe to rerun. Not for orch's agents: they get it only through
# their own tool entry in orch.toml (trial ticket beads-orch-29pz).
#
# - uv comes from pipx, Serena from `uv tool install`, both outside the gate venv.
# - The global config ~/.serena/serena_config.yml is not on a volume: created here and
#   set to the classic tool interface (the default REPL interface runs arbitrary Python
#   and ignores tool exclusions), no web dashboard, no memories or onboarding (memory
#   lives in Beads), no shell tool.
# - The MCP registration is local to this project folder (it lives in ~/.claude, a volume).
#   A user-scope registration would also start Serena in every headless agent run.
set -euo pipefail

SERENA_VERSION="${SERENA_VERSION:-2.1.0}"
ws="${1:-/workspaces/beads-orch}"

command -v uv >/dev/null || pipx install uv
uv tool install --force -p 3.13 "serena-agent==$SERENA_VERSION"
export PATH="$HOME/.local/bin:$PATH"

cfg="$HOME/.serena/serena_config.yml"
[ -f "$cfg" ] || serena init
python3 - "$cfg" <<'PY'
import sys

path = sys.argv[1]
want = {
    "agent_interface": ["agent_interface: tools"],
    "web_dashboard": ["web_dashboard: false"],
    "web_dashboard_open_on_launch": ["web_dashboard_open_on_launch: false"],
    "excluded_tools": ["excluded_tools:", "- execute_shell_command"],
    "base_modes": ["base_modes:", "- interactive", "- editing", "- no-memories", "- no-onboarding"],
}
out, skip = [], False
for line in open(path, encoding="utf-8").read().splitlines():
    key = line.split(":", 1)[0] if line and not line[0].isspace() and line[0] not in "#-" else None
    if key is not None:
        skip = False
        if key in want:
            out.extend(want.pop(key))
            skip = True  # drop the old value and its list items
            continue
    if skip and (line.startswith("- ") or line.startswith("  ")):
        continue
    skip = False
    out.append(line)
for lines in want.values():
    out.extend(lines)
open(path, "w", encoding="utf-8").write("\n".join(out) + "\n")
PY

# Serena writes .serena/ into the project root; keep it out of commits (worktrees share this file).
exclude="$(git -C "$ws" rev-parse --git-common-dir)/info/exclude"
grep -qxF '.serena/' "$exclude" 2>/dev/null || echo '.serena/' >> "$exclude"

serena download-ls-dependencies python || true

if ! (cd "$ws" && claude mcp get serena >/dev/null 2>&1); then
  (cd "$ws" && claude mcp add --scope local serena -- \
    "$HOME/.local/bin/serena" start-mcp-server --context claude-code --project "$ws" \
    --enable-web-dashboard False --open-web-dashboard False)
fi
serena --version
