# Proposed classification of the security requirement rows

Proposal for task 4.1 of `security-docs-split` (beads-orch-npu8o.11), one line per full row of `docs/security/security-requirements.md`, for the human review of task 4.2.
Criterion (ADR-0177 Decision 8): `security` only when the row protects a security property and a risk names it; exact strings, argument lists, label sets and log texts are `spec` or `functional`.
For `security` the `R-` ids are the risk-register rows whose Requirement column names the id (otherwise rows that name it elsewhere); `spec` names `<capability>: <requirement>` of `openspec/specs/<capability>/spec.md`.

| ID | proposed class | R- ids or target | reason |
|---|---|---|---|
| REQ-1 | security | R-1 | host code execution in the test boundary: committed fake-bd binaries must match their recorded hashes |
| REQ-2 | security | R-1 | reviewed contribution: a changed fake-bd binary needs a reproducible rebuild before it is trusted |
| REQ-3 | security | R-1 | reviewed contribution: CI rebuild ties committed binaries to their source (source-preserving swap) |
| REQ-4 | security | R-1 | host code execution: the fixture fails closed instead of running an unverified binary |
| REQ-6 | security | R-2, R-210 | untrusted gate/agent output must not steer the failure class and the attempt/escalation decision |
| REQ-11 | security | R-8 | agent input: prompts do not reveal the dispatcher install an agent could tamper with |
| REQ-12 | security | R-155 | trust boundary orch/agent: the agent environment is scrubbed of the dispatcher Python and config |
| REQ-13 | security | R-155 | privilege boundary: dispatcher commands refuse to act on their own run workspace |
| REQ-14 | security | R-35, R-153, R-176, R-177 | agent channel: orch-agent loads only the run config and passes argument lists to bd |
| REQ-15 | security | R-8, R-17, R-24 | agent channel: the wrapper is written from a fixed template with a pinned interpreter |
| REQ-16 | security | R-19 | host: the orch-owned bin dir cannot be used to shadow tools or write through symlinks |
| REQ-19 | security | R-8, R-13, R-17, R-18, R-22, R-200 | host: an agent run that changes the dispatcher install stops orch |
| REQ-20 | security | R-9, R-11, R-12, R-179 | agent output: the run ticket lifecycle (status, assignee, orch labels) is restored from orch values only |
| REQ-21 | security | R-8 | agent output is acted on only after leftovers, ticket and install are checked |
| REQ-22 | security | R-8, R-14, R-15, R-16, R-21 | host: leftover agent processes are ended by exact run id, never by command line or own pid |
| REQ-24 | security | R-20 | untrusted agent text kept off the Windows command line (cmd.exe injection) |
| REQ-27 | security | R-25 | gate cannot tamper with its own status file (random name, 0600, outside the worktree) |
| REQ-31 | security | R-28 | an agent-written TEST: line cannot weaken the merge gate |
| REQ-38 | security | R-29, R-30, R-152, R-169 | untrusted created ids from a plan result are validated before any bd call |
| REQ-47 | security | R-34 | a gate is skipped only on an exact tree/fingerprint match, so agent changes cannot reuse a pass |
| REQ-49 | security | R-36 | the rerun runs only the operator command, never agent text |
| REQ-52 | security | R-37, R-38, R-55 | untrusted gate output enters the flaky ticket only as one argv element in an orch-chosen ticket |
| REQ-53 | security | R-36 | $GATE_RESULT is built from orch state only, not from agent or gate text |
| REQ-65 | security | R-42 | untrusted agent output is matched only on the sole stdout line |
| REQ-70 | security | R-52 | rerun prompts hold only orch text, no agent output (prompt injection across runs) |
| REQ-74 | security | R-45 | session ids never cross runs (foreign session resume) |
| REQ-77 | security | R-46, R-52 | one orch-built result path; ORCH_RESULT_FILE is not trusted for writes |
| REQ-87 | security | R-49 | attribution: the tool that ran is orch's choice, never a result-file value |
| REQ-92 | security | R-48, R-51 | trust model of codex without sandbox; resume/--last must not appear (foreign session) |
| REQ-95 | security | R-55, R-150, R-210 | test ids from untrusted gate output are bounded display-only text |
| REQ-101 | security | R-60, R-61, R-149, R-183 | base and integration refs move only by compare-and-swap to orch targets |
| REQ-104 | security | R-59, R-201 | integration branch names come only from orch and are checked ref names |
| REQ-106 | security | R-58, R-60, R-150, R-151, R-213 | the base receives a change only under the approval rules after a full gate |
| REQ-110 | security | R-65 | agent text reaches the operator terminal only as one printable line (escape sequences) |
| REQ-111 | security | R-217 | confidentiality of the journal: no prompt text, agent output or environment (secret) values cross into a persistent file; R-75 covers only the paths and gate commands, so R-217 (L1 × I2, band) was added by beads-orch-npu8o.18; R-211 names only case (f) |
| REQ-113 | security | R-67, R-70, R-149 | untrusted transcripts and plugin strategies cannot stop the loop or change a run |
| REQ-115 | security | R-71 | orch logs reads only regular files below the logs dir (forged journal path) |
| REQ-117 | security | R-73, R-210 | journal strings reach bd only as checked ids and CSV only formula-guarded |
| REQ-121 | security | R-77 | doctor --gate runs only operator-configured commands, never ticket text |
| REQ-122 | security | R-78, R-80 | doctor --live sends a constant prompt and prints no agent answer |
| REQ-124 | security | R-79 | shell completion never evaluates a value (code execution on Tab) |
| REQ-125 | security | R-79, R-80 | completers only read, filter untrusted values and load no code |
| REQ-127 | security | R-90 | the merge decision reads only orch data, never agent output |
| REQ-128 | security | R-86 | the diff is read as data from commits orch pins (argument lists, pinned ids) |
| REQ-129 | security | R-90 | every doubt holds the merge for a human (approval boundary) |
| REQ-130 | security | R-89 | an automatic merge merges only the decided head |
| REQ-131 | security | R-87, R-88, R-212 | policy labels are guarded against agent removal (approval boundary) |
| REQ-132 | security | R-91, R-93 | the summary run is confined and its result is untrusted text |
| REQ-133 | security | R-91, R-95 | a summary agent can never decide, unblock or block a merge |
| REQ-137 | security | R-98, R-104, R-201, R-207 | ranker input is bounded escaped data (prompt injection, disclosure) |
| REQ-138 | security | R-103 | the rank run is confined and a failed run changes nothing |
| REQ-139 | security | R-98, R-100, R-207 | the untrusted ranking result is validated against the input and fixed rules |
| REQ-140 | security | R-98, R-99, R-105 | Beads writes of a ranking follow the autonomy level and touch only live candidates |
| REQ-141 | security | R-100, R-201 | no ranking write makes a ticket dispatchable or passes agent text as an option |
| REQ-143 | security | R-99, R-101 | accept applies exactly what the human saw and only the operator can run it |
| REQ-146 | security | R-106 | a forged or malformed candidates state entry cannot steer a write |
| REQ-148 | functional | candidate-ranking | exact log and close-reason texts; R-107 is Resolved by these texts, no spec requirement holds them yet |
| REQ-150 | security | R-108, R-109 | pipeline command values come only from orch and are re-checked at render |
| REQ-151 | security | R-108, R-110 | command steps run confined in a checked clone path, bounded and cleaned up |
| REQ-152 | security | R-110 | command records hold no output and no secrets |
| REQ-153 | security | R-111, R-112, R-113, R-120 | the release moves only configured refs forward, creates only a new tag, never pushes |
| REQ-154 | security | R-113, R-114, R-200 | restart-self runs the same installed orch with no state or ticket value in argv |
| REQ-155 | security | R-115, R-116 | candidate text reaches the proposer only as bounded escaped data below orch's TEST: line |
| REQ-156 | security | R-115, R-116, R-117 | a proposal reaches the base only through the gates and approval |
| REQ-157 | security | R-119 | close-candidates writes only to live candidates with fixed text, ids not scanned from free text |
| REQ-158 | security | R-110, R-118 | hold tickets carry cleaned redacted output and never dispatch |
| REQ-159 | security | R-118 | orch pipeline control is refused inside an agent run |
| REQ-160 | security | R-118, R-120 | a forged pipeline state entry or request loads safely and is auditable |
| REQ-162 | security | R-121, R-122 | $ROLES is configuration text substituted once, never agent or ticket text |
| REQ-164 | security | R-123, R-124, R-126, R-127, R-186 | only orch config and state choose the review tool (review independence) |
| REQ-165 | security | R-124, R-126 | no result-file or review text enters the review note |
| REQ-166 | security | R-125, R-127 | the merge trailer comes from orch's chosen tool, result fields ignored (attribution) |
| REQ-169 | security | R-128, R-129, R-130 | only orch's merge target selects the gate scope; the base gets only full-gated code |
| REQ-170 | security | R-131 | changed paths reach the gate only as a data file, never as arguments |
| REQ-171 | security | R-132 | untrusted JUnit reports are parsed with limits and only known fields |
| REQ-172 | security | R-132, R-133, R-206 | an untrusted report never changes a gate verdict; its dir is orch-owned and removed |
| REQ-174 | security | R-133, R-134, R-135, R-136, R-206 | the debt ticket carries no TEST: line, so report data cannot become a gate command |
| REQ-175 | security | R-128, R-129, R-133 | the affected-test selector reads only the data file and selects everything when unsure |
| REQ-177 | security | R-137, R-139 | the test-debt candidate carries no TEST: line, no agent-chosen title and no role |
| REQ-184 | security | R-141, R-143 | orch approve records an approval bound to a tip (approval boundary) |
| REQ-185 | security | R-141, R-144 | the loop merges only the approved tip and consumes the approval |
| REQ-187 | security | R-142 | orch pause is refused inside an agent run and bounded |
| REQ-196 | spec | secrets: Secret keys accept a reference instead of a value | configuration loading; no risk names it |
| REQ-197 | spec | secrets: Malformed references fail at load | configuration validation and error texts; no risk names it |
| REQ-199 | security | R-218 | secret confidentiality: an unresolved reference names places, never values, in error texts that reach logs, doctor output and hold tickets; R-218 (L1 × I2, band) added by beads-orch-npu8o.18 |
| REQ-201 | security | R-162 | secrets: orch secret set/rm take no value from argv and never show one |
| REQ-202 | security | R-218 | secret confidentiality: `orch secret check`/`list` print names and sources, never values or an echoed bad name; R-218 (L1 × I2, band) added by beads-orch-npu8o.18 |
| REQ-203 | security | R-155, R-156, R-158 | secrets: the doctor check reports sources never values and is skipped in an agent run |
| REQ-204 | security | R-110, R-161 | secrets: values stay out of logs, journal, tickets and hooks; no register row names REQ-204 yet, nearest risks named |
| REQ-205 | security | R-155, R-157, R-159 | secrets: child processes run without secret variables |
| REQ-207 | security | R-161 | secrets: the ntfy token is checked visible ASCII and sent only by orch |
| REQ-236 | spec | acceptance-gate: Attempt checks run before every attempt gate command | gate composition order of an operator command; no risk names it |
| REQ-237 | spec | acceptance-gate: A failing attempt check is named | functional behaviour: failure text, counting and no rerun (ticket example) |
| REQ-243 | spec | ticket-tree: The pipeline opens one change ticket per batch | functional behaviour: an exact bd create argument list (ticket example) |
| REQ-248 | security | R-170, R-184, R-214 | routing and approval integrity: labels on orch-created children decide the role, holds and review; inherited or adopted agent labels would bypass review (R-170 and R-214 name REQ-248, R-184 names case (e)); the earlier `spec` class missed these rows |
| REQ-251 | security | R-219 | integrity of operator files and confinement: the run dir is the workspace's own (0700) and removed without following links, so a confined gate or agent cannot steer orch's removal outside it (TD2); R-219 (L1 × I3, Accepted (human, ADR-0042)) added by beads-orch-npu8o.18 |
| REQ-253 | security | R-219 | integrity: the startup sweep and `temp_root` validation stay inside the root and never follow links (TD2, TD7); R-219 added by beads-orch-npu8o.18 |
