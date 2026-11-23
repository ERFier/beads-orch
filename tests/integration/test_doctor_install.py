"""The install doctor check on a temporary PATH with small `orch` scripts (ADR-0023 D3)."""

from __future__ import annotations

import os
import stat
import sys

import pytest

from beads_orch import __version__
from beads_orch.app import doctor
from beads_orch.app.doctor import make_context

pytestmark = [
    pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell scripts"),
    pytest.mark.component("ops"),
]


def _orch(d, body, name="orch"):
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return p


def _good(d, version=None):
    return _orch(d, f"echo 'orch {version or __version__}'")


def _run(monkeypatch, *dirs):
    monkeypatch.setenv("PATH", os.pathsep.join(str(d) for d in dirs))
    return doctor._install(make_context(None))


def _text(results):
    return " ".join(r.message + " " + r.hint for r in results)


def test_ok_single_working_orch(tmp_path, monkeypatch):
    p = _good(tmp_path / "a")
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert (r.status, r.message) == ("ok", f"{p} (orch {__version__})")


def test_no_candidate(tmp_path, monkeypatch):
    (r,) = _run(monkeypatch, tmp_path)
    assert r.status == "warn"
    assert r.message == f"no orch on PATH (this orch: {sys.argv[0]})"
    assert "pipx install beads-orch" in r.hint


def test_broken_first_and_working_second(tmp_path, monkeypatch):
    bad = _orch(tmp_path / "a", "exit 1")
    good = _good(tmp_path / "b", "9.9.9")
    (r,) = _run(monkeypatch, tmp_path / "a", tmp_path / "b")
    assert r.status == "fail"
    assert f"{bad} does not run (exit 1)" in r.message
    assert f"{good} (orch 9.9.9)" in r.message
    assert str(bad) in r.hint


def test_broken_first_nothing_else(tmp_path, monkeypatch):
    bad = _orch(tmp_path / "a", "exit 3")
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert (r.status, r.message) == ("fail", f"{bad} does not run (exit 3)")


def test_broken_first_unmatched_output_is_a_failure(tmp_path, monkeypatch):
    _orch(tmp_path / "a", "echo hello")
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert r.status == "fail" and "does not run (exit 0)" in r.message


def test_first_times_out(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "PROBE_TIMEOUT", 1)
    _orch(tmp_path / "a", "exec /bin/sleep 30")
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert r.status == "fail" and "does not run (timed out)" in r.message


def test_first_cannot_start(tmp_path, monkeypatch):
    d = tmp_path / "a"
    d.mkdir()
    p = d / "orch"
    p.write_text("#!/nonexistent/interp\n")
    p.chmod(0o755)
    (r,) = _run(monkeypatch, d)
    assert r.status == "fail" and "does not run (exit 127)" in r.message


def test_two_working_orch_warn(tmp_path, monkeypatch):
    a = _good(tmp_path / "a")
    b = _good(tmp_path / "b")
    (r,) = _run(monkeypatch, tmp_path / "a", tmp_path / "b")
    assert r.status == "warn"
    assert str(a) in r.message and str(b) in r.message


def test_symlink_duplicates_are_one_candidate(tmp_path, monkeypatch):
    _good(tmp_path / "a")
    (tmp_path / "link").symlink_to(tmp_path / "a")
    (r,) = _run(monkeypatch, tmp_path / "a", tmp_path / "link")
    assert r.status == "ok"


def test_version_differs(tmp_path, monkeypatch):
    _good(tmp_path / "a", "0.0.1")
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert r.status == "warn"
    assert f"orch on PATH is 0.0.1, this orch is {__version__}" in r.message


def _editable(tmp_path, url, editable=True):
    dist = tmp_path / "lib" / "python3.12" / "site-packages" / "beads_orch-0.dist-info"
    dist.mkdir(parents=True)
    (dist / "direct_url.json").write_text(
        f'{{"url": "{url}", "dir_info": {{"editable": {str(editable).lower()}}}}}'
    )


def test_editable_missing_source(tmp_path, monkeypatch):
    _good(tmp_path / "bin")
    _editable(tmp_path, "file:///gone")
    (r,) = _run(monkeypatch, tmp_path / "bin")
    assert r.status == "warn" and "/gone (missing)" in r.message


