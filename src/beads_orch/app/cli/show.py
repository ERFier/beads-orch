"""The orch show commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import sys
import tomllib
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING

from ...adapters import skills
from ...adapters import specs as adapters_specs
from ...adapters.beads.bd import (
    issue,
    role_of,
)
from ...core import approval as core_approval
from ...core import flowdef as core_flowdef
from ...core import flowrender
from ...core.text import PROMPT_RUN_TIME, change_value_ok, one_line
from ...platform import journal
from ...platform.config import (
    C,
    ConfigError,
    all_dbs,
    find_config,
    repo_path,
)
from ...platform.util import git
from ...store.state import (
    load_state,
)
from ...store.tickets import tickets as ticket_repo
from .. import flowdef
from ..kinds import common as kinds
from ..kinds import plan
from ..readmodel import find_db
from .control import _check_ticket_id
from .questions import _plain

if TYPE_CHECKING:
    from ...platform.layers import Selection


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


def _show_role_error(a_role: str) -> str:
    return f"prompts show: unknown role {one_line(a_role, 64)!r}; roles: " + ", ".join(
        one_line(r, 64) for r in C.roles
    )


def _show_select_role(a) -> tuple[str, str] | int:
    """Return (role, repo) for `prompts show <role> [--repo R]`, or the exit code."""
    from ...platform.config import level_of
    from ..loop.common import AGENTLESS_KINDS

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
    from ...platform.config import level_of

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
    from ...core import budget as core_budget

    by_kind = {c.kind: c for c in cuts}
    out = []
    for p in parts:
        c = by_kind.get(p.kind)
        out.append(
            {
                "bytes": len(p.text.encode("utf-8")),
                "tokens": core_budget.estimate(p.text),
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
        source = core_approval.clean(p.source).replace("\n", " ")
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
                    f"${k} = {core_approval.clean(v).replace(chr(10), ' ')}"
                    for k, v in p.placeholders.items()
                )
            )
        body = core_approval.clean(p.text).split("\n")
        if body and body[-1] == "":
            body.pop()
        lines.extend(f"│ {line}" for line in body)
    last = "run time: " + (", ".join(run_time) or "(none)")
    if budget_line:
        last += "; " + budget_line
    lines.append(last)
    return "\n".join(lines)


def cmd_flow(a):
    if a.action == "drift":
        return cmd_flow_drift(a)
    return cmd_flow_show(a)


def cmd_flow_drift(a):
    """Group the flow-drift journal lines by signature; no state, lock, bd or process."""
    from .. import ticketflow

    if a.repo is not None and a.repo not in all_dbs():
        print(f"flow drift: unknown repo {one_line(a.repo, 64)!r}", file=sys.stderr)
        return 2
    if not journal.enabled():
        print("flow drift: the run journal is off ([general] journal = false)")
        return 0
    drifts = ticketflow.report(journal.read(), a.repo)
    if a.format == "json":
        print(json.dumps({"schema": "orch-flow-drift", "v": 1, "drifts": drifts}, indent=2))
    else:
        print(ticketflow.render_report(drifts) if drifts else "flow drift: no drift recorded")
    return 1 if drifts else 0


def cmd_flow_show(a):
    """Print orch's built-in flow from orch.toml alone: no state, lock, bd or process."""
    repo = C.system if a.repo is None else a.repo
    if repo not in all_dbs():
        print(f"flow show: unknown repo {one_line(repo, 64)!r}", file=sys.stderr)
        return 2
    doc = flowdef.build(C, repo, [a.level] if a.level else None)
    problems = core_flowdef.validate(doc)
    if problems:
        for p in problems:
            print(f"flow show: {p}", file=sys.stderr)
        return 1
    print(flowrender.render(doc, a.format))
    return 0


def cmd_graph(a):
    """Print the live work of all repos as orch-flow instances; takes no lock, writes nothing."""
    from .. import graph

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
    problems = core_flowdef.validate(doc)
    for p in problems:
        print(f"graph: {p}", file=sys.stderr)
    if problems:
        return 1
    print(flowrender.render(doc, a.format))
    return 1 if failed else 0


def cmd_prompts_show(a):
    """Print the next-run prompt of a role or ticket part by part; writes nothing (ADR-0063)."""
    from .. import agents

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
                from ..gitops import ticket_base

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
                parts = plan.meta_prompt_parts(
                    db,
                    ticket,
                    st,
                    rc,
                    s,
                    kind,
                    snap=C.snap,
                    ref=adapters_specs.spec_ref(ticket, db),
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
        from ...platform.config import context_tokens, prompt_share_pct
        from .. import budget as _budget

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
                f"(tool {core_approval.clean(tool)}: context_tokens {info['context_tokens']}, "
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
    from .. import gitops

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
    from ...platform.layers import Selection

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
    from ...platform import layers
    from .. import gate as app_gate

    # log lines from records() go to stderr with --json
    picked = _config_select(a)
    if isinstance(picked, int):
        return picked
    sel, note = picked
    with contextlib.redirect_stdout(sys.stderr) if a.json else contextlib.nullcontext():
        recs = layers.records(C, sel)
        comps = app_gate.rule_components(C, sel.repo, sel.paths)
        scopes = layers.scope_lines(C)
    if note:
        print(f"config show: {note}", file=sys.stderr)
    if a.json:
        print(json.dumps(layers.render_json(sel, recs, scopes, comps), ensure_ascii=False))
    else:
        print(layers.render_text(recs, scopes, comps), end="")
    return 0
