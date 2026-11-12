"""The architecture review feature: registration and doctor check (ADR-0164, REQ-696).

The settings are validated by `config._check_architecture_review`; triggers, filing and the
prompt come with later tickets of the change.
"""

from __future__ import annotations

import statistics
from datetime import datetime
from pathlib import PurePosixPath

from ..adapters.beads.bd import bd_create, ensure_ticket, list_issues, notes_append
from ..platform import config, hooks, journal, statelock
from ..platform.config import C, all_dbs
from ..platform.util import git, log, parse_time, utc_z
from ..services import archreview as review
from ..store import decisions, state
from ..store._fields import thaw
from ..store.tickets import tickets
from . import decisions as app_decisions

SECTION = "architecture_review"
_logged: set[str] = set()  # repos whose malformed entry was logged (once per process)


def _repo_on(db: str) -> bool:
    repo = C.repos.get(db)
    return isinstance(repo, dict) and config.architecture_review(repo) is not None


def record(db: str, *, change: bool = False, request: str | None = None) -> None:
    """Add one change and/or a request to the repo's entry; never raises (REQ-703)."""
    try:
        if not _repo_on(db):
            return

        def apply(doc: dict) -> dict:
            section = doc.get(SECTION)
            if not isinstance(section, dict):
                section = doc[SECTION] = {}
            entry, bad = review.read_entry(section.get(db))
            if bad and db not in _logged:
                _logged.add(db)
                log(f"{db}: architecture review state entry malformed, treated as empty")
            if change:
                entry["changes"] += 1
            if request is not None and request not in entry["requests"]:
                entry["requests"].append(request)
            section[db] = entry
            return doc

        statelock._rewrite_state(apply, "architecture-review")
    except Exception as ex:  # noqa: BLE001 - a trigger never stops the loop
        log(f"{db}: architecture review record failed: {type(ex).__name__}")


def request_review(db: str, reason: str) -> None:
    """Record `debt:<reason>` for the repo's next review when the review is on; never raises."""
    record(db, request=f"debt:{reason}")


DEBT_LABELS = ("gate-debt", "flaky-debt", "test-debt", "structural-debt")
LABEL = "architecture-review"


def _rows(db: str, *, include_closed: bool) -> list[dict]:
    return [r for r in list_issues(db, include_closed=include_closed) or [] if isinstance(r, dict)]


def _since(raw: object, start: datetime) -> bool:
    when = parse_time(raw)
    return when is not None and when >= start


def _labels(row: dict) -> list[str]:
    raw = row.get("labels")
    return [x for x in raw if isinstance(x, str)] if isinstance(raw, list) else []


def _short(row: dict) -> dict:
    return {"id": str(row.get("id")), "title": str(row.get("title") or "")[:120]}


def _files(db: str, base: str) -> tuple[list[dict], list[dict]]:
    """Per-file line counts of the text files at the base tip, and per-directory totals."""
    cwd = config.repo_path(db)
    out = git("grep", "-I", "-c", "", base, "--", cwd=cwd, check=False).stdout or ""
    counts: dict[str, int] = {}
    prefix = base + ":"
    for line in out.splitlines():
        name, _, num = line.rpartition(":")
        if name.startswith(prefix) and num.isdigit():
            counts[name[len(prefix) :]] = int(num)
    ranked = sorted(counts.items(), key=lambda x: (-x[1], x[0]))
    files = [{"path": p, "lines": n} for p, n in ranked]
    totals: dict[str, int] = {}
    for path, n in counts.items():
        parent = str(PurePosixPath(path).parent)
        totals[parent] = totals.get(parent, 0) + n
    dirs = [{"dir": d, "lines": n} for d, n in sorted(totals.items(), key=lambda x: (-x[1], x[0]))]
    return files, dirs


def _gate(lines: list[dict], db: str, start: datetime) -> dict:
    times = []
    for ln in lines:
        if ln.get("type") != "gate" or ln.get("repo") != db or ln.get("stage") != "merge":
            continue
        d = ln.get("duration_s")
        if journal.gate_scope(ln) == "full" and isinstance(d, int | float) and d >= 0:
            if _since(ln.get("start"), start):
                times.append(float(d))
    return {"count": len(times), "median_s": round(statistics.median(times)) if times else None}