def test_editable_existing_source(tmp_path, monkeypatch):
    src = tmp_path / "src dir"
    src.mkdir()
    _good(tmp_path / "bin")
    _editable(tmp_path, "file://" + str(src).replace(" ", "%20"))
    (r,) = _run(monkeypatch, tmp_path / "bin")
    assert r.status == "warn"
    assert str(src) in r.message and "(missing)" not in r.message


def test_not_editable_direct_url_is_ok(tmp_path, monkeypatch):
    _good(tmp_path / "bin")
    _editable(tmp_path, "file:///gone", editable=False)
    (r,) = _run(monkeypatch, tmp_path / "bin")
    assert r.status == "ok"


def test_editable_without_url(tmp_path, monkeypatch):
    _good(tmp_path / "bin")
    dist = tmp_path / "lib" / "python3.12" / "site-packages" / "beads_orch-0.dist-info"
    dist.mkdir(parents=True)
    (dist / "direct_url.json").write_text('{"dir_info": {"editable": true}}')
    (r,) = _run(monkeypatch, tmp_path / "bin")
    assert r.status == "warn" and "source unknown" in r.message


def test_editable_found_through_interpreter_prefix(tmp_path, monkeypatch):
    venv = tmp_path / "venv"
    (venv / "bin").mkdir(parents=True)
    py = venv / "bin" / "py"
    py.write_text("#!/bin/sh\n")
    py.chmod(0o755)
    _orch(tmp_path / "bin", f"echo 'orch {__version__}'")
    script = tmp_path / "bin" / "orch"
    script.write_text(f"#!{py}\necho 'orch {__version__}'\n")
    _editable(venv, "file:///gone")
    # the script has an interpreter that is not a shell: probe fails, so use env-free check
    assert doctor._shebang_interpreter(script) == str(py)
    urls = doctor._editable_sources([venv])
    assert urls == ["file:///gone"]


def test_shebang_forms(tmp_path, monkeypatch):
    sh = "/bin/sh"
    p = tmp_path / "s"
    for text, want in [
        (f"#!{sh}\n", sh),
        (f"#!{sh} -e\n", sh),
        ("#!/usr/bin/env sh\n", shutil_which("sh")),
        ("#!/usr/bin/env -S sh -e\n", shutil_which("sh")),
        ("#!/usr/bin/env\n", None),
        ("#!\n", None),
        ("#!/usr/bin/env -S\n", None),
        ("echo hi\n", None),
        ("", None),
    ]:
        p.write_text(text)
        assert doctor._shebang_interpreter(p) == want, text
    assert doctor._shebang_interpreter(tmp_path / "missing") is None
    assert doctor._shebang_interpreter(tmp_path / "x.exe") is None


def shutil_which(name):
    import shutil

    return shutil.which(name)


def test_req120_a_empty_and_relative_path_entries(tmp_path, monkeypatch):
    rel = tmp_path / "rel"
    _good(rel)
    monkeypatch.chdir(tmp_path)
    _good(tmp_path)
    assert doctor._orch_candidates(os.pathsep.join(["", ".", "rel"])) == []


def test_req120_a_at_most_20_candidates(tmp_path, monkeypatch):
    dirs = [tmp_path / f"d{i:02d}" for i in range(25)]
    for d in dirs:
        _good(d)
    (r,) = _run(monkeypatch, *dirs)
    assert r.status == "warn"
    assert sum(str(d) in r.message for d in dirs) == 20


def test_req120_b_at_most_six_probes(tmp_path, monkeypatch):
    log = tmp_path / "calls.log"
    dirs = [tmp_path / f"d{i}" for i in range(8)]
    for d in dirs:
        _orch(d, f"echo call >> '{log}'\nexit 1")
    (r,) = _run(monkeypatch, *dirs)
    assert r.status == "fail"
    assert len(log.read_text().splitlines()) == 6


