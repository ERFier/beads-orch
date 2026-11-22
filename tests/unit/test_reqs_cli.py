"""`orch reqs` in process on a security directory below tmp_path (ADR-0177, REQ-755..757)."""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest

from beads_orch.app import reqs
from beads_orch.app.cli.reqs import cmd_reqs
from beads_orch.core import itemdocs
from beads_orch.core.itemdocs import REQ, Item

RISKS = "| **R-1** | a risk |\n"
SINGLE = (
    "# Security requirements\n\n## Requirement index\n\nIntro.\n\n"
    "| ID | class | where |\n|---|---|---|\n| REQ-7 | obsolete | gone: no longer needed |\n\n"
    "| ID | Requirement | Security test case | Blocks release |\n|---|---|---|---|\n"
    "| **REQ-49** (the title) | MUST do it. | Offline: (a) one; (b) two | Yes |\n\n"
)


def item(n: int, title: str = "Title", klass: str = "security") -> Item:
    headers = [("Class", klass)]
    headers += [("Risks", "R-1"), ("Blocks release", "yes")] if klass == "security" else []
    if klass == "functional":
        headers += [("Blocks release", "no"), ("Moving", "beads-orch-abcd")]
    return Item(f"REQ-{n}", title, tuple(headers), "MUST work.", (("a", "Case one."),))


def folder(tmp_path: Path, items=(), moved=(), register_title: str | None = None) -> Path:
    sec = tmp_path / "sec"
    (sec / "requirements").mkdir(parents=True)
    (sec / "risk-register.md").write_text(RISKS)
    for it in items:
        (sec / "requirements" / f"{it.id}.md").write_text(itemdocs.render_item(REQ, it))
    text = itemdocs.render_register(REQ, items, moved)
    (sec / "requirements" / "README.md").write_text(text)
    return sec


def run(sec: Path, action: str, **kw) -> int:
    ns = dict(
        dir=str(sec), repo=None, action=action, id=None, write=False, check=False,
        klass=None, grep=None, force=False,
    )  # fmt: skip
    return cmd_reqs(argparse.Namespace(**{**ns, **kw}))


@pytest.mark.parametrize("final_newline", [True, False])
def test_req756_show_a_requirement(tmp_path, capsys, final_newline):
    sec = folder(tmp_path, [item(49)])
    path = sec / "requirements/REQ-49.md"
    if not final_newline:
        path.write_text(path.read_text().rstrip("\n"))
    assert run(sec, "show", id="REQ-49") == 0
    assert capsys.readouterr().out == path.read_text()
    assert path.read_text().endswith("\n") is final_newline


def test_req756_repo_completer_returns_repos_sorted(monkeypatch):
    from beads_orch.app.cli import reqs as cli_reqs

    monkeypatch.setattr(cli_reqs, "find_config", lambda *_a, **_k: None)
    monkeypatch.setattr(cli_reqs.C, "load", lambda *_a, **_k: None)
    monkeypatch.setattr(
        cli_reqs.C, "repos", {"sys": 1, "csaf-toolkit": 2, "csaf-pipeline": 3}, raising=False
    )
    assert cli_reqs._complete_repos("") == ["csaf-pipeline", "csaf-toolkit", "sys"]
    assert cli_reqs._complete_repos("csaf") == ["csaf-pipeline", "csaf-toolkit"]


def test_req756_show_a_moved_id(tmp_path, capsys):
    sec = folder(tmp_path, [item(49)], ["| REQ-7 | obsolete | gone: no longer needed |"])
    assert run(sec, "show", id="REQ-7") == 0
    assert capsys.readouterr().out == "| REQ-7 | obsolete | gone: no longer needed |\n"


def test_req756_unknown_id(tmp_path, capsys):
    sec = folder(tmp_path, [item(49)])
    assert run(sec, "show", id="REQ-99999") == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "REQ-99999" in captured.err


def test_req756_list_by_class(tmp_path, capsys):
    sec = folder(tmp_path, [item(49), item(50, klass="functional")])
    assert run(sec, "list", klass="security") == 0
    assert capsys.readouterr().out == "| REQ-49 | security | [Title](REQ-49.md) |\n"
    assert run(sec, "list", grep="REQ-50") == 0
    assert capsys.readouterr().out == "| REQ-50 | functional | [Title](REQ-50.md) |\n"


def test_req756_single_file_layout(tmp_path, capsys):
    sec = tmp_path / "sec"
    sec.mkdir()
    (sec / "security-requirements.md").write_text(SINGLE)
    assert run(sec, "show", id="REQ-49") == 0
    assert capsys.readouterr().out == (
        "| **REQ-49** (the title) | MUST do it. | Offline: (a) one; (b) two | Yes |\n"
    )
    assert run(sec, "show", id="REQ-7") == 0
    assert capsys.readouterr().out == "| REQ-7 | obsolete | gone: no longer needed |\n"
    assert run(sec, "list", klass="obsolete") == 0
    assert capsys.readouterr().out.startswith("| REQ-7 |")


def test_req756_control_characters_are_not_printed(tmp_path, capsys):
    sec = folder(tmp_path, [item(49)])
    readme = sec / "requirements/README.md"
    readme.write_text(readme.read_text() + "| REQ-8 | spec | cap\x1b[31m: red\x07\ttab |\n")
    assert run(sec, "list") == 0
    out = capsys.readouterr().out
    assert "\x1b" not in out and "\x07" not in out and "cap[31m: red" in out and "\t" in out
    assert run(sec, "show", id="REQ-8") == 0
    assert "\x1b" not in capsys.readouterr().out


def test_req755_index_check_exit_codes(tmp_path, capsys):
    sec = folder(tmp_path, [item(49)])
    assert run(sec, "index", check=True) == 0
    readme = sec / "requirements/README.md"
    readme.write_text(readme.read_text().replace("[Title]", "[Old]"))
    assert run(sec, "index", check=True) == 1
    assert "REQ-49" in capsys.readouterr().err
    assert run(sec, "index", write=True) == 0
    assert run(sec, "index", check=True) == 0


def test_req755_index_check_fails_for_a_deleted_item_file(tmp_path, capsys):
    sec = folder(tmp_path, [item(49), item(50)])
    (sec / "requirements/REQ-49.md").unlink()
    assert run(sec, "index", check=True) == 1
    assert "REQ-49" in capsys.readouterr().err


def test_req757_existing_folder_is_refused(tmp_path, capsys):
    sec = folder(tmp_path, [item(49)])
    (sec / "security-requirements.md").write_text(SINGLE)
    before = {p: p.read_bytes() for p in sec.rglob("*") if p.is_file()}
    assert run(sec, "split") == 1
    assert "requirements" in capsys.readouterr().err
    assert before == {p: p.read_bytes() for p in sec.rglob("*") if p.is_file()}


def test_req757_failed_split_writes_nothing(tmp_path, capsys):
    sec = tmp_path / "sec"
    sec.mkdir()
    (sec / "security-requirements.md").write_text("# Nothing to split\n")
    assert run(sec, "split") == 1
    assert not (sec / "requirements").exists()


def test_req757_write_files_refuses_paths_outside(tmp_path):
    sec = tmp_path / "sec"
    sec.mkdir()
    for name in ("../out.md", "requirements/../../out.md", "/etc/x"):
        with pytest.raises(ValueError):
            reqs.write_files(sec, {"ok.md": "x", name: "y"})
    assert not (sec / "ok.md").exists() and not (tmp_path / "out.md").exists()
