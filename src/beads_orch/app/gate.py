"""The gate composition: every gate orch starts, from the service's plan and the adapter's run.

`run_gate` (attempt and merge), `release_gate`, `replay_gate` (`orch gate run`), the gate command
readers, the journal and flaky writers, and `TicketGate`, the `GateRunner` that `MergeService`
gets (ADR-0163 Decision 4, REQ-693). Policy comes from `services.gate`, processes and files from
`adapters.gate`. This module does not import `gitops`.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NamedTuple

from ..adapters import gate as gate_adapter
from ..adapters.beads.bd import flaky_note, issue
from ..adapters.gatebackends import RemoteBackend, StageResult, run_stage, stage_fingerprints
from ..adapters.notify import event as notify_event
from ..adapters.notify import ticket_text
from ..core.admission import is_rule_work
from ..platform import hooks, journal
from ..platform.config import GATE_STAGES, C, base_of, key
from ..platform.hooks import emit
from ..platform.util import log
from ..ports.gate_runner import GateOutcome, GateRequest
from ..services import gate as gate_policy
from ..services.gate import GatePlan
from ..store.tickets import _thaw
from ..store.tickets import tickets as ticket_repo


def _test_line_entry(i: dict) -> str | None:
    """Find the first TEST: line, distinguishing an empty value from no line."""
    for line in (i.get("description") or "").splitlines():
        if line.strip().upper().startswith("TEST:"):
            return line
    return None


_NON_STRING_TEST_LOGGED: set[str] = set()


def gate_command(i: dict) -> tuple[str, str] | None:
    """The ticket's gate command and its source: `metadata.test` first, else the TEST: line.

    Returns (command, "field" | "description"), or None when neither exists (ADR-0082). A
    `test` value that is not a string is ignored and logged once per ticket and process.
    """
    metadata = i.get("metadata")
    value = metadata.get("test") if isinstance(metadata, dict) else None
    if isinstance(value, str):
        return value.strip().strip("`"), "field"
    if isinstance(metadata, dict) and "test" in metadata:
        tid = str(i.get("id"))
        if tid not in _NON_STRING_TEST_LOGGED:
            _NON_STRING_TEST_LOGGED.add(tid)
            log(f"{tid}: metadata test is not a string, ignored")
    line = _test_line_entry(i)
    if line is None:
        return None
    return line.split(":", 1)[1].strip().strip("`"), "description"


def test_line(i: dict) -> str:
    """The ticket's gate command, without consulting configured commands."""
    found = gate_command(i)
    return found[0] if found is not None else ""


def gate_row(db: str, i: dict) -> dict:
    """`i` when it carries `metadata`, else its `bd show` row; `i` again if the fetch fails."""
    if "metadata" in i:
        return i
    try:
        row = issue(db, i["id"])
    except Exception:  # noqa: BLE001 - a failing bd call never stops the loop
        return i
    return row if isinstance(row, dict) and row and row.get("id") == i["id"] else i


def attempt_check(db: str) -> str:
    """`attempt_check_command` of repo `db` when a non-empty string, else "" (ADR-0040)."""
    check = C.repos[db].get("attempt_check_command")
    return check if isinstance(check, str) and check else ""


def test_cmd(i: dict, db: str, merge: bool = False, *, scope: str = "full") -> str:
    """The gate command text; an attempt gate with a check is `<check> && <command>`."""
    selected = selected_cmd(i, db, merge, scope=scope)
    check = "" if merge or not selected else attempt_check(db)
    return f"{check} && {selected}" if check else selected


def selected_cmd(i: dict, db: str, merge: bool = False, *, scope: str = "full") -> str:
    """Merge: the scope's command, else test_command, else the TEST: line.

    The scope's command is `integration_test_command` for scope "integration" and
    `standalone_test_command` for scope "standalone" when it is a non-blank string.
    Attempt: TEST: line, attempt_test_command, test_command; `scope` is ignored when merge
    is False.
    """
    if merge:
        names = {"integration": "integration_test_command", "standalone": "standalone_test_command"}
        scoped = C.repos[db].get(names[scope]) if scope in names else None
        if isinstance(scoped, str) and scoped.strip():
            return scoped
        if C.repos[db].get("test_command"):
            return C.repos[db]["test_command"]
    found = gate_command(i)
    if found is not None:
        return found[0]
    attempt = C.repos[db].get("attempt_test_command")
    if not merge and isinstance(attempt, str) and attempt:
        return attempt
    return C.repos[db].get("test_command", "")


