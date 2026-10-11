"""Freshness and parity tests for the fake-bd Go binaries.

Freshness: fails when the Go source has changed but the committed binaries/manifest
were not rebuilt with python tests/fakes/bd-go/build.py.

Parity: proves the native binary behaves identically to the Python reference fake.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_BD_GO = Path(__file__).parent / "fakes" / "bd-go"
_BIN = Path(__file__).parent / "fakes" / "bin"
_MANIFEST = _BIN / "SOURCE.sha256"
_FAKES = Path(__file__).parent / "fakes"
_BUILD_COMMAND = "python tests/fakes/bd-go/build.py"
_PARITY_PREFIX = "proj"


def _source_hash() -> str:
    """SHA-256 over go.mod and all *.go files, sorted by relative path, LF-normalised."""
    sources = sorted(
        [_BD_GO / "go.mod"] + list(_BD_GO.glob("*.go")),
        key=lambda p: str(p.relative_to(_BD_GO)),
    )
    h = hashlib.sha256()
    for path in sources:
        h.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _manifest_source_hash() -> str:
    """Parse and return the 'source' hash from SOURCE.sha256."""
    for line in _MANIFEST.read_text(encoding="utf-8").splitlines():
        if line.startswith("source "):
            return line.split()[1]
    raise ValueError(f"No 'source' line found in {_MANIFEST}")


def _assert_fresh(computed: str, recorded: str) -> None:
    assert computed == recorded, (
        "Go source has changed but fake-bd binaries were not rebuilt.\n"
        f"  recorded hash: {recorded}\n"
        f"  computed hash: {computed}\n"
        f"Run: {_BUILD_COMMAND}"
    )


def _check_binary_hashes(bin_dir: Path, manifest_text: str) -> None:
    """Verify each `binary` line's SHA-256 against the file on disk."""
    for line in manifest_text.splitlines():
        if not line.startswith("binary "):
            continue
        parts = line.split()
        rel_path, expected_hex = parts[1], parts[2]
        bin_file = bin_dir / Path(rel_path)
        if not bin_file.exists():
            raise AssertionError(f"Binary file missing: {rel_path}\nRun: {_BUILD_COMMAND}")
        actual_hex = hashlib.sha256(bin_file.read_bytes()).hexdigest()
        assert actual_hex == expected_hex, (
            f"Binary hash mismatch for {rel_path}.\n"
            f"  recorded: {expected_hex}\n"
            f"  computed: {actual_hex}\n"
            f"Run: {_BUILD_COMMAND}"
        )


def _check_go_version(manifest_text: str, go_mod_text: str) -> None:
    """Assert the manifest's recorded Go version equals go.mod's toolchain version."""
    manifest_version = None
    for line in manifest_text.splitlines():
        if line.startswith("go_version "):
            manifest_version = line.split()[1]
            break
    if manifest_version is None:
        raise ValueError("No 'go_version' line found in manifest")

    toolchain_version = None
    for line in go_mod_text.splitlines():
        if line.startswith("toolchain "):
            toolchain_version = line.split()[1]
            break
    if toolchain_version is None:
        raise ValueError("No 'toolchain' line found in go.mod")

    assert manifest_version == toolchain_version, (
        f"Go version mismatch: manifest says {manifest_version!r}"
        f" but go.mod toolchain says {toolchain_version!r}.\n"
        f"Run: {_BUILD_COMMAND}"
    )


def test_source_hash_matches_manifest() -> None:
    """The committed binaries match the current Go source."""
    _assert_fresh(_source_hash(), _manifest_source_hash())


def test_stale_manifest_message_names_build_command() -> None:
    """A hash mismatch produces a failure message that names the build command."""
    with pytest.raises(AssertionError) as exc_info:
        _assert_fresh("a" * 64, "b" * 64)
    assert _BUILD_COMMAND in str(exc_info.value)


def test_binary_hashes_match_manifest() -> None:
    """Every committed binary matches the per-binary SHA-256 in SOURCE.sha256."""
    _check_binary_hashes(_BIN, _MANIFEST.read_text(encoding="utf-8"))


def test_go_version_matches_go_mod() -> None:
    """The manifest's go_version equals the toolchain line in tests/fakes/bd-go/go.mod."""
    _check_go_version(
        _MANIFEST.read_text(encoding="utf-8"),
        (_BD_GO / "go.mod").read_text(encoding="utf-8"),
    )


def test_binary_hash_mismatch_names_build_command(tmp_path: Path) -> None:
    """A flipped byte in a binary triggers a failure that names the build command."""
    rel_path = "linux-amd64/bd"
    dst = tmp_path / rel_path
    dst.parent.mkdir(parents=True)
    original = (_BIN / rel_path).read_bytes()
    dst.write_bytes(bytes([original[0] ^ 0xFF]) + original[1:])

    # Use only the single manifest line for this binary so the check hits it.
    manifest_text = _MANIFEST.read_text(encoding="utf-8")
    single_line = next(
        line for line in manifest_text.splitlines() if line.startswith(f"binary {rel_path} ")
    )
    with pytest.raises(AssertionError) as exc_info:
        _check_binary_hashes(tmp_path, single_line)
    assert _BUILD_COMMAND in str(exc_info.value)


def test_binary_missing_names_build_command(tmp_path: Path) -> None:
    """A binary line whose file is absent fails clearly and names the build command."""
    manifest_text = f"binary linux-amd64/bd {'a' * 64}\n"
    with pytest.raises(AssertionError) as exc_info:
        _check_binary_hashes(tmp_path, manifest_text)
    assert _BUILD_COMMAND in str(exc_info.value)


def test_go_version_mismatch_names_build_command() -> None:
    """A go_version mismatch between manifest and go.mod fails naming the build command."""
    with pytest.raises(AssertionError) as exc_info:
        _check_go_version("go_version go1.99.0\n", "toolchain go1.27.1\n")
    assert _BUILD_COMMAND in str(exc_info.value)


def test_go_version_missing_in_manifest_raises() -> None:
    """A manifest with no go_version line raises ValueError."""
    with pytest.raises(ValueError, match="go_version"):
        _check_go_version("source aabbcc\n", "toolchain go1.27.1\n")


def test_toolchain_missing_in_go_mod_raises() -> None:
    """A go.mod with no toolchain line raises ValueError."""
    with pytest.raises(ValueError, match="toolchain"):
        _check_go_version("go_version go1.27.1\n", "go 1.27\n")


# ── parity helpers ────────────────────────────────────────────────────────────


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
    env = os.environ | {"BEADS_DIR": str(beads_dir)}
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
        ["close", f"{p}-002"],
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
        ["update", f"{p}-001", "--append-notes", "second line"],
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
        results.append((r.returncode, parsed))
    return results


def _db_snapshot(beads_dir: Path) -> tuple[dict, list[str]]:
    """Return (parsed db.json, insertion-order key list of 'i')."""
    db = json.loads((beads_dir / "db.json").read_text(encoding="utf-8"))
    return db, list(db["i"].keys())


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
        env["BEADS_DIR"] = str(beads_dir)

        def run(*args):
            return subprocess.run(
                [*cmd, *args], env=env, capture_output=True, text=True, encoding="utf-8"
            )

        return run, env, beads_dir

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
