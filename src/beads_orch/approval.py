"""Merge approval policy (ADR-0024): data classes, constants, path classifiers, display helpers.

Standard library only. The functions here are pure: no I/O, no processes, no agent output.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import subprocess
from collections.abc import Iterable
from dataclasses import asdict, dataclass

from .adapters.beads import tracker
from .adapters.beads.bd import all_issues, labels
from .core.approval import (
    _OBJECT_ID,
    FACTORS,
    SUMMARY_NO_TOOL,
    Decision,
    FileStat,
    InputsError,
    Mode,
    _count,
    _from_entry,
    _in_dir,
    _is_code,
    _is_manifest,
    _is_test,
    _norm_dir,
    _numstat,
    _plain,
    _seen,
    _valid,
)
from .platform.config import APPROVAL_DEFAULTS, GATE_STAGES, C, Config, base_of, repo_path
from .platform.hooks import Feature, register_feature
from .platform.util import clean_text, git, utc_z
from .store.tickets import tickets

# Skipped reasons that are not final: a later pass retries them once a summary role exists
# (and, for SUMMARY_NO_TOOL, once a tool of that role is not paused).
SUMMARY_RETRY_REASONS = ("no summary role configured", SUMMARY_NO_TOOL)
GIT_TIMEOUT = 60
WEIGHTS = {
    "labels": 40,
    "paths": 30,
    "contract-files": 25,
    "dependency-manifest": 20,
    "diff-size-lines": 25,
    "diff-size-max": 30,
    "review-rounds-each": 5,
    "review-rounds-max": 15,
    "send-backs-each": 10,
    "send-backs-max": 20,
    "flaky-gate": 10,
    "untested-code": 10,
}


@dataclass(frozen=True)
class Unit:
    db: str
    id: str  # the ticket, or the change's epic
    kind: str  # "ticket" | "change"
    branch: str  # the ticket's feature branch, or the change's integration branch
    tickets: tuple[str, ...]  # ticket: (id,); change: the epic, then its tickets (Decision 5)


@dataclass(frozen=True)
class Policy:
    threshold: int
    labels: tuple[str, ...]
    paths: tuple[str, ...]
    max_diff_lines: int
    # (rule, dir) for adr-dir, security-dir, schemas-dir; non-empty dirs only
    contract_dirs: tuple[tuple[str, str], ...]
    # "orch.toml", plus the loaded orch.toml's repo-relative path if inside the repo
    config_files: tuple[str, ...]
    # ("file", path) per [plugins] files entry, ("dir", path) for prompts_dir; repo-relative,
    # inside the repo only
    loaded: tuple[tuple[str, str], ...] = ()
    gate_definitions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Inputs:
    tip: str  # commit of refs/heads/<unit.branch>
    merge_base: str  # git merge-base of base and tip
    labels: frozenset[str]  # union over unit.tickets
    files: tuple[FileStat, ...]  # sorted by path
    review_rounds: int  # sum over unit.tickets
    sendbacks: int  # sum over unit.tickets
    flaky: bool  # any flaky_gates > 0 over unit.tickets
    seen_only: frozenset[str] = frozenset()  # seen names that no unit ticket carries in Beads now
    # (ticket, its sorted policy labels in Beads now), tickets without any omitted
    observed: tuple[tuple[str, tuple[str, ...]], ...] = ()


def mode(db: str, cfg: Config | None = None) -> Mode:
    """The repo's `require_approval` value: True, False or "policy"."""
    return (cfg or C).repos[db].get("require_approval", True)


def unguarded_definitions(cfg: Config, db: str) -> tuple[str, ...]:
    """Gate-definition globs of a repo whose `require_approval` is false (REQ-398)."""
    if mode(db, cfg) is not False:
        return ()
    return gate_definitions(cfg, db)


def gate_definitions(cfg: Config, db: str) -> tuple[str, ...]:
    """Globs of the files that define what the repo's gate backends run (ADR-0079 Decision 8)."""
    from .platform.hooks import GATE_BACKENDS

    names = {n for stage in (*GATE_STAGES, "release") for n in cfg.stage_backends(db, stage)}
    globs: set[str] = set()
    for name in names:
        cls = GATE_BACKENDS.get(name)
        globs.update(g for g in getattr(cls, "definition", ()) if isinstance(g, str) and g)
        extra = cfg.backend_options(db, name).get("definition", [])
        globs.update(g for g in extra if isinstance(g, str) and g)
    return tuple(sorted(globs))