def note_gate_commit(st: dict, path: str) -> None:
    """Fill the commit of a fresh gate_ok and a passed last_gate record from HEAD."""
    head = None
    rec = st.get("gate_ok")
    if isinstance(rec, dict) and rec.get("commit") == "":
        head = rec["commit"] = gate_adapter.head(path)
    last = st.get("last_gate")
    if isinstance(last, dict) and last.get("passed") is True and last.get("commit") == "":
        last["commit"] = gate_adapter.head(path) if head is None else head


def gate_result(st: dict) -> str:
    """One of the three wordings of ADR-0013 Decision 5 from st.get("last_gate")."""
    last = st.get("last_gate")
    none = "No acceptance gate ran for this ticket (role without tests or repo without a gate)."
    if not isinstance(last, dict):
        return none
    if not {"command", "commit", "passed", "rerun"} <= last.keys():
        return none
    cmd, commit, rerun = last["command"], last["commit"], last["rerun"]
    if not isinstance(cmd, str) or not cmd or not isinstance(commit, str) or not commit:
        return none
    if last["passed"] is not True or not isinstance(rerun, bool):
        return none
    short = commit[:7]
    if rerun is True:
        return (
            f"Acceptance gate: `{cmd}` passed on rerun after a failure on {short} "
            "(see the flaky-tests ticket)."
        )
    return f"Acceptance gate: `{cmd}` passed on {short}."


def record_flaky(
    db: str, i: dict, cmd: str, tail1: str, ids: Sequence[str], st: dict | None = None
) -> None:
    """Log, emit `gate_flaky` and note a gate that passed only on its rerun (REQ-51).

    Names the first run's test ids (display only). Runs after the verdict is fixed; nothing here
    can change it.
    """
    tid = i.get("id")
    names = ", ".join(ids) or "names not found"
    log(f"{tid}: gate flaky: {names} ({cmd})")
    if isinstance(st, dict):
        st.setdefault("history", []).append(f"Gate flaky: {names} ({cmd})")
        n = st.get("flaky_gates", 0)
        st["flaky_gates"] = (n if isinstance(n, int) and not isinstance(n, bool) else 0) + 1
    emit("gate_flaky", db=db, ticket=i, command=cmd, output=tail1, tests=list(ids))
    notify_event(
        "gate-flaky",
        f"{ticket_text(db, str(tid), i.get('title'))}: gate flaky, {len(ids)} test(s)",
        db=db,
        subject=key(db, str(tid)),
    )
    try:
        flaky_note(db, i["id"], cmd, tail1, tests=ids)
    except Exception as e:  # noqa: BLE001
        log(f"{tid}: could not record flaky gate: {e}")


def journal_gate(*, cpus: int | None = None, **fields: Any) -> None:
    """journal.append_gate that can never raise into the gate (ADR-0022 Decision 1).

    Adds `host`, `cpu_model` and `mem_mb` of `schedule.host_info()` (ADR-0064).
    """
    try:
        from ..platform import schedule  # lazy: agentcli must not import it (REQ-255)

        info = gate_adapter.safe(schedule.host_info)
        journal.append_gate(
            cpus=cpus,
            host=getattr(info, "host", None),
            cpu_model=getattr(info, "cpu_model", None),
            mem_mb=getattr(info, "mem_mb", None),
            **fields,
        )
    except Exception as e:  # noqa: BLE001
        log(f"journal: gate line failed: {type(e).__name__}")


def journal_discarded(**fields: Any) -> None:
    """journal.append_gate_discarded that can never raise into the merge."""
    try:
        journal.append_gate_discarded(**fields)
    except Exception as e:  # noqa: BLE001
        log(f"journal: discarded gate line failed: {type(e).__name__}")


def gate_plan(
    db: str, i: dict, path: str | Path, *, merge: bool, scope: str, changed_base: str | None
) -> GatePlan:
    """Choose the command of a gate (run_gate and `orch gate run` share it)."""
    inputs = gate_policy.GateInputs(
        merge=merge,
        scope=scope,
        selected=selected_cmd(i, db, merge=merge, scope="attempt" if not merge else scope),
        check="" if merge else attempt_check(db),
        rules=C.repos[db].get("gate_rules") or [],
        own_command=gate_command(i) is not None,
    )

    def changed() -> tuple[str, ...] | None:
        return () if changed_base == "" else gate_adapter.changed_paths(str(path), changed_base)

    return gate_policy.plan(inputs, changed)


