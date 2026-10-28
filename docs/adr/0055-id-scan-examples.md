# ADR-0055: Id scan examples — ids count only up to the first large gap

Status: Accepted · Date: 2026-10-28 · Candidate beads-orch-ql92 · Spec openspec/changes/id-scan-examples · Amends ADR-0051 (Decisions 2 and 3)

## Context

- **Every `REQ-` reservation fails.** On 2026-10-27, `orch-agent ids REQ- --count 1` in beads-orch exited 1 with `ids: no REQ- ids of 6 digits left in beads-orch` (found while working on `beads-orch-y31a.1`). The scan of ADR-0051 Decision 2 (`gitops.id_scan`, one `git grep -o -w -E` over `docs/adr`, `docs/security` and `docs/decisions.md` on every `refs/heads/*`) counts the example ids in the text:
  - `REQ-999999` in `docs/adr/0051-id-allocation.md` (risk table) and in `docs/security/threat-model.md` (Id-allocation assessment (b) and defect 1, risk R-176);
  - `REQ-999` in `docs/adr/0051-id-allocation.md` (Context and Decision 2).

  The highest number found is therefore 999999, and `state.reserve_ids` refuses the next one. The merge-queue change needed one requirement id; its question `beads-orch-y31a.6` was answered by hand with REQ-292 (ADR-0052).
- **Rewording the docs cannot fix it.** On 2026-10-28, of the 68 local branches, `main`, `develop`, `chore/release-0.35.0`, `chore/release-0.35.1` and every new branch off `develop` carry `REQ-999999`; release branches keep it as long as they exist. Before 0.35.0 the highest `REQ-` id was REQ-287 (`chore/release-0.34.2`).
- **The pruning has the same fault.** ADR-0051 Decision 3 drops a reservation once the base branch "has an id at least as high". With `REQ-999999` on `develop`, every `REQ-` reservation would be dropped at the next call, and its id could be printed again.
- **Real ids are dense.** Measured on 2026-10-28 over all 68 branches in the three configured paths, counting the distinct numbers of each prefix upwards from 0, the largest gap between two consecutive numbers is:

  | Prefix | Largest gap | Highest |
  |---|---|---|
  | `R-` | 3 (R-165 → R-168) | R-177 |
  | `ADR-` | 1 | ADR-0052 |
  | DFD element ids (`F`, `P`, `D`, `E`) | at most 3 | |
  | Assessment and STRIDE row prefixes (`IA`, `CP`, `PI`, …) | at most 3 | |
  | `REQ-` | 292 → 999 → 999999 | |

  Only `REQ-` has gaps larger than 3, and only because of the examples. (`SHA-256` and `ISO-8601` also match the pattern, but nobody reserves those prefixes.) One call reserves at most 20 ids; unused reservations are the only expected source of gaps (ADR-0044 allows gaps, ADR-0051 "Gaps").
- **The inflation risk R-176 is real**, as this shows: a single id in the text, written as an example and not by an attacker, blocks the command for everyone.

This ADR takes the candidate `beads-orch-ql92`.

Code facts the decisions rely on (ADR-0051; `src/beads_orch/gitops.py`, `state.py`, `cli.py`):

- **The scan.** `gitops.id_scan(db, prefix)` runs `git grep -o -w -E -e <prefix>[0-9]+` over every `refs/heads/*` in the configured `adr_dir`, `security_dir` and `decisions_file`, and for `ADR-` also lists the file names in `adr_dir`. `parse_id_lines` keeps only numbers of 1–6 digits and returns the highest `IdNumber(value, width)` per ref. `id_scan` returns `(per_ref, found)`, `found` being the highest over all refs. It runs outside the state lock.
- **The reservation.** `cli.cmd_ids` passes `found` and the base branch's maximum `base_found` to `state.reserve_ids`. In one `state_lock()` hold, `reserve_ids` drops every reservation `<db>:<prefix><n>` with `n <= base_found`, takes `highest = max(found, remaining reservations)`, refuses when `highest + count > 999999` (`ids: no <prefix> ids of 6 digits left in <db>`), prints `highest + 1 …` with the width of `highest`, and records them.
- **The example ids** are prose, often in backticks, next to real ids in the same tables.