def policy(db: str) -> Policy:
    """The policy of repo `db`, built only from the loaded configuration; reads no file."""
    cfg = APPROVAL_DEFAULTS | dict(C.repos[db].get("approval", {}))
    repo = C.repos[db]
    dirs = []
    for rule, name in (
        ("adr-dir", "adr_dir"),
        ("security-dir", "security_dir"),
        ("schemas-dir", "schemas_dir"),
    ):
        d = _norm_dir(str(repo.get(name) or ""))
        if d:
            dirs.append((rule, d))
    files = ["orch.toml"]
    try:
        rel = C.path.relative_to(repo_path(db)).as_posix()
    except ValueError:
        rel = None
    if rel and rel not in files:
        files.append(rel)
    root = repo_path(db).resolve()
    loaded: list[tuple[str, str]] = []
    entries = [("file", C.home / f) for f in C.plugins.get("files", []) if isinstance(f, str)]
    if C.prompts_dir is not None:
        entries.append(("dir", C.prompts_dir))
    for kind, path in entries:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        try:
            relative = resolved.relative_to(root).as_posix()
        except ValueError:
            continue
        entry = (kind, relative)
        if entry not in loaded:
            loaded.append(entry)
    return Policy(
        gate_definitions=gate_definitions(C, db),
        threshold=cfg["threshold"],
        labels=tuple(cfg["labels"]),
        paths=tuple(cfg["paths"]),
        max_diff_lines=cfg["max_diff_lines"],
        contract_dirs=tuple(dirs),
        config_files=tuple(files),
        loaded=tuple(loaded),
    )


def note_seen(s: dict, db: str, tid: str, names: Iterable[str]) -> bool:
    """Add the configured policy labels among `names` to the ticket's policy_labels_seen."""
    if mode(db) != "policy":
        return False
    wanted = set(names) & set(policy(db).labels)
    if not wanted:
        return False
    repo = tickets(s)
    rec = repo.ticket(db, tid)
    new = sorted(_seen(rec.extra) | wanted)
    cur = rec.extra.get("policy_labels_seen")
    if isinstance(cur, list | tuple) and list(cur) == new:
        return False
    repo.put(rec.evolve(extra={**rec.extra, "policy_labels_seen": new}))
    return True


