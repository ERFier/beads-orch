---
name: orch-configure
description: Explain and change a key of orch.toml, with provenance and safe checks.
---

# orch-configure

## Explain a key

- `orch config show --key <key>` prints the effective value and the scope, file and line that set it.
- `orch config show --repo <db>`, `--role <role>` or `--ticket <id>` shows the value for that repo, role or ticket; `--diff` shows only what differs from the defaults.
- `orch prompts show <role>` prints the prompt a role gets, part by part, so you see what a setting changes for the agent. `orch prompts` lists the bundled prompts.

Read the key's meaning in docs/reference/configuration.md before you change it.

## Change a key

1. Find where it is set (`orch config show --key <key>`); change it there, in a copy of the file.
2. Run `orch --config <copy> doctor`; fix what it reports.
3. Replace the live file and run `orch doctor`.

Keys that decide what agents may run or do (trust classes `exec` and `policy`) and approval, budget and autonomy settings are the human's decision. Show the human the diff and ask; do not change them on your own.

To customise a prompt, `orch prompts --copy <name>` copies it into the workspace.
