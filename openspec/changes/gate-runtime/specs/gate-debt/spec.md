## ADDED Requirements

### Requirement: The debt ticket carries the phase medians
When at least one gate of the debt window carries `phases`, the debt ticket's JSON data block SHALL add `phases`: per phase name the number of window gates with it and their median duration, plus `(unmarked)`. It SHALL be written with escaping inside the existing fence, and the fixed text SHALL say that the phase medians show how much of the gate the tests take. The role and pruning rules SHALL stay. (REQ-537)

#### Scenario: Window with phases
- **WHEN** a debt ticket is filed and the window's three gates each have the phases `mypy` and `pytest`
- **THEN** the data block lists `mypy`, `pytest` and `(unmarked)`, each with 3 gates and its median

#### Scenario: Window without phases
- **WHEN** no gate of the window has `phases`
- **THEN** the description is the same as before this change

#### Scenario: Phase name with a TEST prefix
- **WHEN** a gate wrote the phase name `TEST:x`
- **THEN** the name appears only inside the JSON block, no description line starts with `TEST:`, and the ticket's gate command is not taken from it