Goals: example ids and other out-of-sequence ids neither block nor raise reservations, for every prefix; a printed id never equals an id found on a branch; R-176 stays covered.

Non-goals: changing the scanned paths or refs, the input checks, the messages or the output format; rewording old docs.

### Requirement numbers

The change modifies REQ-288 and REQ-289 (`id-allocation`) and adds no requirement, so it needs no new `REQ-` id (which the bug would block). ADR-0055 was reserved with `orch-agent ids ADR-`. No new risk id: R-176 is updated in place, and R-177 keeps its text.

| ID | Requirement | Capability |
|---|---|---|
| REQ-288 (modified) | Ids are reserved across every local branch: counted upwards from 0 until the first gap of more than 100, over branch ids and live reservations together | `id-allocation` |
| REQ-289 (modified) | Reservations are pruned against the counted ids of the base branch | `id-allocation` |

## Decision

### 1. Count from 0 up to the first gap of more than 100 (REQ-288)

For one prefix, take the set of distinct numbers (Decision 2 says which). Sort them and walk upwards from 0: a number is counted when it is at most 100 above the previous counted number (or above 0 for the first); the walk stops at the first number that is not. The **counted top** is the last counted number, with its width; with no counted number there is none. The gap bound is a constant, `ID_GAP = 100`, in `state.py`.

`REQ-` on `develop` today: 1, 2, …, 292 are counted; 999 is 707 above 292, so the walk stops; the counted top is REQ-292.

Why 100: it must be at least the largest `--count` (20) for the guarantee of Decision 2; real gaps are at most 3; the smallest gap of an example today is 707. 100 is five full unused reservations in a row.

Why from 0: the counted top is then monotone. Adding numbers to the set can only fill gaps, never lower the top; Decision 3 relies on that. A workspace whose ids start above 100 has no counted id until the reservations come within 100 of them. It then gets low ids first, which are new (never written), so this is a gap, not a reuse.

Rejected:

- **Count only ids that define a table row or heading.** Format-dependent: `docs/decisions.md` names requirement ids in running text, ADR file names define ADR ids, workspaces have their own layouts, and a row can be written as an example as easily as a sentence.
- **An explicit example marker** (for example a placeholder of six nines in angle brackets, or an HTML comment). Every writer has to remember it; `main` and the release branches keep the unmarked examples.
- **Rewording the docs only.** Same reason; and the next example written by an agent breaks it again.
- **Ignoring ids above a fixed multiple of the median or of the number of ids.** Harder to reason about, and it moves with the data.
- **Walking from the lowest number found instead of from 0.** Not monotone: a branch with a low cluster (1..10) and a base with a high cluster (500..600) give a top of 10 for the union but 600 for the base, so the pruning of Decision 3 could drop a reservation the union walk would print again.
- **A configurable gap** (an `orch.toml` key). No workspace needs another value; a key is contract surface.
- **A warning about ignored ids.** It would print on every call, forever, because the examples stay on `main`; and it is branch-derived output (ADR-0051 prints no branch text).

### 2. Branch ids and live reservations are counted together (REQ-288; amends ADR-0051 Decision 2)

The set of Decision 1 is the union of the numbers found on all branches (and, for `ADR-`, in the `adr_dir` file names) and the numbers of the repo's live reservations for that prefix, after pruning. `reserve_ids` computes the counted top of that union inside the lock, then prints from top + 1 with the top's width, as today.

Guarantee: every number in the set above the counted top is more than 100 above it, and every printed id is at most top + 20. So a printed id never equals a number found on a branch, counted or not. Because unwritten reservations are in the set, a run of unused reservations cannot open a gap that lets an ignored id be printed.

A reservation that lies more than 100 above the rest (only a forged or hand-edited entry, R-177) is ignored like an example id; under ADR-0051 it raised the numbers.

Rejected:

- **Count reservations above the scan's counted top unconditionally.** Six calls of 20 with nothing written yet would put the next printed id 120 above the branch top, past an ignored id 101 above it: a collision.
- **Compute the counted top per ref and take the highest.** A branch with its own far cluster (500..600 written as a chain) would count again.

### 3. Pruning compares with the base branch's counted top (REQ-289; amends ADR-0051 Decision 3)

