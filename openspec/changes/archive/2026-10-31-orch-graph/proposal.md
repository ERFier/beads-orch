# Proposal

## Why

- **The user asked on 2026-10-07 to see how tickets relate** (`beads-orch-fep`). The relations are spread over Beads and orch's state: parent and child ids, `blocks` dependencies, `discovered-from` links of `orch backlog` findings, the review ticket and the ticket it reviews (`state.json` `reviews`, and since state-in-beads the `review_of` field of the Beads metadata `orch`), a plan's tickets (`specs.record_plan`, the `tickets` of a spec record), a work package and the repo epic it was delegated to (`state.json` `wps`), and a question and the ticket it blocks (the question files' `blocks`). No command shows them together, and nothing machine-readable gives them to orch-ui (`beads-orch-izs`).
- **The user added on 2026-10-28 that the graph is the instance layer of the flow graph** (notes of `beads-orch-fep`). flow-show (ADR-0080) shipped the `orch-flow` v1 document with an empty instance layer (`instances`, `relations`) whose records link to a flow step as `<level>:<node>`, and `flowdef.validate` already checks those links. orch-graph fills that layer, so that orch-ui can show where every ticket of a change stands, the queues, the path of a change with the measured time per step from the run journal, and the send-back loops with their counts, with the same renderers and formats as `orch flow show`.
- **The prerequisite is done.** The user decided on 2026-10-19 that state-in-beads (`beads-orch-1t6`) comes first; it was merged on 2026-10-31 (ADR-0081). The counters `attempts`, `review_rounds`, `sendbacks` and `replans` and the review mapping are now in the issue metadata `orch`, readable on any node through `bd`.
- **The data is there; only the view is missing.** Facts read from `develop` on 2026-10-31: `beads.all_issues` lists every row of a repo; `bd show --json` lists a row's `dependencies` with `dependency_type`; `shared.parse` checks a row's `orch` record; `state.q_all` reads the question files; `journal.read` reads `runs.jsonl` tolerantly (agent lines with `ticket`, `role`, `kind`, `duration_s`; gate lines with `ticket` and scope; pipeline lines with `change`, `step` and `duration_s`); `loop.dispatch_order` gives the order `orch queue` prints without writing.
- **No saving is claimed.** The command adds read-only `bd` calls when a person or orch-ui runs it. The Workflow follow-up measures how many calls and how long one run takes in this workspace.

Candidates: beads-orch-fep

## What Changes

- **`orch graph [<ticket> | --change NAME] [--format text|mermaid|dot|bpmn|json]`.** Builds one `orch-flow` v1 document for all repos of the workspace: the flow levels as `orch flow show` builds them for the system repo, and the instance layer filled. Without an argument it holds the live work (every open ticket and every closed ticket that still carries `awaiting-review` or `ready-to-merge`); with a ticket, that ticket's tree; with `--change`, the change ticket labelled `change:NAME` and its tree. Instances one relation away from the selection are added, so no relation has a missing end.
- **Instances.** Every instance is a Beads row with the id `<repo>:<bead id>` and one of the kinds the schema already names: `change` (a top-level epic labelled `change:<name>`), `review`, `question`, `work-package` or `ticket`. Each has its title, its status (the hold label if one is set, else the Beads status), its role, and its step, picked from Beads status, hold labels, close reason, role kind, question files and the pipeline by a fixed table.
- **Relations.** `parent`, every Beads dependency by its type (`blocks`, `discovered-from`, `related`, …), `reviews`, `plans`, `delegates`, `asks` and `mirrors`.
- **Overlay data for orch-ui.** Optional instance keys, which the schema's compatibility rule allows in v1: `role`, `loops` (counts per bound of the ticket level, from the shared ticket record), `path` (the journal's agent, gate and pipeline lines as steps with start, end, duration and outcome) and `queue` (the position in the dispatch order). `flowdef.validate` checks them when present.
- **Same renderers.** `text` prints the tickets as a tree by parent with kind, status, role, step, queue position and loop counts; `mermaid` and `dot` draw the instances and relations, one cluster per repo; `bpmn` draws the flow levels as `orch flow show` does, with a text annotation per node that lists the instances standing there; `json` prints the document. A document with no instances renders as before, so `orch flow show` and the generated docs diagrams do not change.
- **Read-only.** No lock, no state write, no `bd` write, no agent; a repo whose `bd` fails is reported and the others are still shown.

New: the CLI command `orch graph`; the module `graph.py`; the optional instance keys `role`, `loops`, `path`, `queue` and the relation values of `orch-flow` v1, documented in `docs/reference/flow-graph.md`. No `orch.toml` key, no state field, no result-file field, no journal field, no hook event, no label, no dependency.

Not BREAKING: `orch-flow` stays at `v` 1 (keys added, none removed), and `orch flow show` prints the same output.

Out of scope:
- Duration estimates (`beads-orch-esx`). `path` holds measured past durations only.
- The UI itself (`beads-orch-izs`) and a live event stream; orch-ui calls `orch graph --format json`.
- Wait reasons per ticket (`orch queue --all` keeps them); `queue` holds only the position.
- Separating the change node `decisions` from `tickets`: decision tickets are recognised by configurable role names, so they count as `tickets`.
- A multi-repo plan level in the flow (system plan, work packages); a work package links to ticket-level steps.
- Writing anything to Beads, state or the journal.

## Capabilities

### New Capabilities

- `orch-graph`: `orch graph` selects the instances (REQ-430), classifies them (REQ-431), links each to its flow step (REQ-432), relates them (REQ-433), adds loop counts and the measured path (REQ-434) and the queue position (REQ-435), renders them in five formats (REQ-436) and is read-only with untrusted text escaped (REQ-437).

### Modified Capabilities

- `flow-show`: "One versioned graph document for flow and instances" (REQ-401): `orch flow show` emits the instance layer empty, `orch graph` fills it (modified). Optional instance keys are validated (REQ-438, added).

## Impact

- **Code:**
  - `graph.py` (new): selection, classification, step table, relations, overlay keys; the builders are pure functions over rows, state, questions, journal lines and the dispatch order, and one collector reads them.
  - `flowdef.py`: `validate` checks the optional instance keys.
  - `flowrender.py`: the instance part of `text`, `mermaid`, `dot` and `bpmn`; documents without instances render unchanged.
  - `cli.py`: `orch graph` with its help and completion.
- **Tests:** offline. `tests/unit` covers the step table, the classification, the relations, the overlay keys, validation and every renderer with hand-built rows and documents, and the command in process with `bd` replaced. One `tests/integration` test runs `orch graph --format json` against a temporary workspace with the fake `bd` and validates the output. No e2e test.
- **Docs:** ADR-0085, `docs/decisions.md`, `docs/reference/flow-graph.md`, `docs/architecture.md` (module map, security model), `docs/reference/cli.md` and `README.md` (the command), `docs/security/threat-model.md` (requirement index), `changelog.d/+orch-graph.added.md`.
- **Invariants:** no push, no branch move, no merge, no hook event; the command writes nothing. Ticket titles, labels, close reasons, metadata and journal text are untrusted: they are parsed and checked, cut with `flow.one_line`, escaped per format, and never become an argument (ids passed to `bd show` are ids that `bd list` returned and that pass the existing id check).
