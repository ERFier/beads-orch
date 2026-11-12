"""Cross-family review tool choice (ADR-0027 Decision 5): choose_tool, pick_tool, _select_tool,
review_avoid_family."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.app.kinds import common as kinds
from beads_orch.app.kinds.common import choose_tool, pick_tool, review_avoid_family
from beads_orch.platform import config as platform_config
from beads_orch.platform.config import C
from tests.kinds_modules import patch_kinds

TOOLS = {
    "claude-sonnet": {"cmd": ["x"], "provider": "anthropic", "family": "claude"},
    "claude-opus": {"cmd": ["x"], "provider": "anthropic", "family": "claude"},
    "codex": {"cmd": ["x"], "provider": "openai", "family": "gpt"},
    "qwen": {"cmd": ["x"], "provider": "qwen"},
}
DB = "r"
ROLE = {"tools": ["claude-opus", "codex"], "cross_family": True}


@pytest.fixture(autouse=True)
def _tools(monkeypatch):
    monkeypatch.setattr(C, "tools", TOOLS, raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: TOOLS[name]["provider"])
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a, **k: None)


def _state(tool, tid="impl", paused=()):
    entry = {
        "until": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        "cls": "quota",
        "step": 0,
        "expired": False,
    }
    s = {"paused": {p: dict(entry) for p in paused}}
    if tool is not None:
        s["tickets"] = {platform_config.key(DB, tid): {"session": {"tool": tool}}}
    return s


@pytest.mark.req("REQ-164")
@pytest.mark.req("REQ-164")
@pytest.mark.parametrize(
    ("impl", "expected"),
    [("claude-sonnet", "codex"), ("codex", "claude-opus")],
)
def test_review_prefers_other_family(impl, expected):
    s = _state(impl)
    fam = review_avoid_family(s, DB, ROLE, "impl")
    assert pick_tool(s, DB, "rev", ROLE, avoid_family=fam) == expected


@pytest.mark.req("REQ-164")
def test_generic_tool_family_is_its_provider():
    rc = {"tools": ["qwen", "claude-opus"], "cross_family": True}
    s = _state("qwen")
    assert review_avoid_family(s, DB, rc, "impl") == "qwen"
    assert pick_tool(s, DB, "rev", rc, avoid_family="qwen") == "claude-opus"


@pytest.mark.req("REQ-164")
@pytest.mark.req("REQ-168")
def test_paused_other_family_falls_back_and_logs(capsys):
    s = _state("claude-sonnet", paused=("openai",))
    fam = review_avoid_family(s, DB, ROLE, "impl")
    assert kinds._select_tool(s, DB, "rev", "reviewer", ROLE, avoid_family=fam) == "claude-opus"
    assert "rev: no reviewer tool outside family claude available, using claude-opus" in (
        capsys.readouterr().out
    )


@pytest.mark.req("REQ-168")
def test_no_log_when_other_family_chosen(capsys):
    s = _state("claude-sonnet")
    assert kinds._select_tool(s, DB, "rev", "reviewer", ROLE, avoid_family="claude") == "codex"
    assert "outside family" not in capsys.readouterr().out


def test_switch_is_logged_only_after_a_run_on_another_tool(capsys):
    rc = {"tools": ["claude-opus", "codex"]}
    assert kinds._select_tool(_state(None, paused=("anthropic",)), DB, "t", "impl", rc) == "codex"
    assert "switching" not in capsys.readouterr().out  # a first run has nothing to switch from
    assert (
        kinds._select_tool(_state("claude-opus", paused=("anthropic",)), DB, "impl", "impl", rc)
        == "codex"
    )
    assert "impl: switching claude-opus → codex" in capsys.readouterr().out


@pytest.mark.req("REQ-164")
def test_nothing_available_sets_open(capsys):
    s = _state("codex", paused=("openai", "anthropic"))
    assert kinds._select_tool(s, DB, "rev", "reviewer", ROLE, avoid_family="gpt") is None
    assert "rev: no available tool for role reviewer" in capsys.readouterr().out


@pytest.mark.parametrize("bad", [None, 7, "gone"])
def test_missing_implementer_tool_means_no_avoidance(bad):
    s = _state(bad)
    if bad is None:
        s = {}
    else:
        s["tickets"][platform_config.key(DB, "impl")]["session"]["tool"] = bad
    before = repr(s)
    assert review_avoid_family(s, DB, ROLE, "impl") is None
    assert pick_tool(s, DB, "rev", ROLE) == "claude-opus"
    assert repr(s) == before


@pytest.mark.req("REQ-164")
def test_own_last_tool_kept_whatever_family():
    s = _state("claude-sonnet")
    s["tickets"][platform_config.key(DB, "rev")] = {"session": {"tool": "claude-opus"}}
    assert pick_tool(s, DB, "rev", ROLE, avoid_family="claude") == "claude-opus"


@pytest.mark.req("REQ-164")
def test_own_last_tool_paused_switches_family():
    s = _state("codex", paused=("anthropic",))
    s["tickets"][platform_config.key(DB, "rev")] = {"session": {"tool": "claude-opus"}}
    assert pick_tool(s, DB, "rev", ROLE, avoid_family="claude") == "codex"


@pytest.mark.req("REQ-164")
def test_role_without_cross_family_is_plain_choose_tool():
    rc = {"tools": ["claude-opus", "codex"]}
    s = _state("claude-sonnet")
    assert review_avoid_family(s, DB, rc, "impl") is None
    assert review_avoid_family(s, DB, {**rc, "cross_family": "yes"}, "impl") is None
    paused = frozenset({"openai"})
    assert choose_tool(rc["tools"], paused, "codex") == choose_tool(
        rc["tools"], paused, "codex", avoid_family=None
    )
    assert pick_tool(s, DB, "rev", rc) == "claude-opus"


@pytest.mark.req("REQ-164")
def test_unlisted_tool_skipped_when_avoiding():
    assert choose_tool(["ghost", "codex"], frozenset(), avoid_family="gpt") == "ghost"
    assert choose_tool(["ghost", "claude-opus"], frozenset(), avoid_family="gpt") == "claude-opus"


@pytest.mark.req("REQ-164")
@pytest.mark.parametrize("bad", [7, "gone", {"x": 1}, None, ["codex"]])
def test_req164_b_forged_session_tool_gives_todays_choice_and_creates_nothing(bad):
    s = _state("codex")
    s["tickets"][platform_config.key(DB, "impl")]["session"]["tool"] = bad
    before = repr(s)
    assert review_avoid_family(s, DB, ROLE, "impl") is None
    assert pick_tool(s, DB, "rev", ROLE) == choose_tool(ROLE["tools"], frozenset())
    assert repr(s) == before


@pytest.mark.req("REQ-164")
@pytest.mark.parametrize("tickets", [None, 7, ["x"], {"r:impl": 7}, {"r:impl": {"session": 7}}])
def test_req164_b_malformed_tickets_or_session_container_does_not_raise(tickets):
    s = {"paused": {}, "tickets": tickets}
    before = repr(s)
    assert review_avoid_family(s, DB, ROLE, "impl") is None
    assert pick_tool(s, DB, "rev", ROLE) == "claude-opus"
    assert repr(s) == before
    assert "tickets" in s and list(s) == ["paused", "tickets"]


@pytest.mark.req("REQ-164")
def test_req164_b_missing_state_creates_no_tickets_key():
    s = {}
    assert review_avoid_family(s, DB, ROLE, "impl") is None
    assert pick_tool(s, DB, "rev", ROLE) == "claude-opus"
    assert s == {}


@pytest.mark.req("REQ-164")
def test_req164_c_ticket_text_label_and_result_are_no_input():
    """The only arguments are state, role and ids: text, labels and a result never reach the choice."""
    import inspect

    for fn in (review_avoid_family, pick_tool, kinds._select_tool, choose_tool):
        params = set(inspect.signature(fn).parameters)
        assert not params & {"issue", "i", "labels", "text", "res", "result", "description"}
    s = _state("claude-sonnet")
    s["tickets"][platform_config.key(DB, "impl")]["review"] = "review with qwen"
    s["tickets"][platform_config.key(DB, "impl")]["labels"] = ["family:gpt"]
    s["tickets"][platform_config.key(DB, "impl")]["result"] = {"tool": "qwen"}
    s["notes"] = "review with qwen"
    plain = _state("claude-sonnet")
    fam = review_avoid_family(s, DB, ROLE, "impl")
    assert fam == review_avoid_family(plain, DB, ROLE, "impl") == "claude"
    assert pick_tool(s, DB, "rev", ROLE, avoid_family=fam) == "codex"


@pytest.mark.req("REQ-164")
@pytest.mark.parametrize("forged", ["qwen", "claude-sonnet", "ghost", "--all"])
def test_req164_c_forged_tool_outside_the_list_is_never_returned(forged):
    s = _state("codex", paused=("anthropic",))
    s["tickets"][platform_config.key(DB, "rev")] = {"session": {"tool": forged}}
    for fam in (None, "gpt", "claude", "qwen", "nothing"):
        got = pick_tool(s, DB, "rev", ROLE, avoid_family=fam)
        assert got in ROLE["tools"]
    s = _state("codex")
    s["tickets"][platform_config.key(DB, "rev")] = {"session": {"tool": forged}}
    assert pick_tool(s, DB, "rev", ROLE, avoid_family="gpt") == "claude-opus"
    # avoid_family only reorders: a family no listed tool has adds no candidate
    assert pick_tool(s, DB, "rev", ROLE, avoid_family="qwen") == "claude-opus"


@pytest.mark.req("REQ-164")
def test_req164_f_all_providers_paused_opens_and_never_holds(monkeypatch):
    calls = []
    monkeypatch.setattr("beads_orch.app.kinds.common.set_status", lambda *a: calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.work.set_status", lambda *a: calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.review.set_status", lambda *a: calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.plan.set_status", lambda *a: calls.append(a))
    monkeypatch.setattr("beads_orch.app.kinds.rank.set_status", lambda *a: calls.append(a))
    holds = []
    patch_kinds(monkeypatch, "needs_human", lambda *a, **k: holds.append(a), raising=False)
    s = _state("claude-sonnet", paused=("openai", "anthropic"))
    fam = review_avoid_family(s, DB, ROLE, "impl")
    assert kinds._select_tool(s, DB, "rev", "reviewer", ROLE, avoid_family=fam) is None
    assert calls == [(DB, "rev", "open")] and holds == []


@pytest.mark.req("REQ-164")
def test_req164_g_effective_family_chain():
    from beads_orch.adapters import strategies

    cfg = type("Cfg", (), {"tools": {"a": {}, "p": {"provider": "prov"}, "f": {"family": "fam"}}})()
    assert strategies.effective_family("not-a-tool", cfg) == "not-a-tool"
    assert strategies.effective_family("f", cfg) == "fam"
    assert strategies.effective_family("p", cfg) == "prov"
    assert strategies.effective_family("a", cfg) == "a"  # no family, no provider, no strategy


@pytest.mark.req("REQ-164")
@pytest.mark.parametrize("name", ["", "ghost", "../x", "--all", "7"])
def test_req164_g_unknown_name_is_returned_unchanged(name):
    from beads_orch.adapters import strategies

    assert strategies.effective_family(name) == name


@pytest.mark.req("REQ-168")
def test_req168_a_one_fallback_line_per_run(capsys):
    s = _state("claude-sonnet", paused=("openai",))
    for _ in range(2):
        fam = review_avoid_family(s, DB, ROLE, "impl")
        kinds._select_tool(s, DB, "rev", "reviewer", ROLE, avoid_family=fam)
    out = capsys.readouterr().out
    assert (
        out.count("rev: no reviewer tool outside family claude available, using claude-opus") == 2
    )
    assert out.count("outside family") == 2  # once per call, never doubled within one


TIERED = {
    "claude-sonnet": {
        "cmd": ["x"],
        "provider": "anthropic",
        "family": "claude",
        "tier": "standard",
    },
    "codex-terra": {"cmd": ["x"], "provider": "openai", "family": "gpt", "tier": "standard"},
    "claude-opus": {"cmd": ["x"], "provider": "anthropic", "family": "claude", "tier": "frontier"},
    "codex": {"cmd": ["x"], "provider": "openai", "family": "gpt", "tier": "frontier"},
    "qwen": {"cmd": ["x"], "provider": "qwen"},
}
TIER_ROLE = {
    "kind": "review",
    "tier": "standard",
    "tools": ["claude-sonnet", "codex-terra", "claude-opus", "codex"],
    "cross_family": True,
}


@pytest.fixture
def tiered(monkeypatch):
    monkeypatch.setattr(C, "tools", TIERED, raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: TIERED[name]["provider"])


def _choose(s, role=TIER_ROLE):
    fam = review_avoid_family(s, DB, role, "impl")
    return pick_tool(
        s, DB, "rev", role, avoid_family=fam, floor=kinds.review_floor(s, DB, role, "impl")
    )


@pytest.mark.req("REQ-457")
@pytest.mark.parametrize(
    ("impl", "paused", "expected"),
    [
        ("codex", (), "claude-opus"),  # frontier implementation, standard role: frontier first
        ("claude-sonnet", (), "codex-terra"),  # standard implementation: other family, standard
        ("claude-sonnet", ("openai",), "claude-sonnet"),  # other family paused: same family
        (None, (), "claude-sonnet"),  # implementer unknown: first available standard tool
    ],
)
def test_req457_floor_then_family(tiered, impl, paused, expected):
    assert _choose(_state(impl, paused=paused)) == expected


@pytest.mark.req("REQ-457")
def test_req457_other_family_paused(tiered, capsys):
    s = _state("claude-sonnet", paused=("openai",))
    fam = review_avoid_family(s, DB, TIER_ROLE, "impl")
    floor = kinds.review_floor(s, DB, TIER_ROLE, "impl")
    got = kinds._select_tool(s, DB, "rev", "reviewer", TIER_ROLE, avoid_family=fam, floor=floor)
    assert got == "claude-sonnet"
    assert "rev: no reviewer tool outside family claude available" in capsys.readouterr().out


@pytest.mark.req("REQ-457")
def test_req457_role_with_tier_gets_avoid_family(tiered):
    s = _state("codex")
    assert review_avoid_family(s, DB, TIER_ROLE, "impl") == "gpt"
    assert kinds.review_floor(s, DB, TIER_ROLE, "impl") == "frontier"
    assert _choose(s) == "claude-opus"


@pytest.mark.req("REQ-457")
def test_req457_below_floor_fallback_logs_and_never_holds(tiered, monkeypatch, capsys):
    tools = {**TIERED, "qwen": {"cmd": ["x"], "provider": "qwen", "tier": "standard"}}
    monkeypatch.setattr(C, "tools", tools, raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: tools[name]["provider"])
    role = {**TIER_ROLE, "tools": [*TIER_ROLE["tools"], "qwen"]}
    s = _state("codex", paused=("openai", "anthropic"))
    floor = kinds.review_floor(s, DB, role, "impl")
    assert floor == "frontier"
    got = kinds._select_tool(s, DB, "rev", "reviewer", role, floor=floor)
    assert got == "qwen"
    assert "rev: no reviewer tool at tier frontier or higher available, using qwen" in (
        capsys.readouterr().out
    )
    kinds._select_tool(s, DB, "rev", "reviewer", role, avoid_family="gpt", floor=floor)
    assert "no reviewer tool outside family gpt at tier frontier or higher available" in (
        capsys.readouterr().out
    )
    s = _state("codex", paused=("openai", "anthropic", "qwen"))
    assert kinds._select_tool(s, DB, "rev", "reviewer", role, floor=floor) is None


@pytest.mark.req("REQ-457")
@pytest.mark.parametrize("bad", [7, "gone", "qwen", None, {"x": 1}])
def test_req457_forged_session_tool_gives_role_tier(tiered, bad):
    s = _state("codex")
    s["tickets"][platform_config.key(DB, "impl")]["session"]["tool"] = bad
    before = repr(s)
    assert kinds.review_floor(s, DB, TIER_ROLE, "impl") == "standard"
    assert _choose(s) in TIER_ROLE["tools"]
    assert repr(s) == before
    empty: dict = {}
    assert kinds.review_floor(empty, DB, TIER_ROLE, "impl") == "standard"
    assert empty == {}


def test_req457_role_without_tier_has_no_floor(tiered):
    assert kinds.review_floor(_state("codex"), DB, ROLE, "impl") is None


# REQ-164 as amended for roles with `tier` (ADR-0088 Decisions 4 and 5, REQ-456, REQ-457).
PROGS = {
    n: {**t, "cmd": [f"prog-{n}"]} for n, t in TIERED.items()
}  # one program per tool, so PATH can be stubbed per tool
REVIEW_T = {"kind": "review", "tier": "standard", "tools": ["claude-sonnet"], "cross_family": True}
WORK_T = {"tier": "standard", "tools": ["claude-sonnet"]}


@pytest.fixture
def tprogs(monkeypatch):
    """Tiered tools with a program each; `present` (a mutable set) is what PATH resolves."""
    present = set(PROGS)
    monkeypatch.setattr(C, "tools", PROGS, raising=False)
    monkeypatch.setattr(kinds, "provider_of", lambda name: PROGS[name]["provider"])
    monkeypatch.setattr(
        kinds._util, "program_path", lambda p: f"/bin/{p}" if p[5:] in present else None
    )
    return present


def _tchoose(s, rc):
    """The review path for review roles, the work path otherwise: the choice of kinds.py."""
    if rc.get("kind") == "review":
        fam = review_avoid_family(s, DB, rc, "impl")
        return pick_tool(
            s, DB, "rev", rc, avoid_family=fam, floor=kinds.review_floor(s, DB, rc, "impl")
        )
    return pick_tool(s, DB, "t", rc)


@pytest.mark.req("REQ-164")
@pytest.mark.parametrize("rc", [REVIEW_T, WORK_T], ids=["review", "work"])
def test_req164_tier_text_label_result_and_note_are_no_input(tprogs, rc):
    plain = _state("claude-sonnet")
    s = _state("claude-sonnet")
    st = s["tickets"][platform_config.key(DB, "impl")]
    st["review"] = "review with qwen"
    st["labels"] = ["tier:frontier", "family:gpt"]
    st["result"] = {"tool": "qwen", "tier": "frontier"}
    st["notes"] = ["use qwen"]
    s["notes"] = "review with qwen, tier:frontier"
    assert _tchoose(s, rc) == _tchoose(plain, rc)
    assert kinds.review_floor(s, DB, rc, "impl") == kinds.review_floor(plain, DB, rc, "impl")
    assert kinds.usable_tools(rc) == kinds.usable_tools(rc)  # unchanged by any state
    assert _tchoose(s, rc) != "qwen"


@pytest.mark.req("REQ-164")
@pytest.mark.parametrize("bad", ["qwen", "ghost", "--all", 7, {"x": 1}, None, ["codex"]])
@pytest.mark.parametrize("rc", [REVIEW_T, WORK_T], ids=["review", "work"])
def test_req164_tier_forged_session_tool_is_never_returned(tprogs, rc, bad):
    allowed = set(kinds.usable_tools(rc))
    if bad == "qwen":  # untiered and not derived: outside the role's list
        assert "qwen" not in allowed
    for tid in ("impl", "rev"):  # a forged tool as the implementer's and as the ticket's own
        s = _state("codex")
        s["tickets"][platform_config.key(DB, tid)] = {"session": {"tool": bad}}
        before = repr(s)
        if tid == "impl":  # a forged implementer tool gives the role tier as the floor
            assert kinds.review_floor(s, DB, rc, "impl") == "standard"
        got = _tchoose(s, rc)
        assert got in allowed
        assert repr(s) == before  # no new `tickets` key, nothing written
    empty: dict = {}
    assert _tchoose(empty, rc) in allowed
    assert empty == {}


@pytest.mark.req("REQ-164")
@pytest.mark.parametrize("rc", [REVIEW_T, WORK_T], ids=["review", "work"])
@pytest.mark.parametrize("paused", [(), ("anthropic",), ("openai",), ("anthropic", "qwen")])
@pytest.mark.parametrize("missing", [(), ("claude-opus",), ("codex", "codex-terra")])
@pytest.mark.parametrize("impl", [None, "claude-sonnet", "codex", "qwen", "claude-opus"])
def test_req164_tier_choice_is_a_member_of_role_tools(tprogs, rc, paused, missing, impl):
    tprogs.difference_update(missing)
    s = _state(impl, paused=paused)
    got = _tchoose(s, rc)
    assert got is None or (got in kinds.role_tools(rc, C) and got in C.tools)
    assert got is None or got in kinds.usable_tools(rc)


@pytest.mark.req("REQ-164")
def test_req164_tier_without_tier_key_choices_equal_the_old_rule(tprogs):
    rc = {
        "kind": "review",
        "tools": ["codex", "claude-sonnet", "claude-opus"],
        "cross_family": True,
    }
    assert kinds.usable_tools(rc) == rc["tools"] == kinds.role_tools(rc, C)
    for impl in (None, "codex", "claude-sonnet", "qwen", "gone"):
        for paused in ((), ("openai",), ("anthropic",), ("openai", "anthropic")):
            s = _state(impl, paused=paused)
            fam = review_avoid_family(s, DB, rc, "impl")
            old = choose_tool(
                rc["tools"], kinds.paused_providers(s), None, avoid_family=fam, floor=None
            )
            assert kinds.review_floor(s, DB, rc, "impl") is None
            assert pick_tool(s, DB, "rev", rc, avoid_family=fam) == old


@pytest.mark.req("REQ-164")
def test_req164_tier_missing_program_skips_derived_but_not_listed(tprogs):
    tprogs.difference_update({"codex-terra", "claude-sonnet"})
    rc = {**WORK_T, "tools": ["claude-sonnet"]}
    assert "codex-terra" in kinds.role_tools(rc, C)  # derived, program missing
    assert "codex-terra" not in kinds.usable_tools(rc)
    assert kinds.usable_tools(rc) == ["claude-sonnet"]  # listed: kept though its program is gone
    s = _state(None, paused=("anthropic",))
    assert _tchoose(s, rc) is None  # the missing derived tool is not a way out
    assert _tchoose(_state(None), rc) == "claude-sonnet"


@pytest.mark.req("REQ-164")
def test_req164_tier_frontier_review_with_frontier_tools_paused_opens_not_held(
    tprogs, monkeypatch, capsys
):
    rc = {**REVIEW_T, "tier": "frontier", "tools": ["claude-opus", "codex"]}
    opened = []
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.set_status", lambda db, tid, st: opened.append((tid, st))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.set_status", lambda db, tid, st: opened.append((tid, st))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.set_status", lambda db, tid, st: opened.append((tid, st))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.plan.set_status", lambda db, tid, st: opened.append((tid, st))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.rank.set_status", lambda db, tid, st: opened.append((tid, st))
    )
    s = _state("codex", paused=("anthropic", "openai"))
    floor = kinds.review_floor(s, DB, rc, "impl")
    assert floor == "frontier"
    assert kinds.usable_tools(rc) == ["claude-opus", "codex"]  # nothing below frontier derived
    assert kinds._select_tool(s, DB, "rev", "reviewer", rc, avoid_family="gpt", floor=floor) is None
    assert opened == [("rev", "open")]  # open, never held or blocked
    assert "rev: no available tool for role reviewer" in capsys.readouterr().out


@pytest.mark.req("REQ-164")
def test_req164_tier_implementer_below_role_tier_gives_role_tier_floor(tprogs, monkeypatch):
    tools = {**PROGS, "claude-sonnet": {**PROGS["claude-sonnet"], "tier": "small"}}
    monkeypatch.setattr(C, "tools", tools, raising=False)
    rc = {**REVIEW_T, "tier": "frontier", "tools": ["claude-opus"]}
    s = _state("claude-sonnet")  # retiered below the role's tier
    assert kinds.review_floor(s, DB, rc, "impl") == "frontier"
    assert _tchoose(s, rc) in kinds.role_tools(rc, C)
    assert tools[_tchoose(s, rc)]["tier"] == "frontier"
