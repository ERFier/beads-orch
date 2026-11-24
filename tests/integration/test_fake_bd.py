"""Freshness and parity tests for the fake-bd Go binaries.

Freshness: fails when the Go source has changed but the committed binaries/manifest
were not rebuilt with python tests/fakes/bd-go/build.py.

Parity: proves the native binary behaves identically to the Python reference fake.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.unit.test_fake_bd import _BIN, _FAKES, _PARITY_PREFIX

pytestmark = pytest.mark.component("tracker")

# ── parity helpers ────────────────────────────────────────────────────────────


# ── parity tests ──────────────────────────────────────────────────────────────


class TestFakeBdParity:
    """Prove the native Go binary behaves identically to the Python reference fake."""

    @pytest.fixture
    def fakes(self):
        """Return (py_cmd, native_cmd); skip when no native binary is present."""
        native = _native_bd_exe()
        if native is None:
            pytest.skip("no native bd binary for this platform")
        return [sys.executable, str(_FAKES / "bd")], [str(native)]

    @pytest.fixture
    def beads_dirs(self, tmp_path):
        """Two fresh BEADS_DIR paths that both resolve to prefix _PARITY_PREFIX."""
        py_dir = tmp_path / "py" / _PARITY_PREFIX / ".beads"
        go_dir = tmp_path / "go" / _PARITY_PREFIX / ".beads"
        py_dir.mkdir(parents=True)
        go_dir.mkdir(parents=True)
        return py_dir, go_dir

    def test_full_sequence_parity(self, beads_dirs, fakes):
        """Same command sequence on both fakes yields equal exit codes, outputs, and db.json."""
        py_dir, go_dir = beads_dirs
        py_cmd, go_cmd = fakes

        py_results = _run_sequence(py_cmd, py_dir)
        go_results = _run_sequence(go_cmd, go_dir)

        for results in (py_results, go_results):
            assert results[-1][0] == 0
            assert results[-1][1][0]["notes"] == "first\nsecond line"
            assert results[-1][1][0]["title"] == "Updated title"

        for step, (py_step, go_step) in enumerate(zip(py_results, go_results, strict=True)):
            assert py_step[0] == go_step[0], (
                f"step {step}: exit code mismatch: py={py_step[0]}, go={go_step[0]}"
            )
            assert py_step[1] == go_step[1], (
                f"step {step}: stdout mismatch:\n  py={py_step[1]!r}\n  go={go_step[1]!r}"
            )

        py_db, py_order = _db_snapshot(py_dir)
        go_db, go_order = _db_snapshot(go_dir)

        assert py_order == go_order, f"issue key order: py={py_order!r}, go={go_order!r}"
        assert py_db == go_db, f"db.json mismatch:\n  py={py_db!r}\n  go={go_db!r}"

    @pytest.mark.parametrize("flag", ["--priority", "-p"])
    @pytest.mark.parametrize("value", ["1", "0", "4", "5", "-1", "high"])
    def test_update_priority_parity(self, fakes, tmp_path, flag, value):
        """update --priority stores an int 0-4 and refuses anything else, on both fakes."""
        p = _PARITY_PREFIX
        seen = []
        for label, cmd in zip(("py", "go"), fakes, strict=True):
            bd_dir = tmp_path / label / p / ".beads"
            bd_dir.mkdir(parents=True)
            env = os.environ | {"BEADS_DIR": str(bd_dir)}
            subprocess.run([*cmd, "create", "A", "-p", "4"], env=env, capture_output=True)
            r = subprocess.run(
                [*cmd, "update", f"{p}-001", flag, value, "--status", "blocked"],
                env=env,
                capture_output=True,
            )
            seen.append((r.returncode, r.stdout, _db_snapshot(bd_dir)))
        assert seen[0] == seen[1]
        assert seen[0][0] == (0 if value in {"0", "1", "4"} else 1)

    def test_show_missing_exits_1(self, fakes, tmp_path):
        """bd show <missing-id> exits 1 on both fakes."""
        py_cmd, go_cmd = fakes
        p = _PARITY_PREFIX
        for label, cmd in [("py", py_cmd), ("go", go_cmd)]:
            bd_dir = tmp_path / label / p / ".beads"
            bd_dir.mkdir(parents=True)
            env = os.environ | {"BEADS_DIR": str(bd_dir)}
            r = subprocess.run([*cmd, "show", f"{p}-999"], env=env, capture_output=True)
            assert r.returncode == 1, f"{label}: expected exit 1, got {r.returncode}"

    def test_reopen_missing_exits_1(self, fakes, tmp_path):
        """bd reopen <missing-id> exits 1 on both fakes."""
        py_cmd, go_cmd = fakes
        p = _PARITY_PREFIX
        for label, cmd in [("py", py_cmd), ("go", go_cmd)]:
            bd_dir = tmp_path / label / p / ".beads"
            bd_dir.mkdir(parents=True)
            env = os.environ | {"BEADS_DIR": str(bd_dir)}
            r = subprocess.run([*cmd, "reopen", f"{p}-999"], env=env, capture_output=True)
            assert r.returncode == 1, f"{label}: expected exit 1, got {r.returncode}"

    def test_equal_priority_insertion_order(self, fakes, tmp_path):
        """A, B, C with equal priority -> ready and list return A, B, C on both fakes."""
        py_cmd, go_cmd = fakes
        p = _PARITY_PREFIX
        for label, cmd in [("py", py_cmd), ("go", go_cmd)]:
            bd_dir = tmp_path / label / p / ".beads"
            bd_dir.mkdir(parents=True)
            env = os.environ | {"BEADS_DIR": str(bd_dir)}
            for title in ["A", "B", "C"]:
                subprocess.run([*cmd, "create", title, "-p", "2"], env=env, capture_output=True)
            ready_r = subprocess.run(
                [*cmd, "ready"], env=env, capture_output=True, text=True, encoding="utf-8"
            )
            list_r = subprocess.run(
                [*cmd, "list"], env=env, capture_output=True, text=True, encoding="utf-8"
            )
            expected = [f"{p}-001", f"{p}-002", f"{p}-003"]
            ready_ids = [i["id"] for i in json.loads(ready_r.stdout)]
            list_ids = [i["id"] for i in json.loads(list_r.stdout)]
            assert ready_ids == expected, f"{label} ready order: {ready_ids!r}"
            assert list_ids == expected, f"{label} list order: {list_ids!r}"


class TestFakeBdCallControls:
    """Both fakes implement lifecycle rules and expose calls before running them."""

    @pytest.fixture(params=["python", "native"])
    def fake(self, request, tmp_path):
        if request.param == "python":
            cmd = [sys.executable, str(_FAKES / "bd")]
        else:
            native = _native_bd_exe()
            if native is None:
                pytest.skip("no native bd binary for this platform")
            cmd = [str(native)]
        beads_dir = tmp_path / _PARITY_PREFIX / ".beads"
        env = dict(os.environ)
        env.pop("FAKE_BD_LOG", None)
        env.pop("FAKE_BD_FAIL", None)
        env.pop("FAKE_BD_NOW", None)
        env["BEADS_DIR"] = str(beads_dir)

        def run(*args):
            return subprocess.run(
                [*cmd, *args], env=env, capture_output=True, text=True, encoding="utf-8"
            )

        return run, env, beads_dir

    @pytest.mark.parametrize("reason", [None, "Covered by y", ""])
    def test_close_stores_reason_and_timestamp(self, fake, reason):
        run, env, beads_dir = fake
        env["FAKE_BD_NOW"] = "2026-10-19T12:34:56Z"
        issue_id = json.loads(run("create", "Close me").stdout)["id"]
        args = [] if reason is None else ["--reason", reason]
        closed = run("close", issue_id, *args)
        assert closed.returncode == 0, closed.stderr
        for command in [("show", issue_id, "--json"), ("list", "--all", "--json")]:
            result = run(*command)
            assert result.returncode == 0, result.stderr
            issue = json.loads(result.stdout)[0]
            assert issue["status"] == "closed"
            assert issue["closed_at"] == env["FAKE_BD_NOW"]
            if reason is None:
                assert "close_reason" not in issue
            else:
                assert issue["close_reason"] == reason
        stored = json.loads((beads_dir / "db.json").read_text())["i"][issue_id]
        assert stored["closed_at"] == env["FAKE_BD_NOW"]

    def test_close_uses_current_utc_time_without_override(self, fake):
        run, _, _ = fake
        issue_id = json.loads(run("create", "Close me").stdout)["id"]
        before = datetime.now(UTC).replace(microsecond=0)
        assert run("close", issue_id).returncode == 0
        after = datetime.now(UTC).replace(microsecond=0)
        shown = json.loads(run("show", issue_id, "--json").stdout)[0]
        closed_at = shown["closed_at"]
        parsed = datetime.strptime(closed_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        assert parsed.strftime("%Y-%m-%dT%H:%M:%SZ") == closed_at
        assert before <= parsed <= after
        assert "close_reason" not in shown

    def test_show_dependency_details_are_derived_without_changing_store(self, fake):
        run, _, beads_dir = fake
        a, b, c = [json.loads(run("create", title).stdout)["id"] for title in ("A", "B", "C")]
        assert run("dep", "add", a, b, "--type", "related").returncode == 0
        assert run("dep", "add", a, c).returncode == 0
        assert run("update", a, "--status", "in_progress").returncode == 0
        assert run("close", c).returncode == 0

        def dep(issue_id, title, status, kind):
            return {"id": issue_id, "title": title, "status": status, "dependency_type": kind}

        db_file = beads_dir / "db.json"
        before = db_file.read_bytes()
        shown = json.loads(run("show", a, "--json").stdout)[0]
        assert shown["deps"] == [c]
        assert shown["links"] == [[b, "related"]]
        assert shown["dependencies"] == [
            dep(c, "C", "closed", "blocks"),
            dep(b, "B", "open", "related"),
        ]
        assert shown["dependents"] == []
        for issue_id, kind in [(b, "related"), (c, "blocks")]:
            target = json.loads(run("show", issue_id, "--json").stdout)[0]
            assert target["dependencies"] == []
            assert target["dependents"] == [dep(a, "A", "in_progress", kind)]
        assert db_file.read_bytes() == before
        listed = json.loads(run("list", "--all", "--json").stdout)
        assert all("dependencies" not in issue and "dependents" not in issue for issue in listed)

        # Missing targets keep their IDs and types, with empty title/status.
        for args in [("missing-blocker",), ("missing-link", "--type", "related")]:
            assert run("dep", "add", a, *args).returncode == 0
        # Incoming relations preserve issue insertion order and relation order.
        assert run("dep", "add", c, b).returncode == 0
        assert run("dep", "add", c, b, "--type", "related").returncode == 0
        # A self-reference is outgoing but is not an entry from another issue.
        assert run("dep", "add", b, b).returncode == 0
        shown = json.loads(run("show", a, "--json").stdout)[0]
        assert shown["dependencies"] == [
            dep(c, "C", "closed", "blocks"),
            dep("missing-blocker", "", "", "blocks"),
            dep(b, "B", "open", "related"),
            dep("missing-link", "", "", "related"),
        ]
        shown = json.loads(run("show", b, "--json").stdout)[0]
        assert shown["dependencies"] == [dep(b, "B", "open", "blocks")]
        assert shown["dependents"] == [
            dep(a, "A", "in_progress", "related"),
            dep(c, "C", "closed", "blocks"),
            dep(c, "C", "closed", "related"),
        ]

    def test_comments_add_preserves_text_and_appends(self, fake):
        run, _, _ = fake
        created = run("create", "Comments")
        assert created.returncode == 0
        issue_id = json.loads(created.stdout)["id"]
        assert "comments" not in json.loads(created.stdout)
        comments = []
        for text in ("a\nb", "Review summary: \"quoted\" and 'single' $(literal); café", ""):
            added = run("comments", "add", issue_id, text)
            assert added.returncode == 0, added.stderr
            assert json.loads(added.stdout) == {"text": text}
            comments.append({"text": text})
            shown = run("show", issue_id, "--json")
            assert shown.returncode == 0, shown.stderr
            assert json.loads(shown.stdout)[0]["comments"] == comments

    def test_comments_add_missing_exits_1_without_changing_store(self, fake):
        run, _, beads_dir = fake
        assert run("create", "Existing").returncode == 0
        db_file = beads_dir / "db.json"
        before = db_file.read_bytes()
        assert run("comments", "add", "missing", "a\nb").returncode == 1
        assert db_file.read_bytes() == before

    @pytest.mark.parametrize("args", [[], ["list"]])
    def test_comments_unknown_subcommand(self, fake, args):
        run, _, _ = fake
        result = run("comments", *args)
        assert result.returncode == 0
        assert result.stdout == "ok\n"

    @pytest.mark.parametrize("initial_notes", [None, "", "existing"])
    def test_append_notes_with_status(self, fake, initial_notes):
        """Append to absent, empty or populated notes while also updating status."""
        run, _, beads_dir = fake
        created = run("create", "Notes")
        assert created.returncode == 0
        issue_id = json.loads(created.stdout)["id"]
        if initial_notes is not None:
            db_file = beads_dir / "db.json"
            db = json.loads(db_file.read_text(encoding="utf-8"))
            db["i"][issue_id]["notes"] = initial_notes
            db_file.write_text(json.dumps(db), encoding="utf-8")
        updated = run("update", issue_id, "--append-notes", "first", "--status", "in_progress")
        assert updated.returncode == 0
        shown = run("show", issue_id)
        assert shown.returncode == 0
        issue = json.loads(shown.stdout)[0]
        assert issue["notes"] == ("existing\nfirst" if initial_notes else "first")
        assert issue["status"] == "in_progress"

    @pytest.mark.parametrize("append_args", [[], ["--append-notes", ""], ["--append-notes"]])
    @pytest.mark.parametrize("initial_notes", [None, "existing"])
    def test_append_notes_noop(self, fake, append_args, initial_notes):
        """Absent, empty and missing-value appends preserve notes and omit unused keys."""
        run, _, beads_dir = fake
        created = run("create", "Notes")
        assert created.returncode == 0
        issue_id = json.loads(created.stdout)["id"]
        assert "notes" not in json.loads(created.stdout)
        if initial_notes is not None:
            assert run("update", issue_id, "--append-notes", initial_notes).returncode == 0
        db_file = beads_dir / "db.json"
        before = json.loads(db_file.read_text(encoding="utf-8"))
        assert run("update", issue_id, *append_args).returncode == 0
        assert json.loads(db_file.read_text(encoding="utf-8")) == before
        for args in [("show", issue_id), ("list",)]:
            result = run(*args)
            assert result.returncode == 0
            issue = json.loads(result.stdout)[0]
            if initial_notes is None:
                assert "notes" not in issue
            else:
                assert issue["notes"] == initial_notes

    @pytest.mark.parametrize("command", ["close", "supersede"])
    @pytest.mark.parametrize("status", ["open", "in_progress", "blocked"])
    @pytest.mark.parametrize("grandchild", [False, True])
    def test_open_descendants_refuse_close_or_supersede(self, fake, command, status, grandchild):
        run, _, beads_dir = fake
        parent = json.loads(run("create", "Parent").stdout)["id"]
        replacement = json.loads(run("create", "Replacement").stdout)["id"]
        child = json.loads(run("create", "Child", "--parent", parent).stdout)["id"]
        if grandchild:
            descendant = json.loads(run("create", "Grandchild", "--parent", child).stdout)["id"]
            assert run("update", child, "--status", "closed").returncode == 0
        else:
            descendant = child
        assert run("update", descendant, "--status", status).returncode == 0
        args = [command, parent]
        if command == "supersede":
            args += ["--with", replacement]
        db_file = beads_dir / "db.json"
        before = db_file.read_bytes()
        refused = run(*args)
        assert refused.returncode == 1
        assert refused.stderr == "cannot close: open child issues\n"
        assert refused.stdout == ""
        assert db_file.read_bytes() == before
        assert json.loads(run("show", parent).stdout)[0]["status"] == "open"
        assert run("close", descendant).returncode == 0
        assert run(*args).returncode == 0
        shown = json.loads(run("show", parent).stdout)[0]
        assert shown["status"] == "closed"
        if command == "supersede":
            assert shown["links"] == [[replacement, "supersedes"]]

    @pytest.mark.parametrize("command", ["close", "supersede"])
    def test_id_prefix_without_dot_does_not_block(self, fake, command):
        run, _, beads_dir = fake
        parent = json.loads(run("create", "Parent").stdout)["id"]
        unrelated = json.loads(run("create", "Unrelated").stdout)["id"]
        db_file = beads_dir / "db.json"
        db = json.loads(db_file.read_text(encoding="utf-8"))
        issue = db["i"].pop(unrelated)
        issue["id"] = parent + "0"
        db["i"][issue["id"]] = issue
        db_file.write_text(json.dumps(db), encoding="utf-8")
        args = [command, parent]
        if command == "supersede":
            args += ["--with", issue["id"]]
        assert run(*args).returncode == 0
        assert json.loads(run("show", parent).stdout)[0]["status"] == "closed"
        assert json.loads(run("show", issue["id"]).stdout)[0]["status"] == "open"

    def test_supersede_appends_link(self, fake):
        run, _, _ = fake
        old = json.loads(run("create", "Old").stdout)["id"]
        new = json.loads(run("create", "New").stdout)["id"]
        assert run("dep", "add", old, new, "--type", "related").returncode == 0
        assert run("supersede", old, "--with", new).returncode == 0
        shown = json.loads(run("show", old).stdout)[0]
        assert shown["status"] == "closed"
        assert shown["links"] == [[new, "related"], [new, "supersedes"]]
        assert "close_reason" not in shown
        assert "closed_at" not in shown
        assert shown["dependencies"] == [
            {"id": new, "title": "New", "status": "open", "dependency_type": kind}
            for kind in ("related", "supersedes")
        ]
        assert json.loads(run("show", new).stdout)[0]["status"] == "open"

    @pytest.mark.parametrize(
        ("args", "error"),
        [
            (["close", "missing"], "issue not found: missing"),
            (["close"], "close: id required"),
            (["supersede", "missing", "--with", "proj-001"], "issue not found: missing"),
            (["supersede", "proj-001", "--with", "missing"], "issue not found: missing"),
            (["supersede", "proj-001"], "supersede: --with required"),
            (["supersede", "proj-001", "--with"], "supersede: --with required"),
            (["supersede"], "supersede: --with required"),
        ],
    )
    def test_invalid_close_or_supersede_preserves_database(self, fake, args, error):
        run, _, beads_dir = fake
        assert run("create", "Existing").returncode == 0
        db_file = beads_dir / "db.json"
        before = db_file.read_bytes()
        failed = run(*args)
        assert failed.returncode == 1
        assert failed.stderr == error + "\n"
        assert failed.stdout == ""
        assert db_file.read_bytes() == before

    def test_list_label_combines_all_filters(self, fake):
        run, _, _ = fake
        ids = [
            json.loads(run("create", title, "-l", labels).stdout)["id"]
            for title, labels in [("Closed", "a,b"), ("A", "a"), ("AB", "a,b"), ("B", "b")]
        ]
        assert run("close", ids[0]).returncode == 0

        def listed(*args):
            result = run("list", *args)
            assert result.returncode == 0
            return [issue["id"] for issue in json.loads(result.stdout)]

        assert listed("--label", "a") == ids[1:3]
        assert listed("--all", "--label", "a") == ids[:3]
        assert listed("--label", "a", "--label-any", "b,c") == [ids[2]]
        assert listed("--all", "--label", "a", "--label-any", "b,c") == [ids[0], ids[2]]
        assert listed("--all", "--label", "a", "--label-any", "c") == []
        assert listed("--all", "--label", "missing") == []
        assert listed("--all", "--label", "") == []

    @pytest.mark.parametrize("assignee", ["--force", "--claim", "alice=bob", ""])
    def test_single_token_assignee_is_literal(self, fake, assignee):
        run, _, _ = fake
        issue_id = json.loads(run("create", "A").stdout)["id"]
        assert run("update", issue_id, "--assignee", "bob", "--status", "blocked").returncode == 0
        assert run("update", issue_id, f"--assignee={assignee}").returncode == 0
        issue = json.loads(run("show", issue_id).stdout)[0]
        assert (issue["assignee"], issue["status"]) == (assignee, "blocked")
        assert run("update", issue_id, "--assignee", "bob").returncode == 0
        issue = json.loads(run("show", issue_id).stdout)[0]
        assert (issue["assignee"], issue["status"]) == ("bob", "blocked")

    def test_call_log_appends_filtered_arguments_in_order(self, fake, tmp_path):
        run, env, beads_dir = fake
        log = tmp_path / "calls.jsonl"
        env["FAKE_BD_LOG"] = str(log)
        create = ["create", "Café = A"]
        issue_id = json.loads(run("--json", *create, "--json").stdout)["id"]
        show = ["show", issue_id]
        update = ["update", issue_id, "--assignee=--force"]
        assert run(*show, "--json").returncode == 0
        assert run(*update, "--json").returncode == 0
        assert [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] == [
            {"argv": args, "beads_dir": str(beads_dir)} for args in [create, show, update]
        ]
        db = json.loads((beads_dir / "db.json").read_text(encoding="utf-8"))
        assert db["i"][issue_id]["assignee"] == "--force"
        assert db["i"][issue_id]["status"] == "open"

    def test_forced_failure_is_logged_and_preserves_database(self, fake, tmp_path):
        run, env, beads_dir = fake
        issue_id = json.loads(run("create", "A").stdout)["id"]
        db_file = beads_dir / "db.json"
        before = db_file.read_bytes()
        log = tmp_path / "calls.jsonl"
        env["FAKE_BD_LOG"] = str(log)
        env["FAKE_BD_FAIL"] = f"update {issue_id} --assignee="
        args = ["update", issue_id, "--assignee=--force", "--status", "closed"]
        failed = run(*args, "--json")
        assert failed.returncode == 1
        assert failed.stderr == "fake bd: forced failure\n"
        assert failed.stdout == ""
        assert db_file.read_bytes() == before
        assert json.loads(log.read_text(encoding="utf-8")) == {
            "argv": args,
            "beads_dir": str(beads_dir),
        }
        assert run("show", issue_id).returncode == 0
        assert run("update", issue_id, "--assignee", "bob").returncode == 0
        assert json.loads(run("show", issue_id).stdout)[0]["assignee"] == "bob"

    def test_forced_failure_without_log_creates_nothing(self, fake):
        run, env, beads_dir = fake
        env["FAKE_BD_FAIL"] = "create"
        failed = run("create", "A")
        assert failed.returncode == 1
        assert failed.stderr == "fake bd: forced failure\n"
        assert not beads_dir.exists()

    @pytest.mark.parametrize("corrupt_db", [False, True])
    def test_log_written_before_ordinary_failure(self, fake, tmp_path, corrupt_db):
        run, env, beads_dir = fake
        if corrupt_db:
            beads_dir.mkdir(parents=True)
            (beads_dir / "db.json").write_text("invalid JSON", encoding="utf-8")
        log = tmp_path / "calls.jsonl"
        env["FAKE_BD_LOG"] = str(log)
        args = ["show", "missing"]
        assert run(*args, "--json").returncode == 1
        assert json.loads(log.read_text(encoding="utf-8")) == {
            "argv": args,
            "beads_dir": str(beads_dir),
        }

    @pytest.mark.parametrize("log_target", ["directory", "full"])
    def test_log_io_failure_does_not_run_command(self, fake, tmp_path, log_target):
        run, env, beads_dir = fake
        if log_target == "full":
            log = Path("/dev/full")
            if not log.exists():
                pytest.skip("write-failure device unavailable on this platform")
        else:
            log = tmp_path
        env["FAKE_BD_LOG"] = str(log)
        failed = run("create", "A")
        assert failed.returncode == 1
        assert failed.stderr
        assert not beads_dir.exists()

    def test_empty_controls_are_disabled(self, fake):
        run, env, _ = fake
        env["FAKE_BD_LOG"] = ""
        env["FAKE_BD_FAIL"] = ""
        assert run("create", "A").returncode == 0

    # ── python fake functional tests ──────────────────────────────────────────────

    def test_create_metadata_is_shown_and_listed(self, fake):
        run, _, _ = fake
        created = run("create", "With", "--metadata", '{"test": "pytest x", "n": 3}')
        assert created.returncode == 0, created.stderr
        issue_id = json.loads(created.stdout)["id"]
        plain_id = json.loads(run("create", "Without").stdout)["id"]
        shown = json.loads(run("show", issue_id, "--json").stdout)[0]
        assert shown["metadata"] == {"test": "pytest x", "n": 3}
        rows = {row["id"]: row for row in json.loads(run("list", "--json").stdout)}
        assert rows[issue_id]["metadata"] == {"test": "pytest x", "n": 3}
        assert "metadata" not in rows[plain_id]
        assert "metadata" not in json.loads(run("show", plain_id, "--json").stdout)[0]

    @pytest.mark.parametrize(
        "value",
        ["[1]", "not json", "null", '{"test": NaN}', '{"test": Infinity}', '{"test": -Infinity}'],
    )
    def test_create_metadata_rejects_a_non_object(self, fake, value):
        run, _, _ = fake
        result = run("create", "Bad", "--metadata", value)
        assert result.returncode == 1
        assert "--metadata" in result.stderr

    def test_set_and_unset_metadata(self, fake):
        run, _, _ = fake
        issue_id = json.loads(run("create", "M").stdout)["id"]

        def metadata():
            return json.loads(run("show", issue_id, "--json").stdout)[0].get("metadata")

        assert run("update", issue_id, "--set-metadata", "test=a=b").returncode == 0
        assert metadata() == {"test": "a=b"}
        assert run("update", issue_id, "--set-metadata", "test=first").returncode == 0
        assert run("update", issue_id, "--set-metadata", "test=last", "--set-metadata", "x=1")
        assert metadata() == {"test": "last", "x": 1}
        assert run("update", issue_id, "--unset-metadata", "test", "--unset-metadata", "x")
        assert metadata() is None

    def test_update_description_replaces_it(self, fake):
        run, _, _ = fake
        issue_id = json.loads(run("create", "D", "-d", "old").stdout)["id"]
        assert run("update", issue_id, "--description", "new text").returncode == 0
        assert json.loads(run("show", issue_id, "--json").stdout)[0]["description"] == "new text"
        assert run("update", issue_id, "-d", "short").returncode == 0
        assert json.loads(run("show", issue_id, "--json").stdout)[0]["description"] == "short"

    def test_help_lists_the_metadata_flags(self, fake):
        run, _, _ = fake
        assert "--metadata" in run("create", "--help").stdout
        update_help = run("update", "--help").stdout
        for flag in ("--set-metadata", "--unset-metadata", "--description"):
            assert flag in update_help

    def test_no_metadata_switch_hides_and_rejects_the_flags(self, fake):
        run, env, _ = fake
        env["ORCH_FAKE_BD_NO_METADATA"] = "1"
        issue_id = json.loads(run("create", "N").stdout)["id"]
        assert "--metadata" not in run("create", "--help").stdout
        update_help = run("update", "--help").stdout
        assert "--set-metadata" not in update_help
        assert "--unset-metadata" not in update_help
        assert "--description" in update_help
        for args in (
            ("create", "X", "--metadata", "{}"),
            ("update", issue_id, "--set-metadata", "a=b"),
            ("update", issue_id, "--unset-metadata", "a"),
        ):
            result = run(*args)
            assert result.returncode == 1
            assert "unknown flag" in result.stderr

    def test_set_metadata_stores_json_values_like_real_bd(self, fake):
        run, env, _ = fake
        issue_id = json.loads(run("create", "T").stdout)["id"]
        for kv in ("a=true", "b=false", "c=12", "d=1.5", "e=pytest", "f=007"):
            assert run("update", issue_id, "--set-metadata", kv).returncode == 0
        shown = json.loads(run("show", issue_id, "--json").stdout)[0]
        assert shown["metadata"] == {
            "a": True,
            "b": False,
            "c": 12,
            "d": 1.5,
            "e": "pytest",
            "f": "007",
        }
        assert shown["metadata"]["a"] is True


class TestPythonFakeLifecycle:
    """assignee, claim, reopen, list --all and --label-any on the Python fake alone."""

    @pytest.fixture
    def bd(self, tmp_path):
        beads_dir = tmp_path / _PARITY_PREFIX / ".beads"
        beads_dir.mkdir(parents=True)
        env = os.environ | {"BEADS_DIR": str(beads_dir)}

        def run(*args: str) -> Any:
            r = subprocess.run(
                [sys.executable, str(_FAKES / "bd"), *args],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            return json.loads(r.stdout) if r.stdout.strip().startswith(("[", "{")) else r

        return run

    def test_ready_returns_100_rows_unless_limit_zero(self, bd):
        """bd ready caps its output at 100 rows like the real bd; --limit 0 lifts the cap."""
        for n in range(105):
            bd("create", f"T{n}", "-p", "2")
        capped = bd("ready")
        assert len(capped) == 100
        everything = bd("ready", "--limit", "0")
        assert len(everything) == 105
        assert everything[-1]["title"] == "T104"

    def test_new_issue_has_empty_assignee(self, bd):
        bd("create", "A")
        shown = bd("show", f"{_PARITY_PREFIX}-001")
        assert shown[0]["assignee"] == ""

    def test_claim_sets_assignee_and_status(self, bd):
        i = f"{_PARITY_PREFIX}-001"
        bd("create", "A")
        bd("update", i, "--claim")
        issue = bd("show", i)[0]
        assert (issue["assignee"], issue["status"]) == ("fake", "in_progress")

    def test_assignee_set_and_clear_keep_status(self, bd):
        i = f"{_PARITY_PREFIX}-001"
        bd("create", "A")
        bd("update", i, "--assignee", "alice", "--status", "blocked")
        issue = bd("show", i)[0]
        assert (issue["assignee"], issue["status"]) == ("alice", "blocked")
        bd("update", i, "--assignee", "")
        issue = bd("show", i)[0]
        assert (issue["assignee"], issue["status"]) == ("", "blocked")
        bd("update", i)
        assert bd("show", i)[0]["status"] == "blocked"

    def test_reopen_closed_issue(self, bd):
        i = f"{_PARITY_PREFIX}-001"
        bd("create", "A")
        bd("close", i)
        bd("reopen", i)
        assert bd("show", i)[0]["status"] == "open"

    def test_reopen_missing_exits_1(self, bd):
        assert bd("reopen", f"{_PARITY_PREFIX}-999").returncode == 1

    def test_list_all_and_label_any(self, bd):
        p = _PARITY_PREFIX
        bd("create", "A", "-l", "urgent")
        bd("create", "B", "-l", "other")
        bd("create", "C")
        bd("close", f"{p}-001")
        ids = lambda *args: [x["id"] for x in bd("list", *args)]  # noqa: E731
        assert ids() == [f"{p}-002", f"{p}-003"]
        assert ids("--all") == [f"{p}-001", f"{p}-002", f"{p}-003"]
        assert ids("--label-any", "urgent,other") == [f"{p}-002"]
        assert ids("--all", "--label-any", "urgent,other") == [f"{p}-001", f"{p}-002"]
        assert ids("--label-any", "nomatch") == []


# ── fixture selection tests ───────────────────────────────────────────────────


class TestWorkspaceFixtureSelection:
    """Prove the workspace fixture selects the native fake on PATH and falls back to Python.

    Design Decision 4: if tests/fakes/bin/<goos>-<goarch>/ has the binary and ORCH_TEST_FAKE_BD
    is not 'python', PATH is <per-test launcher dir> : <native bin dir> : <original PATH>.
    Otherwise the Python bd launcher is installed in the per-test launcher dir.
    """

    def test_native_bd_resolves_into_bin_dir(self, workspace, tmp_path):
        """On a supported platform, which("bd") resolves into tests/fakes/bin/ and bd create runs.

        Skipped when no committed binary exists for this platform, or when ORCH_TEST_FAKE_BD=python
        forces the fallback (the user opted out of native behaviour for this run).
        """
        if _native_bd_exe() is None or os.environ.get("ORCH_TEST_FAKE_BD") == "python":
            pytest.skip(
                "no native bd binary for this platform or ORCH_TEST_FAKE_BD forces fallback"
            )
        workspace()

        resolved = shutil.which("bd")
        assert resolved is not None, "bd not found on PATH after workspace setup"
        assert Path(resolved).resolve().is_relative_to(_BIN.resolve()), (
            f"expected bd under {_BIN}, got {resolved!r}"
        )

        # Verify the binary actually runs (covers "Binary shared across tests" scenario).
        beads_dir = tmp_path / "nd" / "proj" / ".beads"
        beads_dir.mkdir(parents=True)
        r = subprocess.run(
            ["bd", "create", "Test", "-p", "2"],
            env=os.environ | {"BEADS_DIR": str(beads_dir)},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert r.returncode == 0, f"native bd create failed: {r.stderr}"

    def test_forced_fallback_resolves_to_launcher_dir(self, workspace, monkeypatch, tmp_path):
        """With ORCH_TEST_FAKE_BD=python, which("bd") resolves to the per-test launcher dir.

        The Python launcher must not be inside tests/fakes/bin/, and bd create must succeed,
        proving both the resolution and the runnable Python fallback (spec scenario: Forced fallback).
        """
        monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
        workspace()

        resolved = shutil.which("bd")
        assert resolved is not None, "bd not found on PATH with ORCH_TEST_FAKE_BD=python"
        resolved_path = Path(resolved).resolve()
        assert resolved_path.is_relative_to(tmp_path.resolve()), (
            f"expected bd under {tmp_path}, got {resolved!r}"
        )
        assert not resolved_path.is_relative_to(_BIN.resolve()), (
            f"bd resolved into {_BIN!r} despite ORCH_TEST_FAKE_BD=python"
        )

        beads_dir = tmp_path / "fb" / "proj" / ".beads"
        beads_dir.mkdir(parents=True)
        r = subprocess.run(
            ["bd", "create", "Test", "-p", "2"],
            env=os.environ | {"BEADS_DIR": str(beads_dir)},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert r.returncode == 0, f"Python fallback bd create failed: {r.stderr}"


def _native_bd_exe() -> Path | None:
    """Return the platform-native bd binary path, or None if not present."""
    sys_map = {"Windows": "windows", "Linux": "linux", "Darwin": "darwin"}
    arch_map = {"AMD64": "amd64", "x86_64": "amd64", "arm64": "arm64", "aarch64": "arm64"}
    goos = sys_map.get(platform.system())
    goarch = arch_map.get(platform.machine())
    if not goos or not goarch:
        return None
    ext = ".exe" if goos == "windows" else ""
    candidate = _BIN / f"{goos}-{goarch}" / f"bd{ext}"
    return candidate if candidate.is_file() else None


def _run_sequence(bd_cmd: list, beads_dir: Path) -> list[tuple[int, Any]]:
    """Run the standard parity command sequence; return (exit_code, parsed_stdout) per step.

    The sequence covers: create (with/without --parent), equal priorities, a non-ASCII title,
    update --status, close, label add/remove, dep add (with/without --type), remember,
    memories, ready, list, assignee/claim/reopen, list --all/--label-any, and show of a
    missing id, close with open children, supersede, list --label, and two notes
    appends followed by an empty append (a no-op) and show.
    """
    env = os.environ | {"BEADS_DIR": str(beads_dir), "FAKE_BD_NOW": "2026-10-19T12:34:56Z"}
    p = _PARITY_PREFIX
    commands: list[list[str]] = [
        ["create", "Alpha", "-p", "2"],
        ["create", "Beta", "-p", "2"],
        ["create", "Gamma", "-p", "2"],
        ["create", "Café ☕", "-p", "1"],  # non-ASCII title, priority 1
        ["create", "Child", "--parent", f"{p}-001"],  # child of Alpha
        ["close", f"{p}-001"],  # refused while child is open
        ["close", f"{p}-001.1"],
        ["close", f"{p}-001"],
        ["update", f"{p}-001", "--status", "in_progress"],
        ["close", f"{p}-002", "--reason", "Covered by y"],
        ["label", "add", f"{p}-003", "urgent"],
        ["label", "remove", f"{p}-003", "urgent"],
        ["dep", "add", f"{p}-003", f"{p}-001"],  # without --type (defaults to blocks)
        ["dep", "add", f"{p}-003", f"{p}-004", "--type", "relates"],
        ["remember", "my-note", "--key", "note1"],
        ["memories"],
        ["ready"],
        ["list"],
        ["update", f"{p}-001", "--assignee", "alice"],
        ["update", f"{p}-001", "--assignee", ""],
        ["update", f"{p}-001", "--claim"],
        ["update", f"{p}-001"],  # no --status: status stays unchanged
        ["show", f"{p}-001"],
        ["show", f"{p}-003", f"{p}-001"],  # batched: one row per id, in argument order
        ["show", f"{p}-001", f"{p}-999"],  # batched with an unknown id: exit 1
        ["reopen", f"{p}-002"],  # closed above
        ["reopen", f"{p}-999"],  # missing id
        ["close", f"{p}-002"],
        ["label", "add", f"{p}-004", "urgent"],
        ["list", "--all"],
        ["list", "--label-any", "urgent,other"],
        ["list", "--all", "--label-any", "urgent"],
        ["list", "--label", "urgent"],
        ["list", "--all", "--label", "urgent", "--label-any", "urgent,other"],
        ["supersede", f"{p}-003", "--with", f"{p}-004"],
        ["show", f"{p}-003"],
        ["supersede", f"{p}-999", "--with", f"{p}-004"],
        ["supersede", f"{p}-004", "--with", f"{p}-999"],
        ["supersede", f"{p}-004"],
        ["show", f"{p}-999"],  # missing id
        ["update", f"{p}-001", "--append-notes", "first"],
        ["update", f"{p}-001", "--title", "Updated title", "--append-notes", "second line"],
        ["update", f"{p}-001", "--append-notes", ""],  # no-op
        ["show", f"{p}-001"],
    ]
    results = []
    for args in commands:
        r = subprocess.run(
            [*bd_cmd, *args],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        raw = r.stdout.strip()
        parsed: Any = None
        if raw:
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = raw
        for row in parsed if isinstance(parsed, list) else [parsed]:
            if isinstance(row, dict):
                row.pop("created_at", None)  # wall-clock stamp, differs between two runs
        results.append((r.returncode, parsed))
    return results


def _db_snapshot(beads_dir: Path) -> tuple[dict, list[str]]:
    """Return (parsed db.json, insertion-order key list of 'i')."""
    db = json.loads((beads_dir / "db.json").read_text(encoding="utf-8"))
    for issue in db["i"].values():
        issue.pop("created_at", None)  # wall-clock stamp, differs between two runs
    return db, list(db["i"].keys())


class TestFakeBdVersion:
    """Both fakes answer `version` before reading BEADS_DIR and log nothing."""

    @pytest.fixture(params=["python", "native"])
    def cmd(self, request):
        if request.param == "python":
            return [sys.executable, str(_FAKES / "bd")]
        native = _native_bd_exe()
        if native is None:
            pytest.skip("no native bd binary for this platform")
        return [str(native)]

    @pytest.mark.parametrize("extra", [[], ["--json"]])
    def test_version_without_beads_dir(self, cmd, extra, tmp_path):
        log = tmp_path / "calls.jsonl"
        env = {k: v for k, v in os.environ.items() if k not in ("BEADS_DIR", "FAKE_BD_FAIL")}
        env["FAKE_BD_LOG"] = str(log)
        r = subprocess.run(
            [*cmd, "version", *extra], env=env, capture_output=True, text=True, encoding="utf-8"
        )
        assert r.returncode == 0, r.stderr
        assert r.stdout == "bd version 1.3.1 (fake)\n"
        assert not log.exists()

    def test_update_help_without_beads_dir(self, cmd, tmp_path):
        env = {k: v for k, v in os.environ.items() if k != "BEADS_DIR"}
        env.update(FAKE_BD_LOG=str(tmp_path / "calls.jsonl"), FAKE_BD_FAIL="update")
        r = subprocess.run(
            [*cmd, "update", "--help"],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert r.returncode == 0, r.stderr
        assert r.stdout == (
            "Usage: bd update [flags]\n\nFlags:\n"
            "  --title <text>\n"
            "  --status <status>\n"
            "  --assignee <name>\n"
            "  --claim\n"
            "  --append-notes <text>\n"
            "  --notes <text>\n"
            "  -d, --description <text>\n"
            "  --set-metadata <k=v>\n"
            "  --unset-metadata <k>\n"
        )
        assert list(tmp_path.iterdir()) == []


class TestFakeBdMetadataAndClaims:
    """Both fakes store metadata and honour --claim with BEADS_ACTOR (ADR-0081)."""

    @pytest.fixture(params=["python", "native"])
    def bd(self, request, tmp_path):
        if request.param == "python":
            cmd = [sys.executable, str(_FAKES / "bd")]
        else:
            native = _native_bd_exe()
            if native is None:
                pytest.skip("no native bd binary for this platform")
            cmd = [str(native)]
        bd_dir = tmp_path / _PARITY_PREFIX / ".beads"
        bd_dir.mkdir(parents=True)
        base = {k: v for k, v in os.environ.items() if k != "BEADS_ACTOR"}
        base["BEADS_DIR"] = str(bd_dir)

        def run(*args, actor=None):
            env = base | ({"BEADS_ACTOR": actor} if actor else {})
            return subprocess.run(
                [*cmd, *args], env=env, capture_output=True, text=True, encoding="utf-8"
            )

        iid = json.loads(run("create", "T").stdout)["id"]
        run.iid = iid  # type: ignore[attr-defined]
        return run

    def _show(self, bd):
        return json.loads(bd("show", bd.iid, "--json").stdout)[0]

    def test_set_metadata_last_wins_and_unset_removes(self, bd):
        i = bd.iid
        assert bd("update", i, "--set-metadata", "orch=a=b").returncode == 0
        assert self._show(bd)["metadata"] == {"orch": "a=b"}
        bd("update", i, "--set-metadata", "orch=2", "--set-metadata", "x=1")
        assert self._show(bd)["metadata"] == {"orch": 2, "x": 1}
        bd("update", i, "--unset-metadata", "orch", "--unset-metadata", "x")
        assert "metadata" not in self._show(bd)

    def test_list_rows_carry_metadata(self, bd):
        bd("update", bd.iid, "--set-metadata", "orch=v")
        rows = json.loads(bd("list", "--json").stdout)
        assert rows[0]["metadata"] == {"orch": "v"}

    @pytest.mark.parametrize(
        ("actor", "expected"), [(None, "fake"), ("orch-aaaaaaaaaaaa", "orch-aaaaaaaaaaaa")]
    )
    def test_claim_uses_actor_and_repeats(self, bd, actor, expected):
        assert bd("update", bd.iid, "--claim", actor=actor).returncode == 0
        shown = self._show(bd)
        assert (shown["status"], shown["assignee"]) == ("in_progress", expected)
        assert bd("update", bd.iid, "--claim", actor=actor).returncode == 0
        assert self._show(bd) == shown

    @pytest.mark.parametrize(
        "extra", [[], ["--status", "open"], ["--assignee", ""], ["--assignee="]]
    )
    def test_claim_by_other_actor_is_refused(self, bd, extra):
        bd("update", bd.iid, "--claim", actor="orch-aaaaaaaaaaaa")
        before = self._show(bd)
        r = bd("update", bd.iid, "--claim", *extra, actor="orch-bbbbbbbbbbbb")
        assert r.returncode == 1
        assert "already claimed by orch-aaaaaaaaaaaa" in r.stderr
        assert self._show(bd) == before

    def test_empty_assignee_clears_and_help_lists_flags(self, bd):
        bd("update", bd.iid, "--claim")
        bd("update", bd.iid, "--assignee", "")
        assert self._show(bd)["assignee"] == ""
        helptext = bd("update", "--help").stdout
        assert "--set-metadata" in helptext
        assert "--claim" in helptext