def journal_run(
    run: gate_adapter.GateRun,
    *,
    db: str,
    ticket: str,
    stage: str,
    scope: str,
    tests: object = None,
    rules: Sequence[str] | None = None,
) -> None:
    """Journal one gate run: the one rule for every gate, a rerun is stage "rerun" with
    `rerun_of` the stage it reruns. Only a rule key is journalled as `admission`; a full gate
    keeps its historic line."""
    adm = run.admission if run.admission and is_rule_work(run.admission[0]) else None
    journal_gate(
        ticket=ticket,
        repo=db,
        stage="rerun" if run.rerun else stage,
        rerun_of=stage if run.rerun else None,
        command=run.command,
        start=run.start,
        end=run.end,
        duration_s=run.seconds,
        outcome=run.outcome,
        flaky=run.rerun and run.outcome == "passed",
        scope=scope,
        tests=tests if isinstance(tests, dict) else None,
        peak_rss_mb=run.peak_rss_mb,
        cpu_s=run.cpu_s,
        gate_workers=run.gate_workers,
        nice=run.nice,
        cpus=run.cpus,
        rules=rules if not run.rerun else None,
        backend=run.backend,
        steps=run.steps if run.backend is not None else None,
        fallback_of=run.fallback_of,
        phases=run.phases,
        hang=run.hang,
        idle_max_s=run.idle_max_s,
        flaky_tests=run.flaky_tests,
        admission=adm[0] if adm else None,
        est_mem_mb=adm[1] if adm else None,
        est_cores=adm[2] if adm else None,
        est_source=adm[3] if adm else None,
    )


