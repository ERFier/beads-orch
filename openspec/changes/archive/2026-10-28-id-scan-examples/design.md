# Design

## Context

Code facts the decisions rely on (ADR-0051, `src/beads_orch/gitops.py`, `state.py`, `cli.py`):

- **The scan.** `gitops.id_scan(db, prefix)` runs `git grep -o -w -E -e <prefix>[0-9]+` over every `refs/heads/*` in the configured `adr_dir`, `security_dir` and `decisions_file`, and for `ADR-` also lists the file names in `adr_dir`. `parse_id_lines` keeps only numbers of 1–6 digits and returns the highest `IdNumber(value, width)` per ref. `id_scan` returns `(per_ref, found)`, `found` being the highest over all refs. It runs outside the state lock.
- **The reservation.** `cli.cmd_ids` passes `found` and the base branch's maximum `base_found` to `state.reserve_ids`, which, in one `state_lock()` hold, drops every reservation `<db>:<prefix><n>` with `n <= base_found`, takes `highest = max(found, remaining reservations)`, refuses when `highest + count > 999999` (`ids: no <prefix> ids of 6 digits left in <db>`), prints `highest + 1 …` with the width of `highest`, and records them.
- **The example ids.** `REQ-999` and `REQ-999999` stand in ADR-0051 and the threat model, on `develop`, `main` and the 0.35.x release branches (proposal, Why). They are prose, often in backticks, next to real ids in the same tables.
- **Real ids are dense.** Measured on 2026-10-28 over 68 branches, counting each prefix's distinct numbers upwards from 0: largest gap 3 (`R-`), and 1 for `ADR-` and `REQ-` below REQ-292. One call reserves at most 20 ids; unused reservations are the only expected source of gaps (ADR-0044 allows gaps, ADR-0051 "Gaps").

Goals: example and other out-of-sequence ids neither block nor raise reservations, for every prefix; a printed id never equals an id on a branch; R-176 stays covered.

Non-goals: changing the scanned paths or refs, the input checks, the messages or the output format; rewording old docs.

### Requirement numbers

The change modifies REQ-288 and REQ-289 (`id-allocation`) and adds no requirement, so it needs no new `REQ-` id (which the bug would block). ADR-0055 was reserved with `orch-agent ids ADR-`. No new risk id: R-176 is updated in place.

## Decisions

### 1. Count from 0 up to the first gap of more than 100

For one prefix, take the set of distinct numbers (Decision 2 says which). Sort them and walk upwards from 0: a number is counted when it is at most 100 above the previous counted number (or above 0 for the first); the walk stops at the first number that is not. The **counted top** is the last counted number, with its width; with no counted number there is none. The gap bound is a constant, `ID_GAP = 100`, in `state.py`.

`REQ-` on `develop` today: 1, 2, …, 292 are counted; 999 is 707 above 292, so the walk stops; the counted top is REQ-292.

Why 100: it must be at least the largest `--count` (20) for Decision 2's guarantee; real gaps are at most 3; the smallest gap of an example today is 707. 100 is five full unused reservations in a row.

Why from 0: the counted top is then monotone. Adding numbers to the set can only fill gaps, never lower the top. Decision 3 relies on that. A workspace whose ids start above 100 has no counted id until the reservations come within 100 of them; it then gets low ids first, which are new (never written), so this is a gap, not a reuse.

Rejected:
- **Count only ids that define a table row or heading.** Format-dependent: `docs/decisions.md` names requirement ids in running text, ADR file names define ADR ids, workspaces have their own layouts, and a row can be written as an example as easily as a sentence.
- **An explicit example marker** (for example `REQ-<six nines>` or an HTML comment). Every writer has to remember it; `main` and the release branches keep the unmarked examples.
- **Rewording the docs only.** Same reason; and the next example written by an agent breaks it again.
- **Ignoring ids above a fixed multiple of the median or the count of ids.** Harder to reason about, and it moves with the data.
- **Walking from the lowest number found instead of from 0.** Not monotone: a branch with a low cluster (REQ-1..10) and a base with REQ-500..600 gives a top of 10 for the union but 600 for the base, so the pruning of Decision 3 could drop a reservation the union walk would print again.
- **A configurable gap** (`orch.toml` key). No workspace needs another value; a key is contract surface.
- **A warning about ignored ids.** It would print on every call, forever, because the examples stay on `main`; and it is branch-derived output (ADR-0051 prints no branch text).

### 2. Branch ids and live reservations are counted together

