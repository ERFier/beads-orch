"""The setup and extension mechanisms are registered features with guide pages (REQ-498)."""

from __future__ import annotations

import re
import string
from importlib import resources

import pytest

from beads_orch.app import doctor
from beads_orch.app.doctor import Context
from beads_orch.platform import hooks
from beads_orch.platform.config import Config

PAGES = {
    "secrets": "secrets.md",
    "prompt-overrides": "prompts-and-plugins.md",
    "plugins": "prompts-and-plugins.md",
    "notifications": "notifications.md",
    "container-engine": "container-engine.md",
    "team-config": "layered-config.md",
    "repo-config": "layered-config.md",
}
KEPT = {
    "notifications": ("0.1.0", ("notify.ntfy_url", "notify.channels")),
    "container-engine": ("0.46", ("containers",)),
    "team-config": ("0.47.0", ("team",)),
    "repo-config": ("0.47.0", ("repos.*.repo_config",)),
}


def test_req498_setup_registered():
    found = {f.name: f for f in hooks.builtin_features()}
    for name in ("secrets", "prompt-overrides", "plugins"):
        assert found[name].default_on is True
        assert found[name].since == "0.49.0"
    for name, (since, keys) in KEPT.items():
        assert (found[name].since, found[name].keys) == (since, keys)
    assert found["notifications"].commands == ("notify",)
    for name, page in PAGES.items():
        assert found[name].docs.split(",")[0] == f"docs/guide/how/{page}"


def test_req498_setup_owned_by_implementing_module():
    owners = {
        "secrets": "beads_orch.platform.secrets",
        "plugins": "beads_orch.platform.hooks",
        "prompt-overrides": "beads_orch.app.agents",
        "notifications": "beads_orch.adapters.notify",
        "container-engine": "beads_orch.adapters.containers",
        "team-config": "beads_orch.platform.layers",
        "repo-config": "beads_orch.platform.layers",
    }
    hooks.builtin_features()
    for name, module in owners.items():
        assert hooks._FEATURE_MODULES[name] == module
    assert {"beads_orch.platform.secrets", "beads_orch.platform.hooks"} <= set(
        hooks.BUILTIN_FEATURE_MODULES
    )


def test_req498_plain_workspace(tmp_path):
    template = resources.files("beads_orch").joinpath("templates/orch.toml")
    path = tmp_path / "orch.toml"
    text = string.Template(template.read_text(encoding="utf-8")).substitute(
        repo='"sys"', base_branch='"main"', test_command='"true"'
    )
    path.write_text(text, encoding="utf-8")
    cfg = Config().load(path)
    lines = doctor.run(
        Context(cfg=cfg, config_error=None, repos=(), tools=()), only=["config-coverage"]
    )
    default_on = [f.name for f in hooks.builtin_features() if f.default_on]
    assert default_on
    said = " ".join(f"{line.label} {line.message} {line.hint}" for line in lines)
    # a name must not match inside a longer one: `debt` is not `flaky-debt`
    named = [n for n in default_on if re.search(rf"(?<![\w-]){re.escape(n)} \(since", said)]
    assert not named


# The rows the bundled templates produced before the guide pages existed; the only
# difference allowed now is the guide page in front of the docs pointer in the hint.
BASELINE = [
    (
        "warn",
        "config-coverage",
        "change-pipeline (since 0.17.0) is not set up: a repo runs its changes "
        "through a configured pipeline of steps",
        "add repos.*.pipeline; see docs/guide/how/integration-branches.md, docs/extending.md",
        "docs/guide/how/change-pipeline.md",
    ),
    (
        "warn",
        "config-coverage",
        "fix-command (since 0.61.0) is not set up: a per-repo autofix command runs before "
        "each agent commit",
        "add repos.*.fix_command; see docs/reference/configuration.md",
        "docs/guide/how/fix-command.md",
    ),
    (
        "warn",
        "config-coverage",
        "flaky-debt (since 0.51.0) is not set up: a test that keeps passing only on its gate "
        "rerun files one ticket to fix it",
        "add repos.*.flaky_debt_threshold; see docs/reference/configuration.md",
        "docs/guide/how/flaky-debt.md",
    ),
    (
        "warn",
        "config-coverage",
        "architecture-review (since 0.62.0) is not set up: a periodic architecture review of "
        "a repo against its target document",
        "add repos.*.architecture_review.every or repos.*.architecture_review.on; "
        "see docs/guide/how/architecture-review.md",
        "docs/guide/how/architecture-review.md",
    ),
    (
        "warn",
        "config-coverage",
        "review-requests (since 0.47.0) is not set up: review requests on a git host "
        "for units waiting for approval",
        "add repos.*.review_requests; see docs/extending.md",
        "docs/guide/how/review-requests.md",
    ),
    (
        "warn",
        "config-coverage",
        "size-debt (since 0.66.0) is not set up: a P1 candidate when files exceed the size "
        "limits of the repo's size budget",
        "add repos.*.size_budget; see docs/guide/how/size-debt.md",
        "docs/guide/how/size-debt.md",
    ),
    (
        "warn",
        "config-coverage",
        "boundary-debt (since 0.66.0) is not set up: a candidate when layer-boundary violations "
        "exceed the repo's boundary budget",
        "add repos.*.boundary_budget; see docs/reference/configuration.md",
        "docs/guide/how/boundary-debt.md",
    ),
    (
        "warn",
        "config-coverage",
        "path-debt (since 0.66.0) is not set up: a candidate when second code paths of "
        "declared operations exceed the target",
        "add repos.*.path_registry; see docs/guide/how/path-debt.md",
        "docs/guide/how/path-debt.md",
    ),
    (
        "warn",
        "config-coverage",
        "gate-selection (since 0.66.0) is not set up: a cheaper gate for standalone merges and a "
        "full base gate after every N of them",
        "add repos.*.standalone_test_command; see docs/guide/how/gate-selection.md",
        "docs/guide/how/gate-selection.md",
    ),
]


@pytest.mark.parametrize("name", ["orch.toml", "orch-workspace.toml"])
def test_req498_templates_only_gain_guide_pages_in_hints(tmp_path, name):
    template = resources.files("beads_orch").joinpath(f"templates/{name}")
    path = tmp_path / "orch.toml"
    text = string.Template(template.read_text(encoding="utf-8")).safe_substitute(
        repo='"sys"', base_branch='"main"', test_command='"true"'
    )
    path.write_text(text, encoding="utf-8")
    cfg = Config().load(path)
    lines = doctor.run(
        Context(cfg=cfg, config_error=None, repos=(), tools=()), only=["config-coverage"]
    )
    actual = []
    for line in lines:
        page = re.search(r"docs/guide/how/[\w.-]+\.md", line.hint)
        assert page, line.hint
        stripped = line.hint.replace(page.group(0) + ", ", "", 1)
        actual.append((line.status, line.label, line.message, stripped, page.group(0)))
    assert sorted(actual) == sorted(BASELINE)  # registration order depends on import order
