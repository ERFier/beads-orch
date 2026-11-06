"""Command line: `orch <command>`."""

from __future__ import annotations

import argparse
import contextlib
import csv
import getpass
import io
import json
import math
import os
import re
import shutil
import signal
import stat
import string
import subprocess
import sys
import tempfile
import time
import tomllib
import uuid
import weakref
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from . import (
    __version__,
    approval,
    candidates,
    containers,  # noqa: F401 -- importing it registers the container-engine feature
    decisions,
    doctor,
    flow,
    flowdef,
    flowrender,
    hooks,
    journal,
    kinds,
    openspec,
    pipeline,
    progress,
    secrets,
    skills,
    slots,
    speckit,
    specs,
    strategies,
    util,
)
from .adapters.beads import tracker
from .beads import (
    RELEASE_AFTER_KEY,
    bd_create,
    change_value_ok,
    closed_with_labels,
    dep_add,
    ensure_ticket,
    find_backlog,
    find_db,
    has_label,
    issue,
    key_part,
    label_rm,
    labels,
    metadata_support,
    open_descendants,
    open_issues,
    read_back_metadata,
    role_of,
    set_metadata,
    unset_metadata,
)
from .config import (
    AGENT_ANSWERERS,
    CONFIG_NAME,
    C,
    ConfigError,
    all_dbs,
    base_of,
    find_config,
    is_system_level,
    key,
    own_agent_workspace,
    repo_path,
    root_of,
    tool_model,
    tool_strategy,
)
from .flow import check_change_name, one_line
from .gitops import (
    _ID_OK,  # the ticket id rule of ADR-0021 Decision 4 (REQ-107 (a))
    approval_branch,
    approval_tip,
    change_epic,
    integration_branch,
    paths_text,
    ticket_base,
)
from .hooks import load_plugins
from .kinds import claim_deferred, complete_ask, set_notify_deferred
from .notify import event as notify_event
from .state import (
    QUESTION_ROUTE_AT,
    approval_of,
    clean_reason,
    dispatch_pause,
    load_state,
    log,
    pause_end,
    pause_entries,
    q_all,
    q_by_any_id,
    q_display,
    q_format,
    q_open_for,
    q_save,
    questions_since_replan,
    record_answer,
    reusable_answer,
    runs,
    save_state,
)
from .store.changes import changes as change_repo
from .store.tickets import tickets as ticket_repo
from .util import git, parse_time, utc_z

if TYPE_CHECKING:
    from .layers import Selection


def agent_db(a):
    db = getattr(a, "db", None) or os.environ.get("ORCH_DB")
    if not db and getattr(a, "blocks", None):
        db = find_db(a.blocks)
    if not db and getattr(a, "from_", None):
        db = find_db(a.from_)
    if db not in C.repos:
        sys.exit("Unknown database. Pass --db <repo> (set automatically in dispatcher runs).")
    return db


def toml_str(value: str) -> str:
    """Render value as a quoted TOML basic string.

    Escapes backslash and double-quote; rejects control characters.
    Returns the value including its surrounding double quotes.
    """
    for c in value:
        if ord(c) < 0x20 or ord(c) == 0x7F:
            raise ValueError(f"Control character in value: {value!r}")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return '"' + escaped + '"'


def detect_base_branch(cwd: Path) -> tuple[str, bool]:
    """Return (branch, detected). detected=False means the main fallback was used."""
    for name in ("develop", "main", "master"):
        r = git("rev-parse", "--verify", "--quiet", f"refs/heads/{name}", cwd=cwd, check=False)
        if r.returncode == 0:
            return (name, True)
    r = git("symbolic-ref", "--short", "-q", "HEAD", cwd=cwd, check=False)
    if r.returncode == 0 and r.stdout.strip():
        rh = git("rev-parse", "--verify", "HEAD", cwd=cwd, check=False)
        if rh.returncode == 0:
            return (r.stdout.strip(), True)
    return ("main", False)


def detect_gate(cwd: Path) -> tuple[str, bool]:
    """Return (test_command, detected). detected=False means no marker matched."""
    pyproject = cwd / "pyproject.toml"
    if pyproject.exists() and "ruff" in pyproject.read_text(encoding="utf-8"):
        return ("ruff check . && ruff format --check . && pytest", True)
    if (cwd / ".pre-commit-config.yaml").exists():
        return ("pre-commit run --all-files", True)
    if _npm_test_script(cwd / "package.json"):
        return ("npm test", True)
    if (cwd / "go.mod").exists():
        return ("go test ./...", True)
    if (cwd / "Cargo.toml").exists():
        return ("cargo test", True)
    if (cwd / "pom.xml").exists():
        return ("mvn -B test", True)
    if (cwd / "build.gradle").exists() or (cwd / "build.gradle.kts").exists():
        return ("./gradlew test" if (cwd / "gradlew").exists() else "gradle test", True)
    if pyproject.exists():
        return ("pytest", True)
    return ("", False)


def _npm_test_script(path: Path) -> bool:
    """Return whether a bounded package.json contains a usable scripts.test entry."""
    try:
        if not path.is_file() or path.stat().st_size > 1_048_576:
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return False
        scripts = data.get("scripts")
        if not isinstance(scripts, dict):
            return False
        test_script = scripts.get("test")
        return (
            isinstance(test_script, str)
            and bool(test_script.strip())
            and "no test specified" not in test_script
        )
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return False


_SPEC_GLOB_DIR = "specs"
_DECISION_SOURCES = (
    "docs/adr",
    "doc/adr",
    "adr",
    "docs/decisions",
    "decisions",
    "docs/decisions.md",
    "DECISIONS.md",
)


def detect_inventory(cwd: Path) -> dict:
    """Return what `orch init` detects in cwd; writes nothing, starts no process but git."""
    base, base_ok = detect_base_branch(cwd)
    gate, gate_ok = detect_gate(cwd)
    spec_formats: list[str] = []
    if (cwd / "openspec").is_dir():
        spec_formats.append("openspec")
    specs_dir = cwd / _SPEC_GLOB_DIR
    if (cwd / ".specify").is_dir() or (
        specs_dir.is_dir() and any(d.joinpath("spec.md").is_file() for d in specs_dir.iterdir())
    ):
        spec_formats.append("speckit")
    programs = sorted(
        {s.probe_program for s in hooks.STRATEGIES.values() if s.probe_program is not None}
    )
    return {
        "base_branch": {"value": base, "detected": base_ok},
        "test_command": {"value": gate, "detected": gate_ok},
        "beads": (cwd / ".beads").is_dir(),
        "spec_formats": spec_formats,
        "decision_sources": [d for d in _DECISION_SOURCES if (cwd / d).exists()],
        "agent_programs": {p: util.program_path(p) is not None for p in programs},
    }


def cmd_init(a):
    detect, as_json = getattr(a, "detect", False), getattr(a, "json", False)
    if detect and as_json:
        print(json.dumps(detect_inventory(Path.cwd()), indent=2))
        return
    if detect or as_json:
        print("orch init: --detect and --json go together", file=sys.stderr)
        raise SystemExit(2)
    target = Path.cwd() / CONFIG_NAME
    if target.exists() and not a.force:
        sys.exit(f"{target} exists; use --force to overwrite.")

    def _read_template(name: str) -> str:
        return resources.files("beads_orch").joinpath("templates", name).read_text(encoding="utf-8")

    if getattr(a, "workspace", False):
        target.write_text(_read_template("orch-workspace.toml"), encoding="utf-8")
    else:
        name = Path.cwd().name
        base, base_ok = detect_base_branch(Path.cwd())
        gate, gate_ok = detect_gate(Path.cwd())
        tmpl = string.Template(_read_template("orch.toml"))
        target.write_text(
            tmpl.substitute(
                repo=toml_str(name), base_branch=toml_str(base), test_command=toml_str(gate)
            ),
            encoding="utf-8",
        )
    gi = Path.cwd() / ".gitignore"
    lines = gi.read_text(encoding="utf-8").splitlines() if gi.exists() else []
    if ".orchestra/" not in lines:
        gi.write_text("\n".join([*lines, ".orchestra/"]) + "\n", encoding="utf-8")
    if getattr(a, "workspace", False):
        print(
            f"Wrote {target} (multi-repo workspace template)."
            " Edit [workspace] and [repos], then run `bd init` in every repo."
        )
    else:
        print(f"Initialised {name!r} as a single-repo workspace.")
        print(f"  base_branch:  {base}")
        print(f"  test_command: {gate or '(not detected)'}")
        if not base_ok:
            print(f"Warning: could not detect the base branch, using {base!r}.")
        if not gate_ok:
            print("Hint: set test_command in orch.toml.")
        else:
            print(
                "Hint: write JUnit XML into $ORCH_GATE_REPORT for orch metrics --tests "
                'and test budgets; see docs/extending.md "Gates in other languages".'
            )
        print("Tip: for a multi-repo workspace, use `orch init --workspace`.")


def cmd_run(a):
    from .loop import run

    run(once=a.once, max_tickets=a.max)


def cmd_plan(a):
    text = Path(a.file).read_text(encoding="utf-8") if a.file else a.text
    db = a.repo or C.system
    if db not in C.repos:
        sys.exit(f"Unknown repo {db!r}.")
    role = "system-plan" if is_system_level(db) else "plan"
    folder = a.spec or (f"openspec/changes/{a.change}" if a.change else None)
    if not folder:
        if not text.strip():
            sys.exit("Give a description, --file, --spec or --change.")
        print(
            bd_create(db, f"Plan: {text.strip().splitlines()[0][:66]}", text, [f"role:{role}"], 1)
        )
        return
    st = load_state()
    try:
        tid = specs.plan_change(st, db, folder, intro=text.strip())
    except specs.PlanError as e:
        sys.exit(str(e))
    save_state(st)
    print(tid)


def cmd_spec_context(a):
    """Print the agent context of a repo: a Spec Kit constitution or an OpenSpec config.yaml."""
    repo = a.repo or C.system
    if repo not in C.repos:
        print(f"spec-context: unknown repo {one_line(repo, 64)!r}", file=sys.stderr)
        return 2
    write = getattr(a, "write", False)
    if write and a.format == "speckit":
        print(
            "spec-context: --write is for --format openspec; write a Spec Kit constitution "
            "with /speckit.constitution",
            file=sys.stderr,
        )
        return 2
    text = speckit.constitution(repo) if a.format == "speckit" else openspec.config_text(repo)
    if not write:
        print(text, end="")
        return 0
    target = repo_path(repo) / "openspec" / "config.yaml"
    try:
        old = target.read_text(encoding="utf-8") if target.exists() else None
        merged = openspec.merge_config(old, text, bool(getattr(a, "force", False)))
    except (ValueError, OSError) as e:
        print(f"spec-context: {e}", file=sys.stderr)
        return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".config.yaml.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(merged)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    print(target)
    return 0


def cmd_spec_constitution(a):
    print(
        "orch: spec-constitution is deprecated, use spec-context --format speckit", file=sys.stderr
    )
    a.format = "speckit"
    return cmd_spec_context(a)


def _plain(value):
    """A record value as plain dicts and lists, the shape agent-facing readers expect."""
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _defer_notification(db, tid, blocked) -> bool:
    """True for a question that may route its work ticket to a replan; reads state only."""
    if C.roles.get(role_of(blocked) or "", {}).get("kind") != "work":
        return False
    try:
        rec = ticket_repo(load_state()).get(db, tid)
        st = {"questions_at_replan": rec.questions_at_replan} if rec is not None else None
    except (OSError, ValueError, RuntimeError):
        st = None
    return questions_since_replan(db, tid, st) + 1 >= QUESTION_ROUTE_AT


def _reuse_answer(q, earlier, blocked):
    """Answer a literal repeat from the earlier answer and tell the agent to continue."""
    q["reused_from"] = earlier["id"]
    q["id"] = ensure_ticket(
        q["db"],
        f"question-reuse:{q['db']}:{q['blocks']}:{earlier['id']}",
        f"Question: {q['question'][:60]}",
        q_format({**q, "id": "new"}),
        ["question"],
        blocked.get("priority", 2),
        root_of(q["blocks"]),
        create=bd_create,
        closed_ok=False,
    )
    q_save(q)
    record_answer(q, f"same as {earlier['id']}: {earlier['answer']}", by="orch")
    log(f"{q['id']}: repeats {earlier['id']} on {q['blocks']}, answered from it")
    text = one_line(" ".join(str(earlier["answer"]).split()), 500)
    print(
        f"Question {q['id']} repeats {earlier['id']}, already answered: {text}. "
        "Continue with this answer; do not ask it again."
    )


