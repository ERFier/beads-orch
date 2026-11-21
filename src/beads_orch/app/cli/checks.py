"""The orch checks commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import contextlib
import getpass
import os
import shutil
import sys
import tempfile
from pathlib import Path

from ...adapters import strategies
from ...adapters.beads.bd import (
    issue,
)
from ...core.text import one_line
from ...platform import secrets
from ...platform.config import (
    C,
    ConfigError,
    all_dbs,
    find_config,
    own_agent_workspace,
    repo_path,
)
from ...platform.hooks import load_plugins
from ...platform.util import git
from ...store.state import (
    load_state,
)
from ...store.tickets import tickets as ticket_repo
from .. import doctor
from .. import gate as gates
from ..gitops import _ID_OK
from ..readmodel import find_db
from .common import _STATUS_OF_OUTCOME, AGENT_RUN_REFUSAL


@contextlib.contextmanager
def _replay_worktree(rp: Path, ref: str):
    """A temporary detached worktree of `ref` under the run root, gone afterwards."""
    from ...adapters import gate as gate_adapter

    root = gate_adapter.run_root()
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
    from ...adapters.gatebackends import RemoteBackend
    from ...adapters.git import ops
    from ...platform.hooks import GATE_BACKENDS
    from .. import gitops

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
        if ops.wt_path(db, ticket).is_dir():
            path = ops.wt_path(db, ticket)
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
    target = None
    if a.stage == "attempt" and ticket:
        try:
            target = gitops.ticket_base(db, item, load_state())
        except (OSError, KeyError, ValueError):
            target = "unresolved ticket base"  # not a ref name: the file holds `*`
    with contextlib.ExitStack() as stack:
        where = path if path is not None else stack.enter_context(_replay_worktree(rp, ref))
        done = gates.replay_gate(db, item, where, a.stage, runs, ticket=ticket, target=target)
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
