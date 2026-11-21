"""The opt-in feature configuration coverage doctor check (ADR-0065)."""

from __future__ import annotations

import pytest

import beads_orch.adapters.beads.bd as beads  # noqa: F401  (register features before fixtures snapshot them)
import beads_orch.app.kinds.common as kinds  # noqa: F401
import beads_orch.app.reviewreq  # noqa: F401
import beads_orch.platform.layers  # noqa: F401
from beads_orch.app import doctor
from beads_orch.app.doctor import Context, run
from beads_orch.platform import hooks
from beads_orch.platform.config import Config


@pytest.fixture
def feature_context(tmp_path):
    saved = list(hooks.FEATURES)
    hooks.FEATURES.clear()
    config_path = tmp_path / "orch.toml"
    config_path.write_text(
        '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\nlevel = "system"\n[roles]\n',
        encoding="utf-8",
    )
    cfg = Config().load(config_path)
    yield Context(cfg=cfg, config_error=None, repos=(), tools=())
    hooks.FEATURES[:] = saved


def add_feature(name="sample", **changes):
    fields = {
        "name": name,
        "since": "1.2",
        "keys": ("tools.cache",),
        "docs": "docs/cache.md",
        "summary": "cache support",
    }
    hooks.FEATURES.append(hooks.Feature(**{**fields, **changes}))


def test_req339_missing(feature_context):
    add_feature()
    [line] = run(feature_context, only=["config-coverage"])
    assert line.status == "warn"
    assert "sample (since 1.2)" in line.message and "cache support" in line.message
    assert "tools.cache" in line.hint and "docs/cache.md" in line.hint


def test_req339_not_applicable(feature_context):
    add_feature(applies=lambda cfg: False)
    [line] = run(feature_context, only=["config-coverage"])
    assert line.status == "ok"
    assert line.message == "0 features set up, 1 not applicable"


def test_req339_ok_counts(feature_context):
    add_feature("ready", configured=lambda cfg: True)
    add_feature("skip", applies=lambda cfg: False)
    [line] = run(feature_context, only=["config-coverage"])
    assert line.message == "1 features set up, 1 not applicable"


def test_req339_default_on_feature(feature_context):
    def boom(cfg):
        raise RuntimeError("must not be called")

    [baseline] = run(feature_context, only=["config-coverage"])
    add_feature(
        "gate-debt",
        default_on=True,
        keys=(),
        applies=boom,
        configured=boom,
        check=boom,
    )
    [line] = run(feature_context, only=["config-coverage"])
    assert line == baseline
    assert not names([line], "gate-debt")


def test_req339_never_fail(feature_context):
    add_feature("missing")
    add_feature(
        "inconsistent", keys=("roles",), configured=lambda cfg: True, check=lambda cfg: ["bad"]
    )
    add_feature("raising", configured=lambda cfg: (_ for _ in ()).throw(RuntimeError("boom")))
    got = run(feature_context, only=["config-coverage"])
    assert all(line.status in {"ok", "warn"} for line in got)
    assert all(
        line.status in {"ok", "warn"}
        for line in doctor.run(feature_context, only=["config-coverage"])
    )


def test_req340_check_problems(feature_context):
    checked = []
    add_feature(
        "configured",
        configured=lambda cfg: True,
        check=lambda cfg: checked.append(True) or ["one", "two"],
    )
    add_feature(
        "not-configured", configured=lambda cfg: False, check=lambda cfg: pytest.fail("called")
    )
    got = run(feature_context, only=["config-coverage"])
    assert [line.message for line in got] == [
        "configured: one",
        "configured: two",
        "not-configured (since 1.2) is not set up: cache support",
    ]
    assert checked == [True]


@pytest.mark.parametrize(
    "broken",
    [
        {"configured": lambda cfg: (_ for _ in ()).throw(KeyError("oops"))},
        {"applies": lambda cfg: "yes"},
        {"configured": lambda cfg: True, "check": lambda cfg: [1]},
    ],
)
def test_req340_contained(feature_context, broken):
    add_feature("broken", **{"configured": lambda cfg: True, **broken})
    add_feature("valid", configured=lambda cfg: True, check=lambda cfg: ["still runs"])
    got = run(feature_context, only=["config-coverage"])
    assert got[0].status == "warn" and "broken" in got[0].message
    if "configured" in broken and "check" not in broken:
        assert "KeyError" in got[0].message
    assert got[1].message == "valid: still runs"


def test_req339_cleaned(feature_context):
    add_feature(summary="cache\x1b support")
    [line] = run(feature_context, only=["config-coverage"])
    assert "cache? support" in line.message


