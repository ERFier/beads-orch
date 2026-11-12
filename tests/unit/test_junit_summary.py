from __future__ import annotations

import builtins
import json
import os
from pathlib import Path

import pytest

from beads_orch.platform import journal
from beads_orch.platform.journal import junit_summary


def _suite(cases: str) -> str:
    return f'<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite>{cases}</testsuite></testsuites>'


def _write(d: Path, name: str, content: str | bytes) -> None:
    p = d / name
    p.write_bytes(content if isinstance(content, bytes) else content.encode())


def test_two_files_summed_with_groups_and_counts(tmp_path):
    _write(
        tmp_path,
        "a.xml",
        _suite(
            '<testcase classname="tests.unit.test_x" name="t1" time="1.5"/>'
            '<testcase file="tests/e2e/test_flow.py" name="t2" time="9.1"><failure/></testcase>'
            '<testcase classname="c" name="t3" time="0.5"><skipped/></testcase>'
            '<testcase classname="c" name="t4"><error/><skipped/></testcase>'
        ),
    )
    _write(tmp_path, "b.xml", _suite('<testcase classname="" name="t5" time="1"/>'))
    summary, problem = junit_summary(tmp_path)
    assert problem == ""
    assert summary["count"] == 5
    assert summary["failed"] == 2
    assert summary["skipped"] == 1
    assert summary["seconds"] == 12.1
    assert summary["slowest"][0] == ["tests/e2e/test_flow.py::t2", 9.1]
    assert ["tests/e2e", 9.1, 1] in summary["groups"]
    assert ["tests/unit", 1.5, 1] in summary["groups"]
    assert ["(none)", 1.0, 1] in summary["groups"]
    assert ["c", 0.5, 2] in summary["groups"]
    assert summary["files"][0] == ["tests/e2e/test_flow.py", 9.1, 1]


def test_group_helper():
    assert journal._group("tests/unit/test_x.py", True) == "tests/unit"
    assert journal._group("tests.unit.test_x", False) == "tests/unit"
    assert journal._group("a.b/c", True) == "a/b"
    assert journal._group("", False) == "(none)"


def test_doctype_refused_in_any_case(tmp_path):
    case = '<testcase classname="c" name="n"/>'
    for i, tag in enumerate(("<!DOCTYPE x>", "<!doctype x>")):
        _write(tmp_path, f"{i}.xml", f"{tag}<testsuite>{case}</testsuite>")
    summary, problem = junit_summary(tmp_path)
    assert summary is None
    assert problem == "read 0 of 2 files (2 skipped: doctype)"


def test_encoding_refusals(tmp_path):
    case = '<testsuite><testcase classname="c" name="n"/></testsuite>'
    _write(tmp_path, "a.xml", "<a>x\0</a>")
    _write(tmp_path, "b.xml", b"\xff\xfe" + case.encode("utf-16-le"))
    _write(tmp_path, "c.xml", b"<a>\xc3\x28</a>")
    _write(tmp_path, "d.xml", f'<?xml version="1.0" encoding="cp1026"?>{case}')
    _write(tmp_path, "e.xml", b"\xef\xbb\xbf" + case.encode())
    summary, problem = junit_summary(tmp_path)
    assert summary["count"] == 1
    assert problem == "read 1 of 5 files (4 skipped: encoding)"


def test_size_count_and_type_limits(tmp_path):
    _write(tmp_path, "big.xml", b"<a>" + b"x" * (9 * 2**20) + b"</a>")
    (tmp_path / "target.xml.real").write_text("x")
    os.symlink(tmp_path / "target.xml.real", tmp_path / "link.xml")
    (tmp_path / "dir.xml").mkdir()
    summary, problem = junit_summary(tmp_path)
    assert summary is None
    assert problem == "read 0 of 1 files (1 skipped: size)"
    (tmp_path / "big.xml").unlink()
    for i in range(17):
        _write(tmp_path, f"f{i:02}.xml", _suite(f'<testcase classname="c" name="n{i}"/>'))
    summary, problem = junit_summary(tmp_path)
    assert summary["count"] == 16
    assert problem == "read 16 of 17 files (1 skipped: count)"


def test_size_discovered_while_reading(tmp_path, monkeypatch):
    _write(tmp_path, "a.xml", "<a/>")
    monkeypatch.setattr(journal, "REPORT_BYTES", 2)
    assert junit_summary(tmp_path) == (None, "read 0 of 1 files (1 skipped: size)")
    monkeypatch.setattr(journal, "REPORT_BYTES", 10)
    _write(tmp_path, "a.xml", "<a>" + "x" * 8)  # fstat 11 > 10
    assert junit_summary(tmp_path)[1].endswith("size)")