def run_gate(
    db: str,
    i: dict,
    path: Any,
    merge: bool = False,
    st: dict | None = None,
    *,
    scope: str = "full",
    changed_base: str | None = None,
    facts: dict[str, bool] | None = None,
) -> tuple:
    """Run the acceptance gate. Returns (ok, why, gate_kind).

    gate_kind is "env" for environment/infra failures or "code" for test failures.
    Callers use gate_kind to route env failures to needs_human without counting an attempt.
    A failing `gate_setup` is reported through a temp ORCH_GATE_STATUS file and is "env".
    With `st`, a gate that passed on the same tree and command is skipped and a green run is
    recorded in st["gate_ok"] (ADR-0013 Decisions 2 and 6).
    `scope` applies to merge gates only; an attempt gate is always scope "attempt". A merge
    scope other than "integration", "standalone" or "full" raises ValueError.
    `changed_base` names the ref (the ticket's merge target) the changed-paths file
    (ORCH_GATE_CHANGED, every gate, ADR-0175 Decision 5) and the choice by `gate_rules` are
    taken against (ADR-0061). A merge gate lists the paths since the merge base; an attempt gate
    lists the paths that differ between the target tree and HEAD (two-tree diff). Without
    `changed_base`, or when the diff fails, the file holds `*`. Only merge gates get a report
    directory.
    With `facts`, a passing merge gate (run, flaky rerun pass or reused record) sets
    facts["full"] to whether it covered the repo's full command, unnarrowed: scope `full` and no
    gate rule chose the command (ADR-0180 Decision 2, REQ-749). A failure, an attempt gate and
    an empty command leave it unset.
    """
    plan = gate_plan(db, i, path, merge=merge, scope=scope, changed_base=changed_base)
    scope = plan.scope
    selected, check, cmd, rule_stage = plan.selected, plan.check, plan.cmd, plan.stage
    paths, by_rules, rule_names, rule_note = plan.paths, plan.by_rules, plan.names, plan.note
    track = st is not None and not merge
    tables = {r.get("name"): r for r in C.repos[db].get("gate_rules") or [] if isinstance(r, dict)}
    declared_light = bool(rule_names) and all(
        tables.get(n, {}).get("light") is True for n in rule_names or ()
    )
    plain = gate_adapter.stage_backends(db, rule_stage) == ["shell"]
    remote = any(
        issubclass(cls, RemoteBackend)
        for cls in (hooks.GATE_BACKENDS.get(n) for n in gate_adapter.stage_backends(db, rule_stage))
        if cls is not None
    )

    def covered() -> None:
        if facts is not None and merge:
            facts["full"] = scope == "full" and not by_rules

    def last(ok: bool, rerun: bool = False) -> None:
        if track and st is not None:
            st["last_gate"] = {"command": cmd or "", "commit": "", "passed": ok, "rerun": rerun}

    if not cmd:
        last(True)
        return True, "", "code"
    tid = i.get("id")
    stage = "merge" if merge else "attempt"
    own = None if merge or by_rules else gate_command(i)
    from_field = own is not None and own[1] == "field"
    started = f"{tid}: {stage} gate started" + (" (gate command from field)" if from_field else "")
    words = {"passed": "passed", "failed": "failed", "timeout": "timed out", "env": "failed (env)"}

    gate_report: list[str] = []

    def report(run: gate_adapter.GateRun) -> None:
        tests = None
        if merge and not run.rerun and gate_report:
            try:
                tests, problem = journal.junit_summary(Path(gate_report[0]))
            except Exception:  # noqa: BLE001 - a report must not change the gate result
                tests, problem = None, "failed"
            if problem:
                log(f"{tid}: gate report: {problem}")
        text = f"{words[run.outcome]} in {round(run.seconds)} s"
        if run.rerun:
            log(f"{tid}: {stage} gate rerun {text}")
        else:
            log(f"{tid}: {stage} gate {text}" + (", rerun started" if run.more else ""))
        journal_run(
            run,
            db=db,
            ticket=str(tid),
            stage=stage,
            scope=scope,
            tests=tests,
            rules=rule_names,
        )

    info: dict[str, str] = {}
    tree: str | None = None

    def stage_changed() -> tuple[str, ...] | None:
        if not merge or plain:
            return None
        if paths is not gate_policy.NOT_COMPUTED:
            return paths
        return () if changed_base == "" else gate_adapter.changed_paths(path, changed_base)

    def noted() -> str:
        name = info.get("backend", "shell")
        return cmd if name == "shell" else f"{cmd} [backend {name}]"

    def execute() -> Sequence[Any]:
        try:
            files = gate_adapter.gate_files(
                path,
                scope,
                changed=True,
                changed_base=changed_base,
                report=merge,
                direct=not merge,
                **({} if not merge or paths is gate_policy.NOT_COMPUTED else {"paths": paths}),
            )
        except OSError as e:
            return [False, f"gate data files not created: {e}", "env", None]
        gate_report[:] = [files.report] if files.report else []
        try:
            return gate_adapter.execute(
                db,
                cmd,
                path,
                report,
                files=files,
                check=check,
                command=selected,
                stage=stage,
                ticket=str(tid),
                rerun=not by_rules,
                backend_stage=rule_stage,
                changed=stage_changed(),
                tree=tree or "",
                info=info,
                rules=rule_names,
                light=declared_light,
            )
        finally:
            gate_adapter.remove_gate_files(files)

    if rule_note:
        log(f"{tid}: {rule_note}")
    if st is None:
        log(started)
        *done, flaky = execute()
        result = tuple(done)
        if result[0]:
            covered()
        if flaky is not None:
            record_flaky(db, i, noted(), *flaky)
        return result
    tree = gate_adapter.gate_tree(path)
    head_tree = gate_adapter.head(path, "HEAD^{tree}") if merge and tree else ""
    if merge and tree != head_tree:
        tree = None
    setup = C.repos[db].get("gate_setup", "")
    fp: str | None = gate_policy.fingerprint(C.gate_shell, setup, cmd, scope)
    extra = ""
    if not plain:
        probe = gate_adapter.gate_request(
            db,
            path,
            rule_stage,
            selected,
            check=check,
            changed=stage_changed(),
            tree=tree or "",
            resources=False,
        )
        parts = stage_fingerprints(db, rule_stage, probe)
        if parts is None:
            fp = None  # a backend that cannot fingerprint disables reuse for this gate
        else:
            fp = gate_policy.fingerprint(C.gate_shell, setup, cmd, scope, parts)
            extra = "|".join(parts[1::2])
    rec: Any = st.get("gate_ok")
    if gate_policy.reusable(
        rec,
        tree=tree,
        fingerprint=fp,
        extra=extra,
        plain=plain,
        remote=remote,
        head=gate_adapter.head(path) if remote else "",
        enabled=C.repos[db].get("reuse_gate_results", True) is not False,
    ):
        log(
            f"{i.get('id')}: gate skipped, passed on {rec.get('commit')} "
            "with the same tree and command"
        )
        at = journal.now()
        from ..platform import schedule  # lazy: agentcli must not import it (REQ-255)

        reused = schedule.current()
        journal_gate(
            ticket=str(tid),
            repo=db,
            stage=stage,
            rerun_of=None,
            command=cmd,
            start=at,
            end=at,
            duration_s=None,
            outcome="reused",
            flaky=False,
            scope=scope,
            resources=False,
            gate_workers=reused.gate_workers,
            nice=reused.nice or 0,
            cpus=gate_adapter.safe(schedule.usable_cpus),
            rules=rule_names,
        )
        last(True)
        covered()
        return True, "", "code"
    log(started)
    *done, flaky = execute()
    result = tuple(done)
    last(result[0], rerun=flaky is not None)
    if result[0]:
        covered()
    if flaky is not None:
        tail1, ids = flaky
        record_flaky(db, i, noted(), tail1, ids, st)
    elif result[0] and tree and fp is not None and (merge or gate_adapter.gate_tree(path) == tree):
        st["gate_ok"] = {
            "tree": tree,
            "fingerprint": fp,
            "command": cmd,
            "commit": gate_adapter.head(path) if merge or remote else "",
            "rerun": False,
        }
        if info.get("extra"):
            st["gate_ok"]["extra"] = info["extra"]
    return result