def cmd_ask(a):
    db = agent_db(a)
    blocked = issue(db, a.blocks)
    options = dict(o.split("=", 1) for o in a.option)
    q = {
        "id": None,
        "db": db,
        "blocks": a.blocks,
        "question": a.question,
        "context": a.context,
        "options": {k.strip().upper(): v.strip() for k, v in options.items()},
        "suggest": a.suggest,
        "answerer": a.answerer,
        "asked_for": a.answerer,
        "asked_at": time.strftime("%Y-%m-%d %H:%M"),
        "answer": None,
        "mirror": None,
    }
    same = ("db", "blocks", "question", "context", "options", "suggest")
    for old in q_open_for(db, a.blocks):
        if all(old.get(k) == q[k] for k in same) and (
            old.get("asked_for", old["answerer"]) == a.answerer
        ):
            complete_ask(old, blocked)  # a replay finishes a cut-off ask
            print(f"Question {old['id']} created. Stop working now.")  # idempotent replay
            return
    triage = C.roles.get(role_of(blocked) or "", {}).get("question_triage") or None
    if triage:
        earlier = reusable_answer(db, a.blocks, a.question)
        if earlier:
            _reuse_answer(q, earlier, blocked)
            return
    answerer = "opus" if a.answerer == "system" and db == C.system else a.answerer
    lbl = {
        "opus": "role:answer-system" if is_system_level(db) else "role:answer-opus",
        "human": "answer:human",
        "system": "answer:system",
    }[answerer]
    deferred = answerer == "human" and _defer_notification(db, a.blocks, blocked)
    if triage and answerer == "human":
        q["triage_role"] = triage
        if not deferred:  # triage instead of the human (Decision 3)
            lbl = f"role:{triage}"
            q["answerer"] = answerer = "opus"
    desc = q_format({**q, "id": "new"})
    canon = json.dumps(
        {
            k: (dict(sorted(v.items())) if k == "options" else v)
            for k, v in {**{k: q[k] for k in same}, "answerer": a.answerer}.items()
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    q["id"] = ensure_ticket(
        db,
        f"question:{db}:{a.blocks}:{key_part(canon)}",
        f"Question: {a.question[:60]}",
        desc,
        ["question", lbl],
        blocked.get("priority", 2),
        root_of(a.blocks),
        create=bd_create,
        closed_ok=False,
    )
    if answerer == "human":  # released by the loop if the ask is cut off before the notify
        set_notify_deferred(q, True)  # saves the question under the state lock
    else:
        q_save(q)  # answerable from here on, even if the later steps are cut off
    complete_ask(q, blocked)
    if q.get("triage_role") and answerer == "opus":
        log(f"{q['id']}: question for the human on {a.blocks} triaged to {q['triage_role']}")
    if answerer == "human" and not deferred:
        if claim_deferred(q) is not None:  # the loop may have released it already
            notify_event(
                "question",
                q_display(q),
                db=q["db"],
                subject=key(q["db"], q["blocks"]),
            )
    print(f"Question {q['id']} created. Stop working now.")


BACKLOG_AFFECTS = ("adr", "architecture", "setting", "contract")
BACKLOG_MAX_FILES = 20


def backlog_fields(
    files: Sequence[str] | None, affects: Sequence[str] | None
) -> tuple[list[str], list[str]]:
    """Check the `files` and `affects` of a finding (REQ-504); ValueError names the field."""
    fl = list(files or [])
    if len(fl) > BACKLOG_MAX_FILES:
        raise ValueError(f"files: at most {BACKLOG_MAX_FILES} paths, got {len(fl)}")
    for f in fl:
        if not f or not f.isprintable() or any(c.isspace() for c in f):
            raise ValueError("files: a path is empty or has whitespace or unprintable characters")
        if f.startswith("-"):
            raise ValueError("files: a path may not start with '-'")
        if f.startswith(("/", "\\")) or (len(f) > 1 and f[1] == ":"):
            raise ValueError("files: a path must be repo-relative, not absolute")
        if ".." in f.replace("\\", "/").split("/"):
            raise ValueError("files: a path may not contain a '..' segment")
    af: list[str] = []
    for w in affects or []:
        if w not in BACKLOG_AFFECTS:
            raise ValueError(f"affects: unknown word; allowed: {', '.join(BACKLOG_AFFECTS)}")
        if w not in af:
            af.append(w)
    return fl, af


def cmd_backlog(a):
    try:
        files, affects = backlog_fields(getattr(a, "files", None), getattr(a, "affects", None))
    except ValueError as e:
        print(f"orch backlog: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    db = agent_db(a)
    extra = ""
    if files:
        extra += "\n\nFiles: " + ", ".join(files)
    if affects:
        extra += ("\n" if files else "\n\n") + "Affects: " + ", ".join(affects)
    desc = a.details + extra + (f"\n\nFound while working on {a.from_}." if a.from_ else "")
    title = a.title[:72]
    marker = f"Found while working on {a.from_}." if a.from_ else None

    def earlier() -> str | None:  # a finding filed before findings carried an orch-key
        for x in find_backlog(db, title):
            xdesc = x.get("description", "") or ""
            if (marker is None and "Found while working on " not in xdesc) or (
                marker is not None and marker in xdesc
            ):
                return str(x["id"])
        return None

    nid = ensure_ticket(  # idempotent: the finding already exists
        db,
        f"backlog:{a.from_ or ''}:{key_part(title)}",
        title,
        desc,
        ["backlog"],
        4,
        None,
        a.type,
        create=bd_create,
        closed_ok=False,
        legacy=earlier,
    )
    if a.from_ and not any(  # non-blocking link: "found this while working on X"
        isinstance(d, dict)
        and d.get("id") == a.from_
        and d.get("dependency_type") == "discovered-from"
        for d in issue(db, nid).get("dependencies") or []
    ):
        dep_add(db, nid, a.from_, "discovered-from")  # also repairs a cut-off earlier run
    print(nid)


def cmd_ids(a: argparse.Namespace) -> None:
    from . import gitops, state

    cmd = "orch-agent ids" if getattr(a, "owner", None) else "orch ids"
    prefix, count = a.prefix, a.count
    if not state.ID_PREFIX_RE.fullmatch(prefix):
        print(
            f"{cmd}: invalid prefix {one_line(prefix, 20)!r}: "
            "use 1–8 capital letters and an optional -",
            file=sys.stderr,
        )
        raise SystemExit(2)
    digits = count.lstrip("0")
    if not (
        count.isascii() and count.isdigit() and len(digits) <= 2 and 1 <= int(digits or "0") <= 20
    ):
        print(f"{cmd}: --count must be an integer from 1 to 20", file=sys.stderr)
        raise SystemExit(2)
    repo = getattr(a, "repo", None)
    if repo is None and len(C.repos) == 1:
        repo = next(iter(C.repos))
    elif repo is None:
        print(f"{cmd}: --repo is needed in a workspace with several repos", file=sys.stderr)
        raise SystemExit(2)
    if repo not in C.repos:
        print(f"{cmd}: unknown repo {one_line(repo, 64)!r}", file=sys.stderr)
        raise SystemExit(2)
    owner = getattr(a, "owner", None) or "human"
    try:
        per_ref = gitops.id_scan(repo, prefix)
        found = set().union(*per_ref.values())
        base_found = per_ref.get(f"refs/heads/{base_of(repo)}", set())
        ids = state.reserve_ids(
            repo,
            prefix,
            int(count),
            owner,
            found,
            base_found,
            journal.iso(datetime.now(UTC)),
        )
    except ValueError as e:
        print(f"{cmd}: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    except (RuntimeError, TimeoutError) as e:
        print(f"{cmd}: {e}", file=sys.stderr)
        raise SystemExit(1) from None
    for i in ids:
        print(i)


def cmd_decisions(a: argparse.Namespace) -> int:
    if a.repo not in C.repos:
        print(f"orch decisions: unknown repo {one_line(a.repo, 64)!r}", file=sys.stderr)
        return 2
    s = load_state()
    try:
        if a.action == "list":
            for line in decisions.list_lines(s, a.repo):
                print(line)
            return 0
        if a.action == "import":
            try:
                code = decisions.import_entries(
                    s, a.repo, decisions.entries(Path(a.path)), a.only, a.dry_run, a.path
                )
            finally:
                if not a.dry_run:
                    save_state(s)
        elif a.action == "retire":
            try:
                code = decisions.retire(s, a.repo, a.ids, a.by, a.reason)
            finally:
                save_state(s)
        else:
            code = decisions.accept(s, a.repo, a.ids)
            save_state(s)
        return code
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"orch decisions: {one_line(error, 200)}", file=sys.stderr)
        return 1


def _triaged_answered(questions: list[dict]) -> list[dict]:
    """Answered questions that triage or reuse answered without the human, newest first."""
    qs = [
        q
        for q in questions
        if q.get("answer")
        and (q.get("triage_role") or q.get("reused_from"))
        and q.get("answered_by") != "human"
    ]
    return sorted(
        qs,
        key=lambda q: (str(q.get("answered_at") or ""), str(q.get("asked_at") or "")),
        reverse=True,
    )


def _triaged_text(q: dict) -> str:
    """q_display of a question plus its cleaned answer line."""
    return (
        f"{q_display(q)}\n  Answer ({one_line(q.get('answered_by'), 64)}, "
        f"{one_line(q.get('answered_at'), 32)}): {one_line(q.get('answer'), 500)}"
    )


def cmd_questions(a):
    if a.triaged:
        print(
            "\n\n".join(_triaged_text(q) for q in _triaged_answered(q_all()))
            or "No triaged questions."
        )
        return
    open_qs = [q for q in q_all() if not q.get("answer")]
    qs = [q for q in open_qs if a.all or q.get("answerer") == "human"]
    text = "\n\n".join(q_display(q) for q in qs)
    agents = 0 if a.all else sum(1 for q in open_qs if q.get("answerer") in AGENT_ANSWERERS)
    if agents:
        line = f"{agents} waiting for an answer agent (orch questions --all lists them)"
        text = f"{text}\n\n{line}" if text else line
    print(text or "No open questions.")


def cmd_answer(a):
    q = q_by_any_id(a.qid)
    if not q:
        sys.exit(
            f"No question {a.qid}. If it is a question ticket without a question file "
            "(an ask cut off early), answer in the ticket it blocks and close the question ticket."
        )
    if q.get("answer"):
        sys.exit(f"{a.qid} is already answered: {q['answer']}")
    record_answer(q, a.answer, "human", note=a.note, general=a.general)


def _approved_text(ap: dict) -> str:
    """The approval line of `orch status` and `orch pending` (ADR-0030 Decision 6)."""
    return (
        f"approved by {one_line(ap['by'], 64)} at {one_line(ap['at'], 64)} "
        f"(tip {ap['tip'][:12]}), merges at the next pass of orch run"
    )


def _ready_marker(db: str, x: dict, s: dict) -> tuple[bool, str, str | None]:
    """Whether a ready-to-merge ticket needs a human approval now, its marker, and the tip.

    Read only, the same decision as the merge (gitops.merge_or_hold, hold_for_approval and the
    merge queue): a change member merges into its change branch without approval; a change
    epic and a base-branch ticket follow the repo's require_approval mode, a pipeline hold and
    the stored decision (ADR-0024). Nothing is computed or stored here.
    """
    tid = x["id"]
    try:
        tip = approval_tip(db, tid, x, s)
    except (ConfigError, OSError, subprocess.SubprocessError):
        tip = None
    if has_label(db, x, "needs-human"):
        # A merge hold: the merge queue skips the row for every target until
        # `orch approve` clears the label, whatever the approval mode says.
        return True, f"needs your approval → orch approve {one_line(approval.clean(tid), 80)}", tip
    if change_epic(db, tid, s) is None:
        target = ticket_base(db, x, s)
        if target != base_of(db):
            branch = one_line(approval.clean(target), 200)
            return False, f"no approval needed: merges into its change branch {branch}", tip
    ap = approval_of(s, db, tid)
    if ap is not None and tip is not None and ap["tip"] == tip:
        by = one_line(approval.clean(ap["by"]), 64)
        return False, f"approved by {by} (tip {tip[:12]}), waiting for the merge queue", tip
    need = f"needs your approval → orch approve {one_line(approval.clean(tid), 80)}"
    mode = approval.mode(db)
    if approval.forced(s, db, tid) or mode is True:
        return True, need, tip
    if mode is False:
        return False, "no approval needed (approval is off for this repo)", tip
    entry = approval.stored(s, db, tid)
    if entry is None or tip is None:
        return False, "not decided yet", tip
    try:
        current = entry["fingerprint"] == approval.fingerprint(tip, approval.policy(db))
    except (ConfigError, OSError, subprocess.SubprocessError):
        current = False
    if not current:
        # Stale: the merge queue recomputes this decision, so no outcome is shown yet.
        return False, "not decided yet", tip
    if entry["human"] is True:
        return True, need, tip
    return (
        False,
        f"no approval needed (policy score {entry['score']}/{entry['threshold']}, "
        "below the threshold)",
        tip,
    )


_MARKER_CACHE: dict[tuple[str, str], tuple[bool, str, str | None]] | None = None


def _marker_once(db: str, x: dict, s: dict) -> tuple[bool, str, str | None]:
    """`_ready_marker`, computed once per (db, ticket) while a command holds the cache."""
    if _MARKER_CACHE is None:
        return _ready_marker(db, x, s)
    key = (db, x["id"])
    if key not in _MARKER_CACHE:
        _MARKER_CACHE[key] = _ready_marker(db, x, s)
    return _MARKER_CACHE[key]


def _summary_lines(s: dict, db: str, tid: str, entry: dict) -> list[str]:
    """The labelled summary block of one pending row (ADR-0024 Decision 7)."""
    rec = ticket_repo(s).get(db, tid)
    sm = _plain(rec.approval_summary) if rec is not None else None
    status = sm.get("status") if isinstance(sm, dict) else None
    if isinstance(sm, dict) and status == "done" and isinstance(sm.get("text"), str):
        return [
            "   Summary (agent-written, not used for the decision):",
            *(f"     {line}" for line in approval.clean(sm["text"]).split("\n")),
        ]
    # A stale "no summary role configured" is not shown once a summary role exists (the next
    # loop pass runs the summary); it reads as not written yet.
    stale = (
        isinstance(sm, dict)
        and status == "skipped"
        and sm.get("reason") == "no summary role configured"
        and "summary" in C.roles
    )
    if isinstance(sm, dict) and (status == "failed" or status == "skipped") and not stale:
        reason = approval.clean(str(sm.get("reason") or "unknown")).replace("\n", " ")
        return [f"   No summary available ({reason})."]
    if status == "pending" or (status != "done" and entry["human"]):
        return ["   Summary not written yet."]
    return []


def _request_lines(s: dict, db: str, tid: str) -> list[str]:
    """The review request of a unit and its stored error, cleaned (ADR-0090 Decision 5)."""
    held = ticket_repo(s).get(db, tid)
    rec = _plain(held.review_request) if held is not None else None
    if not isinstance(rec, dict):
        return []
    lines = []
    url, number = rec.get("url"), rec.get("number")
    if isinstance(url, str) and url:
        lines.append(f"   request {one_line(approval.clean(url), 300)}")
    elif isinstance(number, int) and not isinstance(number, bool):
        lines.append(f"   request #{number}")
    asked = rec.get("changes_requested_by")
    if isinstance(asked, list) and asked:
        who = ", ".join(one_line(approval.clean(str(x)), 100) for x in asked[:50])
        lines.append(f"   changes requested by {who}")
    error = rec.get("error")
    if isinstance(error, str) and error:
        at = one_line(approval.clean(str(rec.get("error_at") or "")), 32)
        lines.append(
            f"   request error: {one_line(approval.clean(error), 100)}"
            + (f" at {at}" if at else "")
        )
    return lines


def cmd_pending(a):
    s = load_state()
    rows = []
    human = False  # an open entry that needs a human, or a closed one to approve again
    for db in all_dbs():
        for x in open_issues(db):
            if not has_label(db, x, "ready-to-merge"):
                continue
            needs, marker, now_tip = _ready_marker(db, x, s)
            human = human or needs
            rows.append(f"{one_line(x['id'], 80)} ({db}): {approval.clean(x.get('title', ''))}")
            rows.append("   " + marker)
            rows.append(f"   tip {now_tip[:12]}" if now_tip else "   tip unreadable")
            rows += _request_lines(s, db, x["id"])
            entry = approval.stored(s, db, x["id"])
            ap = approval_of(s, db, x["id"])
            if ap:
                rows.append("   " + _approved_text(ap))
            if entry:
                rows.append("   " + approval.decision_text(entry))
                rows += _summary_lines(s, db, x["id"], entry)
    for db in all_dbs():
        closed = [
            f"{x['id']} ({db}): {approval.clean(x.get('title', ''))} "
            "(closed — merge with `orch approve` after reopening)"
            for x in closed_with_labels(db)
            if has_label(db, x, "ready-to-merge")
        ]
        human = human or bool(closed)
        rows += closed
    if not human:
        rows.insert(0, "Nothing waiting for approval.")
    print("\n".join(rows))


def cmd_approve(a):
    s = load_state()
    approved: list[str] = []
    held: list[tuple[str, str]] = []
    tips: dict[str, str] = {}
    stored = False
    for tid in a.ids:
        db = find_db(tid, s)
        i = issue(db, tid) if db else {}
        lb = labels(i)
        if "ready-to-merge" not in lb:
            print(f"{tid}: not ready to merge, skipped.")
            continue
        tip = approval_tip(db, tid, i, s)
        if tip is None:
            branch = one_line(approval_branch(db, tid, i, s), 200)
            print(f"{tid}: cannot read the tip of {branch}, skipped.")
            continue
        old = approval_of(s, db, tid)
        if old and old["tip"] == tip:
            by, at = one_line(old["by"], 64), one_line(old["at"], 64)
            print(
                f"{tid}: already approved by {by} at {at} (tip {tip[:12]}); "
                "orch run merges it at its next pass."
            )
            continue
        try:
            by = one_line(getpass.getuser(), 64) or "unknown"
        except Exception:  # noqa: BLE001 - any failure of the user lookup means unknown
            by = "unknown"
        s.setdefault("approvals", {})[key(db, tid)] = {
            "by": by,
            "at": utc_z(),
            "tip": tip,
        }
        stored = True
        approved.append(tid)
        tips[tid] = tip
        if "needs-human" in lb:
            held.append((db, tid))
    if stored:
        save_state(s)
    for db, tid in held:
        label_rm(db, tid, "needs-human")
    for tid in approved:
        print(f"{tid}: approved at {tips[tid][:12]}; orch run merges it at its next pass.")


def cmd_notify(a):
    qs = [q for q in q_all() if not q.get("answer") and q.get("answerer") == "human"]
    if qs:
        notify_event(
            "question",
            f"{len(qs)} open question(s)\n\n" + "\n\n".join(q_display(q) for q in qs),
        )


def _local_until(until) -> str:
    """`YYYY-MM-DD HH:MM (local)` or `orch unpause` for an open end."""
    if until is None:
        return "orch unpause"
    return f"{until.astimezone():%Y-%m-%d %H:%M} (local)"


def _changes_lines(s: dict, open_by_db: dict[str, list[dict]] | None = None) -> list[str]:
    """One line per open integration record, sorted by key (ADR-0019 Decision 6)."""
    specs = s.get("specs") or {}
    issues: dict[str, list[dict]] = open_by_db if open_by_db is not None else {}
    lines = []
    for k in sorted(specs):
        rec = specs[k]
        if not isinstance(rec, dict) or rec.get("done"):
            continue
        planned = rec.get("integration") is True
        if not rec.get("integration_branch") and not rec.get("blocked") and not planned:
            continue
        db = k.split(":", 1)[0]
        if db not in issues:
            issues[db] = open_issues(db)
        epic = rec.get("epic") or ""
        parts = []
        n = len(open_descendants(epic, issues[db])) if epic else 0
        if n:
            parts.append(f"{n} open ticket" + ("" if n == 1 else "s"))
        if not rec.get("integration_branch") and not rec.get("blocked"):
            # planned change: ensure_integration creates its branch with the first ticket
            parts.append("not started (branch created with the first ticket)")
        epic_issue = next((x for x in issues[db] if x["id"] == epic), None)
        human = epic_issue is not None and has_label(db, epic_issue, "needs-human")
        ready = epic_issue is not None and has_label(db, epic_issue, "ready-to-merge")
        if rec.get("conflict"):
            text = f"held — base conflict in {paths_text(rec['conflict'])}"
            ct = rec.get("conflict_ticket")
            if isinstance(ct, str) and ct:
                text += f"; resolving in {one_line(ct, 80)}"
            parts.append(text)
        elif rec.get("blocked"):
            parts.append(f"held — {rec['blocked']}")
        elif rec.get("change_merge") == "pending":
            if epic_issue is not None and ready:
                parts.append(_marker_once(db, epic_issue, s)[1])
            elif human:
                parts.append("held — needs human")
        name = PurePosixPath(k.split(":", 1)[1]).name
        branch = rec.get("integration_branch") or integration_branch(
            k, change_repo(s).get(db, k.split(":", 1)[1])
        )
        text = "; ".join(parts)
        lines.append(
            f"  {branch}  change {name} (epic {one_line(epic, 80)})" + (f": {text}" if text else "")
        )
    return lines


def _inflight_lines(db: str, items: list[dict], s: dict, questions: list[dict]) -> list[str]:
    """Sections for tickets in review and waiting in one db (ADR-0021 Decision 5)."""

    def has(lb):
        return [x for x in items if has_label(db, x, lb)]

    lines: list[str] = []
    open_ids = {x["id"] for x in items}
    repo = ticket_repo(s)
    in_review = []
    for x in has("awaiting-review"):
        rids = [rid for rid in repo.reviews_of(db, x["id"]) if rid in open_ids]
        in_review.append(f"     {x['id']} → review {', '.join(rids) if rids else '?'}")
    if in_review:
        lines += ["   In review:", *in_review]
    ready = has("ready-to-merge")
    if ready:
        lines.append("   Ready to merge: " + ", ".join(one_line(x["id"], 80) for x in ready))
        for x in ready:
            lines.append(f"     {one_line(x['id'], 80)}: {_marker_once(db, x, s)[1]}")
        for x in ready:
            entry = approval.stored(s, db, x["id"])
            if entry and entry["human"] is True:
                lines.append(f"     {one_line(x['id'], 80)}: {approval.decision_text(entry)}")
        for x in ready:
            ap = approval_of(s, db, x["id"])
            if ap:
                lines.append(f"     {one_line(x['id'], 80)}: {_approved_text(ap)}")
        for x in ready:
            for line in _request_lines(s, db, x["id"]):
                lines.append(f"     {one_line(x['id'], 80)}:{line[2:]}")
    asks = [
        f"     {one_line(q['blocks'], 80)}: {q['id']} ({q.get('answerer', '?')}"
        f"{', answer agent' if q.get('answerer') in AGENT_ANSWERERS else ''}"
        f"{', asked for human' if q.get('triage_role') and q.get('answerer') != 'human' else ''}) "
        f"{one_line(q.get('question'), 80)}"
        for q in questions
        if q.get("db") == db and q.get("blocks") and not q.get("answer")
    ]
    if asks:
        lines += ["   Waiting for an answer:", *asks]
    wps = s.get("wps") or {}
    waits = [
        f"     {x['id']} → {wps[x['id']].get('db', '?')}"
        for x in has("awaiting-repo")
        if isinstance(wps.get(x["id"]), dict)
    ]
    if waits:
        lines += ["   Waiting for a repo:", *waits]
    return lines


def _pipeline_lines(
    s: dict,
    now: datetime,
    ready_by_db: dict[str, list[dict]],
    open_by_db: dict[str, list[dict]],
) -> list[str]:
    """Pipeline, WIP and Expedited lines of `orch status`, from the loop's own filter and flow."""
    from .loop import _until_text, dispatchable

    active = {p: e for p, e in pause_entries(s, now).items() if e["active"]}
    until = {p: _until_text(e["until"]) for p, e in active.items()}
    cands: list[flow.Candidate] = []
    for db, rows in ready_by_db.items():
        cands += dispatchable(
            db,
            rows,
            frozenset(active),
            until,
            s,
            lambda db=db: open_by_db.get(db, []),  # type: ignore[misc]
            quiet=True,
        )
    marks = s.get("expedited")
    marks = [m for m in marks if flow.valid_mark(m)] if isinstance(marks, list) else []
    wip = flow.wip_count(open_by_db, runs(s), has_label)
    waiting, running_new = [*wip.review, *wip.queued], wip.running_new
    lines: list[str] = []
    if cands or waiting:
        parts = []
        for n, name in enumerate(flow.STAGES, 1):
            raw = [
                c.issue.get("updated_at")
                for c in cands
                if flow.stage(c, s, open_by_db.get(c.db, [])) == n
            ]
            part = f"{name} {len(raw)}"
            if raw:
                stamps = [_stamp(x) for x in raw]
                oldest = min(range(len(raw)), key=lambda k: stamps[k])
                part += f" (oldest {flow.age_text(raw[oldest], now)})"
            parts.append(part)
        lines.append("Pipeline: " + ", ".join(parts))
    for db in pipeline.pipeline_repos():
        flying = slots.units(s, db)
        queue = sorted(slots.waiting(s, db), key=slots._rank)
        if flying or queue:
            maximum = slots.limit(db)
            text = f"Changes in flight: {_pl_text(db, 80)} {len(flying)}/{maximum}"
            if flying:
                text += " (" + ", ".join(_pl_text(u.name, 100) for u in flying) + ")"
            if queue:
                text += "; waiting: " + ", ".join(_pl_text(u.name, 100) for u in queue)
            lines.append(text)
    if wip.review or wip.queued or wip.merging or running_new:
        limit = C.general.get("wip_limit", 2)
        text = f"in review {len(wip.review)}, queued for merge {len(wip.queued)}"
        if wip.merging:
            text += f" (+{len(wip.merging)} merging, not counted)"
        text += f", new running {len(running_new)}"
        if limit == 0:
            text += " (no limit)"
        else:
            text += f", limit {limit}"
            if len(waiting) + len(running_new) >= limit and any(
                flow.stage(c, s, open_by_db.get(c.db, [])) == 4
                and flow.expedite_rank(c, marks, s) == len(marks)
                for c in cands
            ):
                text += ": new work held"
        lines.append(text)
    shown = []
    for m in marks:
        tree = 0
        for x in open_by_db.get(m["db"], []):
            ref = specs.spec_ref(x, m["db"])
            c = flow.Candidate(m["db"], x, "", "", 0, ref.key if ref else None)
            tree += flow.in_tree(c, m, s)
        shown.append(f"{m['id']} ({tree} open)")
    if shown:
        lines.append("Expedited: " + ", ".join(shown))
        lines.append("expedite reorders only; other work still starts")
    return lines


def _stamp(ts) -> datetime:
    """The updated_at of a row as an aware datetime; unknown stamps sort as newest."""
    try:
        then = datetime.fromisoformat(str(ts).strip())
    except ValueError:
        return datetime.max.replace(tzinfo=UTC)
    return then if then.tzinfo else then.replace(tzinfo=UTC)


def _job_lines(s) -> tuple[list[str], set[str]]:
    """The Jobs block body for `orch status` and the tickets those jobs own (read-only)."""
    from . import pool, state

    entries = list(state.runs(s).items())
    marker = s.get("running")
    tids = {str(e["tid"]) for _, e in entries if e.get("tid")}
    if isinstance(marker, dict) and marker.get("tid"):
        if str(marker["tid"]) not in tids:
            entries.append(
                ("running", {**marker, "kind": marker.get("step") or "ticket", "step": None})
            )
        tids.add(str(marker["tid"]))
        if marker.get("merging"):
            tids.add(str(marker["merging"]))
    tids |= {str(e["merging"]) for _, e in entries if e.get("merging")}
    out = []
    for jid, e in entries:
        branch = f"{e.get('db', '?')}/{e['branch']}" if e.get("branch") else None
        target = e.get("tid") or branch or e.get("db") or "?"
        who = ", ".join(one_line(e[k], 40) for k in ("role", "tool") if e.get(k))
        started = str(e.get("started") or "?")
        try:
            started = f"{datetime.fromisoformat(started):%H:%M}"
        except ValueError:
            pass
        line = f"  {one_line(jid, 40)} {one_line(e.get('kind') or '?', 20)} {one_line(target, 80)}"
        if who:
            line += f" ({who})"
        line += f" since {one_line(started, 32)}"
        where = [one_line(e[k], 80) for k in ("step", "what") if e.get(k)]
        if e.get("merging"):
            where.append(f"merging {one_line(e['merging'], 80)}")
        if where:
            line += ", " + ", ".join(where)
        out.append(line)
    waiting = pool.read_waiting(C.data / "pool.json")
    if waiting:
        out.append("Waiting:")
    for w in waiting:
        line = (
            f"  {one_line(w.get('label'), 80)} {one_line(w.get('work'), 40)}: "
            f"{one_line(w.get('reason'), 120)}"
        )
        est = []
        for field, unit in (("mem_mb", "MB"), ("cores", "cores")):
            val = w.get(field)
            if isinstance(val, int | float) and not isinstance(val, bool):
                est.append(f"{one_line(format(val, 'g'), 20)} {unit}")
        if est:
            line += f" (est. {', '.join(est)})"
        out.append(line)
    return out, tids


def _refusal_line() -> str | None:
    """The loop's reason for not starting a dispatchable ticket (dispatch-refusal.json)."""
    from . import pool

    row = pool.read_refusal(C.data / "dispatch-refusal.json")
    if row is None:
        return None
    who = one_line(row.get("ticket") or "a ticket", 80)
    return f"Not starting: {who} is dispatchable but refused: {one_line(row.get('reason'), 160)}"


def _merge_refusal_line() -> str | None:
    """The loop's reason for not starting a queued merge job (merge-refusal.json)."""
    from . import pool

    row = pool.read_refusal(C.data / "merge-refusal.json")
    if row is None:
        return None
    where = f"{one_line(row.get('db') or '?', 160)} -> {one_line(row.get('target') or '?', 160)}"
    return f"Merge waiting: {where}: {one_line(row.get('reason'), 160)}"


_ACTIVITY_MAX_DEPTH = 5000  # deeper rows are skipped: a forged depth must not size the indent


def _activity_lines(now: datetime) -> list[str]:
    """Format the live activity file as printable status lines."""
    rows = progress.read_activity(C.data / "activity.json")
    if not rows:
        return []
    out = ["Activity:"]
    for row in rows:
        try:
            since_value = row.get("since")
            if not isinstance(since_value, str):
                continue
            since = datetime.fromisoformat(since_value)
            if since.tzinfo is None or since.utcoffset() is None:
                continue
            depth = row.get("depth")
            if (
                isinstance(depth, bool)
                or not isinstance(depth, int)
                or not 0 <= depth <= _ACTIVITY_MAX_DEPTH
            ):
                continue
            subject, what = one_line(row.get("subject")), one_line(row.get("what"))
            local_since = since.astimezone()
            elapsed = journal.duration_text((now.astimezone() - local_since).total_seconds())
            line = (
                f"{' ' * (2 + 2 * depth)}{subject}: {what} since "
                f"{one_line(local_since.strftime('%H:%M'))} ({one_line(elapsed)})"
            )
            expect = row.get("expect_s")
            if (
                isinstance(expect, int | float)
                and not isinstance(expect, bool)
                and math.isfinite(expect)
            ):
                try:
                    expected_end = (
                        (since + timedelta(seconds=expect)).astimezone().strftime("%H:%M")
                    )
                    line += (
                        f", usually {one_line(journal.duration_text(expect))}, "
                        f"expected end {one_line(expected_end)}"
                    )
                except (OverflowError, TypeError, ValueError):
                    line += ", no estimate"
            else:
                line += ", no estimate"
            out.append(line)
        except (OverflowError, TypeError, ValueError):
            continue
    return out if len(out) > 1 else []


def cmd_status(a):
    global _MARKER_CACHE
    _MARKER_CACHE = {}
    try:
        _status(a)
    finally:
        _MARKER_CACHE = None


def _status(a):
    from .loop import _claimed_in_progress, _orphaned_in_progress, read_ready

    s = load_state()
    questions = q_all()
    now = datetime.now(UTC)
    open_by_db: dict[str, list[dict]] = {}
    for db in all_dbs():
        items = open_by_db[db] = open_issues(db)

        def has(lb, items=items, db=db):
            return [x for x in items if has_label(db, x, lb)]

        ready_items = has("ready-to-merge")
        need_approval = sum(1 for x in ready_items if _marker_once(db, x, s)[0])
        print(
            f"== {db}: {len(items)} open, {len(ready_items)} ready to merge "
            f"({need_approval} need your approval), "
            f"{len(has('needs-human'))} need you, {len(has('human-task'))} human tasks, "
            f"{len(has('backlog'))} backlog"
        )
        # A ticket with both labels (a pipeline hold) is listed once; counts stay per label.
        listed: set[str] = set()
        for x in has("needs-human") + has("human-task"):
            if x["id"] in listed:
                continue
            listed.add(x["id"])
            print(f"   {x['id']}: {one_line(x.get('title', ''), 80)}")
        stranded = closed_with_labels(db)
        if stranded:
            print("   Closed with unmerged work:")
            for x in stranded:
                print(f"     {x['id']}: {one_line(x.get('title', ''), 80)}")
        for line in _inflight_lines(db, items, s, questions):
            print(line)
        open_ids = {x["id"] for x in items}
        done = [
            f"     {one_line(q['blocks'], 80)}: {one_line(q.get('id'), 80)} "
            f"({one_line(q.get('answered_by'), 64)}"
            + (f", repeats {one_line(q['reused_from'], 80)}" if q.get("reused_from") else "")
            + f") {one_line(q.get('question'), 80)} → {one_line(q.get('answer'), 120)}"
            for q in _triaged_answered(questions)
            if q.get("db") == db and isinstance(q.get("blocks"), str) and q["blocks"] in open_ids
        ]
        if done:
            print("   Answered without you:")
            for line in done:
                print(line)
    for line in _pipeline_lines(s, now, read_ready(), open_by_db):
        print(line)
    open_h = [q for q in questions if not q.get("answer") and q.get("answerer") == "human"]
    print(f"Open questions for you: {len(open_h)}")
    job_lines, job_tids = _job_lines(s)
    orphans = _orphaned_in_progress(skip_tid=job_tids, open_by_db=open_by_db)
    if orphans:
        print("Possibly orphaned in_progress:")
        for odb, otid in orphans:
            print(f"   {otid} ({odb})")
    from .shared import known_instance_id

    foreign = [
        (db, i, who)
        for db, i, who in _claimed_in_progress(open_by_db)
        if who != known_instance_id()
    ]
    for db, i, who in foreign:
        print(f"Claimed by another orch instance {who}: {i['id']} ({db})")
    active = [(p, e) for p, e in sorted(pause_entries(s, datetime.now(UTC)).items()) if e["active"]]
    dp = dispatch_pause(s, datetime.now(UTC))
    if dp is not None and dp["active"]:
        reason = clean_reason(dp["reason"])
        print(
            f"Dispatch paused by {one_line(dp['by'], 64)} since {one_line(dp['since'], 32)} "
            f"until {_local_until(dp['until'])}" + (f": {reason}" if reason else "")
        )
    if C.tools:
        paused = {p for p, _ in active}
        print("Tools:")
        for name in C.tools:
            provider = strategies.provider_of(name)
            cols = [
                name,
                tool_strategy(name),
                provider,
                strategies.family_of(name) or "-",
                tool_model(name) or "-",
            ]
            if provider in paused:
                cols.append("paused")
            print("  " + "  ".join(cols))
    if active:
        print("Paused providers:")
        for provider, e in active:
            if e["cls"] == "manual":
                print(
                    f"  {one_line(provider, 64)}  manual  until {_local_until(e['until'])}  "
                    f"set by {one_line(e['by'], 64)} since {one_line(e['since'], 32)}"
                )
                reason = clean_reason(e["detail"])
                if reason:
                    print(f"  {reason}")
                continue
            print(
                f"  {one_line(provider, 64)}  {one_line(e['cls'], 64)}  until "
                f"{e['until'].astimezone():%Y-%m-%d %H:%M} (local)  {clean_reason(e['detail'])}"
            )
    from . import schedule  # lazy: agentcli imports cli and must not load schedule (REQ-255)

    path = schedule.settings_path()
    act = schedule.Active()
    try:
        st = schedule.load(path)
    except schedule.ScheduleError as e:
        print("\n".join(schedule.describe(None, act, path=path, error=str(e))))
    else:
        act = schedule.active(st, schedule.now()) if st is not None else schedule.Active()
        print("\n".join(schedule.describe(st, act, path=path)))
        if "merges" in act.hold:
            print("  merges held by schedule")
    has_jobs = bool(job_lines) and (job_lines[0] != "Waiting:")
    if has_jobs:
        print(f"Jobs (max_parallel {act.max_parallel}, max_gates {act.max_gates}):")
    else:
        print("Jobs: none")
    if job_lines:
        print("\n".join(job_lines))
    for refusal in (_refusal_line(), _merge_refusal_line()):
        if refusal:
            print(refusal)
    activity_lines = _activity_lines(now)
    if activity_lines:
        print("\n".join(activity_lines))
    changes = _changes_lines(s, open_by_db)
    if changes:
        print("Changes:")
        print("\n".join(changes))


_LOG_TAIL = 5 * 1024 * 1024


def _print_log(path_str: object) -> None:
    """Print a run's log under C.logs only: regular file, tail of 5 MiB, no terminal escapes."""
    if not isinstance(path_str, str) or not path_str:
        print("Log not available (no log recorded).")
        return
    try:
        p = Path(path_str).resolve()
        inside = p.is_relative_to(C.logs.resolve())
    except (OSError, ValueError, RuntimeError):
        print("Log not available (unreadable path).")
        return
    if not inside:
        print("Log not available (outside the logs directory).")
        return
    try:
        fd = os.open(p, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        print("Log not available (cannot be opened).")
        return
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            print("Log not available (not a regular file).")
            return
        truncated = st.st_size > _LOG_TAIL
        if truncated:
            os.lseek(fd, st.st_size - _LOG_TAIL, os.SEEK_SET)
        chunks, left = [], _LOG_TAIL
        while left > 0:
            b = os.read(fd, min(left, 1 << 20))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
    except OSError:
        print("Log not available (cannot be read).")
        return
    finally:
        os.close(fd)
    text = b"".join(chunks).decode("utf-8", errors="replace")
    text = "".join(c if c.isprintable() or c in "\n\t" else "?" for c in text)
    if truncated:
        print("(log truncated to the last 5 MiB)")
    print(text, end="" if text.endswith("\n") or not text else "\n")


def _journal_row(e: dict, n: int | None) -> tuple[str, str, str, str, str]:
    def s(key: str) -> str | None:
        v = e.get(key)
        return v if isinstance(v, str) and v else None

    t = parse_time(e.get("start") or e.get("at"))
    start = f"{t.astimezone():%Y-%m-%d %H:%M:%S}" if t else "-"
    d = e.get("duration_s")
    dur = (
        d
        if type(d) in (int, float) and d == d and abs(d) != float("inf")  # type: ignore[arg-type]
        else None
    )
    if e.get("type") == "gate_discarded":
        what = f"gate discarded ({s('target') or '?'} moved)"
        outcome = "moved"
    elif e.get("type") == "gate":
        stage = s("stage")
        what = "rerun gate" if stage == "rerun" else f"{stage or '?'} gate"
        outcome = (s("outcome") or "-") + (" flaky" if e.get("flaky") is True else "")
    else:
        what = f"{s('kind') or '?'} {s('tool') or '?'}" + (
            " (rerun)" if e.get("rerun") is True else ""
        )
        outcome = s("status") or s("class") or "-"
    cells = (str(n) if n else "-", start, what, journal.duration_text(dur), outcome)
    return tuple(one_line(c, 200) for c in cells)  # type: ignore[return-value]


def _journal_table(rows: Sequence[tuple[str, ...]]) -> list[str]:
    head = ("#", "start", "what", "duration", "outcome")
    allrows = [head, *rows]
    w = [max(len(r[i]) for r in allrows) for i in range(5)]
    return [
        "  ".join(c.ljust(w[i]) if i < 4 else c for i, c in enumerate(r)).rstrip() for r in allrows
    ]


QUEUE_REASONS = {
    "label": "held by label",
    "not-open": "not open",
    "provider-paused": "provider paused",
    "sub-tickets": "open sub-tickets",
    "change-held": "change held",
    "change-slot": "waiting for a change slot",
    "ancestor-running": "waiting for the running job of",
}


def _queue_detail(reason: str, detail: str) -> str:
    """One detail text; lists are cleaned id by id so a long list is not cut (RV8)."""
    if reason in ("sub-tickets", "label", "blocked", "ancestor-running"):
        return ", ".join(one_line(x, 200) for x in detail.split(", "))
    return one_line(detail, 400)


def _queue_waiting(db, rows, ready_ids, ordered, skipped, s, questions, wip_text):
    """`(id, role, reason, detail)` per open ticket of a role of this level not in the order."""
    from .beads import open_blockers
    from .config import level_of

    why = {tid: (r, d) for tid, r, d in skipped}
    job_of = {e["tid"]: job for job, e in runs(s).items() if e.get("db") == db and e.get("tid")}
    out = []
    for i in rows:
        role = role_of(i)
        rc = C.roles.get(role) if role else None
        tid = i.get("id")
        if rc is None or rc.get("level", "repo") != level_of(db) or tid in ordered:
            continue
        if tid in why:
            reason, detail = why[tid]
        elif tid in ready_ids:
            reason, detail = "wip", wip_text
        elif i.get("status") == "in_progress":
            reason, detail = "in-progress", job_of.get(tid, "")
        elif asked := [
            q
            for q in questions
            if q.get("db") == db and q.get("blocks") == tid and not q.get("answer")
        ]:
            reason, detail = "question", f"{asked[0].get('id')} ({asked[0].get('answerer')})"
        elif blockers := open_blockers(db, i if "dependencies" in i else issue(db, tid)):
            reason, detail = "blocked", ", ".join(blockers)
        else:
            reason, detail = "not-ready", ""
        out.append((tid, role, reason, detail))
    return out


def _queue_reason_text(reason: str, detail: str) -> str:
    text = _queue_detail(reason, detail)
    if reason == "wip":
        return text
    if reason == "change-slot" and text.startswith(QUEUE_REASONS[reason]):
        return text
    if reason == "in-progress":
        return "in progress" + (f" (job {text})" if text else "")
    if reason == "question":
        return f"waiting for an answer {text}"
    if reason == "blocked":
        return f"blocked by {text}"
    if reason == "not-ready":
        return "not ready in Beads"
    return f"{QUEUE_REASONS[reason]}: {text}" if text else QUEUE_REASONS[reason]


def pause_inputs(s, now: datetime) -> tuple[frozenset[str], dict[str, str]]:
    """The paused repos and their `until` texts that `loop.dispatch_order` takes; reads only."""
    from .loop import _until_text

    active = {p: e for p, e in pause_entries(s, now).items() if e["active"]}
    return frozenset(active), {p: _until_text(e["until"]) for p, e in active.items()}


def cmd_queue(a):
    """Print the dispatch order and, with --all, why other tickets wait; writes nothing."""
    from . import schedule  # lazy: agentcli imports cli and must not load schedule (REQ-255)
    from .beads import ready
    from .loop import AGENTLESS_KINDS, _until_text, dispatch_order, read_ready

    if a.repo is not None and a.repo not in C.repos:
        print(
            f"queue: unknown repo {one_line(a.repo, 64)!r}; repos: "
            + ", ".join(one_line(d, 64) for d in all_dbs()),
            file=sys.stderr,
        )
        return 2
    s = load_state()
    now = datetime.now(UTC)
    ready_by_db = {a.repo: ready(a.repo)} if a.repo else read_ready()
    dp = dispatch_pause(s, now)
    dp = dp if dp is not None and dp["active"] else None
    held_by_schedule = False
    try:
        st = schedule.load(schedule.settings_path())
        held_by_schedule = st is not None and "tickets" in schedule.active(st, schedule.now()).hold
    except schedule.ScheduleError:
        pass
    active, paused_until = pause_inputs(s, now)
    open_by_db: dict[str, list[dict]] = {}
    skipped: list[tuple[str, str, str]] = []
    order: dict[str, list] = {db: [] for db in ready_by_db}
    for db, c in dispatch_order(
        active,
        paused_until,
        s,
        ready_by_db,
        open_by_db=open_by_db,
        quiet=True,
        skipped=skipped,
    ):
        order[db].append(c)
    # The loop starts no ticket below a ticket whose job runs (its claim covers the subtree).
    running = {
        (e["db"], e["tid"]) for e in runs(s).values() if e.get("tid") and e.get("kind") != "merge"
    }
    for db, cands in order.items():
        kept = []
        for c in cands:
            tid = str(c.issue["id"])
            parents = sorted(t for d, t in running if d == db and tid.startswith(t + "."))
            if parents:
                skipped.append((tid, "ancestor-running", ", ".join(parents)))
            else:
                kept.append(c)
        order[db] = kept
    marks: list[dict] = s["expedited"] if isinstance(s.get("expedited"), list) else []
    questions = q_all() if a.all else []
    out_repos = []
    for db, cands in order.items():
        if db not in open_by_db:
            open_by_db[db] = open_issues(db)
        nexts = []
        for c in cands:
            rc = C.roles[c.role]
            tid = c.issue["id"]
            if rc.get("kind") in AGENTLESS_KINDS:
                tool = "-"
            else:
                linked = ticket_repo(s).review(db, tid) if rc.get("kind") == "review" else None
                impl = linked.review_of if linked is not None else None
                avoid = kinds.review_avoid_family(s, db, rc, impl) if impl else None
                tool = kinds.pick_tool(s, db, tid, rc, avoid_family=avoid) or "no tool"
            rank = flow.expedite_rank(c, marks, s)
            nexts.append(
                {
                    "id": tid,
                    "role": c.role,
                    "tool": tool,
                    "stage": flow.STAGES[flow.stage(c, s, open_by_db[db]) - 1],
                    "expedited": marks[rank]["id"] if rank < len(marks) else None,
                    "position": c.index + 1,
                }
            )
        waiting = []
        if a.all:
            for d in all_dbs():
                if d not in open_by_db:
                    open_by_db[d] = open_issues(d)
            wip = flow.wip_count(open_by_db, runs(s), has_label)
            running_new = wip.running_new
            waiting = _queue_waiting(
                db,
                open_by_db[db],
                {r.get("id") for r in ready_by_db[db]},
                {c.issue["id"] for c in cands},
                [e for e in skipped if any(r.get("id") == e[0] for r in ready_by_db[db])],
                s,
                questions,
                f"{len(wip.review)} in review, {len(wip.queued)} queued for merge"
                + (f" (+{len(wip.merging)} merging, not counted)" if wip.merging else "")
                + f", {len(running_new)} new running, wip_limit {C.general.get('wip_limit', 2)}",
            )
        out_repos.append((db, nexts, waiting))
    if a.json:
        doc = {
            "v": 1,
            "held": (
                {
                    "by": dp["by"],
                    "until": dp["until"].isoformat() if dp["until"] else None,
                    "reason": dp["reason"],
                }
                if dp
                else {"schedule": "tickets"}
                if held_by_schedule
                else None
            ),
            "repos": [
                {
                    "repo": db,
                    "next": [{**n, "expedited": n["expedited"] is not None} for n in nexts],
                    "waiting": [
                        {"id": t, "role": r, "reason": why, "detail": d} for t, r, why, d in waiting
                    ],
                }
                for db, nexts, waiting in out_repos
            ],
        }
        print(json.dumps(doc))
        return 0
    if dp:
        print(
            f"dispatch paused by {one_line(dp['by'], 64)} until {_until_text(dp['until'])}: "
            "nothing starts"
        )
    if held_by_schedule:
        print("tickets held by schedule: nothing starts")
    for db, nexts, waiting in out_repos:
        print(f"== {one_line(db, 64)}")
        for n, x in enumerate(nexts, 1):
            reasons = []
            if x["expedited"] is not None:
                reasons.append(f"expedited {one_line(x['expedited'], 80)}")
            reasons += [f"stage {x['stage']}", f"bd ready #{x['position']}"]
            print(
                f"{n}. {one_line(x['id'], 80)} {one_line(x['role'], 64)} "
                f"{one_line(x['tool'], 64)}: {', '.join(reasons)}"
            )
        if not nexts:
            print("nothing to start")
        if a.all:
            for refusal in (_refusal_line(), _merge_refusal_line()):
                if refusal:
                    print(refusal)
            print("Waiting:")
            for t, r, why, d in waiting:
                print(f"  {one_line(t, 80)} {one_line(r, 64)}: {_queue_reason_text(why, d)}")
    return 0


def cmd_logs(a):
    if not journal.enabled():
        print("The run journal is off ([general] journal = false).")
        return
    jp = journal.path()
    if not jp.exists():
        print(f"No run journal yet ({one_line(str(jp), 4096)}).")
        return
    if a.repo is not None and a.repo not in C.repos:
        print(f"Unknown repo {one_line(a.repo, 200)!r}.")
        raise SystemExit(1)
    tname = one_line(a.ticket, 200)
    hits = [
        e
        for e in journal.read(jp)
        if e.get("ticket") == a.ticket and (a.repo is None or e.get("repo") == a.repo)
    ]
    if not hits:
        print(f"No journaled runs for {tname}.")
        raise SystemExit(1)
    far = datetime.max.replace(tzinfo=UTC)
    hits.sort(key=lambda e: parse_time(e.get("start")) or far)
    entries: list[tuple[int | None, dict]] = []
    n = 0
    for e in hits:
        if e.get("type") == "agent":
            n += 1
            entries.append((n, e))
        else:
            entries.append((None, e))
    rows = [_journal_row(e, i) for i, e in entries]
    if a.last or a.run is not None:
        if n == 0:
            print(f"{tname} has no agent runs.")
            raise SystemExit(1)
        want = n if a.last else a.run
        if not 1 <= want <= n:
            print(f"Run {want} not found; {tname} has runs 1–{n}.")
            raise SystemExit(1)
        idx = next(k for k, (i, _) in enumerate(entries) if i == want)
        e = entries[idx][1]
        print("\n".join(_journal_table([rows[idx]])))
        print()
        _print_log(e.get("log"))
        tr = e.get("transcript")
        if isinstance(tr, str) and tr:
            print(f"Transcript: {one_line(tr, 4096)}")
        else:
            print("Transcript: none recorded")
        return
    print("\n".join(_journal_table(rows)))


_METRIC_HEAD = (
    "runs",
    "agent",
    "gate",
    "input",
    "cached",
    "cache write",
    "output",
    "cost",
    "usage",
)
_CSV_HEAD = (
    "name",
    "runs",
    "agent_s",
    "gate_s",
    "input",
    "cached_input",
    "cache_write",
    "output",
    "cost_usd",
    "runs_with_usage",
    "runs_total",
)


def _csv_cell(v):
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _cost_text(c) -> str:
    return "-" if c is None else f"${c:.2f}"


def _metrics_cells(r: dict) -> list[str]:
    return [
        one_line(r["name"], 200),
        str(r["runs"]),
        journal.duration_text(r["agent_s"]),
        journal.duration_text(r["gate_s"]),
        str(r["input"]),
        str(r["cached_input"]),
        str(r["cache_write"]),
        str(r["output"]),
        _cost_text(r["cost_usd"]),
        f"{r['runs_with_usage']}/{r['runs']} runs with usage",
    ]


def _metrics_table(title: str, rows: list[dict]) -> list[str]:
    allrows = [[title, *_METRIC_HEAD], *[_metrics_cells(r) for r in rows]]
    w = [max(len(r[i]) for r in allrows) for i in range(len(allrows[0]))]
    return [
        "  ".join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r)).rstrip()
        for r in allrows
    ]


def _write_metrics_csv(d: Path, name: str, rows: list[dict]) -> None:
    with open(d / f"metrics-{name}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(_CSV_HEAD)
        for r in rows:
            w.writerow(
                [
                    _csv_cell(r["name"]),
                    r["runs"],
                    r["agent_s"],
                    r["gate_s"],
                    r["input"],
                    r["cached_input"],
                    r["cache_write"],
                    r["output"],
                    "" if r["cost_usd"] is None else r["cost_usd"],
                    r["runs_with_usage"],
                    r["runs"],
                ]
            )


def _opt(v):
    return "" if v is None else v


def _grid(head: list[str], rows: list[list[str]]) -> list[str]:
    allrows = [head, *[[one_line(c, 300) for c in r] for r in rows]]
    w = [max(len(r[i]) for r in allrows) for i in range(len(head))]
    return [
        "  ".join(c.ljust(w[i]) if i == 0 else c.rjust(w[i]) for i, c in enumerate(r)).rstrip()
        for r in allrows
    ]


def _scope_table(rows: list[dict]) -> list[str]:
    return _grid(
        ["scope", "host", "profile", "gates", "reused", "gate time", "median"],
        [
            [
                r["scope"],
                "-" if r["host"] is None else r["host"],
                r["profile"],
                str(r["gates"]),
                str(r["reused"]),
                journal.duration_text(r["gate_s"]),
                journal.duration_text(r["median_s"]),
            ]
            for r in rows
        ],
    )


def _phase_table(rows: list[dict]) -> list[str]:
    return _grid(
        ["gate phases", "stage", "scope", "repo", "gates", "median", "total"],
        [
            [
                r["phase"],
                r["stage"],
                r["scope"],
                r["repo"],
                str(r["gates"]),
                journal.duration_text(r["median_s"]),
                journal.duration_text(r["total_s"]),
            ]
            for r in rows
        ],
    )


def _host_table(rows: list[dict]) -> list[str]:
    dash = lambda v: "-" if v is None else str(v)  # noqa: E731
    return _grid(
        ["host", "cpu model", "mem_mb", "cpus", "first", "last", "runs", "gates"],
        [
            [
                r["host"],
                dash(r["cpu_model"]),
                dash(r["mem_mb"]),
                dash(r["cpus"]),
                dash(r["first"]),
                dash(r["last"]),
                str(r["runs"]),
                str(r["gates"]),
            ]
            for r in rows
        ],
    )


def _write_csv(d: Path, name: str, head: list[str], rows: list[list]) -> None:
    with open(d / f"metrics-{name}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(head)
        for r in rows:
            w.writerow([_csv_cell(c) for c in r])


def _metrics_tests(a, lines, change, history=None) -> None:
    t = journal.test_tables(
        lines,
        change,
        history=history,
        e2e_group={
            db: r.get("test_budget_e2e_group", "tests/e2e")
            for db, r in C.repos.items()
            if isinstance(r, dict)
        },
    )
    out: list[str] = []
    secs = lambda x: f"{x:.2f} s"  # noqa: E731
    specs_ = [
        ("tests", ["test", "mean", "max", "gates"], ("mean", "max")),
        ("files", ["file", "mean", "tests", "gates"], ("mean",)),
        ("groups", ["group", "mean", "tests", "gates"], ("mean",)),
    ]
    if any(t[k] for k, _, _ in specs_):
        for key, head, fl in specs_:
            if not t[key]:
                continue
            out += _grid(
                head,
                [[secs(r[c]) if c in fl else str(r[c]) for c in head] for r in t[key]],
            ) + [""]
    else:
        out += ["No gate in the window reported tests.", ""]
    if t["trend"]:
        out += _grid(
            ["change", "gates", "median", "first"],
            [
                [r["change"], str(r["gates"]), journal.duration_text(r["median_s"]), r["first"]]
                for r in t["trend"]
            ],
        )
    if t["budget"]:
        num = lambda v, f: "-" if v is None else format(v, f)  # noqa: E731
        out += [""] + _grid(
            ["change", "gate_s", "added_s", "noise_s", "est_s", "added_tests", "added_e2e", "like"],
            [
                [
                    r["change"],
                    num(r["gate_s"], ".1f"),
                    num(r["added_s"], "+.1f"),
                    num(r["noise_s"], ".1f"),
                    num(r["est_s"], "+.1f"),
                    num(r["added_tests"], "+d"),
                    num(r["added_e2e"], "+d"),
                    r["suffix"].strip(" ()") or "-",
                ]
                for r in t["budget"]
            ],
        )
    print("\n".join(out).rstrip())
    if a.csv is None:
        return
    try:
        a.csv.mkdir(parents=True, exist_ok=True)
        for key, head, _ in specs_:
            if t[key]:
                _write_csv(a.csv, key, head, [[r[c] for c in head] for r in t[key]])
        if t["trend"]:
            _write_csv(
                a.csv,
                "trend",
                ["change", "gates", "median_s", "first"],
                [[r["change"], r["gates"], r["median_s"], r["first"]] for r in t["trend"]],
            )
        if t["budget"]:
            _write_csv(
                a.csv,
                "budget",
                ["change", "gate_s", "added_s", "noise_s", "est_s", "added_tests", "added_e2e"],
                [
                    [
                        r["change"],
                        *[
                            _opt(r[k])
                            for k in (
                                "gate_s",
                                "added_s",
                                "noise_s",
                                "est_s",
                                "added_tests",
                                "added_e2e",
                            )
                        ],
                    ]
                    for r in t["budget"]
                ],
            )
    except OSError as e:
        print(f"Cannot write {one_line(str(a.csv), 4096)}: {one_line(str(e), 200)}")
        raise SystemExit(1) from None


def cmd_metrics(a):
    host = getattr(a, "host", None)
    if host is not None and (
        host != journal.UNKNOWN_HOST and journal._HOST_RE.fullmatch(host) is None
    ):
        print(
            f"orch metrics: --host takes a host id or 'unknown', not {one_line(host, 80)!r}",
            file=sys.stderr,
        )
        return 2
    jp = journal.path()
    if not jp.exists():
        print(f"No run journal yet ({one_line(str(jp), 4096)}).")
        if not journal.enabled():
            print("The run journal is off ([general] journal = false).")
        return
    lines = history = journal.read(jp)
    if a.since is not None:
        kept = []
        for e in lines:
            t = parse_time(e.get("start"))
            if t is not None and t.astimezone().date() >= a.since:
                kept.append(e)
        lines = kept
    if host is not None:
        lines = journal.host_filter(lines, host)
        history = journal.host_filter(history, host)
        if not lines:
            print(f"no journal lines for host {host}")
            return 0
    s = load_state()
    cache: dict = {}
    groups: dict = {}

    def change(e):
        repo, tid = e.get("repo"), e.get("ticket")
        if not isinstance(repo, str) or not isinstance(tid, str):
            return None
        if (repo, tid) not in groups:
            groups[(repo, tid)] = specs.change_display(
                repo, specs.change_group(repo, tid, cache, s), s
            )
        return groups[(repo, tid)]

    def field(k):
        return lambda e: e.get(k) if isinstance(e.get(k), str) else None

    def day(e):
        t = parse_time(e.get("start"))
        return None if t is None else f"{t.astimezone():%Y-%m-%d}"

    if a.tests:
        _metrics_tests(a, lines, change, history)
        return
    tables = [
        ("change", journal.summarize(lines, change, gates=True)),
        ("ticket", journal.summarize(lines, field("ticket"), gates=True)),
        ("role", journal.summarize(lines, field("role"), gates=False)),
        ("tool", journal.summarize(lines, field("tool"), gates=False)),
        ("day", journal.summarize(lines, day, gates=True)),
    ]
    scope = journal.scope_rows(lines)
    phases = journal.phase_rows(lines)
    out: list[str] = []
    for title, rows in tables:
        out += _metrics_table(title, rows) + [""]
    if scope:
        out += _scope_table(scope) + [""]
    if phases:
        out += _phase_table(phases) + [""]
    hosts = journal.host_rows(lines)
    if hosts:
        out += _host_table(hosts) + [""]
    agents = [e for e in lines if e.get("type") == "agent"]
    m = len(agents)
    n = sum(1 for e in agents if isinstance(e.get("usage"), dict))
    gate_s = sum(r["gate_s"] for r in tables[0][1])
    agent_s = sum(r["agent_s"] for r in tables[0][1])
    costs = [r["cost_usd"] for r in tables[0][1] if r["cost_usd"] is not None]
    out.append(
        f"Total: {m} runs, agent {journal.duration_text(agent_s)}, "
        f"gate {journal.duration_text(gate_s)}, cost ${sum(costs):.2f} "
        f"({n}/{m} runs with usage)"
    )
    print("\n".join(out))
    if a.csv is not None:
        try:
            a.csv.mkdir(parents=True, exist_ok=True)
            for title, rows in tables:
                _write_metrics_csv(a.csv, title, rows)
            if scope:
                _write_csv(
                    a.csv,
                    "scope",
                    [
                        "scope",
                        "host",
                        "gate_workers",
                        "nice",
                        "gates",
                        "reused",
                        "gate_s",
                        "median_s",
                    ],
                    [
                        [
                            r["scope"],
                            _opt(r["host"]),
                            _opt(r["gate_workers"]),
                            _opt(r["nice"]),
                            r["gates"],
                            r["reused"],
                            r["gate_s"],
                            _opt(r["median_s"]),
                        ]
                        for r in scope
                    ],
                )
            if phases:
                _write_csv(
                    a.csv,
                    "phases",
                    ["repo", "stage", "scope", "phase", "gates", "median_s", "total_s"],
                    [
                        [
                            r["repo"],
                            r["stage"],
                            r["scope"],
                            r["phase"],
                            r["gates"],
                            _opt(r["median_s"]),
                            _opt(r["total_s"]),
                        ]
                        for r in phases
                    ],
                )
            if hosts:
                _write_csv(
                    a.csv,
                    "hosts",
                    ["host", "cpu_model", "mem_mb", "cpus", "first", "last", "runs", "gates"],
                    [
                        [
                            r["host"],
                            *[_opt(r[k]) for k in ("cpu_model", "mem_mb", "cpus")],
                            *[one_line(_opt(r[k]), 300) for k in ("first", "last")],
                            r["runs"],
                            r["gates"],
                        ]
                        for r in hosts
                    ],
                )
        except OSError as e:
            print(f"Cannot write {one_line(str(a.csv), 4096)}: {one_line(str(e), 200)}")
            raise SystemExit(1) from None


def cmd_unpause(a) -> int:
    s = load_state()
    sec = s.get("paused")
    if not isinstance(sec, dict):
        sec = s["paused"] = {}
    names = sorted(sec) if a.provider is None else [a.provider] if a.provider in sec else []
    for p in names:
        entry = sec.pop(p)
        provider = one_line(str(p), 64)
        cls = entry.get("cls") if isinstance(entry, dict) else None
        if cls == "manual":
            by = one_line(str(entry.get("by", "")), 64)
            print(f"unpaused {provider} (manual, set by {by})")
        elif isinstance(cls, str) and cls:
            print(f"unpaused {provider} ({one_line(cls, 64)})")
        else:
            print(f"unpaused {provider}")
    ended = bool(names)
    if a.provider is None and "dispatch_pause" in s:
        pause = dispatch_pause(s, datetime.now(UTC))
        s.pop("dispatch_pause")
        if pause is not None:
            print(f"dispatch resumed (set by {one_line(pause['by'], 64)})")
        else:
            print("dispatch resumed")
        ended = True
    if not ended:
        print("nothing paused")
    save_state(s)
    return 0


def cmd_pause(a) -> int:
    if a.provider and a.all_:
        print("orch pause: give a provider or --all, not both", file=sys.stderr)
        return 2
    if not a.provider and not a.all_:
        print(a.pause_usage, end="", file=sys.stderr)
        return 2
    providers = sorted({strategies.provider_of(t) for t in C.tools})
    if not a.all_ and a.provider not in providers:
        print(
            f"orch pause: unknown provider {one_line(a.provider, 80)!r}; "
            f"configured providers: {', '.join(providers) or 'none'}"
        )
        return 1
    now = datetime.now(UTC)
    try:
        end = pause_end(a.for_, a.until, now)
    except ValueError as e:
        print(f"orch pause: {e}", file=sys.stderr)
        return 1
    try:
        by = one_line(getpass.getuser(), 64) or "unknown"
    except Exception:  # noqa: BLE001 - any failure of the user lookup means unknown
        by = "unknown"
    s = load_state()
    since = utc_z(now)
    if a.all_:
        s["dispatch_pause"] = {
            "by": by,
            "since": since,
            "until": end.isoformat() if end else None,
            "reason": clean_reason(a.reason),
        }
    else:
        if not isinstance(s.get("paused"), dict):
            s["paused"] = {}
        s["paused"][a.provider] = {
            "cls": "manual",
            "until": end.isoformat() if end else None,
            "detail": clean_reason(a.reason),
            "by": by,
            "since": since,
            "step": 0,
            "notified": True,
            "expired": False,
        }
    save_state(s)
    if end is None:
        when = "orch unpause"
    else:
        local = end.astimezone()
        same_day = local.date() == now.astimezone().date()
        when = local.strftime("%H:%M" if same_day else "%Y-%m-%d %H:%M")
    print(f"dispatch paused until {when}" if a.all_ else f"paused {a.provider} until {when}")
    return 0


def _check_ticket_id(tid: str) -> None:
    if not _ID_OK.fullmatch(tid) or tid.startswith(("-", ".", "/")) or ".." in tid:
        print(f"invalid ticket id: {tid!r}")
        raise SystemExit(1)


def _expedite_target(a) -> tuple[str, str]:
    """Validate the argument and --repo; return (kind, id). Nothing else runs before this."""
    if a.change is not None:
        try:
            kind, ident = "change", check_change_name(a.change)
        except ValueError:
            print(f"invalid change name: {a.change!r}")
            raise SystemExit(1) from None
    else:
        _check_ticket_id(a.ticket)
        kind, ident = "ticket", a.ticket
    if a.repo is not None and a.repo not in C.repos:
        print(f"Unknown repo {a.repo!r}.")
        raise SystemExit(1)
    return kind, ident


def _change_dir_ok(db: str, name: str) -> bool:
    changes = repo_path(db) / "openspec" / "changes"
    folder = changes / name
    return folder.is_dir() and folder.resolve().parent == changes.resolve()


def _expedite_db(a, kind: str, ident: str, s: dict) -> str:
    if kind == "ticket":
        db = a.repo if a.repo is not None else find_db(ident, s)
        row = (tracker(db).get(ident, check=False) or {}) if db else {}
        if row.get("id") != ident:
            print(f"Unknown ticket {ident}.")
            raise SystemExit(1)
        if row.get("status") == "closed":
            print(f"{ident} is closed; nothing to expedite.")
            raise SystemExit(1)
        return db
    dbs = [a.repo] if a.repo is not None else all_dbs()
    found = [d for d in dbs if _change_dir_ok(d, ident)]
    if not found:
        print(f"Unknown change {ident}.")
        raise SystemExit(1)
    if len(found) > 1:
        print(f"Change {ident} exists in {', '.join(found)}; give --repo.")
        raise SystemExit(1)
    return found[0]


def _marks(s: dict) -> list:
    marks = s.get("expedited")
    return marks if isinstance(marks, list) else []


def _is_mark(m, db: str | None, kind: str, ident: str) -> bool:
    return (
        isinstance(m, dict)
        and m.get("kind") == kind
        and m.get("id") == ident
        and (db is None or m.get("db") == db)
    )


def _note_unranked(s: dict, ids: list[str]) -> None:
    """Say that a ranking is requested for open candidates no ranking holds (REQ-552)."""
    if candidates.rank_role_problem() is not None:
        return
    e = candidates.entry(s)
    held = {c for b in e["batches"] for c in b["candidates"]}
    for i in dict.fromkeys(ids):
        if i not in held and i not in e["asked"] and _open_candidate(i):
            print(f"{i} is not in the ranking; orch requests a ranking at its next poll")


def cmd_expedite(a) -> int:
    kind, ident = _expedite_target(a)
    s = load_state()
    db = _expedite_db(a, kind, ident, s)
    marks = _marks(s)
    if any(_is_mark(m, db, kind, ident) for m in marks):
        print(f"{ident} is already expedited.")
        return 0
    since = journal.iso(datetime.now(UTC))
    s["expedited"] = [*marks, {"db": db, "kind": kind, "id": ident, "since": since}]
    save_state(s)
    print(f"Expedited {ident} ({db}).")
    if kind == "ticket":
        _note_unranked(s, [ident])
    return 0


def cmd_unexpedite(a) -> int:
    kind, ident = _expedite_target(a)
    s = load_state()
    marks = _marks(s)
    hit = next((m for m in marks if _is_mark(m, a.repo, kind, ident)), None)
    if hit is None:
        print(f"{ident} is not expedited.")
        return 0
    s["expedited"] = [m for m in marks if m is not hit]
    save_state(s)
    print(f"Unexpedited {ident} ({hit.get('db')}).")
    return 0


def _ranking_needs_human(o: dict | None) -> bool:
    if o is None:
        return False
    try:
        return "needs-human" in labels(issue(o["db"], o["id"]) or {})
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def _spent_pins(e: dict) -> list[tuple[str, str]]:
    """Pins outside the stored batches that Beads shows as used up, with the reason."""
    spent: list[tuple[str, str]] = []
    for cid in candidates.missing_pinned(e):
        found: list[dict] = []
        failed = False
        for db in all_dbs():
            try:
                i = issue(db, cid)
            except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
                failed = True  # a repo that does not hold the id fails like an unreadable one
                continue
            if isinstance(i, dict) and i:
                found.append(i)
        if failed and not found:
            continue  # nothing read anywhere: the pin is kept
        reason = candidates.pin_spent(cid, found)
        if reason is not None:
            spent.append((cid, reason))
    return spent


def _candidates_show(a) -> int:
    s = load_state()
    candidates.open_ticket(s)  # drops a closed ticket from the entry
    e = candidates.entry(s)
    lines = candidates.drop_pins(s, _spent_pins(e))
    with contextlib.redirect_stdout(sys.stderr) if a.json else contextlib.nullcontext():
        for line in lines:
            log(line)  # on stderr with --json, so stdout stays one JSON document
    if e["ticket"] is not None and candidates.settle_closed(s):
        save_state(s)  # housekeeping closes that are already done are not asked of the operator
        e = candidates.entry(s)
    elif lines:
        e = candidates.entry(s)
    marks = candidates._expedited(s)
    rs = candidates.rows(e, marks)
    autonomy = C.candidates["autonomy"]
    kw = {"autonomy": autonomy, "expedited": marks, "needs_human": _ranking_needs_human(e["open"])}
    if a.json:
        print(json.dumps(candidates.render_json(e, rs, **kw), ensure_ascii=False))
    else:
        print("\n".join(candidates.render_table(e, rs, **kw)))
    if e["ticket"] is not None:
        if not isinstance(s.get("candidates"), dict):
            s["candidates"] = {}
        s["candidates"]["v"] = 1
        s["candidates"]["shown"] = candidates.shown_binding(e, rs)
        save_state(s)
    elif lines:
        save_state(s)
    return 0


def _candidates_rank() -> int:
    problem = candidates.rank_role_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    s = load_state()
    created, db, tid = candidates.request(
        s, "requested with orch candidates rank", datetime.now(UTC)
    )
    if not created:
        print(f"Ranking ticket {tid} ({db}) is already open; no second one created.")
        return 0
    save_state(s)
    print(
        f"Created ranking ticket {tid} ({db}). orch run dispatches it like any new ticket; "
        f"orch expedite {tid} runs it first."
    )
    return 0


def _open_candidate(x: str) -> bool:
    """True when x is an open candidate in any repo (read from Beads, never from the ranking)."""
    if not candidates.id_ok(x):
        return False
    for db in all_dbs():
        try:
            i = issue(db, x)
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
            continue
        if candidates.is_open_candidate(i, x):
            return True
    return False


def _candidates_pin(a) -> int:
    if a.clear == bool(a.names):  # both, or neither
        print(
            "orch candidates pin: give candidate ids or --clear, not both or neither",
            file=sys.stderr,
        )
        return 2
    s = load_state()
    pinned: list[str] = []
    if not a.clear:
        stored = {b["name"]: b["candidates"] for b in candidates.entry(s)["batches"]}
        for n in a.names:
            if _open_candidate(n):
                pinned.append(n)
            elif n in stored:  # deprecated alias: the batch's current candidates
                print(
                    f"orch candidates pin: pinning batch names is deprecated; pinning the "
                    f"candidates of {candidates._s(n, 40)} instead. Pin candidate ids.",
                    file=sys.stderr,
                )
                pinned += stored[n]
            else:
                print(
                    f"orch candidates pin: {candidates._s(n, 200)} is not an open candidate",
                    file=sys.stderr,
                )
                return 1
        pinned = list(dict.fromkeys(pinned))
    if not isinstance(s.get("candidates"), dict):
        s["candidates"] = {}
    s["candidates"]["v"] = 1
    s["candidates"]["pins"] = pinned
    s["candidates"]["pinned"] = []  # the legacy list of batch names
    save_state(s)
    print("Pins cleared." if a.clear else "Pinned: " + ", ".join(pinned))
    _note_unranked(s, pinned)
    return 0


def _candidates_accept(a) -> int:
    items = a.items
    if "all" in items and items != ["all"]:
        print("orch candidates accept: all cannot be mixed with row numbers", file=sys.stderr)
        return 2
    if items != ["all"] and not all(i.isascii() and i.isdigit() for i in items):
        print("orch candidates accept: give row numbers or all", file=sys.stderr)
        return 2
    s = load_state()
    keys, refusal = candidates.accept_keys(candidates.entry(s), C.candidates["autonomy"], items)
    if refusal:
        print(refusal, file=sys.stderr)
        return 1
    shown = candidates.entry(s)["shown"]["keys"]
    result = candidates.apply(s, keys, stale=items == ["all"], path="accept")
    bad = False
    for k, outcome in result:
        print(f"{shown.index(k) + 1}: {outcome}")
        bad = bad or outcome == "skipped" or outcome.startswith("failed")
    return 1 if bad else 0


def cmd_candidates(a) -> None:
    """Dispatch on a.action; main ignores return values, so a failure raises SystemExit."""
    action = a.action
    if action is None:
        code = _candidates_show(a)
    elif action == "rank":
        code = _candidates_rank()
    elif action == "pin":
        code = _candidates_pin(a)
    else:
        code = _candidates_accept(a)
    if code:
        raise SystemExit(code)


def _pl_text(x: object, n: int = 300) -> str:
    """Untrusted state text for the terminal (REQ-159 (d))."""
    return one_line(approval.clean(str(x)), n)


def _pl_when(raw: object) -> str:
    try:
        return datetime.fromisoformat(str(raw)).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return _pl_text(raw, 40)


def _pl_status(e: dict, i: int) -> str | None:
    if e["run"] is None or e["state"] == "done":
        return None
    if i < e["index"]:
        return "done"
    return e["state"] if i == e["index"] else None


def _pl_requests(s, db: str) -> list[dict]:
    sec = s.get("pipeline_requests")
    out = []
    for k in sorted(k for k in sec if isinstance(k, str)) if isinstance(sec, dict) else []:
        r = sec[k]
        if k.startswith(f"{db}:") and isinstance(r, dict) and r.get("db") == db:
            out.append({x: r.get(x) if isinstance(r.get(x), str) else None for x in _PL_REQ_KEYS})
    return out


_PL_REQ_KEYS = ("action", "batch", "step", "at")


def _pl_info(e: dict, step: str, status: str | None) -> str:
    if status == "held":
        h = e["hold"]
        if h and e["close_check"] and e["close_check"]["state"] == "unconfirmed":
            return _pl_text(e["message"])
        if h:
            return (
                f"{_pl_text(h['reason'])} → ticket {h['ticket']}"
                if h["ticket"]
                else (_pl_text(h["reason"]))
            )
        return _pl_text(e["message"])
    p = e["proposal"]
    if step == "propose" and p and status in ("done", "running", "waiting"):
        return f"{p['ticket']} (batch {_pl_text(e['batch'] or '?', 40)})"
    if step == "release" and status == "done" and (e["tag"] or e["version"]):
        return _pl_text(e["tag"] or e["version"], 40)
    if step == "plan" and status == "done" and e["plan"]:
        return _pl_text(e["plan"], 80)
    if status in ("running", "waiting") and (e["ticket"] or e["message"]):
        return ": ".join(x for x in (e["ticket"], _pl_text(e["message"])) if x)
    return ""


def _pl_next(s, db: str, e: dict) -> tuple[str | None, str]:
    autonomy = C.candidates["autonomy"]
    name, _ = pipeline.next_batch(s, db, live=False)
    if name:
        why = (
            "chosen with orch pipeline start"
            if e["batch"]
            else ("autonomy 3: the top batch of the ranking")
        )
        return name, f"{_pl_text(name, 40)} ({why})"
    if autonomy != 3:
        return None, f"chosen with orch pipeline start <batch> (autonomy {autonomy})"
    return None, "none in the ranking"


def _pl_table(s, db: str, configured: bool) -> list[str]:
    e = pipeline.entry(s, db)
    d = _pl_text(db, 80)
    if not configured:
        return [f"Pipeline of {d}: not configured"]
    steps = e["steps"] if e["run"] and e["state"] != "done" else C.pipelines[db]["steps"]
    if not e["run"]:
        head = f"Pipeline of {d}: no run yet"
    elif e["state"] == "done":
        head = f"Pipeline of {d}: last run {_pl_text(e['run'], 20)} finished"
    elif e["early"]:
        head = (
            f"Pipeline of {d}: run {_pl_text(e['run'], 20)} for a free slot, "
            f"started {_pl_when(e['started'])}"
        )
    else:
        what = (
            f"change {_pl_text(e['name'] or e['change'], 80)}"
            if e["change"]
            else ("orch pipeline start")
        )
        head = (
            f"Pipeline of {d}: run {_pl_text(e['run'], 20)} for {what}, "
            f"started {_pl_when(e['started'])}"
        )
    if e["paused"]:
        head += " (paused)"
    lines = [head]
    for i, step in enumerate(steps):
        status = _pl_status(e, i)
        row = f"  {i + 1:<3}{_pl_text(step, 60):<19}{status or '':<10}{_pl_info(e, step, status)}"
        lines.append(row.rstrip())
        if status == "held":
            h = e["hold"]
            tid = h["ticket"] if h and h["ticket"] else "its hold ticket"
            lines.append(
                f"  Retry: close {tid} or orch pipeline resume --repo {d}; "
                f"continue: orch pipeline skip {_pl_text(step, 60)} --repo {d}"
            )
    flying = slots.units(s, db)
    if flying:
        maximum = C.pipelines[db].get("max_changes", 1)
        shown_changes = ", ".join(
            f"{_pl_text(u.name, 100)} ("
            + {
                "change": f"plan {_pl_text(u.plan or '', 80)}",
                "bugs": "bug batch",
                "replan": "mini change",
            }[u.kind]
            + ")"
            for u in flying
        )
        lines.append(f"In flight ({len(flying)} of {maximum}): {shown_changes}")
    queue = sorted(slots.waiting(s, db), key=slots._rank)
    if queue:
        lines.append("Waiting for a slot: " + ", ".join(_pl_text(u.name, 100) for u in queue))
    for x in e["parked"]:
        shown_ticket = _pl_text(x["proposal"]["ticket"], 80)
        lines.append(f"parked: {_pl_text(x['batch'], 100)} ({shown_ticket})")
    if "propose" in steps:
        lines.append("Next batch: " + _pl_next(s, db, e)[1])
    lines.append("Last tick: " + (_pl_when(e["ticked"]) if e["ticked"] else "never"))
    if e["queue"]:
        queued = ", ".join(_pl_text(q, 120) for q in e["queue"])
        lines.append(f"Queued changes: {queued}")
    reqs = _pl_requests(s, db)
    if reqs:
        shown = []
        for r in reqs:
            word = " ".join(_pl_text(x, 40) for x in (r["action"], r["batch"], r["step"]) if x)
            shown.append(f"{word} ({_pl_when(r['at'])})")
        lines.append("Requests: " + ", ".join(shown))
    return lines


def _pl_json(s, db: str, configured: bool) -> dict:
    e = pipeline.entry(s, db)
    steps = (
        e["steps"]
        if e["run"] and e["state"] != "done"
        else (C.pipelines[db]["steps"] if configured else [])
    )
    nxt = pipeline.next_batch(s, db, live=False)[0] if configured else None
    keys = ("run", "change", "name", "started", "state", "paused", "index")
    return {
        "db": db,
        "configured": configured,
        **{k: e[k] for k in keys},
        "early": e["early"],
        "max_changes": C.pipelines.get(db, {}).get("max_changes", 1),
        "in_flight": [
            {
                **next((x for x in e["in_flight"] if x["key"] == u.key), {}),
                "name": u.name,
                "key": u.key,
                "kind": u.kind,
            }
            for u in slots.units(s, db)
        ],
        "slot_waiting": [
            {
                "key": u.key,
                "name": u.name,
                "kind": u.kind,
                "priority": u.priority,
                "since": u.since,
            }
            for u in sorted(slots.waiting(s, db), key=slots._rank)
        ],
        "parked": [
            {
                "batch": x["batch"],
                "proposal": x["proposal"]["ticket"],
                "change_ticket": x["change_ticket"],
                "run": x["run"],
                "at": x["at"],
            }
            for x in e["parked"]
        ],
        "steps": [{"name": n, "status": _pl_status(e, i)} for i, n in enumerate(steps)],
        **{k: e[k] for k in ("ticket", "hold", "batch", "proposal", "plan", "version", "tag")},
        "next_batch": nxt,
        "last_tick": e["ticked"],
        "queue": e["queue"],
        "requests": _pl_requests(s, db),
    }


def _pipeline_show(a) -> int:
    s = load_state()
    sec = s.get("pipeline")
    extra = sorted(k for k in sec if isinstance(k, str)) if isinstance(sec, dict) else []
    rows = [(db, db in C.pipelines) for db in all_dbs() if db in C.pipelines]
    rows += [(db, False) for db in extra if db not in C.pipelines]
    if a.json:
        doc = {
            "v": 1,
            "autonomy": C.candidates["autonomy"],
            "repos": [_pl_json(s, db, ok) for db, ok in rows],
        }
        print(json.dumps(doc))
    elif rows:
        print("\n".join("\n".join(_pl_table(s, db, ok)) for db, ok in rows))
    else:
        print("No repo has a pipeline ([repos.<db>.pipeline]).")
    return 0


def _pipeline_repo(a, s) -> tuple[str | None, int]:
    """The repo a writing action is for, or (None, exit code) after printing why."""
    action = a.action
    pipes = [db for db in all_dbs() if db in C.pipelines]
    if a.repo:
        if a.repo not in C.pipelines:
            print(
                f"orch pipeline: {_pl_text(a.repo, 80)} has no pipeline "
                f"([repos.{_pl_text(a.repo, 80)}.pipeline])",
                file=sys.stderr,
            )
            return None, 1
        return a.repo, 0
    if action == "start":
        batch = next(b for b in candidates.entry(s)["batches"] if b["name"] == a.batch)
        where = candidates.entry(s)["where"]
        dbs = {where.get(tid) for tid in batch["candidates"]}
        db = next(iter(dbs)) if len(dbs) == 1 else None
        if db in C.pipelines and "propose" in C.pipelines[db]["steps"]:
            return db, 0
        print(
            f"orch pipeline start: batch {a.batch} has candidates in several repos or in none "
            "with a pipeline; pass --repo",
            file=sys.stderr,
        )
        return None, 1
    if len(pipes) == 1:
        return pipes[0], 0
    if pipes:
        print(
            f"orch pipeline {action}: several repos have a pipeline; pass --repo", file=sys.stderr
        )
        return None, 2
    print(f"orch pipeline {action}: no repo has a pipeline", file=sys.stderr)
    return None, 1


def _pipeline_refusal(a, s, db: str) -> str | None:
    """Why the request cannot work (the table's checks `tick` repeats), or None."""
    e = pipeline.entry(s, db)
    if a.action == "start" and "propose" not in C.pipelines[db]["steps"]:
        return f"orch pipeline start: the pipeline of {_pl_text(db, 80)} has no propose step"
    confirming = (e["close_check"] or {}).get("state") == "unconfirmed"
    if a.action == "resume" and not (e["paused"] or e["state"] == "held" or confirming):
        return (
            f"orch pipeline resume: the pipeline of {_pl_text(db, 80)} is neither paused nor held"
        )
    if a.action == "skip":
        active = e["state"] != "done"
        cur = e["steps"][e["index"]] if active and e["index"] < len(e["steps"]) else None
        if a.step != cur:
            return (
                f"orch pipeline skip: the pipeline of {_pl_text(db, 80)} is at "
                f"{_pl_text(cur or 'no step', 60)}, not {_pl_text(a.step, 60)}"
            )
        p = e["proposal"]
        if a.step in ("propose", "approve-proposal") and p:
            # A closed, unmerged proposal of `propose` may be skipped (beads-orch-bi35j).
            if a.step == "approve-proposal" or not pipeline.proposal_closed(db, p):
                return f"orch pipeline skip: close proposal {p['ticket']} first"
    return None


def _pipeline_write(a) -> int:
    s = load_state()
    if a.action == "start":
        names = {b["name"] for b in candidates.entry(s)["batches"]}
        if not (candidates.NAME_RE.fullmatch(a.batch) and a.batch in names):
            print(
                f"orch pipeline start: no batch {_pl_text(a.batch, 80)} in the current ranking",
                file=sys.stderr,
            )
            return 1
    db, code = _pipeline_repo(a, s)
    if db is None:
        return code
    why = _pipeline_refusal(a, s, db)
    if why:
        print(why, file=sys.stderr)
        return 1
    now = datetime.now(UTC)
    key = f"{db}:{now.strftime('%Y%m%dT%H%M%S%f')}Z:{uuid.uuid4().hex[:8]}"
    req = {"db": db, "action": a.action, "at": candidates.iso(now)}
    if a.action == "start":
        req["batch"] = a.batch
    if a.action == "skip":
        req["step"] = a.step
    if not isinstance(s.get("pipeline_requests"), dict):
        s["pipeline_requests"] = {}
    s["pipeline_requests"][key] = req
    save_state(s)
    print(
        f"Requested {a.action} for the pipeline of {_pl_text(db, 80)}; "
        "orch run applies it at its next pass."
    )
    return 0


def cmd_pipeline(a) -> None:
    """Show the pipelines, or write one request; a failure raises SystemExit."""
    code = _pipeline_show(a) if a.action is None else _pipeline_write(a)
    if code:
        raise SystemExit(code)


def _rl_json(s, db: str) -> dict:
    e = pipeline.entry(s, db, pipeline.RELEASE)
    active = bool(e["run"]) and e["state"] != "done"
    step = e["steps"][e["index"]] if active and e["index"] < len(e["steps"]) else None
    return {
        "db": db,
        "run": e["run"] if active else None,
        "by": e["by"] if active else [],
        "step": step,
        "state": e["state"] if active else None,
        "since": e["since"] if active else None,
        "paused": e["paused"],
        "hold": e["hold"],
        "pending": e["pending"],
        "last": e["last"],
        "requests": _rl_requests(s, db),
    }


def _rl_requests(s, db: str) -> list[dict]:
    sec = s.get(pipeline.RELEASE.requests)
    out = []
    for k in sorted(k for k in sec if isinstance(k, str)) if isinstance(sec, dict) else []:
        r = sec[k]
        if k.startswith(f"{db}:") and isinstance(r, dict) and r.get("db") == db:
            out.append({x: r.get(x) if isinstance(r.get(x), str) else None for x in _RL_REQ_KEYS})
    return out


_RL_REQ_KEYS = ("action", "step", "at")


def _rl_table(s, db: str) -> list[str]:
    d = _pl_text(db, 80)
    j = _rl_json(s, db)
    if j["run"]:
        by = ", ".join(_pl_text(x, 100) for x in j["by"]) or pipeline.RELEASE_START_SOURCE
        head = f"Release pipeline of {d}: run {_pl_text(j['run'], 20)} by {by}"
        if j["paused"]:
            head += " (paused)"
        lines = [
            head,
            f"  step {_pl_text(j['step'] or 'none', 60)}, {j['state']}"
            f" since {_pl_when(j['since'])}",
        ]
    else:
        lines = [f"Release pipeline of {d}: no run" + (" (paused)" if j["paused"] else "")]
    h = j["hold"]
    if h:
        lines.append(
            f"  Hold: {_pl_text(h['reason'])}" + (f" → ticket {h['ticket']}" if h["ticket"] else "")
        )
    p = j["pending"]
    if p:
        by = ", ".join(_pl_text(x, 100) for x in p["by"])
        lines.append(f"  Pending: by {by}, since {_pl_when(p['at'])}")
    else:
        lines.append("  Pending: none")
    last = j["last"]
    if last and last.get("tag"):
        lines.append(
            f"  Last: {_pl_text(last.get('version'), 40)} (tag {_pl_text(last['tag'], 40)})"
        )
    else:
        lines.append("  Last: none")
    reqs = j["requests"]
    if reqs:
        shown = [
            f"{' '.join(_pl_text(x, 40) for x in (r['action'], r['step']) if x)}"
            f" ({_pl_when(r['at'])})"
            for r in reqs
        ]
        lines.append("  Requests: " + ", ".join(shown))
    return lines


def _release_dbs() -> list[str]:
    return [db for db in all_dbs() if db in getattr(C, "releases", {})]


def _release_show(a) -> int:
    s = load_state()
    dbs = _release_dbs()
    if a.repo is not None:
        dbs = [db for db in dbs if db == a.repo]
    if a.json:
        print(json.dumps({"v": 1, "repos": [_rl_json(s, db) for db in dbs]}))
    elif dbs:
        print("\n".join("\n".join(_rl_table(s, db)) for db in dbs))
    else:
        print("No repo has a release pipeline ([repos.<db>.release]).")
    return 0


def _release_repo(a) -> tuple[str | None, int]:
    action = a.action
    dbs = _release_dbs()
    if a.repo:
        if a.repo not in dbs:
            print(
                f"orch release {action}: {_pl_text(a.repo, 80)} has no release pipeline "
                f"([repos.{_pl_text(a.repo, 80)}.release])",
                file=sys.stderr,
            )
            return None, 1
        return a.repo, 0
    if len(dbs) == 1:
        return dbs[0], 0
    if dbs:
        print(
            f"orch release {action}: several repos have a release pipeline; pass --repo",
            file=sys.stderr,
        )
        return None, 2
    print(f"orch release {action}: no repo has a release pipeline", file=sys.stderr)
    return None, 1


def _release_refusal(a, s, db: str) -> str | None:
    e = pipeline.entry(s, db, pipeline.RELEASE)
    name = _pl_text(db, 80)
    if a.action == "resume" and not (e["paused"] or e["state"] == "held"):
        return f"orch release resume: the release pipeline of {name} is neither paused nor held"
    if a.action == "skip":
        active = e["state"] != "done"
        cur = e["steps"][e["index"]] if active and e["index"] < len(e["steps"]) else None
        if a.step != cur:
            return (
                f"orch release skip: the release pipeline of {name} is at "
                f"{_pl_text(cur or 'no step', 60)}, not {_pl_text(a.step, 60)}"
            )
    return None


def _release_write(a) -> int:
    s = load_state()
    db, code = _release_repo(a)
    if db is None:
        return code
    why = _release_refusal(a, s, db)
    if why:
        print(why, file=sys.stderr)
        return 1
    now = datetime.now(UTC)
    key = f"{db}:{now.strftime('%Y%m%dT%H%M%S%f')}Z:{uuid.uuid4().hex[:8]}"
    req = {"db": db, "action": a.action, "at": candidates.iso(now)}
    if a.action == "skip":
        req["step"] = a.step
    section = pipeline.RELEASE.requests
    if not isinstance(s.get(section), dict):
        s[section] = {}
    s[section][key] = req
    save_state(s)
    print(
        f"Requested {a.action} for the release pipeline of {_pl_text(db, 80)}; "
        "orch run applies it at its next pass."
    )
    return 0


def _release_after(a) -> int:
    """Set or remove `release_after_merge` on a ticket (ADR-0103 Decision 6)."""
    tid = a.id
    _check_ticket_id(tid)
    db = a.repo or find_db(tid, load_state())
    if db is None:
        print(f"orch release after: ticket {tid} is in no repo of this workspace", file=sys.stderr)
        return 1
    if db not in getattr(C, "releases", {}):
        print(
            f"orch release after: {_pl_text(db, 80)} has no release pipeline "
            f"([repos.{_pl_text(db, 80)}.release])",
            file=sys.stderr,
        )
        return 1
    try:
        i = issue(db, tid)
    except (OSError, subprocess.SubprocessError, RuntimeError) as ex:
        print(f"orch release after: cannot read {tid}: {type(ex).__name__}", file=sys.stderr)
        return 1
    if not i:
        print(f"orch release after: ticket {tid} is not in {_pl_text(db, 80)}", file=sys.stderr)
        return 1
    if i.get("status") == "closed":
        print(f"orch release after: {tid} is closed; use orch release start", file=sys.stderr)
        return 1
    if not metadata_support(db):
        print(
            f"orch release after: bd of {_pl_text(db, 80)} has no issue metadata; "
            "use orch release start",
            file=sys.stderr,
        )
        return 1
    try:
        if a.off:
            unset_metadata(db, tid, RELEASE_AFTER_KEY)
        else:
            set_metadata(db, tid, RELEASE_AFTER_KEY, "true")
    except (OSError, subprocess.SubprocessError, RuntimeError, ValueError) as ex:
        print(f"orch release after: bd failed: {type(ex).__name__}", file=sys.stderr)
        return 1
    stored = read_back_metadata(db, tid, RELEASE_AFTER_KEY, "true")
    if stored == a.off:
        print(f"orch release after: {tid} did not read back as expected", file=sys.stderr)
        return 1
    print(
        f"{tid}: release after merge removed"
        if a.off
        else f"{tid}: a release starts after it merges"
    )
    return 0


def cmd_release(a) -> None:
    """Show the release pipelines, or write one request or one flag; failure raises SystemExit."""
    if a.action is None:
        code = _release_show(a)
    elif a.action == "after":
        code = _release_after(a)
    else:
        code = _release_write(a)
    if code:
        raise SystemExit(code)


def cmd_prompts(a):
    """List bundled prompts, or copy them into the workspace's prompts_dir to customise."""
    if getattr(a, "action", None) == "show":
        return cmd_prompts_show(a)
    names = sorted(
        p.name
        for p in resources.files("beads_orch").joinpath("prompts").iterdir()
        if p.name.endswith(".md")
    )
    if not a.copy:
        print("\n".join(names))
        return
    if not C.prompts_dir:
        sys.exit("Set [workspace] prompts_dir in orch.toml first.")
    C.prompts_dir.mkdir(parents=True, exist_ok=True)
    for n in a.copy if a.copy != ["all"] else names:
        dst = C.prompts_dir / n
        if dst.exists():
            print(f"{dst} exists, kept.")
            continue
        dst.write_text(
            resources.files("beads_orch").joinpath("prompts", n).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        print(f"copied {n}")


def _skills_resolved(a) -> tuple[list, list[str]]:
    """Resolve the skills with the workspace's skills_dir if an orch.toml loads, else bundled."""
    skills_dir = None
    try:
        with contextlib.redirect_stdout(sys.stderr):
            path = find_config(a.config)
            skills_dir = C.load(path).skills_dir
    except SystemExit:
        pass  # no orch.toml: bundled skills only
    except (ConfigError, tomllib.TOMLDecodeError) as e:
        print(f"orch skills: {e}; using the bundled skills", file=sys.stderr)
    return skills.resolved(skills_dir)


def cmd_skills(a):
    """List the resolved skills, or install them into a directory (ADR-0091)."""
    found, messages = _skills_resolved(a)
    for m in messages:
        print(m, file=sys.stderr)
    if a.action == "list":
        for s in found:
            print(f"{s.name}  {s.source}  {s.description}")
        return
    targets = ("claude", "agents") if a.target == "all" else (a.target,)
    results = skills.install(Path(a.dir), found, targets, a.force, a.check)
    bad = False
    for path, state in results:
        print(f"{state}  {path}")
        bad = bad or state in ("differs", "missing")
    if bad:
        raise SystemExit(1)


PROMPT_RUN_TIME = ("BRANCH", "RESULT_PATH", "REFERENCE", "SNAPSHOT", "SYSTEM_DIR")


def _show_role_error(a_role: str) -> str:
    return f"prompts show: unknown role {one_line(a_role, 64)!r}; roles: " + ", ".join(
        one_line(r, 64) for r in C.roles
    )


def _show_select_role(a) -> tuple[str, str] | int:
    """Return (role, repo) for `prompts show <role> [--repo R]`, or the exit code."""
    from .config import level_of
    from .loop import AGENTLESS_KINDS

    if a.role not in C.roles:
        print(_show_role_error(a.role), file=sys.stderr)
        return 2
    rc = C.roles[a.role]
    level = rc.get("level", "repo")
    if rc.get("kind") in AGENTLESS_KINDS or not rc.get("prompt"):
        print(f"prompts show: role {a.role} runs no agent", file=sys.stderr)
        return 2
    dbs = [d for d in all_dbs() if level_of(d) == level]
    if a.repo is not None:
        if a.repo not in C.repos:
            print(
                f"prompts show: unknown repo {one_line(a.repo, 64)!r}; repos: "
                + ", ".join(one_line(d, 64) for d in all_dbs()),
                file=sys.stderr,
            )
            return 2
        if a.repo not in dbs:
            print(
                f"prompts show: role {a.role} does not run in repo {a.repo} (level {level})",
                file=sys.stderr,
            )
            return 2
        return a.role, a.repo
    if len(dbs) != 1:
        print(
            f"prompts show: role {a.role} runs in several repos; pass --repo (one of "
            + ", ".join(dbs)
            + ")",
            file=sys.stderr,
        )
        return 2
    return a.role, dbs[0]


def _show_select_ticket(a, s) -> tuple[str, str, dict] | int:
    """Return (role, repo, issue) for `prompts show --ticket T`, or the exit code."""
    from .config import level_of

    _check_ticket_id(a.ticket)
    tid = a.ticket
    try:
        db = find_db(tid, s)
        i = issue(db, tid) if db else {}
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        print(f"prompts show: cannot read ticket {tid}: {type(e).__name__}", file=sys.stderr)
        return 1
    if db is None or not i:
        print(f"prompts show: ticket {tid} is in no repo of this workspace", file=sys.stderr)
        return 2
    role = role_of(i)
    rc = C.roles.get(role) if role else None
    if not role or rc is None or rc.get("level", "repo") != level_of(db):
        print(f"prompts show: ticket {tid} has no role of repo {db}'s level", file=sys.stderr)
        return 2
    if rc.get("kind") not in ("work", "plan", "replan"):
        print(
            "prompts show: --ticket covers roles of kind work, plan and replan; "
            f"run prompts show {role}",
            file=sys.stderr,
        )
        return 2
    for given, got, what in ((a.role, role, "role"), (a.repo, db, "repo")):
        if given is not None and given != got:
            print(
                f"prompts show: {what} {one_line(given, 64)} differs from the {what} of ticket "
                f"{tid}: {one_line(got, 64)}",
                file=sys.stderr,
            )
            return 2
    return role, db, i


def _show_sizes(parts, cuts) -> list[dict]:
    """Per part: bytes, estimated tokens and the cut (None, or the original bytes and lines)."""
    from . import budget

    by_kind = {c.kind: c for c in cuts}
    out = []
    for p in parts:
        c = by_kind.get(p.kind)
        out.append(
            {
                "bytes": len(p.text.encode("utf-8")),
                "tokens": budget.estimate(p.text),
                "cut": None if c is None else {"bytes": c.orig_bytes, "lines": c.lines_left_out},
            }
        )
    return out


def _show_tool(a, role, rc, s, db, tid) -> str | None | int:
    """The tool whose budget `prompts show` uses: --tool, else the ticket's last tool when it
    is one of the role's tools, else the first one. Never consults pauses. Or the exit code."""
    tools = kinds.usable_tools(rc)
    if a.tool is not None:
        if a.tool not in tools:
            print(
                f"prompts show: tool {one_line(a.tool, 64)} is not a tool of role "
                f"{one_line(role, 64)}; tools: " + ", ".join(one_line(t, 64) for t in tools),
                file=sys.stderr,
            )
            return 2
        return a.tool
    last = kinds._session_tool(s, db, tid) if tid else None
    if last in tools:
        return last
    return tools[0] if tools else None


def _show_text(parts, run_time: list[str], sizes=None, budget_line: str | None = None) -> str:
    lines = []
    for n, p in enumerate(parts, 1):
        source = approval.clean(p.source).replace("\n", " ")
        size = ""
        if sizes is not None:
            z = sizes[n - 1]
            size = f" ({z['bytes']} B, ~{z['tokens']} tok"
            if z["cut"]:
                size += f", cut from {z['cut']['bytes']} B"
            size += ")"
        lines.append(f"── {n}. {source}{size} ──")
        if p.placeholders:
            lines.append(
                "placeholders: "
                + "; ".join(
                    f"${k} = {approval.clean(v).replace(chr(10), ' ')}"
                    for k, v in p.placeholders.items()
                )
            )
        body = approval.clean(p.text).split("\n")
        if body and body[-1] == "":
            body.pop()
        lines.extend(f"│ {line}" for line in body)
    last = "run time: " + (", ".join(run_time) or "(none)")
    if budget_line:
        last += "; " + budget_line
    lines.append(last)
    return "\n".join(lines)


def cmd_flow(a):
    return cmd_flow_show(a)


def cmd_flow_show(a):
    """Print orch's built-in flow from orch.toml alone: no state, lock, bd or process."""
    repo = C.system if a.repo is None else a.repo
    if repo not in all_dbs():
        print(f"flow show: unknown repo {one_line(repo, 64)!r}", file=sys.stderr)
        return 2
    doc = flowdef.build(C, repo, [a.level] if a.level else None)
    problems = flowdef.validate(doc)
    if problems:
        for p in problems:
            print(f"flow show: {p}", file=sys.stderr)
        return 1
    print(flowrender.render(doc, a.format))
    return 0


def cmd_graph(a):
    """Print the live work of all repos as orch-flow instances; takes no lock, writes nothing."""
    from . import graph

    if a.change is not None and not change_value_ok(a.change):
        print(f"graph: invalid change name {one_line(a.change, 64)!r}", file=sys.stderr)
        return 2
    mode = graph.Mode(ticket=a.ticket, change=a.change)
    try:
        doc, failed = graph.collect(mode)
    except LookupError as e:
        what = "change" if a.change is not None else "ticket"
        print(f"graph: unknown {what} {one_line(str(e), 64)!r}", file=sys.stderr)
        return 2
    for line in failed:
        print(line, file=sys.stderr)
    problems = flowdef.validate(doc)
    for p in problems:
        print(f"graph: {p}", file=sys.stderr)
    if problems:
        return 1
    print(flowrender.render(doc, a.format))
    return 1 if failed else 0


def cmd_prompts_show(a):
    """Print the next-run prompt of a role or ticket part by part; writes nothing (ADR-0063)."""
    from . import agents

    if a.ticket is None and a.role is None:
        print("prompts show: pass a role or --ticket", file=sys.stderr)
        return 2
    run_time = frozenset(PROMPT_RUN_TIME)
    s = load_state()
    ticket = None
    tool: str | None = None
    fitted = None
    if a.ticket is not None:
        picked = _show_select_ticket(a, s)
        if isinstance(picked, int):
            return picked
        role, db, ticket = picked
        rc = C.roles[role]
        chosen_tool = _show_tool(a, role, rc, s, db, ticket["id"])
        if isinstance(chosen_tool, int):
            return chosen_tool
        tool = chosen_tool
        kind = rc["kind"]
        st = _plain(ticket_repo(s).ticket(db, ticket["id"]).to_unit().data)
        tid = ticket["id"]
        try:
            if kind == "work":
                from .gitops import ticket_base

                parts = kinds.work_prompt_parts(
                    db,
                    ticket,
                    st,
                    rc,
                    refs=(),
                    snap=C.snap,
                    run_time=run_time,
                    tool=tool,
                    TICKET=tid,
                    BASE=ticket_base(db, ticket, s),
                )
            else:
                parts = kinds.meta_prompt_parts(
                    db,
                    ticket,
                    st,
                    rc,
                    s,
                    kind,
                    snap=C.snap,
                    ref=specs.spec_ref(ticket, db),
                    run_time=run_time,
                    tool=tool,
                    TICKET=tid,
                    DB=db,
                )
            if hasattr(parts, "parts"):
                fitted, parts = parts, parts.parts
        except (OSError, subprocess.SubprocessError, RuntimeError) as e:
            print(f"prompts show: cannot read ticket {tid}: {type(e).__name__}", file=sys.stderr)
            return 1
    else:
        chosen = _show_select_role(a)
        if isinstance(chosen, int):
            return chosen
        role, db = chosen
        rc = C.roles[role]
        kind = rc.get("kind", "work")
        if a.tool is not None:
            picked_tool = _show_tool(a, role, rc, s, db, "")
            if isinstance(picked_tool, int):
                return picked_tool
        parts = agents.render_parts(rc, db, snap=C.snap, run_time=run_time)
    head = parts[0].text if parts else ""
    used = [f"${n}" for n in PROMPT_RUN_TIME if re.search(r"\$" + n + r"(?![A-Za-z0-9_])", head)]
    sizes = _show_sizes(parts, fitted.cuts if fitted and not fitted.over else [])
    info = None
    if fitted is not None and tool is not None:
        from . import budget as _budget
        from .config import context_tokens, prompt_share_pct

        info = {
            "tool": tool,
            "context_tokens": context_tokens(tool),
            "share_pct": prompt_share_pct(),
            "tokens": _budget.budget_of(tool),
        }
    if a.json:
        doc = {
            "v": 1,
            "role": role,
            "repo": db,
            "ticket": ticket["id"] if ticket else None,
            "kind": kind,
            "parts": [
                {"source": p.source, "kind": p.kind, "text": p.text, **z}
                for p, z in zip(parts, sizes, strict=True)
            ],
            "placeholders": parts[0].placeholders if parts else {},
            "run_time": used,
        }
        if info is not None:
            doc["budget"] = info
        print(json.dumps(doc))
    else:
        line = None
        if info is not None and fitted is not None and tool is not None:
            line = (
                f"start prompt ~{fitted.tokens} tok of budget {info['tokens']} "
                f"(tool {approval.clean(tool)}: context_tokens {info['context_tokens']}, "
                f"share {info['share_pct']}%)"
            )
        print(_show_text(parts, used, sizes, line))
    return 0


def _config_names(what: str, given: str, known) -> str:
    return f"config show: unknown {what} {one_line(given, 64)!r}; {what}s: " + ", ".join(
        one_line(k, 64) for k in known
    )


def _config_ticket_paths(db: str, i: dict, s: dict) -> tuple[list[str], str | None]:
    """The changed paths of the ticket's branch against its target (read-only git), or the
    reason none is known. The branch name is orch's own (state or `branch_name`)."""
    from . import gitops

    held = ticket_repo(s).get(db, i["id"])
    branch = (held.branch if held is not None else None) or gitops.branch_name(i)
    rp = repo_path(db)
    try:
        target = gitops.ticket_base(db, i, s)
        tip = git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=rp, check=False)
        if tip.returncode:
            return [], f"branch {one_line(branch, 80)} does not exist"
        diff = git(
            "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff",
            f"{target}...refs/heads/{branch}", "--",
            cwd=rp, check=False,
        )  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return [], "git cannot tell"
    if diff.returncode:
        return [], f"git cannot diff {one_line(branch, 80)} against {one_line(target, 80)}"
    return [p for p in diff.stdout.split("\0") if p], None


def _config_select(a) -> tuple[Selection, str | None] | int:
    """Resolve --repo, --role and --ticket to one Selection, or return the exit code. Ticket
    data only picks a configured repo, role or path; the `role:` label is a lookup key."""
    from .layers import Selection

    dbs = all_dbs()
    if a.repo is not None and a.repo not in C.repos:
        print(_config_names("repo", a.repo, dbs), file=sys.stderr)
        return 2
    if a.role is not None and a.role not in C.roles:
        print(_config_names("role", a.role, C.roles), file=sys.stderr)
        return 2
    repo, role, note = a.repo, a.role, None
    paths: list[str] = []
    if a.ticket is not None:
        _check_ticket_id(a.ticket)
        tid = a.ticket
        s = load_state()
        try:
            db = find_db(tid, s)
            i = issue(db, tid) if db else {}
        except (OSError, subprocess.SubprocessError, RuntimeError) as e:
            print(f"config show: cannot read ticket {tid}: {type(e).__name__}", file=sys.stderr)
            return 1
        if db is None or not i:
            print(f"config show: ticket {tid} is in no repo of this workspace", file=sys.stderr)
            return 2
        label = role_of(i)
        if not label or label not in C.roles:
            shown = one_line(label, 64) if label else "(none)"
            print(
                f"config show: ticket {tid} has no configured role (label {shown!r})",
                file=sys.stderr,
            )
            return 2
        for given, got, what in ((a.role, label, "role"), (a.repo, db, "repo")):
            if given is not None and given != got:
                print(
                    f"config show: {what} {one_line(given, 64)} differs from the {what} of "
                    f"ticket {tid}: {one_line(got, 64)}",
                    file=sys.stderr,
                )
                return 2
        repo, role = db, label
        paths, why = _config_ticket_paths(db, i, s)
        if why is not None:
            note = f"no path is known for ticket {tid}: {why}"
    if repo is None and len(dbs) == 1:
        repo = dbs[0]
    if a.path is not None:
        if repo is None:
            print("config show: --path needs a repo; pass --repo or --ticket", file=sys.stderr)
            return 2
        paths, note = [a.path], None
    sel = Selection(repo, role, a.path, a.ticket, paths, a.key, a.diff)
    return sel, note


def cmd_config(a):
    return cmd_config_show(a)


def cmd_config_show(a):
    """Print the effective keys with their provenance; writes nothing, takes no lock (ADR-0086)."""
    from . import layers

    # log lines from records() go to stderr with --json
    picked = _config_select(a)
    if isinstance(picked, int):
        return picked
    sel, note = picked
    with contextlib.redirect_stdout(sys.stderr) if a.json else contextlib.nullcontext():
        recs = layers.records(C, sel)
        comps = layers.components(C, sel.repo, sel.paths)
        scopes = layers.scope_lines(C)
    if note:
        print(f"config show: {note}", file=sys.stderr)
    if a.json:
        print(json.dumps(layers.render_json(sel, recs, scopes, comps), ensure_ascii=False))
    else:
        print(layers.render_text(recs, scopes, comps), end="")
    return 0


PATH_ARGUMENTS: weakref.WeakSet[argparse.Action] = weakref.WeakSet()


def _complete_none(**_kwargs):
    return {}


def _completes(action: argparse.Action, kind: str) -> argparse.Action:
    """Declare what Tab offers for a value argument (ADR-0077 Decision 2).

    `kind` is a value kind (a key of `_COMPLETERS`), `none` (nothing) or `path` (file names, the
    only kind that falls back to argcomplete's default completer).
    """
    if kind == "path":
        PATH_ARGUMENTS.add(action)
    elif kind == "none":
        # fixed choices complete through argcomplete's own ChoicesCompleter
        if action.choices is None:
            action.completer = _complete_none  # type: ignore[attr-defined]
    else:
        action.completer = _COMPLETERS[kind]  # type: ignore[attr-defined]
    return action


def _arg(
    parser: argparse.ArgumentParser | argparse._ArgumentGroup, kind: str, *args, **kwargs
) -> argparse.Action:
    return _completes(parser.add_argument(*args, **kwargs), kind)


def add_ask_args(x: argparse.ArgumentParser, *, free_text_required: bool = True) -> None:
    # free_text_required=False (orch-agent) leaves the free-text options unset (None) so that
    # agentcli can tell "absent" from "empty" before it reads them from stdin (ADR-0008).
    text_default = "" if free_text_required else None
    _arg(x, "none", "--blocks", required=True, help="ticket the question blocks")
    _arg(x, "none", "--question", required=free_text_required, help="the question")
    _arg(x, "none", "--context", default=text_default, help="background for the answerer")
    _arg(
        x,
        "none",
        "--option",
        action="append",
        default=[] if free_text_required else None,
        help="a possible answer as KEY=TEXT (repeatable)",
    )
    _arg(x, "none", "--suggest", default=text_default, help="the asker's suggested answer")
    x.add_argument(
        "--answerer",
        choices=["opus", "human", "system"],
        default="opus",
        help="who answers: opus, human or system",
    )
    _arg(x, "repos", "--db", help="repo of the ticket (default: found by id)")


def add_ids_args(x: argparse.ArgumentParser) -> None:
    _arg(x, "none", "prefix", help="id prefix, e.g. ADR-, REQ- or R-")
    _arg(x, "none", "--count", default="1", help="how many ids to reserve (1–20)")


def add_backlog_args(x: argparse.ArgumentParser, *, free_text_required: bool = True) -> None:
    _arg(x, "none", "--title", required=free_text_required, help="ticket title")
    _arg(
        x,
        "none",
        "--details",
        default="" if free_text_required else None,
        help="ticket description",
    )
    _arg(x, "none", "--from", dest="from_", help="ticket the finding was discovered in")
    _arg(
        x,
        "none",
        "--file",
        dest="files",
        action="append",
        default=None,
        help="repo-relative path the finding concerns (repeatable, at most 20)",
    )
    _arg(
        x,
        "none",
        "--affects",
        type=lambda v: v.split(","),
        default=None,
        help="comma-separated: adr, architecture, setting, contract",
    )
    x.add_argument(
        "--type",
        default="task",
        choices=["task", "bug", "feature", "chore"],
        help="ticket type",
    )
    _arg(x, "repos", "--db", help="repo to file it in (default: found by --from)")


DESCRIPTION = (
    "Dispatch Beads tickets to coding agents in git worktrees, gate their work, "
    "and merge it after approval; for one repo or a workspace of repos."
)
EPILOG = """\
usual flow:
  orch doctor                       check this host and workspace
  orch plan TEXT | --change NAME    turn a request or spec into tickets
  orch run                          dispatch ready tickets to agents
  orch questions, orch answer ID    answer what agents asked
  orch pending, orch approve ID     record approvals of reviewed work
  orch status, orch logs, orch metrics
docs: README.md and docs/ in the beads-orch repository"""
HIDDEN_COMMANDS: frozenset[str] = frozenset()


def build_parser():
    p = argparse.ArgumentParser(
        prog="orch",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    _arg(
        p,
        "path",
        "--config",
        help=f"path to {CONFIG_NAME} (default: $ORCH_CONFIG or search upward)",
    )
    p.add_argument(
        "--version",
        action="version",
        version=f"orch {__version__}",
        help="show orch's version and exit",
    )
    sub = p.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    x = sub.add_parser("init", help=f"write a template {CONFIG_NAME} here")
    x.add_argument("--force", action="store_true", help="overwrite an existing orch.toml")
    x.add_argument(
        "--workspace", action="store_true", help="write the multi-repo workspace template"
    )
    x.add_argument(
        "--detect", action="store_true", help="with --json: print what init detects, write nothing"
    )
    x.add_argument("--json", action="store_true", help="with --detect: print JSON")
    x.set_defaults(f=cmd_init, needs_config=False)

    x = sub.add_parser("plan", help="turn a request or a spec into tickets")
    _arg(x, "none", "text", nargs="?", default="", help="the request in plain words")
    _arg(x, "path", "--file", help="read the request from FILE")
    _arg(x, "repos", "--repo", help="repo to plan in (default: the system repo)")
    _arg(
        x,
        "path",
        "--spec",
        help="spec folder in the repo: a Spec Kit feature (specs/003-name) "
        "or an OpenSpec change (openspec/changes/name)",
    )
    _arg(
        x,
        "changes",
        "--change",
        help="OpenSpec change name; short for --spec openspec/changes/NAME",
    )
    x.set_defaults(f=cmd_plan)

    x = sub.add_parser(
        "spec-constitution", help="print a Spec Kit constitution that points to AGENTS.md and ADRs"
    )
    _arg(x, "repos", "--repo", help="repo to write the constitution for (default: the system repo)")
    x.set_defaults(f=cmd_spec_constitution)

    x = sub.add_parser(
        "spec-context",
        help="print the agent context of a repo: a Spec Kit constitution or OpenSpec config.yaml",
    )
    _arg(x, "repos", "--repo", help="repo to print the context for (default: the system repo)")
    _arg(
        x,
        "none",
        "--format",
        required=True,
        choices=["speckit", "openspec"],
        help="speckit: the constitution; openspec: the text of openspec/config.yaml",
    )
    x.add_argument(
        "--write",
        action="store_true",
        help="merge the openspec context into openspec/config.yaml of the repo; no commit",
    )
    x.add_argument(
        "--force", action="store_true", help="with --write, replace an existing context and rules"
    )
    x.set_defaults(f=cmd_spec_context)

    x = sub.add_parser("run", help="dispatch ready tickets to agents")
    x.add_argument("--once", action="store_true", help="run one pass, then stop")
    _arg(x, "none", "--max", type=int, help="stop after N tickets")
    x.set_defaults(f=cmd_run)

    x = sub.add_parser("ask", help="ask a question that blocks a ticket")
    add_ask_args(x)
    x.set_defaults(f=cmd_ask)

    x = sub.add_parser("backlog", help="file an out-of-scope finding as a backlog ticket")
    add_backlog_args(x)
    x.set_defaults(f=cmd_backlog)

    x = sub.add_parser("ids", help="reserve the next free ids of a prefix such as ADR-, REQ-")
    add_ids_args(x)
    _arg(x, "repos", "--repo", help="repo to reserve in (default: the only repo)")
    x.set_defaults(f=cmd_ids)

    x = sub.add_parser("questions", help="list open questions for a human")
    x.add_argument("--all", action="store_true", help="include questions for opus and system")
    x.add_argument(
        "--triaged",
        action="store_true",
        help="list questions answered without you (triaged or repeated), newest first",
    )
    x.set_defaults(f=cmd_questions)

    x = sub.add_parser("answer", help="answer an open question")
    _arg(x, "questions", "qid", help="question id")
    _arg(x, "none", "answer", help="the answer text or option key")
    _arg(x, "none", "--note", help="a note kept with the answer")
    x.add_argument(
        "--general", action="store_true", help="also record the answer as a general decision"
    )
    x.set_defaults(f=cmd_answer)

    sub.add_parser("pending", help="list tickets waiting for approval").set_defaults(f=cmd_pending)
    x = sub.add_parser(
        "approve",
        help="record approvals; orch run merges the approved tickets",
        description=(
            "Tab completion offers ready-to-merge tickets (at most 20); other tickets, closed "
            "ones included, still work when typed."
        ),
    )
    _arg(x, "approve", "ids", nargs="+", help="ticket ids to approve")
    x.set_defaults(f=cmd_approve)
    sub.add_parser(
        "notify",
        help="send a notification for open human questions",
        description=(
            "Send a notification for open human questions using the configured notification "
            "channel. Use this to resend or check notifications on demand; orch run sends its "
            "own notifications as questions are filed."
        ),
    ).set_defaults(f=cmd_notify)
    sub.add_parser(
        "status", help="show the dispatcher's state, tickets in review and running steps"
    ).set_defaults(f=cmd_status)
    x = sub.add_parser(
        "queue", help="show which tickets orch run starts next and, with --all, why others wait"
    )
    _arg(x, "repos", "--repo", metavar="DB", help="only this repo")
    x.add_argument("--all", action="store_true", help="also list the tickets that wait, with why")
    x.add_argument("--json", action="store_true", help="print one JSON document")
    x.set_defaults(f=cmd_queue)
    x = sub.add_parser(
        "logs",
        help="list a ticket's journaled runs or print one run's log",
        description="Tab completion offers only tickets with journaled runs.",
    )
    _arg(x, "run-tickets", "ticket", help="ticket id")
    _arg(x, "repos", "--repo", help="repo of the ticket")
    g = x.add_mutually_exclusive_group()
    g.add_argument("--last", action="store_true", help="the ticket's last agent run")
    _arg(g, "none", "--run", type=int, metavar="N", help="the Nth agent run (1-based)")
    x.set_defaults(f=cmd_logs)
    x = sub.add_parser("metrics", help="sum the run journal per change, ticket, role, tool and day")
    _arg(
        x,
        "none",
        "--since",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="only runs since this day",
    )
    _arg(
        x,
        "none",
        "--host",
        metavar="HOST",
        help="only lines of this host id, or 'unknown' for lines without one",
    )
    _arg(
        x,
        "path",
        "--csv",
        type=Path,
        metavar="DIR",
        help="also write the tables as CSV files into DIR",
    )
    x.add_argument(
        "--tests",
        action="store_true",
        help="print the slowest tests, files and groups and the full-gate trend instead",
    )
    x.set_defaults(f=cmd_metrics)
    x = sub.add_parser(
        "unpause",
        help="end a provider pause early; without a provider, every pause and the dispatch pause",
    )
    _arg(x, "paused", "provider", nargs="?", help="provider to unpause (default: all)")
    x.set_defaults(f=cmd_unpause)
    x = sub.add_parser(
        "pause",
        help="pause one provider, or with --all every new ticket, until orch unpause "
        "or the given end",
    )
    _arg(x, "providers", "provider", nargs="?", help="a provider of a configured tool")
    x.add_argument(
        "--all",
        action="store_true",
        dest="all_",
        help="hold every new ticket and agent run; merges continue",
    )
    g = x.add_mutually_exclusive_group()
    _arg(g, "none", "--for", dest="for_", metavar="DURATION", help="<n>m, <n>h or <n>d")
    _arg(g, "none", "--until", metavar="TIME", help="HH:MM or YYYY-MM-DDTHH:MM, local time")
    _arg(x, "none", "--reason", metavar="TEXT", default="", help="why, shown by orch status")
    x.set_defaults(f=cmd_pause, pause_usage=x.format_usage())
    for name, fn, text in (
        ("expedite", cmd_expedite, "run a ticket tree or an OpenSpec change first"),
        ("unexpedite", cmd_unexpedite, "remove an expedite mark"),
    ):
        offered = (
            "open root tickets that are not expedited"
            if name == "expedite"
            else "expedited tickets"
        )
        x = sub.add_parser(
            name,
            help=text,
            description=(
                f"Tab completion offers {offered} (at most 20); other tickets, closed ones "
                "included, still work when typed."
                + (
                    " An expedited candidate's change ticket is expedited too."
                    if name == "expedite"
                    else ""
                )
            ),
        )
        g = x.add_mutually_exclusive_group(required=True)
        _arg(g, f"{name}-tickets", "ticket", nargs="?", help="root ticket id")
        _arg(g, "changes", "--change", metavar="NAME", help="OpenSpec change name")
        _arg(x, "repos", "--repo", help="repo of the ticket or change")
        x.set_defaults(f=fn)
    x = sub.add_parser(
        "candidates", help="rank and batch open OpenSpec candidates, apply accepted proposals"
    )
    x.add_argument("--json", action="store_true", help="print the ranking as one JSON object")
    cs = x.add_subparsers(
        dest="action", required=False, metavar="ACTION", help="without one: show the ranking"
    )
    cs.add_parser("rank", help="create a ranking ticket unless one is open")
    y = cs.add_parser("accept", help="apply the shown rows with these numbers, or all of them")
    _arg(
        y,
        "candidate-rows",
        "items",
        nargs="+",
        metavar="N|all",
        help="row numbers from orch candidates",
    )
    y = cs.add_parser(
        "pin",
        help="put the batches of these candidates first",
        description=(
            "Tab completion offers open `openspec-candidate` tickets (at most 20); other "
            "tickets, closed ones included, still work when typed."
        ),
    )
    _arg(
        y,
        "candidates",
        "names",
        nargs="*",
        metavar="CANDIDATE",
        help="open candidate ids, in order (batch names work for now, deprecated)",
    )
    y.add_argument("--clear", action="store_true", help="remove all pins")
    x.set_defaults(f=cmd_candidates)
    x = sub.add_parser("decisions", help="import, list, accept and retire decision records")
    ds = x.add_subparsers(
        dest="action", required=True, metavar="ACTION", help="what to do with decision records"
    )
    for name, help_text in (
        ("import", "import a decision log or ADR folder"),
        ("list", "list registered decision records and their states"),
        ("accept", "vouch for existing decision records"),
        ("retire", "take registered decision records out of the prompt"),
    ):
        y = ds.add_parser(
            name,
            help=help_text,
            description=(
                "Tab completion offers unregistered decision records (at most 20); other "
                "tickets, closed ones included, still work when typed."
                if name == "accept"
                else None
            ),
        )
        _arg(y, "repos", "--repo", required=True, metavar="DB", help="the repo database")
        if name == "import":
            _arg(y, "path", "path", help="decision log file or ADR folder")
            y.add_argument("--dry-run", action="store_true", help="show entries without writing")
            _arg(
                y,
                "none",
                "--only",
                action="append",
                default=[],
                metavar="KEY",
                help="import this key",
            )
        elif name == "accept":
            _arg(
                y, "decisions", "ids", nargs="+", metavar="ID", help="existing decision record ids"
            )
        elif name == "retire":
            _arg(y, "none", "ids", nargs="+", metavar="ID", help="registered decision record ids")
            _arg(y, "none", "--by", metavar="ID", help="the decision record that replaces them")
            _arg(y, "none", "--reason", required=True, help="why the records are retired")
    x.set_defaults(f=cmd_decisions)
    x = sub.add_parser("pipeline", help="show and control the change pipeline of each repo")
    x.add_argument("--json", action="store_true", help="print the pipelines as one JSON object")
    ps = x.add_subparsers(
        dest="action", required=False, metavar="ACTION", help="without one: show the pipelines"
    )
    for name, text in (
        ("start", "start a run at propose, or choose the batch of the run before it"),
        ("pause", "stop the pipeline before its next step"),
        ("resume", "continue a paused or held pipeline"),
        ("skip", "pass the current step without running it"),
    ):
        y = ps.add_parser(name, help=text)
        if name == "start":
            _arg(y, "batches", "batch", metavar="BATCH", help="a batch name of orch candidates")
        if name == "skip":
            _arg(y, "steps", "step", metavar="STEP", help="the current step of the run")
        _arg(
            y,
            "repos",
            "--repo",
            metavar="DB",
            help="the repo (default: the only one with a pipeline)",
        )
    x.set_defaults(f=cmd_pipeline)
    x = sub.add_parser("release", help="show and control the release pipeline of each repo")
    x.add_argument("--json", action="store_true", help="print the release pipelines as JSON")
    _arg(x, "repos", "--repo", metavar="DB", help="the repo (default: all with a release table)")
    ps = x.add_subparsers(
        dest="action", required=False, metavar="ACTION", help="without one: show the pipelines"
    )
    for name, text in (
        ("start", "ask for a release run (the source is orch release start)"),
        ("pause", "stop the release pipeline before its next step"),
        ("resume", "continue a paused or held release pipeline"),
        ("skip", "pass the current step of the release run without running it"),
        ("after", "flag a ticket so a release starts after it merges, or remove the flag"),
    ):
        y = ps.add_parser(name, help=text, description=text)
        if name == "skip":
            _arg(y, "steps", "step", metavar="STEP", help="the current step of the run")
        if name == "after":
            _arg(y, "none", "id", metavar="ID", help="the open ticket to flag")
            y.add_argument(
                "--off", action="store_true", help="remove the flag instead of setting it"
            )
        _arg(
            y,
            "repos",
            "--repo",
            metavar="DB",
            default=argparse.SUPPRESS,
            help="the repo (default: the only one with a release table)",
        )
    x.set_defaults(f=cmd_release)
    x = sub.add_parser("secret", help="store and check the secrets orch.toml refers to")
    ps = x.add_subparsers(
        dest="action", required=True, metavar="ACTION", help="what to do with the secret"
    )
    y = ps.add_parser("set", help="store a secret in the keyring (value from stdin or a prompt)")
    _arg(y, "secrets", "name", metavar="NAME", help="the secret name")
    y = ps.add_parser("check", help="show where each secret resolves from, never its value")
    _arg(
        y,
        "secrets",
        "names",
        nargs="*",
        metavar="NAME",
        help="secret names (default: those orch.toml uses)",
    )
    ps.add_parser("list", help="list the secret references of orch.toml and their sources")
    y = ps.add_parser("rm", help="remove a secret from the keyring")
    _arg(y, "secrets", "name", metavar="NAME", help="the secret name")
    x.set_defaults(f=cmd_secret)
    x = sub.add_parser("doctor", help="check this host, the configuration and the tools")
    x.add_argument("--gate", action="store_true", help="also run each repo's gate setup probe")
    x.add_argument("--live", action="store_true", help="also run each agent tool once (uses quota)")
    x.add_argument("--list", action="store_true", help="list the checks and exit")
    _arg(x, "checks", "--only", metavar="NAME", help="run only the check NAME")
    x.set_defaults(f=cmd_doctor, needs_config=False)
    x = sub.add_parser("gate", help="replay a stage's gate for a ticket or branch")
    gs = x.add_subparsers(
        dest="action", required=True, metavar="ACTION", help="what to do with a gate"
    )
    y = gs.add_parser(
        "run",
        help="run the gate orch would run, and move nothing",
        description="Run the gate orch would run for a stage, in the ticket's worktree or a "
        "temporary detached worktree of the branch. It writes no state, journal line, ticket "
        "change or ref. A remote backend runs only when named with --backend. Exit code: 0 "
        "passed, 1 failed, 2 env, timeout or unavailable.",
    )
    _arg(y, "none", "target", metavar="TICKET|BRANCH", help="a ticket id or a branch name")
    y.add_argument(
        "--stage",
        required=True,
        choices=GATE_STAGES_REPLAY,
        help="the gate stage to replay",
    )
    _arg(
        y,
        "backends",
        "--backend",
        action="append",
        metavar="NAME",
        help="run this gate backend instead of the stage's own; repeat to compare",
    )
    _arg(y, "repos", "--repo", metavar="DB", help="the repo of a branch (default: the only one)")
    y.set_defaults(f=cmd_gate_run)
    x = sub.add_parser("completion", help="print a shell completion script")
    x.add_argument(
        "shell", choices=["bash", "zsh", "fish"], help="the shell to print the script for"
    )
    x.set_defaults(f=cmd_completion, needs_config=False)
    x = sub.add_parser("skills", help="list or install the agent skills")
    ks = x.add_subparsers(dest="action", required=True, metavar="ACTION", help="what to do")
    ks.add_parser("list", help="list the resolved skills with source and description")
    y = ks.add_parser("install", help="write the skills into .claude/skills and .agents/skills")
    y.add_argument("--target", choices=["claude", "agents", "all"], default="all")
    _arg(y, "path", "--dir", default=".", metavar="D", help="directory to install into")
    y.add_argument("--force", action="store_true", help="overwrite differing files")
    y.add_argument("--check", action="store_true", help="write nothing; exit 1 if stale")
    x.set_defaults(f=cmd_skills, needs_config=False)
    x = sub.add_parser("prompts", help="list bundled prompts or copy them for customisation")
    _arg(
        x,
        "prompts",
        "--copy",
        nargs="+",
        metavar="NAME|all",
        help="copy these prompts (or all) into the workspace for customisation",
    )
    ps = x.add_subparsers(
        dest="action", required=False, metavar="ACTION", help="without one: list or copy"
    )
    y = ps.add_parser(
        "show",
        help="print the prompt a role or ticket gets, part by part",
        description=(
            "Tab completion offers open tickets with a `role:` label (at most 20); other "
            "tickets, closed ones and tickets beyond the bound included, still work when typed."
        ),
    )
    _arg(y, "roles", "role", nargs="?", metavar="ROLE", help="a role of orch.toml [roles]")
    _arg(y, "repos", "--repo", metavar="DB", help="the repo (default: the only one of the level)")
    _arg(
        y,
        "prompt-tickets",
        "--ticket",
        metavar="ID",
        help="show the next-run prompt of this ticket",
    )
    _arg(
        y,
        "none",
        "--tool",
        metavar="T",
        help="fit to the budget of this tool of the role (default: the ticket's last tool, "
        "else the role's first)",
    )
    y.add_argument("--json", action="store_true", help="print the parts as one JSON object")
    x.set_defaults(f=cmd_prompts)

    x = sub.add_parser("config", help="show the effective configuration with its provenance")
    cs = x.add_subparsers(dest="action", required=True, metavar="ACTION", help="what to do")
    y = cs.add_parser(
        "show",
        help="print each effective key with the scope, file and line that set it",
        description=(
            "Read-only: takes no lock, writes no state, Beads, git, snapshot or hook, and runs "
            "beside `orch run`. --ticket reads the ticket with bd show and the branch with "
            "read-only git."
        ),
    )
    _arg(
        y, "repos", "--repo", metavar="DB", help="only this repo below repos.* (default: the only)"
    )
    _arg(y, "roles", "--role", metavar="ROLE", help="only this role and its tools")
    _arg(y, "none", "--path", metavar="P", help="add the gate rules and command for this path")
    _arg(
        y,
        "prompt-tickets",
        "--ticket",
        metavar="ID",
        help="take repo, role and changed paths from this ticket",
    )
    _arg(y, "config-keys", "--key", metavar="K", help="only this key and the keys below it")
    y.add_argument("--diff", action="store_true", help="only keys that differ from the default")
    y.add_argument("--json", action="store_true", help="print one JSON object")
    x.set_defaults(f=cmd_config, skip_plugins=True)  # reads only; no hook event

    x = sub.add_parser(
        "graph",
        help="print the live tickets, changes and reviews as instances of the flow",
        description=(
            "Read-only: takes no lock, writes no state, journal or file, runs only bd list, "
            "show and ready, starts no agent. Without a selection it shows the open work and "
            "the tickets in review or waiting for approval of every repo."
        ),
    )
    g = x.add_mutually_exclusive_group()
    _arg(g, "none", "ticket", nargs="?", metavar="TICKET", help="only this ticket and its tree")
    _arg(g, "changes", "--change", metavar="NAME", help="only the tickets of this change")
    _arg(
        x,
        "none",
        "--format",
        choices=["text", "mermaid", "dot", "bpmn", "json"],
        default="text",
        help="output format (default: text)",
    )
    x.set_defaults(f=cmd_graph, skip_plugins=True)  # reads only; no hook event (ADR-0085)
    x = sub.add_parser("flow", help="print orch's built-in flow of tickets, changes and pipeline")
    fs = x.add_subparsers(dest="action", required=True, metavar="ACTION", help="what to do")
    y = fs.add_parser(
        "show",
        help="print the flow as text, Mermaid, DOT, BPMN or JSON",
        description=(
            "Read-only: reads orch.toml only, takes no lock, reads no state and starts no "
            "process. Without --level every level prints: pipeline, change, ticket."
        ),
    )
    _arg(y, "repos", "--repo", metavar="DB", help="the repo (default: the system repo)")
    _arg(
        y,
        "none",
        "--level",
        choices=["pipeline", "change", "ticket"],
        help="print only this level (default: all three)",
    )
    _arg(
        y,
        "none",
        "--format",
        choices=["text", "mermaid", "dot", "bpmn", "json"],
        default="text",
        help="output format (default: text)",
    )
    x.set_defaults(f=cmd_flow, skip_plugins=True)  # reads orch.toml only (ADR-0080)

    def set_subcommand_descriptions(parser: argparse.ArgumentParser) -> None:
        for action in parser._actions:
            if not isinstance(action, argparse._SubParsersAction):
                continue
            help_by_name = {choice.dest: choice.help for choice in action._choices_actions}
            for name, child in action.choices.items():
                if child.description is None:
                    description = help_by_name.get(name)
                    if isinstance(description, str) and description.strip():
                        child.description = description
                set_subcommand_descriptions(child)

    set_subcommand_descriptions(p)
    return p


COMPLETION_HINT = 'shell completion not installed: pip install "beads-orch[completion]"'


def _argcomplete():
    """The argcomplete module, or None without the `completion` extra (ADR-0077 D1)."""
    try:
        import argcomplete
        import argcomplete.completers
    except ImportError:
        return None
    return argcomplete


def _unknown_subcommand(parser: argparse.ArgumentParser, line: str) -> bool:
    """True when a word before the cursor names no subcommand of the command reached so far.

    argcomplete cannot parse an invalid choice and falls back to the top-level commands, so
    `orch accept <TAB>` would offer `--help --config ... candidates ...` (beads-orch-zj9a).
    The words are split the way argcomplete splits them (quotes kept, the word under the
    cursor left out), so a quoted option value with spaces stays one word.
    """
    from argcomplete.lexers import split_line  # lazy: only with the `completion` extra

    words = split_line(line)[3]
    current, i = parser, 1
    while i < len(words):
        word = words[i]
        i += 1
        if word.startswith("-"):
            action = next((a for a in current._actions if word in a.option_strings), None)
            if action is not None and action.nargs != 0 and "=" not in word:
                i += 1  # the option's value
            continue
        subparsers = next(
            (a for a in current._actions if isinstance(a, argparse._SubParsersAction)), None
        )
        if subparsers is None:
            return False  # positional arguments: nothing to check
        if word not in subparsers.choices:
            return True
        current = subparsers.choices[word]
    return False


def _complete_on_tab(parser: argparse.ArgumentParser) -> None:
    """Answer a Tab (`_ARGCOMPLETE` set); without the extra exit 1 and write nothing."""
    argcomplete = _argcomplete()
    if argcomplete is None:
        raise SystemExit(1)
    line = os.environ.get("COMP_LINE", "")
    try:
        line = line[: int(os.environ["COMP_POINT"])]
    except (KeyError, ValueError):
        pass
    if _unknown_subcommand(parser, line):
        raise SystemExit(0)  # no candidates: the shell offers nothing
    argcomplete.autocomplete(
        parser,
        default_completer=argcomplete.completers.FilesCompleter(),
        always_complete_options="long",
        exclude=sorted(HIDDEN_COMMANDS),
    )


GATE_STAGES_REPLAY = ("attempt", "integration", "base", "release")
_STATUS_OF_OUTCOME = {"passed": "pass", "failed": "fail", "timeout": "timeout", "env": "env"}


@contextlib.contextmanager
def _replay_worktree(rp: Path, ref: str):
    """A temporary detached worktree of `ref` under the run root, gone afterwards."""
    from . import gitops

    root = gitops.run_root()
    root.mkdir(parents=True, exist_ok=True)
    top = Path(tempfile.mkdtemp(prefix="orch-gate-run-", dir=root))
    path = top / "wt"
    try:
        git("worktree", "add", "--quiet", "--detach", str(path), ref, cwd=rp)
        yield path
    finally:
        git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
        shutil.rmtree(top, ignore_errors=True)
        git("worktree", "prune", cwd=rp, check=False)


def cmd_gate_run(a):
    """Replay a stage's gate for a ticket or branch; moves nothing (ADR-0079 Decision 10)."""
    from . import gitops
    from .gatebackends import RemoteBackend
    from .hooks import GATE_BACKENDS

    names = list(a.backend or [])
    for value in (a.target, *names):
        if not value or value.startswith("-"):
            print(
                f"gate run: refused {one_line(value, 64)!r}: it must not start with '-'",
                file=sys.stderr,
            )
            return 2
    db, ticket, item, branch, path = None, "", {}, a.target, None
    if "/" not in a.target and _ID_OK.fullmatch(a.target):
        db = find_db(a.target, load_state())
    if db is not None:
        ticket, item = a.target, issue(db, a.target)
        held = ticket_repo(load_state()).get(db, ticket)
        branch = (held.branch if held is not None else None) or gitops.branch_name(item)
        if gitops.wt_path(db, ticket).is_dir():
            path = gitops.wt_path(db, ticket)
    else:
        db = a.repo or (next(iter(C.repos)) if len(C.repos) == 1 else None)
        if db is None or db not in C.repos:
            print(
                "gate run: name the repo with --repo; repos: " + ", ".join(all_dbs()),
                file=sys.stderr,
            )
            return 2
        if git("check-ref-format", "--branch", a.target, cwd=repo_path(db), check=False).returncode:
            print(
                f"gate run: {one_line(a.target, 64)!r} is neither a ticket nor a branch name",
                file=sys.stderr,
            )
            return 2
    rp = repo_path(db)
    ref = f"refs/heads/{branch}"
    if path is None and git("rev-parse", "-q", "--verify", ref, cwd=rp, check=False).returncode:
        print(
            f"gate run: no worktree or branch {one_line(str(branch), 64)!r} in {db}",
            file=sys.stderr,
        )
        return 2
    configured = C.stage_backends(db, a.stage)
    if names:
        runs = [[n] for n in names]
    else:
        keep = []
        for n in configured:
            if issubclass(GATE_BACKENDS.get(n) or object, RemoteBackend):
                print(f"{n}: skipped (remote, name it with --backend)")
            else:
                keep.append(n)
        runs = [keep] if keep else []
    with contextlib.ExitStack() as stack:
        where = path if path is not None else stack.enter_context(_replay_worktree(rp, ref))
        done = gitops.replay_gate(db, item, where, a.stage, runs, ticket=ticket)
    if done is None:
        print(f"gate run: no gate command for stage {a.stage} in {db}", file=sys.stderr)
        return 2
    statuses: list[str] = []
    for replay in done:
        for run in replay.runs:
            status = _STATUS_OF_OUTCOME.get(run.outcome, "env")
            print(f"{run.backend or 'shell'}: {status} in {round(run.seconds)} s")
            for step in run.steps or ():
                if step.get("status") == "fail":
                    print(f"  step {one_line(str(step.get('name')), 80)}: fail")
        statuses.append(replay.done.result.status)
    if len(names) >= 2:
        print("backends agree" if len(set(statuses)) == 1 else "backends differ")
    if any(x in ("env", "timeout", "unavailable") for x in statuses):
        return 2
    return 1 if "fail" in statuses else 0


def cmd_completion(a):
    argcomplete = _argcomplete()
    if argcomplete is None:
        print(COMPLETION_HINT, file=sys.stderr)
        return 1
    print(
        argcomplete.shellcode(
            ["orch"], shell=a.shell, complete_arguments=["-o", "nospace"], argcomplete_script="orch"
        ),
        end="",
    )


def _load_for_doctor(config: str | None) -> str | None:
    """Load config, plugins and strategies; the reason when any of it fails (ADR-0023 D7)."""
    try:
        C.load(find_config(config))
    except ConfigError as e:
        return str(e)
    except SystemExit as e:
        return str(e.code)
    except Exception as e:  # noqa: BLE001 - a broken config is a `fail config` line
        return str(e)
    try:
        load_plugins()
    except SystemExit as e:
        return str(e.code)
    except Exception as e:  # noqa: BLE001
        return f"plugin loading failed: {type(e).__name__}: {e}"
    try:
        strategies.validate_strategies(C)
    except SystemExit as e:
        return str(e.code)
    except Exception as e:  # noqa: BLE001
        return str(e)
    return None


def _doctor_line(line) -> None:
    text = f"{line.status:<5}{line.label}  {line.message}"
    if line.hint and line.status != "ok":
        text += f"  — hint: {line.hint}"
    print(text)


def _secret_source(name: str) -> tuple[str, str | None]:
    """(text, places) for one name: its source, or "missing (<places>)"."""
    refs = {r.name: r for _, r in secrets.references(C.raw)}
    ref = refs.get(name, secrets.Ref(name))
    value = {"secret": name} if ref.env is None else {"secret": name, "env": ref.env}
    try:
        return secrets.source(value, None, C.keyring_service), None
    except secrets.SecretError as e:
        return f"missing ({e.places})", e.places


def _secret_env_var(name: str) -> str:
    for _, ref in secrets.references(C.raw):
        if ref.name == name:
            return ref.env or secrets.env_name(name)
    return secrets.env_name(name)


def _secret_value(service: str, name: str) -> str:
    if sys.stdin.isatty():
        return getpass.getpass(f"value for {service}/{name}: ")
    value = sys.stdin.readline()
    value = value.removesuffix("\n")
    return value.removesuffix("\r")


def cmd_secret(a) -> int:
    """Set, check, list or remove secrets; no output ever contains a value."""
    names = a.names if a.action == "check" else [getattr(a, "name", None)]
    for name in names:
        if name is not None and not secrets.NAME_RE.fullmatch(name):
            print(
                f"orch secret {a.action}: secret name must match [a-z0-9][a-z0-9-]{{0,62}}",
                file=sys.stderr,
            )
            return 2
    service = C.keyring_service
    if a.action in ("set", "rm"):
        if not secrets.has_keyring():
            print(f"orch secret {a.action}: {secrets.EXTRA_HINT}", file=sys.stderr)
            return 2
        name = a.name
        try:
            if a.action == "set":
                value = _secret_value(service, name)
                if not value:
                    print("orch secret set: empty value, nothing stored", file=sys.stderr)
                    return 2
                secrets.store(name, value, service)
                print(f"stored {service}/{name}")
                return 0
            removed = secrets.remove(name, service)
        except secrets.SecretError as e:
            print(f"orch secret {a.action}: {e}", file=sys.stderr)
            return 1
        print(f"{'removed' if removed else 'no entry'} {service}/{name}")
        var = _secret_env_var(name)
        if os.environ.get(var):
            print(f"note: {var} is set in the environment; orch secret rm cannot remove it")
        return 0 if removed else 1
    refs = secrets.references(C.raw)
    if a.action == "list":
        for key, ref in refs:
            text, _ = _secret_source(ref.name)
            print(f"{ref.name}  {secrets.key_text(key)}  {text}")
        if not refs:
            print("no secret references")
        return 0
    wanted = a.names or list(dict.fromkeys(ref.name for _, ref in refs))
    code = 0
    for name in wanted:
        text, places = _secret_source(name)
        print(f"{name}: {text}")
        code = 1 if places is not None else code
    if not wanted:
        print("no secret references")
    return code


def cmd_doctor(a):
    builtin = {c.name for c in doctor.checks()}
    error = _load_for_doctor(a.config)
    cfg = None if error else C
    if cfg is not None and (a.gate or a.live) and own_agent_workspace(C.path):
        print(f"orch doctor: {AGENT_RUN_REFUSAL}", file=sys.stderr)
        raise SystemExit(2)
    registered = [c for c in doctor.checks() if cfg is not None or c.name in builtin]
    if a.list:
        for c in registered:
            flag = f" (--{c.flag})" if c.flag else ""
            print(f"{c.name:<14}{c.scope:<6}{doctor._clean(c.doc, 200)}{flag}")
        if cfg is None:
            print("(plugin checks not listed: configuration not loaded)")
        return
    if a.only is not None:
        check = next((c for c in registered if c.name == a.only), None)
        if check is None:
            print(f"orch doctor: unknown check '{a.only}'; see orch doctor --list", file=sys.stderr)
            raise SystemExit(2)
        if check.flag and not getattr(a, check.flag):
            print(f"orch doctor: check '{a.only}' needs --{check.flag}", file=sys.stderr)
            raise SystemExit(2)
    only = None if a.only is None else [a.only]
    lines = doctor.run(
        doctor.make_context(cfg, error), only, deep=a.gate, live=a.live, report=_doctor_line
    )
    counts = {s: sum(1 for ln in lines if ln.status == s) for s in doctor.STATUSES}
    summary = f"doctor: {counts['ok']} ok, {counts['warn']} warn, {counts['fail']} fail"
    if cfg is None:
        skipped = sum(
            1
            for c in registered
            if c.needs_config
            and (a.only is None or c.name == a.only)
            and (c.flag is None or getattr(a, c.flag))
        )
        if skipped:
            summary += f", {skipped} checks skipped (configuration not loaded)"
    print(summary)
    if counts["fail"]:
        raise SystemExit(1)


COMPLETE_MAX_TITLE = 80
COMPLETE_MAX_TICKETS = 20
COMPLETE_CACHE_TTL = 10
COMPLETE_CACHE_MAX_BYTES = 1 << 20
COMPLETE_CACHE_MAX_IDS = 1000
_COMPLETION_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$")


def _complete_word(values) -> list[str]:
    """Keep only validated words, from every source and every cache (ADR-0077 Decision 5)."""
    return [v for v in values if isinstance(v, str) and _COMPLETION_VALUE.fullmatch(v)]


def _complete_title(text) -> str:
    """A description for zsh and fish: one printable line of at most 80 characters."""
    if not isinstance(text, str):
        return ""
    text = re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|.)?", "", text)
    text = re.sub(r"[\n\r\t\v\f]", " ", text)
    text = "".join(c for c in text if c.isprintable())
    text = re.sub(r" {2,}", " ", text).strip()
    if len(text) > COMPLETE_MAX_TITLE:
        text = text[: COMPLETE_MAX_TITLE - 1].rstrip() + "…"
    return text


def _complete_titled(titles) -> dict[str, str]:
    """Validated ids with cleaned descriptions; an empty description keeps the id."""
    if not isinstance(titles, dict):
        return {}
    return {i: _complete_title(t) for i, t in titles.items() if _complete_word([i])}


def _cache_read(kind: str, repo: str | None = None) -> dict[str, str] | None:
    """The cached ids of `kind` with their titles when the cache is valid and fresh, else None."""
    path = C.data / f"completion-{kind}.json"
    try:
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > COMPLETE_CACHE_MAX_BYTES:
            return None
        with os.fdopen(fd, "rb", closefd=False) as f:
            d = json.loads(f.read(COMPLETE_CACHE_MAX_BYTES + 1))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    if not isinstance(d, dict) or d.get("v") != 1 or d.get("config") != str(C.path):
        return None
    if d.get("repo") != repo:
        return None
    t, ids = d.get("time"), d.get("ids")
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        return None
    if not 0 <= time.time() - t < COMPLETE_CACHE_TTL:
        return None
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        return None
    titles = d.get("titles")
    titles = titles if isinstance(titles, dict) else {}
    return _complete_titled({i: titles.get(i) for i in ids})


def _cache_write(kind: str, ids: dict[str, str], repo: str | None = None) -> None:
    """Write the cache atomically; only into an existing data directory; errors are ignored."""
    if not C.data.is_dir():
        return
    name = f"completion-{kind}.json"
    body = {
        "v": 1,
        "config": str(C.path),
        "repo": repo,
        "time": time.time(),
        "ids": list(ids)[:COMPLETE_CACHE_MAX_IDS],
        "titles": {i: ids[i] for i in list(ids)[:COMPLETE_CACHE_MAX_IDS] if ids[i]},
    }
    try:
        util.atomic_write(C.data / name, json.dumps(body), mode=0o600)
    except OSError:
        pass


def _complete_dbs(parsed_args) -> list[str]:
    """The repos a ticket completion reads: the typed `--repo` when configured, else all."""
    repo = getattr(parsed_args, "repo", None)
    if repo is None:
        return all_dbs()
    return [repo] if repo in C.repos else []


def _bd_ids(kind: str, parsed_args, rows_of, limit: int = COMPLETE_CACHE_MAX_IDS) -> dict[str, str]:
    """Ids of `kind` with titles from one cached `bd list` per repo: `rows_of(db)` gives
    (priority, id, title)."""
    repo = getattr(parsed_args, "repo", None)
    cached = _cache_read(kind, repo)
    if cached is not None:
        return dict(list(cached.items())[:limit])
    rows: list[tuple[int, str, str | None]] = []
    for db in _complete_dbs(parsed_args):
        rows += rows_of(db)
    out = _complete_titled({i: t for _, i, t in sorted(rows, key=lambda r: r[:2])})
    out = dict(list(out.items())[:COMPLETE_CACHE_MAX_IDS])
    _cache_write(kind, out, repo)
    return dict(list(out.items())[:limit])


def _priority(x) -> int:
    p = x.get("priority")
    return p if isinstance(p, int) and not isinstance(p, bool) else 4


def _completer(needs_config: bool = True, with_args: bool = False):
    """A completer of `kind`: loads the config without plugins, honours a typed `--config`,
    returns validated words and `{}` on any error; it writes nothing to stderr (REQ-125 c)."""

    def wrap(values):
        def completer(prefix="", parsed_args=None, **_kwargs):
            try:
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    if needs_config:
                        C.load(find_config(getattr(parsed_args, "config", None)))
                    found = values(parsed_args) if with_args else values()
                    if isinstance(found, dict):
                        return _complete_titled(found)
                    return _complete_word(found)
            except (Exception, SystemExit):  # noqa: BLE001 - never fail a completion
                return {}

        completer.__name__ = values.__name__
        return completer

    return wrap


@_completer()
def _complete_questions() -> dict[str, str]:
    return {q["id"]: q.get("question") for q in q_all() if not q.get("answer")}


@_completer()
def _complete_approve() -> dict[str, str]:
    cached = _cache_read("approve")
    if cached is None:
        cached = _complete_titled(
            {
                x["id"]: x.get("title")
                for db in all_dbs()
                for x in open_issues(db)
                if has_label(db, x, "ready-to-merge")
            }
        )
        cached = dict(list(cached.items())[:COMPLETE_CACHE_MAX_IDS])
        _cache_write("approve", cached)
    return dict(list(cached.items())[:COMPLETE_MAX_TICKETS])


@_completer(with_args=True)
def _complete_prompt_tickets(parsed_args) -> dict[str, str]:
    return _bd_ids(
        "prompt-tickets",
        parsed_args,
        lambda db: [(_priority(x), x["id"], x.get("title")) for x in open_issues(db) if role_of(x)],
        limit=COMPLETE_MAX_TICKETS,
    )


@_completer(with_args=True)
def _complete_run_tickets(parsed_args) -> dict[str, str]:
    repos = set(_complete_dbs(parsed_args))
    last: dict[str, str] = {}
    for e in journal.read():
        t = e.get("ticket")
        when = e.get("end") or e.get("start")
        if e.get("type") == "agent" and isinstance(t, str) and isinstance(when, str):
            if e.get("repo") in repos and when >= last.get(t, ""):
                last[t] = when
    ids = sorted(last, key=lambda t: last[t], reverse=True)[:COMPLETE_MAX_TICKETS]
    repo = getattr(parsed_args, "repo", None)
    cached = _cache_read("run-tickets", repo)
    titles = cached if cached is not None else {}
    if cached is None:
        titles = {}
        repos_with_ids = {
            e["repo"]
            for e in journal.read()
            if e.get("ticket") in ids and isinstance(e.get("repo"), str)
        }
        for db in repos_with_ids & repos:
            try:
                rows = tracker(db).all()
                if not isinstance(rows, list):
                    continue
                titles.update(
                    {
                        row["id"]: row.get("title")
                        for row in rows
                        if isinstance(row, dict) and row.get("id") in ids
                    }
                )
            except Exception as exc:  # noqa: BLE001 - a failed repo still offers its journal ids
                util.log(f"completion could not read ticket titles from {db}: {exc}")
                continue
        titles = _complete_titled({i: titles.get(i) for i in ids})
        _cache_write("run-tickets", titles, repo)
    return _complete_titled({i: titles.get(i) for i in ids})


def _open_titles(parsed_args) -> dict[str, str | None]:
    """Titles of the open tickets of the repos a completion reads."""
    return {x["id"]: x.get("title") for db in _complete_dbs(parsed_args) for x in open_issues(db)}


def _expedited_tickets(parsed_args) -> list[dict]:
    repos = set(_complete_dbs(parsed_args))
    return [
        m
        for m in _marks(load_state())
        if isinstance(m, dict) and m.get("kind") == "ticket" and m.get("db") in repos
    ]


@_completer(with_args=True)
def _complete_expedite_tickets(parsed_args) -> dict[str, str]:
    marked = {m.get("id") for m in _expedited_tickets(parsed_args)}
    ids = _bd_ids(
        "expedite-tickets",
        parsed_args,
        lambda db: [
            (_priority(x), x["id"], x.get("title")) for x in open_issues(db) if "." not in x["id"]
        ],
    )
    return dict([(i, t) for i, t in ids.items() if i not in marked][:COMPLETE_MAX_TICKETS])


@_completer(with_args=True)
def _complete_unexpedite_tickets(parsed_args) -> dict[str, str | None]:
    marks = _expedited_tickets(parsed_args)
    ids = list(dict.fromkeys(m.get("id") for m in reversed(marks)))[:COMPLETE_MAX_TICKETS]
    titles = _open_titles(parsed_args)
    return {i: titles.get(i) for i in ids}


@_completer(with_args=True)
def _complete_candidates(parsed_args) -> dict[str, str]:
    return _bd_ids(
        "candidates",
        parsed_args,
        lambda db: [
            (_priority(x), x["id"], x.get("title"))
            for x in open_issues(db)
            if candidates.is_candidate(x)
        ],
        limit=COMPLETE_MAX_TICKETS,
    )


def _candidate_row_label(r: candidates.Row) -> str:
    """The short action of a ranking row, as `orch candidates` names it."""
    item = r.item
    if r.key.startswith("batch:"):
        return f"batch {item.get('name')}"
    if r.key.startswith("bugs:"):
        return f"bug batch {item.get('name')}"
    if r.key.startswith("tr:"):
        return f"verdict {item.get('id')}: {item.get('verdict')}"
    return candidates._hk_text(item)


@_completer(with_args=True)
def _complete_candidate_rows(parsed_args) -> dict[str, str]:
    """Row numbers of the shown table `orch candidates` displayed, plus `all`; numbers already
    typed are left out. Numbers follow the shown binding, as `accept` resolves them, not the live
    ranking. Reads state only: no ticket is opened, no state is written."""
    if C.candidates["autonomy"] == 0:
        return {}  # accept refuses everything at autonomy 0
    s = load_state()
    e = candidates.entry(s)
    shown = e["shown"]
    if e["ticket"] is None or shown is None:
        return {}
    if shown["ticket"] != e["ticket"] or shown["at"] != e["at"]:
        return {}  # accept refuses a stale table
    typed = [t for t in (getattr(parsed_args, "items", None) or []) if isinstance(t, str)]
    if "all" in typed:
        return {}
    by_key = {r.key: r for r in candidates.rows(e, candidates._expedited(s))}
    keys = shown["keys"]
    if any(k not in by_key for k in keys):
        return {}  # accept refuses a table whose rows changed
    taken = {int(t) for t in typed if t.isascii() and t.isdigit()}
    out = {str(n): _candidate_row_label(by_key[k]) for n, k in enumerate(keys, 1) if n not in taken}
    if not typed:
        out["all"] = "every row shown"  # accept refuses all mixed with row numbers
    return out


@_completer(with_args=True)
def _complete_decisions(parsed_args) -> dict[str, str]:
    s = load_state()

    def rows_of(db: str) -> list[tuple[int, str, str | None]]:
        known = decisions.registry(s, db)
        rows = decisions.records(db).items()
        return [(0, r, row.get("title")) for r, row in rows if r not in known]

    return _bd_ids("decisions", parsed_args, rows_of, limit=COMPLETE_MAX_TICKETS)


@_completer()
def _complete_providers() -> list[str]:
    return sorted({strategies.provider_of(t) for t in C.tools})


@_completer()
def _complete_paused() -> list[str]:
    now = datetime.now(UTC)
    return [
        k
        for k, e in pause_entries(load_state(), now).items()
        if e["until"] is None or e["until"] > now
    ]


@_completer(needs_config=False)
def _complete_prompts() -> list[str]:
    names = sorted(
        p.name
        for p in resources.files("beads_orch").joinpath("prompts").iterdir()
        if p.name.endswith(".md")
    )
    return [*names, "all"]


@_completer()
def _complete_changes() -> list[str]:
    names: set[str] = set()
    for db in all_dbs():
        try:
            found = list((repo_path(db) / "openspec" / "changes").iterdir())
        except OSError:
            continue
        for d in found:
            try:
                if d.is_dir():
                    names.add(check_change_name(d.name))
            except (OSError, ValueError):
                pass
    return sorted(names)


@_completer()
def _complete_backends() -> list[str]:
    names = set(hooks.BUILTIN_GATE_BACKENDS)  # local data only: no plugin loading (ADR-0077)
    for db in all_dbs():
        for stage in C.repos[db].get("gate_backends", {}):
            names.update(C.stage_backends(db, stage))
    return sorted(names)


@_completer()
def _complete_repos() -> list[str]:
    return sorted(all_dbs())


@_completer()
def _complete_roles() -> list[str]:
    return sorted(C.roles)


@_completer(needs_config=False)
def _complete_config_keys() -> list[str]:
    from . import confkeys

    return [k.path for k in confkeys.KEYS]


@_completer(needs_config=False)
def _complete_checks() -> list[str]:
    return [c.name for c in doctor.checks()]


@_completer()
def _complete_secrets() -> list[str]:
    return sorted({ref.name for _, ref in secrets.references(C.raw)})


@_completer()
def _complete_batches() -> list[str]:
    return [b["name"] for b in candidates.entry(load_state())["batches"]]


@_completer(with_args=True)
def _complete_steps(parsed_args) -> list[str]:
    s = load_state()
    out: list[str] = []
    release = getattr(parsed_args, "cmd", None) == "release"
    for db in _complete_dbs(parsed_args):
        if release:
            e = pipeline.entry(s, db, pipeline.RELEASE) if db in C.releases else None
        else:
            e = pipeline.entry(s, db) if db in C.pipelines else None
        if e and e["state"] != "done" and e["index"] < len(e["steps"]):
            out.append(e["steps"][e["index"]])
    return list(dict.fromkeys(out))


_COMPLETERS = {
    "questions": _complete_questions,
    "approve": _complete_approve,
    "prompt-tickets": _complete_prompt_tickets,
    "run-tickets": _complete_run_tickets,
    "expedite-tickets": _complete_expedite_tickets,
    "unexpedite-tickets": _complete_unexpedite_tickets,
    "candidates": _complete_candidates,
    "candidate-rows": _complete_candidate_rows,
    "decisions": _complete_decisions,
    "providers": _complete_providers,
    "paused": _complete_paused,
    "prompts": _complete_prompts,
    "changes": _complete_changes,
    "repos": _complete_repos,
    "backends": _complete_backends,
    "roles": _complete_roles,
    "config-keys": _complete_config_keys,
    "checks": _complete_checks,
    "secrets": _complete_secrets,
    "batches": _complete_batches,
    "steps": _complete_steps,
}


REFUSED_IN_AGENT_RUN = frozenset(
    {"run", "plan", "approve", "answer", "notify", "unpause", "pause", "secret", "decisions"}
)
REFUSED_ACTIONS_IN_AGENT_RUN = frozenset(
    {
        ("candidates", "rank"),
        ("candidates", "accept"),
        ("candidates", "pin"),
        ("pipeline", "start"),
        ("pipeline", "pause"),
        ("pipeline", "resume"),
        ("pipeline", "skip"),
        ("release", "start"),
        ("release", "pause"),
        ("release", "resume"),
        ("release", "skip"),
        ("release", "after"),
    }
)
READ_ONLY_COMMANDS = frozenset(
    {"status", "pending", "questions", "metrics", "config", "flow", "completion", "prompts"}
)
AGENT_RUN_REFUSAL = "dispatcher commands are not available inside an agent run"


def _read_only(a) -> bool:
    """True for a parsed listing command; `prompts --copy` and `metrics --csv` write files."""
    writes = (a.cmd == "prompts" and getattr(a, "copy", None)) or (
        a.cmd == "metrics" and getattr(a, "csv", None) is not None
    )
    return a.cmd in READ_ONLY_COMMANDS and not writes


def main(argv=None):
    if hasattr(signal, "SIGPIPE"):
        # a vanished reader (`| tee` killed by Ctrl-C) must not kill a state change; only a
        # parsed read-only operation gets the default action (below)
        signal.signal(signal.SIGPIPE, signal.SIG_IGN)
        util.guard_console()
    for stream in (sys.stdout, sys.stderr):  # a redirected Windows stream defaults to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = build_parser()
    if "_ARGCOMPLETE" in os.environ:
        _complete_on_tab(parser)
    a = parser.parse_args(argv)
    if hasattr(signal, "SIGPIPE") and _read_only(a):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # `orch status | head` prints no traceback
    if getattr(a, "needs_config", True):
        try:
            # load log lines go to stderr when the command prints one JSON document
            quiet = getattr(a, "json", False) and (a.cmd, getattr(a, "action", None)) == (
                "config",
                "show",
            )
            with contextlib.redirect_stdout(sys.stderr) if quiet else contextlib.nullcontext():
                C.load(find_config(a.config))
        except ConfigError as e:
            print(e, file=sys.stderr)
            raise SystemExit(2) from e
        if a.cmd in REFUSED_IN_AGENT_RUN and own_agent_workspace(C.path):
            print(f"orch {a.cmd}: {AGENT_RUN_REFUSAL}", file=sys.stderr)
            raise SystemExit(2)
        if (a.cmd, getattr(a, "action", None)) in REFUSED_ACTIONS_IN_AGENT_RUN and (
            own_agent_workspace(C.path)
        ):
            print(f"orch {a.cmd} {a.action}: {AGENT_RUN_REFUSAL}", file=sys.stderr)
            raise SystemExit(2)
        if not getattr(a, "skip_plugins", False):
            load_plugins()  # hooks also fire for answer and approve
            try:
                strategies.validate_strategies(C)
            except ConfigError as e:
                print(e, file=sys.stderr)
                raise SystemExit(2) from e
    rc = a.f(a)
    if isinstance(rc, int) and rc:
        raise SystemExit(rc)