def test_open_failure_is_type(tmp_path, monkeypatch):
    _write(tmp_path, "a.xml", "<a/>")
    monkeypatch.setattr(journal.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert junit_summary(tmp_path) == (None, "read 0 of 1 files (1 skipped: type)")


def test_read_failure_is_type(tmp_path, monkeypatch):
    _write(tmp_path, "a.xml", "<a/>")
    monkeypatch.setattr(journal.os, "read", lambda *a: (_ for _ in ()).throw(OSError()))
    assert junit_summary(tmp_path) == (None, "read 0 of 1 files (1 skipped: type)")


def test_fifo_is_type(tmp_path, monkeypatch):
    _write(tmp_path, "a.xml", "<a/>")
    real = os.fstat

    class _St:
        st_mode = 0o010644
        st_size = 0

    monkeypatch.setattr(journal.os, "fstat", lambda fd: _St() if fd else real(fd))
    assert junit_summary(tmp_path)[1] == "read 0 of 1 files (1 skipped: type)"


def test_times_count_as_zero_and_json_is_finite(tmp_path):
    cases = "".join(
        f'<testcase classname="c" name="n{i}" time="{t}"/>'
        for i, t in enumerate(("-1", "nan", "inf", "abc", "1e308", "2e6"))
    )
    cases += '<testcase classname="c" name="none"/><testcase classname="c" name="ok" time="2"/>'
    _write(tmp_path, "a.xml", _suite(cases))
    summary, _ = junit_summary(tmp_path)
    assert summary["count"] == 8
    assert summary["seconds"] == 2.0
    json.dumps(summary, allow_nan=False)


def test_hostile_names_are_bounded_and_cleaned(tmp_path):
    name = "\x85&#13;\u2028" * 20 + "a" * 1940
    for part in range(2):
        cases = "".join(
            f'<testcase classname="k{i % 50}" name="{name}{i}" time="{i % 7}"/>'
            for i in range(part * 2500, part * 2500 + 2500)
        )
        _write(tmp_path, f"{part}.xml", _suite(cases))
    summary, problem = junit_summary(tmp_path)
    assert problem == ""
    assert summary["count"] == 5000
    assert len(summary["slowest"]) == 20
    assert len(summary["files"]) == 30
    assert len(summary["groups"]) == 30
    for row in summary["slowest"] + summary["files"] + summary["groups"]:
        assert len(row[0]) <= 300
        assert not set(row[0]) & {"\x85", "\r", "\u2028"}


def test_many_cases_prune_slowest(tmp_path, monkeypatch):
    cases = "".join(f'<testcase classname="c" name="n{i}" time="{i}"/>' for i in range(4100))
    _write(tmp_path, "a.xml", _suite(cases))
    summary, _ = junit_summary(tmp_path)
    assert summary["slowest"][0] == ["c::n4099", 4099.0]
    assert len(summary["slowest"]) == 20


def test_depth_and_truncation_are_parse(tmp_path):
    deep = "<a>" * 65 + "</a>" * 65
    _write(tmp_path, "a.xml", deep)
    _write(tmp_path, "b.xml", '<testsuite><testcase classname="c" name="n"/>')
    _write(tmp_path, "c.xml", "<a>" * 64 + "</a>" * 64)
    _write(tmp_path, "d.xml", _suite('<testcase name="x"><system-out>o</system-out></testcase>'))
    summary, problem = junit_summary(tmp_path)
    assert summary["count"] == 1
    assert problem == "read 2 of 4 files (2 skipped: parse)"


def test_empty_and_missing_directory(tmp_path):
    assert junit_summary(tmp_path) == (None, "no JUnit files")
    assert junit_summary(tmp_path / "missing") == (None, "no JUnit files")


def test_no_testcase_found(tmp_path):
    _write(tmp_path, "a.xml", "<testsuite/>")
    assert junit_summary(tmp_path) == (None, "no test cases")


def test_problem_text_has_no_file_names(tmp_path):
    _write(tmp_path, "x\nmerged.xml", "<a>")
    summary, problem = junit_summary(tmp_path)
    assert summary is None
    assert problem == "read 0 of 1 files (1 skipped: parse)"
    assert "x" not in problem and "\n" not in problem


def test_never_reads_config_and_never_raises(tmp_path, monkeypatch):
    class Boom:
        def __getattr__(self, name):
            raise AssertionError(name)

    monkeypatch.setattr(journal, "C", Boom())
    _write(tmp_path, "a.xml", _suite('<testcase classname="c" name="n"/>'))
    assert junit_summary(tmp_path)[0]["count"] == 1
    monkeypatch.setattr(journal, "_junit_summary", lambda d: 1 / 0)
    assert junit_summary(tmp_path) == (None, "report unreadable")


def _peak(fn) -> int:
    import tracemalloc

    tracemalloc.start()
    try:
        fn()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_memory_bounded_for_sibling_elements_and_empty_cases(tmp_path):
    # tracemalloc slows the parse down a lot, so the files are 1 MiB each; the bound is
    # the same ratio of peak to input as at 2 MiB each (8 MiB measured, 12 MiB allowed).
    for name, el in (("a.xml", "<x/>"), ("b.xml", "<testcase/>")):
        body = "<r>" + el * (2**20 // len(el)) + "</r>"
        _write(tmp_path, name, body)
    peak = _peak(lambda: junit_summary(tmp_path))
    assert peak < 6 * 2**20


def test_memory_bounded_for_many_distinct_keys(tmp_path):
    cases = "".join(f'<testcase file="f{i}.py" name="n{i}" time="{i % 7}"/>' for i in range(20000))
    _write(tmp_path, "a.xml", _suite(cases))
    _write(tmp_path, "b.xml", _suite(cases.replace("f", "g")))
    result = {}
    peak = _peak(lambda: result.update(s=junit_summary(tmp_path)[0]))
    assert peak < 12 * 2**20
    assert result["s"]["count"] == 40000
    assert len(result["s"]["files"]) == 30


def test_children_of_a_case_are_seen_after_nesting(tmp_path):
    case = '<testcase name="a"><system-out><failure/></system-out><skipped/></testcase>'
    _write(tmp_path, "a.xml", _suite(case))
    summary, _ = junit_summary(tmp_path)
    assert (summary["failed"], summary["skipped"]) == (0, 1)


# --- REQ-171 (a)-(h): the security cases of ADR-0028 Decision 4 ---

_CASE = '<testcase classname="c" name="n" time="1"/>'


@pytest.mark.req("REQ-171")
@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs are POSIX only")
def test_req171_a_links_fifos_directories_and_the_17th_file_are_not_read(tmp_path):
    reports = tmp_path / "reports"
    reports.mkdir()
    real = tmp_path / "real.txt"
    real.write_text(_suite(_CASE))
    os.symlink(real, reports / "a.xml")
    os.mkfifo(reports / "b.xml")
    (reports / "c.xml").mkdir()
    assert junit_summary(reports) == (None, "no JUnit files")
    for i in range(17):
        _write(reports, f"f{i:02}.xml", _suite(_CASE))
    summary, problem = junit_summary(reports)  # a FIFO that was opened would block here
    assert summary["count"] == 16
    assert problem == "read 16 of 17 files (1 skipped: count)"
    _write(reports, "f00.xml", b"<a>" + b"x" * (9 * 2**20) + b"</a>")
    for i in range(1, 17):
        (reports / f"f{i:02}.xml").unlink()
    assert junit_summary(reports) == (None, "read 0 of 1 files (1 skipped: size)")


@pytest.mark.req("REQ-171")
def test_req171_b_doctype_utf16_and_nul_are_skipped_and_the_marker_never_opened(
    tmp_path, monkeypatch
):
    marker = tmp_path / "secret-marker"
    marker.write_text("TOP SECRET")
    laughs = (
        '%s<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;"]>'
        '<testsuite><testcase classname="&b;" name="n"/></testsuite>'
    )
    xxe = f'<!DOCTYPE r [<!ENTITY x SYSTEM "file://{marker}">]><testsuite><testcase name="&x;"/></testsuite>'
    reports = tmp_path / "reports"
    reports.mkdir()
    _write(reports, "a.xml", laughs % "<!DOCTYPE r [")
    _write(reports, "b.xml", laughs % "<!doctype r [")
    _write(reports, "c.xml", xxe)
    _write(reports, "d.xml", b"\xff\xfe" + _suite(_CASE).encode("utf-16-le"))
    _write(reports, "e.xml", _suite(_CASE).replace("</testcase>", "").replace("/>", "\0/>", 1))
    opened: list[str] = []
    real_open, real_os_open = builtins.open, os.open
    monkeypatch.setattr(
        builtins, "open", lambda f, *a, **k: (opened.append(str(f)), real_open(f, *a, **k))[1]
    )
    monkeypatch.setattr(
        journal.os, "open", lambda f, *a, **k: (opened.append(str(f)), real_os_open(f, *a, **k))[1]
    )
    summary, problem = junit_summary(reports)
    assert summary is None
    assert problem == "read 0 of 5 files (5 skipped: encoding,doctype)"
    assert not [o for o in opened if "secret-marker" in o]


@pytest.mark.req("REQ-171")
@pytest.mark.parametrize("enc", ["cp1026", "UTF-7"])
def test_req171_c_a_declared_encoding_other_than_utf8_is_skipped(tmp_path, enc):
    _write(tmp_path, "a.xml", f'<?xml version="1.0" encoding="{enc}"?>' + _suite(_CASE))
    assert junit_summary(tmp_path) == (None, "read 0 of 1 files (1 skipped: encoding)")


@pytest.mark.req("REQ-171")
def test_req171_d_deep_and_wide_files_stay_bounded_and_a_truncated_file_is_parse(tmp_path):
    n = 2**20 // 3
    _write(tmp_path, "a.xml", "<a>" * (8 * n) + "</a>" * (8 * n))
    _write(tmp_path, "b.xml", "<r>" + "<x/>" * (2 * 2**20) + "</r>")
    summary, problem = None, ""

    def run():
        nonlocal summary, problem
        summary, problem = junit_summary(tmp_path)

    assert _peak(run) < 64 * 2**20
    assert summary is None
    assert problem.startswith("read ") and "skipped" in problem
    for f in tmp_path.iterdir():
        f.unlink()
    _write(tmp_path, "t.xml", '<testsuite><testcase classname="c" name="n"')
    assert junit_summary(tmp_path) == (None, "read 0 of 1 files (1 skipped: parse)")


@pytest.mark.req("REQ-171")
def test_req171_e_unusable_times_count_as_zero_and_the_summary_is_finite(tmp_path):
    for t in ("nan", "inf", "-1", None, "1e308", "1e308"):
        attr = "" if t is None else f' time="{t}"'
        _write(
            tmp_path,
            f"{len(list(tmp_path.iterdir()))}.xml",
            _suite(f'<testcase classname="c" name="n"{attr}/>'),
        )
    cases = "".join(f'<testcase classname="c" name="m{i}" time="1e308"/>' for i in range(2))
    _write(tmp_path, "z.xml", _suite(cases))
    summary, _ = junit_summary(tmp_path)
    assert summary["seconds"] == 0
    assert all(row[1] == 0 for row in summary["slowest"])
    json.dumps(summary, allow_nan=False)


@pytest.mark.req("REQ-171")
def test_req171_f_5000_hostile_names_are_capped_cut_and_cleaned(tmp_path):
    # raw ESC is not well-formed XML 1.0, so a C1 control (U+0085) stands in for it
    name = "\x85&#13;\u2028" * 20 + "a" * 1940
    for part in range(4):
        cases = "".join(
            f'<testcase classname="k{i}" file="f{i}.py" name="{name}{i}" time="{i % 9}"/>'
            for i in range(part * 1250, (part + 1) * 1250)
        )
        _write(tmp_path, f"{part}.xml", _suite(cases))
    summary, problem = junit_summary(tmp_path)
    assert problem == "" and summary["count"] == 5000
    assert len(summary["slowest"]) <= 20
    assert len(summary["files"]) <= 30
    assert len(summary["groups"]) <= 30
    for row in summary["slowest"] + summary["files"] + summary["groups"]:
        assert len(row[0]) <= 300
        assert not set(row[0]) & {"\x85", "\r", "\u2028"}


@pytest.mark.req("REQ-171")
def test_req171_g_the_problem_text_never_holds_a_file_name(tmp_path):
    _write(tmp_path, "x\nmerged.xml", "<a>")
    _write(tmp_path, "y\n2026-10-20 merged.xml", "<a>" + "\0")
    summary, problem = junit_summary(tmp_path)
    assert summary is None
    assert "x" not in problem and "y" not in problem and "\n" not in problem
    assert "merged" not in problem


@pytest.mark.req("REQ-171")
def test_req171_h_a_raising_config_sentinel_never_escapes(tmp_path, monkeypatch):
    class Boom:
        def __getattr__(self, name):
            raise RuntimeError(name)

    monkeypatch.setattr(journal, "C", Boom())
    _write(tmp_path, "a.xml", _suite(_CASE))
    _write(tmp_path, "b.xml", "<a>")
    summary, problem = junit_summary(tmp_path)
    assert summary["count"] == 1
    assert problem == "read 1 of 2 files (1 skipped: parse)"
