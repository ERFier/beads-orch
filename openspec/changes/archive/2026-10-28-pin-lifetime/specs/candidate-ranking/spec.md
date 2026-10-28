## ADDED Requirements

### Requirement: A pin ends when it is used up
orch SHALL drop a pin when its candidate is closed, no longer a candidate (`not a candidate`), in no repo (`not found`), or proposed by the change pipeline (`proposed in <ticket>`), log `candidates: pin of <id> used up (<reason>)`, and keep the other pins in order. The ranking run, the `propose` and `close-candidates` steps and `orch candidates` SHALL apply this rule; a pin SHALL stay when Beads cannot be read.

#### Scenario: Candidate closed by its change
- **WHEN** `x-3` is pinned and the `close-candidates` step closes it
- **THEN** the pins no longer hold `x-3`, the log has `candidates: pin of x-3 used up (closed)`, and `orch candidates` shows no `pinned candidate x-3 is not in this ranking` line

#### Scenario: Change proposed from a pinned batch
- **WHEN** `x-3` and `x-7` are pinned in that order and the pipeline's proposal `x-20` for the batch holding `x-3` is merged
- **THEN** the pins are `[x-7]` and the log has `candidates: pin of x-3 used up (proposed in x-20)`

#### Scenario: Ranking run after a candidate was closed by hand
- **WHEN** `x-3` and `x-7` are pinned, `x-3` is closed, and a ranking run starts
- **THEN** the ranking input's `pinned` holds only `x-7`, the pins are `[x-7]` before the agent runs, and the log has `candidates: pin of x-3 used up (closed)`

#### Scenario: Pin outside the ranking checked by the view
- **WHEN** `x-9` is pinned, is in no stored batch, and lost the `openspec-candidate` label
- **THEN** `orch candidates` drops it, logs `candidates: pin of x-9 used up (not a candidate)` and lists no missing pin for it

#### Scenario: New candidate not yet ranked
- **WHEN** `x-11` is an open candidate, pinned after the last ranking and in no stored batch
- **THEN** `orch candidates` keeps the pin and shows `pinned candidate x-11 is not in this ranking`

#### Scenario: Beads unreadable
- **WHEN** `x-9` is pinned, is in no stored batch, and `bd show` fails for it
- **THEN** `orch candidates` keeps the pin and logs no used-up line for it

#### Scenario: Held candidate
- **WHEN** the pinned candidate `x-3` is open with the labels `openspec-candidate` and `needs-human`
- **THEN** no check drops its pin

#### Scenario: Role label added
- **WHEN** the pinned candidate `x-3` is open with the labels `openspec-candidate` and `role:worker` and a ranking run starts
- **THEN** the pins no longer hold `x-3` and the log has `candidates: pin of x-3 used up (not a candidate)`