def test_req120_b_shebang_interpreter_is_not_run(tmp_path, monkeypatch):
    marker = tmp_path / "marker"
    interp = tmp_path / "venv" / "bin" / "py"
    interp.parent.mkdir(parents=True)
    interp.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    interp.chmod(0o755)
    d = tmp_path / "bin"
    d.mkdir()
    orch = d / "orch"
    orch.write_text(f"#!{interp}\n")
    orch.chmod(0o755)
    marker.unlink(missing_ok=True)
    _run(monkeypatch, d)
    # the candidate itself is run (its interpreter is the script); a bare shebang read never is
    marker.unlink(missing_ok=True)
    assert doctor._shebang_interpreter(orch) == str(interp)
    assert not marker.exists()


def test_req120_c_long_first_line(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    p = d / "orch"
    p.write_bytes(b"#!" + b"a" * (1 << 20))
    p.chmod(0o755)
    assert doctor._shebang_interpreter(p) is None
    (r,) = _run(monkeypatch, d)
    assert r.status == "fail"


def test_req120_c_fifo_orch(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    os.mkfifo(d / "orch")
    assert doctor._shebang_interpreter(d / "orch") is None
    assert doctor._orch_candidates(str(d)) == []
    (r,) = _run(monkeypatch, d)
    assert r.status == "warn"


def test_req120_c_fifo_direct_url(tmp_path, monkeypatch):
    _good(tmp_path / "bin")
    dist = tmp_path / "lib" / "python3.12" / "site-packages" / "beads_orch-0.dist-info"
    dist.mkdir(parents=True)
    os.mkfifo(dist / "direct_url.json")
    (r,) = _run(monkeypatch, tmp_path / "bin")
    assert r.status == "ok"


def test_req120_c_huge_direct_url(tmp_path, monkeypatch):
    _good(tmp_path / "bin")
    dist = tmp_path / "lib" / "python3.12" / "site-packages" / "beads_orch-0.dist-info"
    dist.mkdir(parents=True)
    (dist / "direct_url.json").write_text(
        '{"dir_info": {"editable": true}, "url": "' + "a" * (10 << 20) + '"}'
    )
    (r,) = _run(monkeypatch, tmp_path / "bin")
    assert r.status == "ok"


def test_req120_c_at_most_ten_direct_urls(tmp_path):
    for i in range(15):
        dist = tmp_path / "lib" / "python3.12" / "site-packages" / f"beads_orch-{i}.dist-info"
        dist.mkdir(parents=True)
        (dist / "direct_url.json").write_text(
            '{"url": "file:///x", "dir_info": {"editable": true}}'
        )
    assert len(doctor._editable_sources([tmp_path])) == 10


@pytest.mark.parametrize(
    "url",
    [
        "file://attacker/share",
        "https://example.com/x",
        "file://[bad",
        "file:////attacker/share",
        "file://localhost//attacker/share",
        "file:///%5C%5Cattacker%5Cshare",
    ],
)
def test_req120_d_foreign_urls_are_text_only(tmp_path, monkeypatch, url):
    _good(tmp_path / "bin")
    _editable(tmp_path, url)
    seen = []

    def spy(real):
        def f(p, *a, **k):
            seen.append(str(p))
            return real(p, *a, **k)

        return f

    monkeypatch.setattr(os.path, "exists", spy(os.path.exists))
    monkeypatch.setattr(os.path, "isdir", spy(os.path.isdir))
    (r,) = _run(monkeypatch, tmp_path / "bin")
    assert r.status == "warn" and "editable install of" in r.message
    assert not any("attacker" in s or "example.com" in s for s in seen)


def test_req120_d_localhost_url_is_checked(tmp_path, monkeypatch):
    _good(tmp_path / "bin")
    _editable(tmp_path, "file://localhost/gone")
    (r,) = _run(monkeypatch, tmp_path / "bin")
    assert "/gone (missing)" in r.message


def test_req120_e_probe_output_is_never_shown(tmp_path, monkeypatch):
    _orch(tmp_path / "a", "echo 'orch 1.0 SECRET-MARK'")
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert "SECRET-MARK" not in _text([r])
    _orch(tmp_path / "b", "printf 'orch 1.0\\033]52;c;eA==\\007'")
    (r,) = _run(monkeypatch, tmp_path / "b")
    assert "\x1b" not in _text([r]) and "eA==" not in _text([r])
    _orch(tmp_path / "c", "echo 'SECRET-MARK'; echo 'SECRET-MARK' >&2; exit 2")
    (r,) = _run(monkeypatch, tmp_path / "c")
    assert "SECRET-MARK" not in _text([r])
    _orch(tmp_path / "d", "echo 'logged in as a@b.c'; echo 'logged in as a@b.c' >&2; exit 2")
    (r,) = _run(monkeypatch, tmp_path / "d")
    assert "a@b.c" not in _text([r])


def test_registered_at_position_two():
    names = [c.name for c in doctor.checks()]
    assert names.index("install") == names.index("python") + 1
    install = next(c for c in doctor.checks() if c.name == "install")
    assert not install.needs_config and install.scope == "host"


# ---------------------------------------------------------------------------
# edge cases beyond the threat-model table (REQ-120 (a), (b), (c))
# ---------------------------------------------------------------------------


def test_req120_b_probe_argv_cwd_and_timeout(tmp_path, monkeypatch):
    p = _good(tmp_path / "a")
    seen = []

    def fake_sh(cmd, cwd, **kw):
        seen.append((list(cmd), cwd, kw.get("timeout"), kw.get("group")))
        import subprocess

        return subprocess.CompletedProcess(cmd, 0, f"orch {__version__}\n", "")

    monkeypatch.setattr(doctor, "sh", fake_sh)
    _run(monkeypatch, tmp_path / "a")
    import tempfile

    assert seen == [([str(p), "--version"], tempfile.gettempdir(), 10, True)]
    assert doctor.PROBE_TIMEOUT == 10


def test_req120_b_timeout_warns_and_child_is_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "PROBE_TIMEOUT", 1)
    pidfile = tmp_path / "child.pid"
    _orch(tmp_path / "a", f"/bin/sleep 60 &\necho $! > '{pidfile}'\nwait")
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert r.status == "fail" and "timed out" in r.message
    pid = int(pidfile.read_text())
    import time

    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        # a zombie of a reaped-by-init child still answers kill 0 briefly
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("the probe's child is still running after the timeout")


def test_req120_b_huge_version_output_is_not_a_version(tmp_path, monkeypatch):
    _orch(
        tmp_path / "a",
        "echo 'orch 1.2.3'\n/usr/bin/head -c 1048576 /dev/zero | /usr/bin/tr '\\0' 'x'",
    )
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert r.status == "fail"
    assert "xxxx" not in _text([r])
    assert len(r.message) < 500


def test_req120_b_huge_single_token_is_cut_or_rejected(tmp_path, monkeypatch):
    _orch(
        tmp_path / "a", "printf 'orch '\n/usr/bin/head -c 1048576 /dev/zero | /usr/bin/tr '\\0' '1'"
    )
    (r,) = _run(monkeypatch, tmp_path / "a")
    assert r.status == "fail"
    assert "1111111" not in _text([r])


def test_req120_a_directory_named_orch_is_not_a_candidate(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    (d / "orch").mkdir(parents=True)
    assert doctor._orch_candidates(str(d)) == []
    (r,) = _run(monkeypatch, d)
    assert r.status == "warn" and r.message.startswith("no orch on PATH")


def test_req120_a_symlink_to_non_executable_is_not_a_candidate(tmp_path, monkeypatch):
    d = tmp_path / "bin"
    d.mkdir()
    target = tmp_path / "plain.txt"
    target.write_text("#!/bin/sh\necho 'orch 1.0'\n")
    target.chmod(0o644)
    (d / "orch").symlink_to(target)
    assert doctor._orch_candidates(str(d)) == []
    (r,) = _run(monkeypatch, d)
    assert r.status == "warn"


def test_req120_a_dangling_symlink_is_not_a_candidate(tmp_path):
    d = tmp_path / "bin"
    d.mkdir()
    (d / "orch").symlink_to(tmp_path / "missing")
    assert doctor._orch_candidates(str(d)) == []


def test_req120_a_non_executable_regular_file_is_not_a_candidate(tmp_path):
    d = tmp_path / "bin"
    d.mkdir()
    (d / "orch").write_text("#!/bin/sh\necho 'orch 1.0'\n")
    (d / "orch").chmod(0o644)
    assert doctor._orch_candidates(str(d)) == []
