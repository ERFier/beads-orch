"""`orch reqs` on crafted requirement files: no write outside the security dir (R-216, REQ-755..757, 759)."""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

import pytest

from beads_orch.app import reqs
from beads_orch.app.cli.reqs import cmd_reqs
from beads_orch.core import itemdocs
from beads_orch.core.itemdocs import REQ, Item

RISKS = "| **R-1** | a risk |\n"
HEADS = "# Security requirements\n\n## Requirement index\n\nIntro.\n\n"
INDEX_HEAD = "| ID | class | where |\n|---|---|---|\n"
REQ_HEAD = "| ID | Requirement | Security test case | Blocks release |\n|---|---|---|---|\n"
ROW = "| **REQ-49** (the title) | MUST do it. | Offline: (a) one | Yes |\n"


def good(n: int = 1) -> Item:
    headers = (("Class", "security"), ("Risks", "R-1"), ("Blocks release", "yes"))
    return Item(f"REQ-{n}", "Title", headers, "MUST work.", (("a", "Case one."),))


def folder(tmp_path: Path, items=()) -> Path:
    sec = tmp_path / "sec"
    (sec / "requirements").mkdir(parents=True)
    (sec / "risk-register.md").write_text(RISKS)
    for it in items:
        (sec / "requirements" / f"{it.id}.md").write_text(itemdocs.render_item(REQ, it))
    (sec / "requirements" / "README.md").write_text(itemdocs.render_register(REQ, items, []))
    return sec


def run(sec: Path, action: str, **kw) -> int:
    ns = dict(
        dir=str(sec), repo=None, action=action, id=None, write=False, check=False,
        klass=None, grep=None, force=False,
    )  # fmt: skip
    return cmd_reqs(argparse.Namespace(**{**ns, **kw}))


def snapshot(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): p.read_text()
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }


def test_req755_crafted_title_id_is_a_problem_naming_the_file(tmp_path, capsys):
    sec = folder(tmp_path, [good(2)])
    (sec / "requirements/REQ-1.md").write_text(
        "# REQ-1/../../x: Title\n\n- Class: security\n- Risks: R-1\n- Blocks release: yes\n"
    )
    before = snapshot(tmp_path)
    assert run(sec, "index", check=True) == 1
    assert "REQ-1.md" in capsys.readouterr().err
    assert run(sec, "index", write=True) == 1
    assert "REQ-1.md" in capsys.readouterr().err
    changed = {k for k, v in snapshot(tmp_path).items() if before.get(k) != v}
    assert all(k.startswith("sec/requirements/") for k in changed)
    assert not (tmp_path / "x").exists()
    assert not any(k.startswith("x") for k in snapshot(tmp_path))


def test_req755_file_whose_title_id_differs_is_named_by_check(tmp_path):
    sec = folder(tmp_path, [good(2)])
    (sec / "requirements/REQ-3.md").write_text(itemdocs.render_item(REQ, good(9)))
    problems = reqs.check_problems(sec)
    assert any(p.startswith("REQ-3.md:") for p in problems)


def test_req755_register_line_with_a_crafted_id_writes_nothing_outside(tmp_path):
    sec = folder(tmp_path, [good(1)])
    readme = sec / "requirements/README.md"
    readme.write_text(
        readme.read_text() + "| REQ-../x | spec | evil |\n| REQ-2/../../y | spec | e |\n"
    )
    before = snapshot(tmp_path)
    run(sec, "index", write=True)
    after = snapshot(tmp_path)
    assert {k for k in after if k not in before} == set()
    assert all(k.startswith("sec/requirements/") for k in after if after[k] != before.get(k))
    assert "../x" not in after["sec/requirements/README.md"]
    assert run(sec, "index", check=True) == 0
    assert [p.name for p in tmp_path.iterdir()] == ["sec"]


