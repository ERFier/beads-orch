# agent-skills Specification

## Purpose
TBD - created by archiving change agent-context. Update Purpose after archive.

## Requirements

### Requirement: orch bundles a set of agent skills
orch SHALL ship the skills `orch-onboard`, `orch-operate`, `orch-candidates`, `orch-configure` and `orch-troubleshoot` as package data, each as `skills/<name>/SKILL.md` with front matter whose `name` equals the folder name and with a one-line `description` (REQ-474). `orch skills list` SHALL print one line per resolved skill with its name, its source (`bundled` or the override path) and its description, and SHALL run without an `orch.toml`.

#### Scenario: Bundled skills listed
- **WHEN** `orch skills list` runs in a directory without `orch.toml`
- **THEN** it prints five lines, one per bundled skill, each naming the skill, `bundled` and its description, and exits 0

#### Scenario: Front matter matches the folder
- **WHEN** the test suite reads every bundled `skills/<name>/SKILL.md`
- **THEN** each starts with front matter whose `name` is `<name>` and whose `description` is non-empty and on one line

### Requirement: orch skills install writes the skills for Claude Code and generic agents
`orch skills install [--target claude|agents|all] [--dir D] [--force] [--check]` SHALL write each resolved skill to `D/.claude/skills/<name>/SKILL.md` and/or `D/.agents/skills/<name>/SKILL.md` (REQ-475). D defaults to the current directory, the target to `all`. A differing file SHALL be kept, listed and exit 1 unless `--force`. `--check` SHALL write nothing and exit 1 on a missing or differing file. It SHALL write no other file and never commit.

#### Scenario: Fresh install
- **WHEN** `orch skills install --dir D` runs in a directory without `orch.toml` and D has no skills
- **THEN** D holds `.claude/skills/orch-onboard/SKILL.md` and `.agents/skills/orch-onboard/SKILL.md` equal to the bundled file, the same for the other four skills, nothing else is created, and it exits 0

#### Scenario: Second run
- **WHEN** the same install runs again
- **THEN** every file is reported `unchanged` and it exits 0

#### Scenario: Edited copy kept
- **WHEN** `D/.claude/skills/orch-operate/SKILL.md` was edited and `orch skills install --dir D` runs
- **THEN** the edited file is unchanged, it is listed as differing, the other files are written, and it exits 1

#### Scenario: Forced install
- **WHEN** the same runs with `--force`
- **THEN** the edited file equals the resolved skill again and it exits 0

#### Scenario: One target
- **WHEN** `orch skills install --target agents --dir D` runs
- **THEN** only files below `D/.agents/skills/` are written

#### Scenario: Check reports stale copies
- **WHEN** an installed `orch-operate` differs from the resolved skill and `orch skills install --check --dir D` runs
- **THEN** it lists `orch-operate`, writes no file and exits 1

#### Scenario: Other skills untouched
- **WHEN** `D/.claude/skills/beads/SKILL.md` exists and `orch skills install --force --dir D` runs
- **THEN** that file is unchanged

### Requirement: A workspace can override and add skills
`[workspace] skills_dir` SHALL name a folder whose `<name>/SKILL.md` replaces the bundled skill of that name or adds a new one; a file whose front matter `name` differs from its folder name SHALL be skipped with a message (REQ-476). The key SHALL have trust class `policy`. The doctor check `skills-dir` (scope `host`) SHALL warn for each override that differs from the bundled skill, naming it and orch's version, and report `ok` otherwise.

#### Scenario: Override and addition
- **WHEN** `skills_dir` holds `orch-operate/SKILL.md` and `team-rules/SKILL.md`, both with a matching `name`
- **THEN** `orch skills list` shows `orch-operate` with the override path, `team-rules` with the override path and the other four as `bundled`, and `orch skills install` writes the override text for both

#### Scenario: Name mismatch
- **WHEN** `skills_dir/foo/SKILL.md` has `name: bar`
- **THEN** `orch skills list` and `orch skills install` skip it with a message naming `foo` and `bar`

#### Scenario: Stale override
- **WHEN** `skills_dir/orch-operate/SKILL.md` differs from the bundled skill
- **THEN** `orch doctor` shows `skills-dir` as `warn` naming `orch-operate` and the installed version, and exits 0 when no check fails

#### Scenario: No skills_dir
- **WHEN** `skills_dir` is not set
- **THEN** the `skills-dir` line shows `ok`

### Requirement: The onboarding skill holds the onboarding conversation
`orch-onboard` SHALL tell the agent to read `orch init --detect --json`, set up Beads, write `orch.toml` with a gate it ran once and roles from the agent programs found; import the decision sources the human calls binding with `orch decisions import`, `--dry-run` first; leave ADR files in place; end with `orch doctor` and one supervised ticket. It SHALL ask the human only approval mode, autonomy, budget and office hours, and agent permissions, and never name `decisions_file` (REQ-477).

#### Scenario: Decisions imported, no decisions file
- **WHEN** the test suite reads the bundled `orch-onboard` skill
- **THEN** it contains `orch decisions import`, `--dry-run` and `orch init --detect --json`, and does not contain `decisions_file`

#### Scenario: Human decisions named
- **WHEN** the test suite reads the bundled `orch-onboard` skill
- **THEN** it names approval, autonomy, budget, office hours and agent permissions as the questions for the human, and `orch doctor` as the last check

### Requirement: The operating skills state who decides
`orch-operate` SHALL let an agent answer a question only from the ticket, the ADRs or the decision records, and SHALL send risk acceptance, outward-facing actions, product and priority questions to the human; it SHALL check an `orch.toml` change on a copy with `orch --config <copy> doctor` first. `orch-candidates` SHALL use only the label `openspec-candidate` and reserve `backlog` for `orch backlog`. No bundled skill SHALL tell the agent to push, tag or publish (REQ-478).

#### Scenario: Human-only decisions
- **WHEN** the test suite reads the bundled `orch-operate` skill
- **THEN** it names risk acceptance, push, tag, publish, product and priority as human decisions and contains `orch --config <copy> doctor`

#### Scenario: Candidate labels
- **WHEN** the test suite reads the bundled `orch-candidates` skill
- **THEN** it contains `openspec-candidate` and `orch backlog`, and does not tell the agent to add the label `backlog` to a candidate

#### Scenario: No outward-facing instruction
- **WHEN** the test suite scans every bundled skill for the commands `git push`, `git tag` and `twine upload`
- **THEN** none is found outside a sentence that reserves it for the human

### Requirement: Skills name only existing commands, keys and docs
A test SHALL check every bundled skill (REQ-479): each inline code span starting with `orch ` SHALL parse with `cli.build_parser()` up to its first `<…>` placeholder; each `orch.toml` key written as `[table] key` or as a dotted path SHALL be in the `confkeys` catalog; each `docs/<path>.md#<anchor>` SHALL name an existing file and heading.

#### Scenario: Renamed option
- **WHEN** a skill names `orch skills install --target agents` and the option `--target` is renamed
- **THEN** the test fails naming the skill and the code span

#### Scenario: Unknown key
- **WHEN** a skill names `[workspace] skills_folder`
- **THEN** the test fails naming the skill and `workspace.skills_folder`

#### Scenario: Missing docs section
- **WHEN** a skill names `docs/guide/skills.md#no-such-section`
- **THEN** the test fails naming the skill and the anchor