class Replay(NamedTuple):
    """One `run_stage` call of `replay_gate`: the runs it reported and what it decided."""

    runs: list[gate_adapter.GateRun]
    done: StageResult


def replay_gate(
    db: str,
    i: dict,
    path: str | Path,
    stage: str,
    backends: Sequence[Sequence[str]],
    *,
    ticket: str = "",
    target: str | None = None,
) -> list[Replay] | None:
    """Run the gate of `stage` as orch would, once per entry of `backends` (`orch gate run`).

    The request is built as `run_gate` and `release_gate` build it. Each entry is the ordered
    backend list of one `run_stage` call. Nothing is journalled, no admission slot is taken, and
    nothing is retried. None when the stage has no gate command. An attempt gate diffs the
    worktree directly against `target` (a branch; the base branch when None), as a real attempt
    gate does; merge and release stages ignore `target`.
    """
    merge = stage != "attempt"
    if stage == "release":
        cmd = test_cmd({}, db, merge=True)
        plan = GatePlan(cmd, "", cmd, "release", "full", (), False, None, "")
        base: str | None = ""
    else:
        branch = base_of(db) if merge or not target else target
        base = f"refs/heads/{branch}"
        scope = "integration" if stage == "integration" else "full"
        plan = gate_plan(db, i, path, merge=merge, scope=scope, changed_base=base)
    if not plan.cmd:
        return None
    path = str(path)
    replay_paths: dict[str, Any] = (
        {} if not merge or plan.paths is gate_policy.NOT_COMPUTED else {"paths": plan.paths}
    )
    files = gate_adapter.gate_files(
        path,
        plan.scope,
        changed=True,
        changed_base=base,
        report=merge,
        direct=not merge,
        **replay_paths,
    )
    out: list[Replay] = []
    try:
        changed = None
        if merge:
            changed = (
                plan.paths
                if plan.paths is not gate_policy.NOT_COMPUTED
                else gate_adapter.changed_paths(path, base)
            )
        request = gate_adapter.gate_request(
            db,
            path,
            plan.stage,
            plan.selected,
            check=plan.check,
            changed=changed,
            tree=gate_adapter.gate_tree(path) or "",
            files=files,
        )
        for names in backends:
            runs: list[gate_adapter.GateRun] = []
            done = run_stage(
                db,
                plan.stage,
                request,
                runs.append,
                ticket=ticket,
                rerun=False,
                shown=plan.cmd,
                backends=list(names),
                admit=False,
            )
            out.append(Replay(runs, done))
    finally:
        gate_adapter.remove_gate_files(files)
    return out