@pytest.mark.parametrize("action", ["show", "list"])
def test_req756_control_characters_of_a_file_are_not_printed(tmp_path, capsys, action):
    sec = folder(tmp_path, [good(1)])
    path = sec / "requirements/REQ-1.md"
    path.write_bytes(
        path.read_bytes().replace(b"MUST work.", b"MUST\x1b[2J work\x08.\tkept\r\r\nmore")
    )
    readme = sec / "requirements/README.md"
    readme.write_bytes(readme.read_bytes() + b"| REQ-8 | spec | a\x1b[2Jb\x08c\td |\r\n")
    assert b"\r" in path.read_bytes() and b"\x1b" in path.read_bytes()
    assert b"\r" in readme.read_bytes() and b"\x1b" in readme.read_bytes()
    if action == "show":
        assert run(sec, "show", id="REQ-1") == 0
        out = capsys.readouterr().out
        assert "MUST[2J work.\tkept" in out and out.count("\n") > 3
    else:
        assert run(sec, "list") == 0
        out = capsys.readouterr().out
        assert "a[2Jbc\td" in out and out.endswith("|\n")
    assert "\x1b" not in out and "\r" not in out


def test_req756_show_unknown_id_with_control_characters_prints_none(tmp_path, capsys):
    sec = folder(tmp_path, [good(1)])
    assert run(sec, "show", id="REQ-1\x1b[2J\r../x") == 1
    captured = capsys.readouterr()
    assert "\x1b" not in captured.err and "\r" not in captured.err and captured.out == ""


def test_req757_split_with_a_crafted_index_id_writes_nothing(tmp_path, capsys):
    sec = tmp_path / "sec"
    sec.mkdir()
    crafted = "| REQ-1/../../evil | obsolete | gone: x |\n"
    (sec / "security-requirements.md").write_text(
        HEADS + INDEX_HEAD + crafted + "\n" + REQ_HEAD + ROW + "\n"
    )
    (sec / "risk-register.md").write_text(RISKS)
    before = snapshot(tmp_path)
    assert run(sec, "split") == 1
    assert capsys.readouterr().err.startswith("orch reqs split:")
    assert snapshot(tmp_path) == before
    assert not (sec / "requirements").exists() and not (tmp_path / "evil.md").exists()


def test_req757_dir_symlink_writes_only_below_the_resolved_dir(tmp_path):
    real = folder(tmp_path / "a", [good(1)])
    other = tmp_path / "other"
    other.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    assert run(link, "index", write=True) == 0
    assert snapshot(other) == {}
    assert (real / "requirements/README.md").read_text().count("REQ-1") >= 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a", "link", "other"]


@pytest.mark.parametrize("action", ["index", "split"])
def test_req757_requirements_symlink_is_not_written_through(tmp_path, capsys, action):
    sec = tmp_path / "sec"
    sec.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "README.md").write_text("keep\n")
    (sec / "requirements").symlink_to(outside, target_is_directory=True)
    (sec / "risk-register.md").write_text(RISKS)
    (sec / "security-requirements.md").write_text(HEADS + INDEX_HEAD + "\n" + REQ_HEAD + ROW)
    before = snapshot(outside)
    code = (
        run(sec, action, write=True, force=True)
        if action == "split"
        else run(sec, "index", write=True)
    )
    assert code == 1
    assert "outside" in capsys.readouterr().err
    assert snapshot(outside) == before


@pytest.mark.parametrize("moving", ["", "   ", "\t"])
def test_req759_functional_item_with_an_empty_moving_fails_check(tmp_path, capsys, moving):
    sec = folder(tmp_path, [good(1)])
    (sec / "requirements/REQ-5.md").write_text(
        f"# REQ-5: Func\n\n- Class: functional\n- Blocks release: no\n- Moving:{moving}\n\n"
        "## Requirement\n\nMUST work.\n"
    )
    assert run(sec, "index", check=True) == 1
    assert "REQ-5.md" in capsys.readouterr().err
    assert any(p.startswith("REQ-5.md:") for p in reqs.check_problems(sec))