def test_registered_after_role_catalog():
    names = [check.name for check in doctor._BUILTINS]
    assert names.index("config-coverage") == names.index("role-catalog") + 1
    assert next(check for check in doctor._BUILTINS if check.name == "config-coverage").doc


BASE = '[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\nlevel = "system"\n'


TOOL = '[tools.t]\ncmd = ["claude"]\nagent = "generic"\n'
PROPOSE = '[roles.propose]\nkind = "work"\nlevel = "repo"\ntool = "t"\n'
RANK = '[roles.rank]\nkind = "rank"\ntool = "t"\n'


def load_context(tmp_path, body="", roles="[roles]\n", extra=""):
    path = tmp_path / "orch.toml"
    path.write_text(BASE + extra + TOOL + roles + body, encoding="utf-8")
    return Context(cfg=Config().load(path), config_error=None, repos=(), tools=())


def coverage(ctx):
    return run(ctx, only=["config-coverage"])


def names(lines, name):
    return [line for line in lines if name in line.message]


def test_req341_registered():
    import beads_orch.app.doctor  # noqa: F401

    got = [f.name for f in hooks.features()]
    for name in (
        "candidate-ranking",
        "change-pipeline",
        "follow-up",
        "gate-scope",
        "notifications",
    ):
        assert name in got


def test_req341_since_in_changelog():
    import pathlib

    text = (pathlib.Path(__file__).parents[2] / "CHANGELOG.md").read_text(encoding="utf-8")
    builtin = {
        "candidate-ranking",
        "change-pipeline",
        "follow-up",
        "gate-scope",
        "notifications",
    }
    for f in hooks.features():
        if f.name in builtin:
            assert f"## [{f.since}]" in text


def test_req339_missing_rank_role(tmp_path):
    got = coverage(load_context(tmp_path))
    [line] = names(got, "candidate-ranking")
    assert line.status == "warn" and "0.16.0" in line.message and "roles.rank" in line.hint
    assert all(line.status != "fail" for line in got)
    [line] = names(got, "change-pipeline")
    assert line.status == "warn" and "0.17.0" in line.message
    assert "repos.*.pipeline" in line.hint


def test_req339_gate_scope_not_applicable(tmp_path):
    ctx = load_context(tmp_path)
    assert not names(coverage(ctx), "gate-scope")
    extra = '[repos.a]\npath = "a"\nintegration_branches = true\n[repos.b]\npath = "b"\n'
    ctx = load_context(tmp_path, extra=extra)
    [line] = names(coverage(ctx), "gate-scope")
    assert line.status == "warn"
    empty = '[repos.a]\npath = "a"\nintegration_branches = true\nintegration_test_command = ""\n'
    assert not names(coverage(load_context(tmp_path, extra=empty)), "gate-scope")


def test_req340_propose_without_ranking(tmp_path):
    extra = '[repos.app]\npath = "app"\n[repos.app.pipeline]\nsteps = ["propose"]\n'
    got = coverage(load_context(tmp_path, roles=PROPOSE, extra=extra))
    [line] = names(got, "change-pipeline")
    assert line.status == "warn" and "app" in line.message and "rank role" in line.message


def test_req341_release_without_follow_up(tmp_path):
    extra = '[repos.app]\npath = "app"\n[repos.app.pipeline]\nsteps = ["release"]\nrelease_branch = "release"\n'
    [line] = names(coverage(load_context(tmp_path, extra=extra)), "follow-up")
    assert "0.39.0" in line.message and "repos.*.pipeline.steps" in line.hint
    extra = '[repos.app]\npath = "app"\n[repos.app.pipeline]\nsteps = ["release", "follow-up"]\nrelease_branch = "release"\n'
    assert not names(coverage(load_context(tmp_path, extra=extra)), "follow-up")


def test_req341_follow_up_without_release(tmp_path):
    extra = '[repos.app]\npath = "app"\n[repos.app.pipeline]\nsteps = ["close-candidates", "propose", "plan"]\n'
    [line] = names(coverage(load_context(tmp_path, roles=PROPOSE, extra=extra)), "follow-up")
    assert line.status == "warn" and "0.39.0" in line.message
    extra = '[repos.app]\npath = "app"\n[repos.app.pipeline]\nsteps = ["follow-up", "propose", "plan"]\n'
    assert not names(coverage(load_context(tmp_path, roles=PROPOSE, extra=extra)), "follow-up")


def test_req341_notify_hook_counts(tmp_path):
    ctx = load_context(tmp_path)
    assert names(coverage(ctx), "notifications")
    saved = dict(hooks.HOOKS)
    try:
        hooks.HOOKS["notify"] = [lambda *a, **k: None]
        assert not names(coverage(ctx), "notifications")
    finally:
        hooks.HOOKS.clear()
        hooks.HOOKS.update(saved)


