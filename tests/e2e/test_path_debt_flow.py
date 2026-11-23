"""The dispatcher loop runs the path-debt detector and files one candidate (ADR-0173, REQ-743)."""

from __future__ import annotations

import pytest

from tests.conftest import git

pytestmark = pytest.mark.component("change")

REPO = "csaf-toolkit"
REGISTRY = "path-registry.toml"
HEAD = (
    'roots = ["src"]\n\n[[operation]]\nname = "spawn"\ncalls = ["os.system"]\n'
    'owners = ["pkg.owner"]\nwhy = "one process start"\n'
)
OWNER = "import os\ndef run():\n    os.system('x')\n"
USER = "import os\ndef go():\n    os.system('y')\n"


def _candidates(ws):
    return [x for x in ws.issues(REPO).values() if "path-debt" in (x.get("labels") or [])]


@pytest.mark.req("REQ-743")
@pytest.mark.req("REQ-719")
def test_req743_loop_files_path_debt_candidate(workspace):
    ws = workspace()
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8").replace("[general]\n", "[general]\njournal = true\n", 1)
    old = f"[repos.{REPO}]\n"
    assert old in text
    text = text.replace(old, f'{old}path_registry = "{REGISTRY}"\npath_debt_target = 1\n', 1)
    path.write_text(text, encoding="utf-8")

    repo = ws.sys.parent / REPO
    files = {REGISTRY: HEAD, "src/pkg/owner.py": OWNER}
    files.update({f"src/pkg/u{i}.py": USER for i in range(3)})
    for name, data in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(data, encoding="utf-8")
    git("add", "-A", cwd=repo)
    git("commit", "-q", "-m", "path debt fixtures", cwd=repo)

    for _ in range(3):
        ws.orch("run", "--once")
    (cand,) = _candidates(ws)
    assert cand["title"] == f"Remove second code paths of {REPO}"
    assert set(cand["labels"]) == {"openspec-candidate", "path-debt"}
    assert cand["priority"] == 1
    assert not any(x.startswith("role:") for x in cand["labels"])
    target = next(ln for ln in cand["description"].splitlines() if ln.startswith("Target:"))
    assert "second code paths" in target and "path_debt_target" in target
    assert "<= 1" in target and "measured 3" in target

    ws.orch("run", "--once")
    ws.orch("run", "--once")
    assert len(_candidates(ws)) == 1