def test_req756_lookup_starts_no_subprocess(tmp_path, monkeypatch, capsys):
    sec = folder(tmp_path, [good(1)])

    def boom(*_a, **_k):
        raise AssertionError("subprocess started")

    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    assert run(sec, "index") == 0
    assert run(sec, "index", check=True) == 0
    assert run(sec, "index", write=True) == 0
    assert run(sec, "show", id="REQ-1") == 0
    assert run(sec, "list") == 0
    assert "REQ-1" in capsys.readouterr().out


def test_req757_symlinked_register_is_not_written_through(tmp_path, capsys):
    sec = folder(tmp_path, [good(1)])
    readme = sec / "requirements/README.md"
    readme.unlink()
    readme.symlink_to("../risk-register.md")
    before = (sec / "risk-register.md").read_text()
    assert run(sec, "index", write=True) == 1
    assert "symlink" in capsys.readouterr().err
    assert (sec / "risk-register.md").read_text() == before


def test_req757_split_force_does_not_write_through_a_symlink(tmp_path, capsys):
    sec = tmp_path / "sec"
    (sec / "requirements").mkdir(parents=True)
    (sec / "risk-register.md").write_text(RISKS)
    (sec / "security-requirements.md").write_text(HEADS + INDEX_HEAD + "\n" + REQ_HEAD + ROW)
    victim = sec / "victim.md"
    victim.write_text("keep\n")
    (sec / "requirements/REQ-49.md").symlink_to(victim)
    before = snapshot(tmp_path)
    assert run(sec, "split", force=True) == 1
    assert "symlink" in capsys.readouterr().err
    assert victim.read_text() == "keep\n"
    assert snapshot(tmp_path) == before


def test_req756_show_does_not_print_a_symlinked_file(tmp_path, capsys):
    sec = folder(tmp_path, [good(1)])
    (sec / "secret.md").write_text("TOP SECRET\n")
    (sec / "requirements/REQ-2.md").symlink_to("../secret.md")
    assert run(sec, "show", id="REQ-2") == 1
    captured = capsys.readouterr()
    assert "TOP SECRET" not in captured.out and "TOP SECRET" not in captured.err


def test_req755_symlinked_item_file_is_not_read(tmp_path):
    sec = folder(tmp_path, [good(1)])
    (sec / "requirements/REQ-3.md").symlink_to(sec / "requirements/REQ-1.md")
    items, _problems = reqs.read_items(sec)
    assert "REQ-1.md" in items and "REQ-3.md" not in items


def test_req757_symlinked_requirements_subdir_inside_sec_is_refused(tmp_path):
    sec = folder(tmp_path, [good(1)])
    (sec / "requirements/notes").symlink_to(sec, target_is_directory=True)
    before = snapshot(tmp_path)
    with pytest.raises(ValueError):
        reqs.write_files(sec, {"requirements/notes/x.md": "x"})
    assert snapshot(tmp_path) == before
    assert not (sec / "x.md").exists()


def test_req755_check_reports_symlinked_item_as_missing(tmp_path, capsys):
    sec = folder(tmp_path, [good(1)])
    real = tmp_path / "elsewhere.md"
    real.write_text(itemdocs.render_item(REQ, good(1)))
    item = sec / "requirements/REQ-1.md"
    item.unlink()
    item.symlink_to(real)
    assert run(sec, "index", check=True) == 1
    assert "REQ-1" in capsys.readouterr().err


def test_req756_list_does_not_follow_a_symlinked_file(tmp_path, capsys):
    sec = folder(tmp_path, [good(1)])
    target = tmp_path / "target.md"
    target.write_text(itemdocs.render_item(REQ, Item(
        "REQ-2", "Hidden", (("Class", "security"), ("Risks", "R-1"), ("Blocks release", "yes")),
        "SYMLINK TARGET TEXT.", (("a", "Case."),),
    )))  # fmt: skip
    (sec / "requirements/REQ-2.md").symlink_to(target)
    run(sec, "list")
    captured = capsys.readouterr()
    assert "SYMLINK TARGET TEXT" not in captured.out + captured.err
    assert "Hidden" not in captured.out
