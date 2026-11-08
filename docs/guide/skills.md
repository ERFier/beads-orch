# Skills

orch bundles five agent skills: short instructions that a coding agent (Claude Code or any tool that reads `SKILL.md` files) loads when a human asks for the matching task. They are written for onboarding and operating orch ([ADR-0091](../adr/0091-agent-context.md)).

| Skill | Use |
| --- | --- |
| `orch-onboard` | onboard a project: inventory, Beads, `orch.toml`, gate, roles, decisions, doctor, first ticket |
| `orch-configure` | explain and change a key of `orch.toml`, with provenance and safe checks |
| `orch-operate` | operate a running workspace: status, queue, questions, holds, metrics |
| `orch-troubleshoot` | find out why a ticket stopped: logs, `needs-human`, gate failures, lost runs |
| `orch-candidates` | capture, refine, pin, rank and propose OpenSpec candidates |

## Commands

- `orch skills list` shows the resolved skills with source (`bundled` or the override path) and description. It needs no `orch.toml`; with one it also applies `skills_dir`.
- `orch skills install [--target claude|agents|all] [--dir D] [--force]` writes the skills into `.claude/skills` and `.agents/skills` below `D` (default: the current directory). Files that differ are kept unless you pass `--force`.
- `orch skills install --check` writes nothing and exits 1 when an installed skill is missing or differs from the resolved one. Run it after an upgrade of orch, then run `orch skills install --force` to refresh the copies.
- `orch doctor` warns (never fails) when no `.claude/skills` or `.agents/skills` folder in the workspace root, a repo or your home directory holds the bundled skills, or they differ from this orch version. Fix it with `orch skills install --target claude --dir ~`.

## Your own skills

Set `[workspace] skills_dir = "skills"` in `orch.toml` (the template has the key commented out). `skills/<name>/SKILL.md` replaces the bundled skill of that name, any other name adds one. `orch doctor` warns when an override differs from the bundled skill. See [Extending](../extending.md#2-custom-prompts).

## The inventory the onboarding skill reads

`orch init --detect --json` prints what `orch init` would detect in the current directory (base branch, test command and more) as one JSON object. It writes nothing.