def gate_of(s: dict, db: str, tid: str, i: dict, path: Any, **kwargs: Any) -> tuple:
    """`run_gate` with the ticket's gate fields; what the gate recorded is written back."""
    repo = ticket_repo(s)
    rec = repo.ticket(db, tid)
    names = ("gate_ok", "last_gate", "history", "flaky_gates")
    st = {n: _thaw(getattr(rec, n)) for n in names}
    try:
        return run_gate(db, i, path, st=st, **kwargs)
    finally:
        changes = {n: st[n] for n in names if st[n] != _thaw(getattr(rec, n))}
        if changes:
            repo.put(rec.evolve(**changes))


def release_gate(db: str, path: Path, ticket: str = "release") -> tuple[bool, str, str]:
    """The full gate of the release (`test_command`), run like any gate with stage "release".

    It runs through `gate_adapter.execute`: the flaky rerun (`gate_rerun`), the env
    classification and the journaling of reruns are those of `run_gate`. Returns (ok, why,
    output tail); `why` is empty when the gate passed.
    """
    cmd = test_cmd({}, db, merge=True)
    if not cmd:
        return False, f"release needs [repos.{db}] test_command", ""
    try:
        files = gate_adapter.gate_files(
            str(path), "full", changed=True, changed_base="", report=True
        )
    except OSError as e:
        return False, f"release gate data files not created: {e}", ""

    def report(run: gate_adapter.GateRun) -> None:
        tests = None
        if not run.rerun:
            try:
                tests, problem = journal.junit_summary(Path(files.report))
            except Exception:  # noqa: BLE001 - a report must not change the gate result
                tests, problem = None, "failed"
            if problem:
                log(f"{ticket}: gate report: {problem}")
        journal_run(run, db=db, ticket=ticket, stage="release", scope="full", tests=tests)

    info: dict[str, str] = {}
    try:
        ok, why, _kind, flaky = gate_adapter.execute(
            db,
            cmd,
            str(path),
            report,
            files=files,
            stage="release",
            ticket=ticket,
            backend_stage="release",
            changed=(),
            info=info,
        )
    finally:
        gate_adapter.remove_gate_files(files)
    if flaky is not None:
        name = info.get("backend", "shell")
        noted = cmd if name == "shell" else f"{cmd} [backend {name}]"
        record_flaky(db, {"id": ticket}, noted, *flaky)
    return ok, why, info.get("output", "")


class TicketGate:
    """Run the merge gate of one ticket (`GateRunner`); the pass state lives in the ticket record.

    `target` is the branch the gate compares against (`changed_base=refs/heads/<target>`); the
    runner carries it because `GateRequest` does not.
    """

    def __init__(self, s: dict, db: str, tid: str, issue: dict, target: str = "") -> None:
        self.s, self.db, self.tid, self.issue, self.target = s, db, tid, issue, target

    def run(self, request: GateRequest) -> GateOutcome:
        start = time.monotonic()
        facts: dict[str, bool] = {}
        ok, why, kind = gate_of(
            self.s,
            self.db,
            self.tid,
            self.issue,
            request.checkout,
            merge=True,
            scope=request.scope,
            changed_base=f"refs/heads/{self.target}",
            facts=facts,
        )
        failure = None if ok else ("env" if kind == "env" else "code")
        return GateOutcome(
            ok, time.monotonic() - start, failure, why or "", full=bool(facts.get("full"))
        )


def rule_components(cfg: Any, repo: str | None, paths: list[str]) -> list[dict]:
    """For `orch config show`, per gate stage: the gate rules the paths match and the command a
    change touching only them runs (the existing rule selection)."""
    # lazily: layers imports schedule, which agentcli must not load (REQ-255)
    from ..platform import layers

    if repo is None or not paths:
        return []
    merged: layers.Merged = cfg.layers.merged
    rules = layers._get(merged.data, f"repos.{repo}.gate_rules")
    if not isinstance(rules, list):
        return []
    setting = layers.effective(merged, f"repos.{repo}.gate_rules")
    out = []
    for stage in GATE_STAGES:
        eligible = [r for r in rules if stage in r.get("stages", GATE_STAGES)]
        if not eligible:
            continue
        hit = [
            {
                "name": r["name"],
                "paths": list(r["paths"]),
                "source": setting.source,
                "line": setting.line,
            }
            for r in eligible
            if any(gate_policy.glob_match(g, p) for g in r["paths"] for p in paths)
        ]
        choice = gate_policy.choose_rules(rules, stage, tuple(paths))
        out.append(
            {
                "stage": stage,
                "rules": hit,
                "command": choice.command or None,
                "reason": choice.reason or None,
            }
        )
    return out