def _git_out(db: str, reason: str, *args: str) -> str:
    try:
        r = git(*args, cwd=repo_path(db), check=False, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        raise InputsError(reason) from None
    if r.returncode:
        raise InputsError(reason)
    return r.stdout


def _tip(db: str, branch: str) -> str:
    """The commit of refs/heads/<branch>, or an InputsError."""
    tip = _git_out(
        db, f"branch {branch} not found", "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}"
    ).strip()
    if not _OBJECT_ID.match(tip):
        raise InputsError(f"branch {branch} not found")
    return tip


def inputs(db: str, unit: Unit, s: dict) -> Inputs:
    """Gather the decision inputs of ADR-0024 Decision 2 from orch's own data only."""
    base = base_of(db)
    tip = _tip(db, unit.branch)
    merge_base = _git_out(
        db, "git merge-base failed", "merge-base", f"refs/heads/{base}", tip
    ).strip()
    if not _OBJECT_ID.match(merge_base):
        raise InputsError("git merge-base failed")
    files = _numstat(
        _git_out(
            db,
            "git diff failed",
            "diff",
            "--numstat",
            "-z",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            merge_base,
            tip,
        )
    )
    per: dict[str, set[str]] = {}
    try:
        if unit.kind == "ticket":
            d = tracker(db).get(unit.id)
            if not isinstance(d, dict):
                raise RuntimeError("bd show returned no issue")
            per[unit.id] = {n for n in labels(d) if isinstance(n, str)}
        else:
            ids = set(unit.tickets)
            rows = [r for r in all_issues(db) if r.get("id") in ids]
            if {r.get("id") for r in rows} != ids:
                raise RuntimeError("bd list --all lacks a ticket of the unit")
            for row in rows:
                per.setdefault(row["id"], set()).update(
                    n for n in labels(row) if isinstance(n, str)
                )
    except (
        OSError,
        subprocess.TimeoutExpired,
        subprocess.CalledProcessError,
        RuntimeError,
        json.JSONDecodeError,
    ):
        raise InputsError("bd failed") from None
    repo = tickets(s)
    entries = []
    seen_names: set[str] = set()
    for tid in unit.tickets:
        r = repo.get(db, tid)
        entries.append(
            {
                n: getattr(r, n)
                for n in ("review_rounds", "sendbacks", "conflict_sendbacks", "flaky_gates")
            }
            if r
            else {}
        )
        seen_names |= _seen(r.extra) if r else frozenset()
    beads_names = set().union(*per.values())
    wanted = set(policy(db).labels)
    observed = tuple(
        (t, names) for t in unit.tickets if (names := tuple(sorted(per.get(t, set()) & wanted)))
    )
    return Inputs(
        tip=tip,
        merge_base=merge_base,
        labels=frozenset(beads_names | seen_names),
        files=files,
        review_rounds=sum(_count(e, "review_rounds") for e in entries),
        sendbacks=sum(_count(e, "sendbacks") + _count(e, "conflict_sendbacks") for e in entries),
        flaky=any(_count(e, "flaky_gates") > 0 for e in entries),
        seen_only=frozenset(seen_names - beads_names),
        observed=observed,
    )


def clean(text: str) -> str:
    """Make text safe for a terminal: keep newlines, tabs become spaces, drop CR, mask the rest."""
    return clean_text(text)


def decision_text(entry: dict) -> str:
    """One display line for a stored decision entry (ADR-0024 Decision 7)."""
    error = entry.get("error")
    if error:
        e = clean(str(error))
        return f"score unavailable ({e}); rules: inputs-unavailable:{e}"
    rules = ", ".join(clean(str(r)) for r in entry.get("rules") or ()) or "none"
    text = f"score {entry.get('score')}/{entry.get('threshold')}; rules: {rules}"
    top = [f"{clean(str(n))} {p}" for n, p in (entry.get("contributions") or ())[:3]]
    if top:
        text += "; top: " + ", ".join(top)
    return text


def decide(inputs: Inputs, cfg: Policy) -> Decision:
    """The rules and the risk score of ADR-0024 Decision 2. Pure: reads only its arguments.

    Rule strings are built from configuration values only, never from a path of the diff.
    """
    paths = [f.path for f in inputs.files]
    total = sum(f.lines for f in inputs.files)
    rules: list[str] = []
    matched_labels = sorted(n for n in set(cfg.labels) if n in inputs.labels)
    rules += [
        f"label:{n} (seen)" if n in inputs.seen_only else f"label:{n}" for n in matched_labels
    ]
    matched_patterns = [p for p in cfg.paths if any(fnmatch.fnmatchcase(path, p) for path in paths)]
    rules += [f"path:{p}" for p in matched_patterns]
    if total > cfg.max_diff_lines:
        rules.append(f"diff-size:{total}>{cfg.max_diff_lines}")
    contract = False
    for rule, d in cfg.contract_dirs:
        if any(_in_dir(path, d) for path in paths):
            rules.append(f"{rule}:{_norm_dir(d)}")
            contract = True
    for entry in cfg.config_files:
        if entry in paths:
            rules.append(f"orch-toml:{entry}")
            contract = True
    for kind, p in cfg.loaded:
        matched = (kind == "file" and p in paths) or (
            kind == "dir" and any(_in_dir(path, p) for path in paths)
        )
        rule = f"loaded-file:{p}"
        if matched and rule not in rules:
            rules.append(rule)
            contract = True
    for glob in cfg.gate_definitions:
        if any(fnmatch.fnmatchcase(path, glob) for path in paths):
            rules.append(f"gate-definition:{glob}")
            contract = True
    w = WEIGHTS
    points = {
        "labels": w["labels"] if matched_labels else 0,
        "paths": w["paths"] if matched_patterns else 0,
        "contract-files": w["contract-files"] if contract else 0,
        "dependency-manifest": w["dependency-manifest"] if any(map(_is_manifest, paths)) else 0,
        "diff-size": min(w["diff-size-max"], total // w["diff-size-lines"]),
        "review-rounds": min(
            w["review-rounds-max"], w["review-rounds-each"] * inputs.review_rounds
        ),
        "send-backs": min(w["send-backs-max"], w["send-backs-each"] * inputs.sendbacks),
        "flaky-gate": w["flaky-gate"] if inputs.flaky else 0,
        "untested-code": (
            w["untested-code"] if any(map(_is_code, paths)) and not any(map(_is_test, paths)) else 0
        ),
    }
    score = sum(points.values())
    contributions = sorted(
        ((n, p) for n, p in points.items() if p > 0),
        key=lambda c: (-c[1], FACTORS.index(c[0])),
    )
    return Decision(
        human=bool(rules) or score >= cfg.threshold,
        score=score,
        threshold=cfg.threshold,
        rules=tuple(rules),
        contributions=tuple(contributions),
    )


def fingerprint(tip: str, cfg: Policy) -> dict:
    """What a stored decision was made for: the branch tip and the policy in force."""
    data = asdict(cfg)
    if not data["gate_definitions"]:
        del data["gate_definitions"]  # keeps stored decisions of repos without definitions valid
    blob = json.dumps(data, sort_keys=True).encode()
    return {"tip": tip, "config": hashlib.sha256(blob).hexdigest()[:16]}


def forced(s: dict, db: str, tid: str) -> str | None:
    """The ticket entry's `human_approval` (a pipeline hold) when it is a non-empty str."""
    r = tickets(s).get(db, tid)
    v = r.human_approval if r else None
    return v if isinstance(v, str) and v else None


def stored(s: dict, db: str, tid: str) -> dict | None:
    """The unit's stored decision entry if it has the shape of ADR-0024 Decision 6, else None."""
    r = tickets(s).get(db, tid)
    a = _plain(r.approval) if r else None
    return a if _valid(a) else None


def summary_retry_due(sm: dict) -> bool:
    """True if a stored summary still has to run: pending, or skipped for a reason that a
    configured summary role or a recovered provider can resolve (ADR-0024 Decision 4)."""
    if sm.get("status") == "pending":
        return True
    return (
        sm.get("status") == "skipped"
        and sm.get("reason") in SUMMARY_RETRY_REASONS
        and "summary" in C.roles
    )


def _to_entry(d: Decision, fp: dict) -> dict:
    return {
        "v": 1,
        "human": d.human,
        "score": d.score,
        "threshold": d.threshold,
        "rules": list(d.rules),
        "contributions": [[n, p] for n, p in d.contributions],
        "fingerprint": fp,
        "decided_at": utc_z(),
        "error": d.error,
    }


def _store(s: dict, db: str, tid: str, entry: dict) -> None:
    repo = tickets(s)
    repo.put(repo.ticket(db, tid).evolve(approval=entry))


def evaluate(db: str, unit: Unit, s: dict, *, sticky: bool = False) -> tuple[Decision | None, bool]:
    """The decision for `unit` (ADR-0024 Decision 3) and whether it is new. Never raises.

    A stored decision is reused by fingerprint only when it is human; an automatic one is
    always recomputed, so a forged state.json can only make the outcome stricter (REQ-129 c).
    """
    if mode(db) != "policy":
        return None, False
    entry = stored(s, db, unit.id)
    if sticky and entry and entry["human"] is True:
        return _from_entry(entry), False
    cfg = policy(db)
    tip = ""
    try:
        tip = _tip(db, unit.branch)
        if (
            entry
            and entry["human"] is True
            and not entry["error"]  # an input error is retried; step 5 keeps it from re-logging
            and entry["fingerprint"] == fingerprint(tip, cfg)
        ):
            return _from_entry(entry), False
        inp = inputs(db, unit, s)
        tip = inp.tip
        d = decide(inp, cfg)
    except InputsError as e:
        reason = str(e)
        d = Decision(True, None, cfg.threshold, (f"inputs-unavailable:{reason}",), (), reason)
        fp = fingerprint(tip, cfg)
        if (
            entry
            and entry["human"] is True
            and entry["error"] == reason
            and (entry["fingerprint"] == fp)
        ):
            return d, False
        _store(s, db, unit.id, _to_entry(d, fingerprint(tip, cfg)))
        return d, True
    for t, names in inp.observed:
        note_seen(s, db, t, names)
    fp = fingerprint(tip, cfg)
    same = (
        bool(entry)
        and entry is not None
        and entry["human"] is False
        and not d.human
        and entry["score"] == d.score
    )
    if not same or entry is None or entry["fingerprint"] != fp:
        _store(s, db, unit.id, _to_entry(d, fp))
    return d, not same


def needs_human_approval(db: str, unit: Unit, s: dict) -> bool:
    """The bool view of `evaluate`: mode true, mode false, else the decision's `human`."""
    m = mode(db)
    if m != "policy":
        return bool(m)
    d, _ = evaluate(db, unit, s)
    return d is not None and d.human


register_feature(
    Feature(
        "merge-approval",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/merge-approval.md",
        summary="a unit merges only after human approval, unless the repo's rules say otherwise",
        default_on=True,
        tunes=("repos.*.require_approval", "repos.*.approval"),
        commands=("approve", "pending"),
        prompts=("summary.md",),
    ),
    module=__name__,
)
