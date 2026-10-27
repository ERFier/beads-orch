## MODIFIED Requirements

### Requirement: orch files one ticket when the gate exceeds its target
After each merge pass, for each repo with `gate_target_s`, orch SHALL take that repo's journaled gates with stage `merge`, scope `full`, outcome `passed` and a start after the repo's recorded `gate_debt.filed` time, and of them the last `gate_target_window` with the profile of the newest one. When that many exist, their median exceeds the target, and no open ticket in the repo has the label `gate-debt`, orch SHALL create one naming that profile and record its id and time in `gate_debt`.

#### Scenario: Target exceeded
- **WHEN** a repo has `gate_target_s = 300`, `gate_target_window = 3`, and its last three full merge gates took 290 s, 410 s and 520 s
- **THEN** orch creates one ticket `Reduce gate time of <repo>` with labels `gate-debt` and `role:test`

#### Scenario: Below target or too few gates
- **WHEN** the median is at most the target, or fewer than `gate_target_window` gates count
- **THEN** no ticket is created

#### Scenario: One ticket at a time
- **WHEN** a `gate-debt` ticket is open and the median still exceeds the target
- **THEN** no second ticket is created

#### Scenario: No refiling from old data
- **WHEN** the `gate-debt` ticket was closed and fewer than `gate_target_window` full merge gates ran since it was filed
- **THEN** no new ticket is created

#### Scenario: Integration gates do not count
- **WHEN** a repo's last ten merge gates are all of scope `integration`
- **THEN** they do not count toward the window

#### Scenario: Gates of another profile do not count
- **WHEN** `gate_target_window = 3`, and the newest full merge gates are 930 s and 990 s with `workers 4, nice 10` after 540 s, 520 s and 500 s with `workers auto, nice 0`
- **THEN** only two gates count, no ticket is created, and the auto gates are not mixed into the median

#### Scenario: Ticket names the profile
- **WHEN** the last three full merge gates with `workers 4, nice 10` have a median above the target
- **THEN** the ticket's description and orch's log line name `workers 4, nice 10`
