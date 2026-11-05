"""Security and edge cases of bd maintenance (REQ-565, REQ-567, REQ-568; ADR-0115, R-211).

`sh` is stubbed; nothing here starts a process or calls a real `bd`.
"""

from __future__ import annotations

import ast
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import beads
from beads_orch.config import C

HOSTILE = "--full ;rm -rf / \n--force\n$(reboot)"


@pytest.fixture
def stub(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    (root / "app" / ".beads").mkdir(parents=True)
    monkeypatch.setattr(C, "root", root, raising=False)
    monkeypatch.setattr(
        C,
        "repos",
        {"app": {"path": "app", "title": HOSTILE, "bd_gc": {"every_h": 24, "x": HOSTILE}}},
        raising=False,
    )
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "general", {"note": HOSTILE}, raising=False)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(beads, "_cache", {})
    monkeypatch.setattr(beads, "_cache_owner", None)
    state = SimpleNamespace(calls=[], kws=[], assignee="", claim_rc=0, gc_out="", gc_rc=0)

    def fake(cmd, cwd=None, check=True, extra_env=None, timeout=None, **kw):
        state.calls.append(cmd)
        state.kws.append(kw)
        sub = cmd[1]
        if sub == "gc":
            return SimpleNamespace(returncode=state.gc_rc, stdout=state.gc_out, stderr="", args=cmd)
        if sub == "show":
            out = json.dumps([{"id": cmd[2], "title": HOSTILE, "assignee": state.assignee}])
            return SimpleNamespace(returncode=0, stdout=out, stderr="", args=cmd)
        if sub == "update":
            return SimpleNamespace(returncode=state.claim_rc, stdout="", stderr="odd", args=cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="", args=cmd)

    monkeypatch.setattr(beads, "sh", fake)
    monkeypatch.setattr(beads, "log", lambda *a, **k: None)
    return state


def test_req565_gc_argv_has_no_ticket_or_config_text(stub):
    beads.gc("app")
    assert stub.calls == [["bd", "gc", "--skip-decay", "--force"]]
    assert type(stub.calls[0]) is list
    assert all(HOSTILE not in a for a in stub.calls[0])
    assert all(not kw.get("shell") for kw in stub.kws)


def test_req565_every_bd_subprocess_of_beads_holds_the_lock():
    path = Path(beads.__file__)
    tree = ast.parse(path.read_text())
    sites: list[tuple[str, ast.Call]] = []

    class V(ast.NodeVisitor):
        def __init__(self) -> None:
            self.fn: list[str] = []

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self.fn.append(node.name)
            self.generic_visit(node)
            self.fn.pop()

        def visit_Call(self, node: ast.Call) -> None:
            f = node.func
            name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
            if name in {"sh", "run", "Popen", "check_output", "check_call"}:
                sites.append((self.fn[-1] if self.fn else "<module>", node))
            self.generic_visit(node)

    V().visit(tree)
    bd_sites = [
        fn
        for fn, call in sites
        if call.args
        and isinstance(call.args[0], (ast.List, ast.Tuple))
        and call.args[0].elts
        and isinstance(call.args[0].elts[0], ast.Constant)
        and call.args[0].elts[0].value == "bd"
    ]
    assert bd_sites == ["_run"]
    other = [fn for fn, _ in sites if fn != "_run"]
    assert other == [], f"subprocess call outside _run: {other}"
    run = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_run")
    held = [
        w
        for w in ast.walk(run)
        if isinstance(w, ast.With)
        and any(
            isinstance(i.context_expr, ast.Call)
            and getattr(i.context_expr.func, "id", "") == "_db_lock"
            for i in w.items
        )
    ]
    assert len(held) == 1
    assert any(
        isinstance(c, ast.Call) and getattr(c.func, "id", "") == "sh" for c in ast.walk(held[0])
    )


@pytest.mark.parametrize(
    "out",
    [
        "x" * 1_000_000,
        "\x00\x01\xff binary \x1b[31m",
        '{"ok": false, "error": "fail"}\n' * 50,
    ],
)
@pytest.mark.parametrize("rc", [0, 1])
def test_req565_gc_output_is_not_parsed(stub, out, rc):
    stub.gc_out, stub.gc_rc = out, rc
    r = beads.gc("app")
    assert r.ok is (rc == 0)
    assert "\n" not in r.reason and len(r.reason) <= 200
    assert r.reason == ("" if rc == 0 else "exit 1")


def test_req567_write_from_worker_thread_invalidates_main_cache(stub):
    with beads.pass_cache():
        beads.issue("app", "app-1")
        t = threading.Thread(target=lambda: beads.bd("app", "label", "add", "app-1", "x"))
        t.start()
        t.join(10)
        beads.issue("app", "app-1")
    assert [c[1] for c in stub.calls].count("show") == 2


def test_req567_cache_cleared_after_exception_in_pass(stub):
    with pytest.raises(RuntimeError, match="boom"):
        with beads.pass_cache():
            beads.issue("app", "app-1")
            assert beads._cache
            raise RuntimeError("boom")
    assert beads._cache == {} and beads._cache_owner is None
    with beads.pass_cache():
        beads.issue("app", "app-1")
    assert [c[1] for c in stub.calls].count("show") == 2


def test_req568_claim_never_served_from_cache(stub):
    stub.claim_rc = 1  # refusal without the usual "already claimed by" text
    with beads.pass_cache():
        assert beads.issue("app", "app-1")["assignee"] == ""  # cache holds the unclaimed row
        stub.assignee = "other-actor"  # another instance claimed it meanwhile
        assert beads.claim("app", "app-1") == "other-actor"
    assert [c[1] for c in stub.calls].count("show") == 2