def _flaky(lines: list[dict], db: str, start: datetime) -> list[dict]:
    found: dict[str, int] = {}
    for ln in lines:
        if ln.get("type") != "gate" or ln.get("repo") != db or ln.get("flaky") is not True:
            continue
        if ln.get("stage") != "rerun" or not _since(ln.get("start"), start):
            continue
        tests = ln.get("flaky_tests")
        for t in tests if isinstance(tests, list) else []:
            if isinstance(t, str):
                found[t] = found.get(t, 0) + 1
    ranked = sorted(found.items(), key=lambda x: (-x[1], x[0]))
    return [{"test": t[:200], "reruns": n} for t, n in ranked]


def _adrs(db: str, base: str, start: datetime) -> list[str]:
    out = (
        git(
            "log", base, f"--since={utc_z(start)}", "--name-only", "--format=", "--", "docs/adr",
            cwd=config.repo_path(db), check=False,
        ).stdout
        or ""
    )  # fmt: skip
    return sorted({ln for ln in out.splitlines() if ln.startswith("docs/adr/")})


def _decisions(s: dict, db: str, start: datetime) -> list[str]:
    rows = app_decisions.records(db)
    found = []
    for rid, entry in decisions.registry(s, db).items():
        row = rows.get(rid)
        if row and _since(entry.get("date"), start):
            found.append(
                (str(entry.get("date")), f"{rid} {' '.join(str(row.get('title') or '').split())}")
            )
    return [text for _, text in sorted(found)]


def prepare(s: dict, db: str, entry: dict, trigger: str, now: datetime) -> dict:
    """The input data of a review, read at the base tip (ADR-0164 Decision 4)."""
    start = review.period_start(entry, now)
    base = config.base_of(db)
    files, dirs = _files(db, base)
    lines = journal.read() if journal.enabled() else []
    everything = _rows(db, include_closed=True)
    debt = [
        {**_short(r), "label": lb}
        for r in everything
        if r.get("status") != "closed"
        for lb in DEBT_LABELS
        if lb in _labels(r)
    ]
    bugs = [
        _short(r)
        for r in everything
        if r.get("status") == "closed"
        and r.get("issue_type") == "bug"
        and _since(r.get("closed_at"), start)
    ]
    known = [
        _short(r)
        for r in everything
        if "structural-debt" in _labels(r)
        and (r.get("status") != "closed" or _since(r.get("closed_at"), start))
    ]
    return review.review_input(
        trigger=trigger,
        files=files,
        dirs=dirs,
        gate=_gate(lines, db, start),
        flaky=_flaky(lines, db, start),
        debt=debt,
        adrs=_adrs(db, base, start),
        decisions=_decisions(s, db, start),
        bugs=bugs,
        known=known,
    )


def _triggers(entry: dict, every: int | None) -> str:
    parts = []
    if every is not None and entry["changes"] >= every:
        parts.append(f"{entry['changes']} changes")
    parts += [r for r in entry["requests"] if r not in parts]
    return ", ".join(parts) or f"{entry['changes']} changes"


def _file_one(s: dict, db: str, cfg: dict) -> None:
    doc = statelock._read_state_doc("architecture-review")
    section = doc.get(SECTION)
    entry, _bad = review.read_entry(section.get(db) if isinstance(section, dict) else None)
    if not review.due(entry, cfg["every"], cfg["on"]):
        return
    if any(LABEL in _labels(r) for r in _rows(db, include_closed=False)):
        return
    now = journal.now()
    filed = utc_z(now)
    trigger = _triggers(entry, cfg["every"])
    data = prepare(s, db, entry, trigger, now)
    text = review.ticket_text(db, cfg["target"], review.input_block(data))
    tid = ensure_ticket(
        db,
        f"architecture-review:{db}:{filed}",
        review.ticket_title(db),
        text,
        [LABEL, "branch:docs", f"role:{cfg['role']}"],
        2,
        None,
        "task",
        create=bd_create,
    )
    if cfg["approval"] == "human":
        repo = tickets(s)
        repo.put(repo.ticket(db, tid).evolve(human_approval=LABEL))

    def apply(disk: dict) -> dict:
        sec = disk.get(SECTION)
        if not isinstance(sec, dict):
            sec = disk[SECTION] = {}
        cur, _ = review.read_entry(sec.get(db))
        # changes and requests that arrived while filing stay for the next review
        cur["changes"] = max(0, cur["changes"] - entry["changes"])
        cur["requests"] = [r for r in cur["requests"] if r not in entry["requests"]]
        sec[db] = review.reset(cur, tid, filed)
        return disk

    statelock._rewrite_state(apply, "architecture-review")
    log(f"{db}: architecture review: filed {tid} ({trigger})")


