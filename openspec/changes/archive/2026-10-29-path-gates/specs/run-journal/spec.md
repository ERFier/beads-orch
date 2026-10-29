## ADDED Requirements

### Requirement: Gate lines name the rules that chose their command
A gate line whose command was chosen by gate rules SHALL carry the field `rules`, the names of the matching rules in config order; other gate lines SHALL NOT carry it. The gate-debt window and the test budget SHALL skip gate lines that carry `rules`. Readers SHALL treat a line without `rules` as a line of the stage's command.

#### Scenario: Rule gate journaled
- **WHEN** a standalone ticket's merge gate runs the command of rule `docs` and passes
- **THEN** its gate line has stage `merge`, scope `full` and `rules` `["docs"]`

#### Scenario: Full gate journaled
- **WHEN** a merge gate runs `test_command`
- **THEN** its gate line has no `rules` field

#### Scenario: Debt window skips rule gates
- **WHEN** a repo sets `gate_target_s = 300`, and the last ten passed full merge gates are five `test_command` runs of 400 s and five rule gates of 20 s
- **THEN** the debt window holds only the five 400 s lines

#### Scenario: Budget skips rule gates
- **WHEN** a change's merge gates include a passed rule gate
- **THEN** that line does not count as a full merge gate of the change's test budget