The set of Decision 1 is the union of the numbers found on all branches (and `ADR-` file names) and the numbers of the repo's live reservations for that prefix, after pruning. `reserve_ids` computes the counted top of that union inside the lock, then prints from top + 1 with the top's width, as today.

Guarantee: every number in the set above the counted top is more than 100 above it, and every printed id is at most `top + 20`. So a printed id never equals a number found on a branch, counted or not. Because unwritten reservations are in the set, a run of unused reservations cannot open a gap that lets an ignored id be printed.

A reservation that lies more than 100 above the rest (only a forged or hand-edited entry, R-177) is ignored like an example id; today it raises the numbers.

Rejected:
- **Count reservations above the scan's counted top unconditionally.** Six calls of 20 with nothing written yet would put the next printed id 120 above the branch top, past an ignored id 101 above it: a collision.
- **Compute the counted top per ref and take the highest.** A branch with its own far cluster (REQ-500..600 written as a chain) would count again.

### 3. Pruning compares with the base branch's counted top

A reservation is dropped once its number is at most the counted top of the base branch's numbers alone (without reservations). Since the base's numbers are a subset of Decision 2's set, the base top is at most the union top (Decision 1, monotone), so a dropped reservation is never printed again.

Rejected: **the base's raw maximum, as today.** With `REQ-999999` on `develop`, every `REQ-` reservation would be dropped at the next call while the union top stays at REQ-292, and the next call would print a dropped, possibly unwritten id again.

### 4. Interfaces inside orch

- `state.counted_top(numbers: Iterable[IdNumber]) -> IdNumber | None`, pure, with `ID_GAP = 100`. For equal values the width of the first kept, as `parse_id_lines` does today.
- `gitops.parse_id_lines(stdout, prefix) -> dict[str, set[IdNumber]]`: every distinct bounded number per ref.
- `gitops.id_scan(db, prefix) -> dict[str, set[IdNumber]]`: the same, plus `ADR-` file numbers per ref. Errors unchanged.
- `state.reserve_ids(db, prefix, count, owner, found, base_found, now)` takes `found` (all scanned numbers) and `base_found` (the base ref's numbers) as iterables of `IdNumber`.
- `cli.cmd_ids` builds the union and the base set; messages and exit codes unchanged.

The overflow check stays: it is reached only when the counted top is near 999999, which now needs a sequence of ids with gaps of at most 100.

Rejected: **keeping maxima in `id_scan` and computing the walk there.** Decision 2 needs the reservations, which are read only inside the lock in `reserve_ids`.

### 5. Docs stay as written; R-176 is updated

ADR-0051's examples and the threat model's `REQ-999999` stay. R-176's treatment and the Id-allocation assessment (b) say that an id more than 100 above the counted ids is ignored, so raising the next number needs a written chain of ids, at most 100 per id; the rating stays L2 × I1, Accepted (band). ADR-0051 is marked as amended by ADR-0055 (Decisions 2 and 3).

## Invariants

- No push, no ref created or moved, no shell, no `git merge`; hooks never stopping the loop is untouched.
- The scan still runs outside the state lock; pruning, choosing and recording still happen in one `state_lock()` hold; only the `ids` section changes.
- Only numbers of 1–6 digits are read from branch content; no branch text is printed or logged.
- Two calls never print the same id; a printed id never equals an id found on a branch.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **A real gap of more than 100** (ids written by hand far ahead) stops the count below them. | The guarantee of Decision 2 keeps printed ids distinct from them; once the sequence comes within 100, they count again. Real gaps measured: at most 3. |
| **Inflation by a written chain.** An agent writes REQ-392, REQ-492, … to raise the next number. | Each written id raises it by at most 100; reaching the bound needs about 10 000 written ids, which review sees. Gaps only (R-176). |
| **Workspaces with ids starting above 100** get low ids first. | New ids, not reuse; documented in `docs/extending.md`. |
| **Memory of the scan.** Sets instead of maxima: about 300 distinct `REQ-` numbers per ref, 68 refs today. | A few tens of thousands of small objects per call; no limit needed. |

Contract surface: none new. Not BREAKING for `orch.toml`, `state.json`, result files or the journal; `tests/fakes/` unchanged; one `fixed` fragment.

## Migration

None. Existing reservations keep their meaning; on 2026-10-28 the live `ids` section of this repo holds only `ADR-` entries. The REQ-292 assigned by hand (ADR-0052) is on the branches and counts.