def file_reviews(s: dict) -> None:
    """File the review ticket of each repo whose review is due and has none open (REQ-698).

    Never raises (REQ-703): on an error the count and requests stay and the next pass retries.
    """
    try:
        dbs = [db for db in all_dbs() if _repo_on(db)]
    except Exception as ex:  # noqa: BLE001 - the filing never stops the loop
        log(f"architecture review failed: {type(ex).__name__}: {str(ex)[:200]}")
        return
    for db in dbs:
        try:
            cfg = config.architecture_review(C.repos[db])
            if cfg is not None:
                _file_one(s, db, cfg)
        except Exception as ex:  # noqa: BLE001 - the filing never stops the loop
            log(f"{db}: architecture review failed: {type(ex).__name__}: {str(ex)[:200]}")


def file_candidates(db: str, tid: str) -> list[str]:
    """File each stored finding of the merged review `tid` as a candidate (ADR-0164 Decision 7).

    Never raises (REQ-703). The filed ids are noted on the review ticket and the stored field
    is cleared; a finding whose ticket exists already (open or closed) is not filed again.
    """
    try:
        repo = tickets(state.load_state())
        record = repo.get(db, tid)
        found, _ = review.findings(thaw(record.structural_debt) if record else None)
        if not found:
            return []
        ids: list[str] = []
        for finding in found:
            try:
                ids.append(
                    ensure_ticket(
                        db,
                        review.candidate_key(db, finding["title"]),
                        finding["title"],
                        review.candidate_text(tid, finding),
                        ["openspec-candidate", "structural-debt"],
                        2,
                        None,
                        "task",
                        create=bd_create,
                    )
                )
            except Exception as ex:  # noqa: BLE001 - one finding never stops the others
                log(f"{db}: architecture review {tid}: candidate failed: {type(ex).__name__}")
        if not ids:
            return []

        # a fresh read: the filing above took time, the record may have moved on
        repo = tickets(state.load_state())
        fresh = repo.get(db, tid)
        if fresh is not None:
            repo.commit(fresh.evolve(structural_debt=None))
        try:
            notes_append(db, tid, "Structural debt candidates filed: " + ", ".join(ids))
        except Exception as ex:  # noqa: BLE001 - a failing note never fails the filing
            log(f"{db}: architecture review {tid}: note failed: {type(ex).__name__}")
        log(f"{db}: architecture review {tid}: filed {len(ids)} candidate(s)")
        return ids
    except Exception as ex:  # noqa: BLE001 - the filing never stops the loop
        log(f"{db}: architecture review {tid}: filing failed: {type(ex).__name__}")
        return []


def _on(cfg: config.Config) -> bool:
    return any(config.architecture_review(repo) is not None for repo in cfg.repos.values())


def _check(cfg: config.Config) -> list[str]:
    if cfg.general.get("journal", True) is False and _on(cfg):
        return ["architecture review has no gate trend data"]
    return []


hooks.register_feature(
    hooks.Feature(
        "architecture-review",
        since="0.62.0",
        keys=("repos.*.architecture_review.every", "repos.*.architecture_review.on"),
        docs="docs/guide/how/architecture-review.md",
        prompts=("architecture-review.md",),
        summary="a periodic architecture review of a repo against its target document",
        tunes=(
            "repos.*.architecture_review.role",
            "repos.*.architecture_review.target",
            "repos.*.architecture_review.approval",
        ),
        configured=_on,
        check=_check,
    ),
    module=__name__,
)