def test_req350_notify_channels_count(tmp_path, monkeypatch):
    monkeypatch.setitem(hooks.CHANNELS, "chat", lambda _notification: True)
    extra = '[notify]\nchannels = ["chat"]\n'

    assert not names(coverage(load_context(tmp_path, extra=extra)), "notifications")


def test_req350_unregistered_notify_channel_warns(tmp_path):
    extra = (
        '[notify]\nntfy_url = "https://ntfy.example/x"\n'
        '[notify.events.question]\nchannels = ["chta"]\n'
    )

    [line] = names(coverage(load_context(tmp_path, extra=extra)), "notifications")

    assert line.status == "warn" and "chta" in line.message


def test_req341_rank_role_other_kind(tmp_path):
    ctx = load_context(tmp_path, roles='[roles.rank]\nkind = "work"\ntool = "t"\n')
    [line] = names(coverage(ctx), "candidate-ranking")
    assert "role rank has kind work" in line.message and 'kind "rank"' in line.message


def test_repo_shaped_config_is_ok(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_SECRET_GH_TOKEN", "x")
    extra = (
        '[notify]\nntfy_url = "https://ntfy.example/x"\n'
        '[repos.app]\npath = "app"\nintegration_branches = true\n'
        'integration_test_command = "true"\n'
        'fix_command = "true"\nflaky_debt_threshold = 3\n'
        'standalone_test_command = "true"\n'
        'size_budget = ".orch/size-budget.toml"\n'
        'boundary_budget = ".orch/boundary-budget.toml"\n'
        'path_registry = ".orch/path-registry.toml"\n'
        'flaky_debt_role = "propose"\n'
        '[repos.app.architecture_review]\nevery = 5\nrole = "propose"\n'
        '[repos.app.pipeline]\nsteps = ["propose", "trigger-release"]\n'
        '[repos.app.release]\nsteps = ["release", "follow-up"]\n'
        'release_branch = "release"\n'
        '[repos.app.review_requests]\nprovider = "github"\nproject = "acme/app"\n'
        'api_url = "http://127.0.0.1:9"\ntoken = { secret = "gh-token" }\n'
        'approvers = ["alice"]\n'
    )
    got = coverage(load_context(tmp_path, roles=PROPOSE + RANK, extra=extra))
    assert [line.status for line in got] == ["ok"]


def test_req519_old_release_config_warns(tmp_path):
    from beads_orch.platform import config

    extra = (
        '[repos.app]\npath = "app"\n'
        '[repos.app.pipeline]\nsteps = ["release", "follow-up"]\nrelease_branch = "release"\n'
    )
    got = names(coverage(load_context(tmp_path, extra=extra)), "release")
    assert [line.status for line in got] == ["warn"]
    assert config.deprecated_release_text("app") in got[0].message


PLUGIN_REMOTE_CACHE = """
from beads_orch.platform import hooks

hooks.register_feature(
    hooks.Feature("remote-cache", "1.0", ("tools.cache",), docs="docs/cache.md", summary="cache")
)
"""

PLUGIN_DUPLICATE = """
from beads_orch.platform import hooks

hooks.register_feature(
    hooks.Feature("candidate-ranking", "9.9", ("tools.x",), docs="docs/x.md", summary="x")
)
"""

PLUGIN_RAISING = """
from beads_orch.platform import hooks


def boom(cfg):
    raise RuntimeError("plugin boom")


hooks.register_feature(
    hooks.Feature(
        "flaky-cache", "1.0", ("tools.cache",), docs="docs/cache.md", summary="c", configured=boom
    )
)
"""


@pytest.fixture
def plugin_doctor(tmp_path, capsys):
    """Run `orch doctor --only config-coverage` with one plugin file; restore global state."""
    from beads_orch.app.cli import main
    from beads_orch.platform.config import C

    saved = (list(hooks.FEATURES), hooks._loaded, dict(vars(C)))

    def go(source, check="config-coverage"):
        (tmp_path / "plugin.py").write_text(source, encoding="utf-8")
        path = tmp_path / "orch.toml"
        path.write_text(BASE + '[plugins]\nfiles = ["plugin.py"]\n[roles]\n', encoding="utf-8")
        hooks._loaded = False
        code = 0
        try:
            main.main(["--config", str(path), "doctor", "--only", check])
        except SystemExit as e:
            code = e.code or 0
        return code, capsys.readouterr().out

    yield go
    hooks.FEATURES[:] = saved[0]
    hooks._loaded = saved[1]
    vars(C).clear()
    vars(C).update(saved[2])


def test_req338_plugin_feature(plugin_doctor):
    code, out = plugin_doctor(PLUGIN_REMOTE_CACHE)
    [line] = [ln for ln in out.splitlines() if "remote-cache" in ln]
    assert line.startswith("warn") and "config-coverage" in line
    assert code == 0


def test_req338_plugin_duplicate_builtin(plugin_doctor):
    code, out = plugin_doctor(PLUGIN_DUPLICATE, "config")
    [line] = [ln for ln in out.splitlines() if ln.startswith("fail")]
    assert "plugin loading failed: ValueError" in line and "candidate-ranking" in line
    assert code == 1
    assert [f.name for f in hooks.features()].count("candidate-ranking") == 1
    assert next(f for f in hooks.features() if f.name == "candidate-ranking").since != "9.9"


def test_req340_plugin_raising(plugin_doctor):
    code, out = plugin_doctor(PLUGIN_RAISING)
    lines = out.splitlines()
    [flaky] = [ln for ln in lines if "flaky-cache" in ln]
    assert flaky.startswith("warn") and "RuntimeError: plugin boom" in flaky
    assert any("candidate-ranking" in ln and ln.startswith("warn") for ln in lines)
    assert not any(ln.startswith("fail") for ln in lines)
    assert code == 0


def test_engine_not_configured(feature_context):
    from beads_orch.adapters import containers  # noqa: F401  (registers container-engine)

    hooks.FEATURES.append(
        hooks.Feature(
            **{
                "name": "container-engine",
                "since": "0.46",
                "keys": ("containers",),
                "docs": "docs/extending.md",
                "summary": "engine",
                "applies": containers._configured,
                "configured": containers._configured,
            }
        )
    )
    lines = run(feature_context, only=["config-coverage"])
    assert not any("container-engine" in line.message for line in lines)


def test_req339_repo_config_coverage(tmp_path, monkeypatch):
    import subprocess

    from beads_orch.platform import layers

    # The workspace root is the parent of the system repo: keep both under tmp_path, so no other
    # test sharing pytest's base directory can touch the repo this one needs.
    system = tmp_path / "system"
    system.mkdir()
    (tmp_path / "app").mkdir()
    seen = []

    def fake_git(*args, **kwargs):
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(layers, "git", fake_git)
    ctx = load_context(system, extra='[repos.app]\npath = "app"\nbase_branch = "main"\n')
    [line] = names(coverage(ctx), "repo-config")
    assert line.status == "warn" and "repos.*.repo_config" in line.hint
    assert seen[0][:2] == ("cat-file", "-e") and seen[0][2] == "main:.orch/repo.toml"


TIER_TOOL = '[tools.small]\ncmd = ["x"]\nagent = "generic"\ntier = "small"\n'
TIER_ROLE = '[roles.impl]\nkind = "work"\nlevel = "repo"\ntier = "small"\n'


@pytest.mark.req("REQ-459")
def test_req459_tiers_without_a_role_using_them(tmp_path):

    got = coverage(load_context(tmp_path, body=TIER_TOOL))
    [line] = names(got, "model-tiers")
    assert line.status == "warn" and "roles.*.tier" in line.hint


@pytest.mark.req("REQ-459")
def test_req459_tiers_not_used(tmp_path):

    got = coverage(load_context(tmp_path))
    assert not names(got, "model-tiers")
    configured = coverage(load_context(tmp_path, body=TIER_TOOL, roles=TIER_ROLE))
    assert not names(configured, "model-tiers")


REQUEST_REPO = '[repos.app]\npath = "app"\n'


def _no_git(monkeypatch):
    import subprocess

    from beads_orch.platform import layers

    monkeypatch.setattr(layers, "git", lambda *a, **k: subprocess.CompletedProcess(a, 1, "", ""))


def test_req341_review_requests_not_configured(tmp_path, monkeypatch):
    _no_git(monkeypatch)
    extra = REQUEST_REPO + 'require_approval = "policy"\n'
    [line] = names(coverage(load_context(tmp_path, extra=extra)), "review-requests")
    assert line.status == "warn" and "0.47.0" in line.message
    assert "repos.*.review_requests" in line.hint


def test_req341_review_requests_without_human_approval(tmp_path, monkeypatch):
    _no_git(monkeypatch)
    # the leading key lands in the BASE [repos.sys] table, so every repo is false
    extra = "require_approval = false\n" + REQUEST_REPO + "require_approval = false\n"
    assert not names(coverage(load_context(tmp_path, extra=extra)), "review-requests")


def test_store_collection_not_configured(tmp_path, monkeypatch):
    _no_git(monkeypatch)
    assert "bd-maintenance" in [f.name for f in hooks.features()]
    assert not names(coverage(load_context(tmp_path, extra=REQUEST_REPO)), "bd-maintenance")
