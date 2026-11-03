---
name: orch-onboard
description: Load when a human asks you to onboard a project into orch: inventory, Beads, orch.toml, gate, roles, decisions, doctor, first ticket.
---

# orch-onboard

Onboard the project in the current directory. Do the mechanical work yourself and ask the human
only what is listed under "Ask the human". For the full walkthrough read
docs/guide/getting-started.md; do not copy it.

## 1. Inventory

Run `orch init --detect --json` and read the result: the languages and test tools found, the
gate candidates, `agent_programs` (which agent programs are on the PATH) and `decision_sources`
(files or folders that look like decision logs or ADRs). Do not guess what the inventory
already tells you.

## 2. Beads

If the project has no Beads database, run `bd init`. Use only the `bd` commands you need; never
point it at another project's database.

## 3. orch.toml

Run `orch init` to write `orch.toml` and edit the result: one repo entry for the database, the
base branch, and the roles below. Keep the file small; defaults are fine.

## 4. The gate

Take the test command from the inventory, run it once yourself in the project, and set it as the
gate only when it passes. If it fails or takes very long, tell the human instead of weakening it.

## 5. Roles

Give each role an agent program from `agent_programs` that is available. Do not name a program
the inventory reports as missing.

## 6. Credentials

If an agent or notification needs a credential, store it with `orch secret set SECRET_NAME` and refer to it
by name in `orch.toml`. Never write a secret value into a file or a ticket.

## 7. Decisions

Show the human each entry of `decision_sources` and ask which of them are binding. For every
binding one, run `orch decisions import --repo <db> <path> --dry-run`, check the entries it
lists, then run `orch decisions import --repo <db> <path>`. Leave the ADR files where they are:
orch reads them, it does not move or rewrite them.

## 8. Check and first ticket

Run `orch doctor` and fix what it reports. Then create one small ticket with `bd create` and
let the human watch it run, supervised, through to review. Never push, tag or publish as part of
onboarding.

## Ask the human

Ask only these, in one short list, with a recommended answer for each:

- the approval mode: who approves a merge;
- the candidate autonomy: how far orch may go on its own before a human looks;
- the budget and office hours: how much it may spend and when it may run;
- the agent permissions: which agents may do what.

Do not ask anything the inventory or the defaults answer.