A reservation is dropped once its number is at most the counted top of the base branch's numbers alone (without reservations). The base's numbers are a subset of the set of Decision 2, so the base top is at most the union top (Decision 1, monotone), and a dropped reservation is never printed again.

Rejected:

- **The base's raw maximum, as in ADR-0051.** With `REQ-999999` on `develop`, every `REQ-` reservation would be dropped at the next call while the union top stays at REQ-292, and the next call would print a dropped, possibly unwritten id again.

### 4. Interfaces inside orch

- `state.counted_top(numbers: Iterable[IdNumber]) -> IdNumber | None`, pure, with `ID_GAP = 100`. For equal values it keeps the width of the first one, as `parse_id_lines` does today.
- `gitops.parse_id_lines(stdout, prefix) -> dict[str, set[IdNumber]]`: every distinct bounded number per ref.
- `gitops.id_scan(db, prefix) -> dict[str, set[IdNumber]]`: the same, plus the `ADR-` file numbers per ref. Errors unchanged.
- `state.reserve_ids(db, prefix, count, owner, found, base_found, now)` takes `found` (all scanned numbers) and `base_found` (the base ref's numbers) as iterables of `IdNumber`.
- `cli.cmd_ids` builds the union and the base set; messages and exit codes unchanged.

The overflow check stays. It is reached only when the counted top is near 999999, which now needs a sequence of ids with gaps of at most 100.

Rejected:

- **Keeping maxima in `id_scan` and computing the walk there.** Decision 2 needs the reservations, which are read only inside the lock in `reserve_ids`.

### 5. Docs stay as written; R-176 is updated

ADR-0051's examples (`REQ-999`, `REQ-999999`) and the threat model's `REQ-999999` stay as written. R-176's treatment and the Id-allocation assessment (b) say that an id more than 100 above the counted ids is ignored, so raising the next number needs a written chain of ids, at most 100 per id; the rating stays L2 × I1, Accepted (band) (security architect, `beads-orch-607x.4`). ADR-0051 is marked as amended by ADR-0055 (Decisions 2 and 3).

Rejected:

- **Rewording or deleting the example ids** in ADR-0051, the threat model or on the release branches. An accepted ADR is immutable, and the release branches keep the old text anyway (Decision 1).

### 6. Compatibility

The change is not BREAKING for `orch.toml`, `state.json`, result files or the journal. It adds no `orch.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command, output message, module or dependency. Existing `ids` entries keep their meaning. `tests/fakes/` is unchanged; one `fixed` changelog fragment (`changelog.d/+id-scan-examples.fixed.md`).

## Invariants

- No push, no ref created or moved, no shell, no `git merge`; hooks never stopping the loop is untouched.
- The scan still runs outside the state lock; pruning, choosing and recording still happen in one `state_lock()` hold; only the `ids` section changes.
- Only numbers of 1–6 digits are read from branch content; no branch text is printed or logged.
- Two calls never print the same id; a printed id never equals an id found on a branch.
- The bound of 1–6 digits, the overflow refusal above 999999, the input checks of ADR-0051 Decision 4, the error messages and the output format of Decision 5 stay as they are.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **A real gap of more than 100** (ids written by hand far ahead) stops the count below them. | The guarantee of Decision 2 keeps printed ids distinct from them; once the sequence comes within 100, they count again. Real gaps measured: at most 3. |
| **Inflation by a written chain.** An agent writes ids 100 apart, each above the last, to raise the next number. | Each written id raises it by at most 100; reaching the bound needs about 10 000 written ids, which review sees. Gaps only (R-176). |
| **An example id within 100 of the sequence** (for example the next free number written as an illustration) is counted. | It is a gap, not a collision: the id is skipped. Examples in ADRs should stay far from the sequence or name no number; this ADR names none in that range. |
| **Workspaces with ids starting above 100** get low ids first. | New ids, not reuse; documented in `docs/extending.md`. |
| **Memory of the scan.** Sets instead of maxima: about 300 distinct `REQ-` numbers per ref, 68 refs today. | A few tens of thousands of small objects per call; no limit needed. |

Security (the threat-model part is `beads-orch-607x.4`, owned by the security architect):

- **R-176 (inflation, bulk reservation)** gets narrower: one written id no longer blocks or raises the next number; a chain of written ids raises it by at most 100 per id. Rating unchanged.
- **R-177 (forged `ids` entry)**: a forged reservation more than 100 above the rest is now ignored; one within 100 still raises numbers (gaps only). Rating unchanged.
- No new flow, read, write or crossing; no new `security` REQ.

## Implementation guidance

### `src/beads_orch/state.py` (Decisions 1–3)

```python
ID_GAP = 100  # Decision 1: the walk stops before a number more than ID_GAP above the last counted


def counted_top(numbers: Iterable[IdNumber]) -> IdNumber | None:
    """Decision 1: walk the distinct values upwards from 0; stop before the first value more
    than ID_GAP above the previous counted one (or above 0). Return the last counted IdNumber
    (for equal values the width of the first one seen), or None when nothing is counted."""


def reserve_ids(
    db: str,
    prefix: str,
    count: int,
    owner: str,
    found: Iterable[IdNumber],
    base_found: Iterable[IdNumber],
    now: str,
) -> list[str]:
    """In one state_lock() hold: read `ids`, drop entries of (db, prefix) at or below
    counted_top(base_found) (Decision 3), take counted_top(found + remaining reservations of
    (db, prefix)) (Decision 2), refuse on overflow, record and write. Returns the printed ids."""
```

- Materialise `found` and `base_found` with `list(...)` before taking the lock.
- Reservations enter the walk as `IdNumber(n, len(digits))` from their parsed keys; malformed keys stay ignored and kept, non-object values still count (ADR-0051 Decision 3).
- Nothing counted → start at 1, width 4 for `ADR-`, else 1 (as today). Overflow check, padding, message and recording unchanged.

### `src/beads_orch/gitops.py` (Decision 4)

```python
def parse_id_lines(stdout: str, prefix: str) -> dict[str, set[IdNumber]]:
    """Every distinct 1–6 digit number of `prefix` per full ref name."""


def id_scan(db: str, prefix: str) -> dict[str, set[IdNumber]]:
    """parse_id_lines of the one `git grep`, plus the `ADR-` file-name numbers per ref.
    Errors unchanged: ValueError for a repo without id paths, RuntimeError on a git failure."""
```

### `src/beads_orch/cli.py` (Decision 4)

- `cmd_ids`: `per_ref = gitops.id_scan(db, prefix)`; `found = set().union(*per_ref.values())`; `base_found = per_ref.get(f"refs/heads/{base_of(db)}", set())`; pass both to `state.reserve_ids`. Messages and exit codes unchanged.

### Tests (offline; `tests/fakes/` unchanged; no new e2e test)

- REQ-288, unit, `tests/unit/test_ids.py`: `test_req288_counted_top` (parametrized: empty; dense values; 1..292 with 999 and 999999; a gap of exactly 100; a gap of 101; a lone value above 100; widths), `test_req288_reservations_join_the_count` (spec scenarios "Reservations close a gap" and "Far reservation ignored").
- REQ-289, unit, `tests/unit/test_ids.py`: `test_req289_example_id_on_the_base_keeps_reservations`.
- REQ-288, integration, `tests/integration/test_ids.py`: `test_req288_example_ids_beyond_the_sequence`, `test_req288_gap_bounds` ("Gap within the bound", "Gap above the bound").
- Call-shape and on-purpose changes of existing tests, with the same expected ids unless the task names otherwise: as listed in `openspec/changes/id-scan-examples/tasks.md` task 2.1, including `test_req290_command_number_at_the_bound_is_refused_every_time`, which now writes a sequence that reaches the bound.

### Docs

`docs/extending.md` ("Allocating sequential ids"), the R-176 treatment and Id-allocation assessment (b) of `docs/security/threat-model.md`, `changelog.d/+id-scan-examples.fixed.md`. `docs/architecture.md` is unchanged: no new module, import or state section.

## Migration

- Workspaces: nothing to do. No `orch.toml` key; existing reservations keep their meaning.
- This repo: on 2026-10-28 the live `ids` section holds only `ADR-` entries. The REQ-292 assigned by hand (ADR-0052) is on the branches and counts.
- Rollback: an older orch reads the same `ids` section and fails on the example ids again.
