from __future__ import annotations

import io
import json
import os
import re
import stat
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from beads_orch.adapters import strategies as s
from beads_orch.platform import journal

START = datetime(2026, 10, 17, 12, tzinfo=UTC)
END = START + timedelta(seconds=30)
SESSION = str(uuid4())


@pytest.fixture(autouse=True)
def homes(tmp_path, monkeypatch):
    for name, subdir in [
        ("HOME", "home"),
        ("CLAUDE_CONFIG_DIR", "claude"),
        ("CODEX_HOME", "codex"),
    ]:
        monkeypatch.setenv(name, str(tmp_path / subdir))


def claude_path(cwd):
    return (
        Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / s.claude_slug(cwd) / f"{SESSION}.jsonl"
    )


def codex_dir(day=START):
    return Path(os.environ["CODEX_HOME"]) / "sessions" / day.strftime("%Y/%m/%d")


def write(path, content=b""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def record(timestamp=START, payload=None):
    if isinstance(timestamp, datetime):
        timestamp = timestamp.isoformat().replace("+00:00", "Z")
    return json.dumps({"timestamp": timestamp, "payload": payload}).encode() + b"\n"


def lookup(cwd):
    return s.Codex().transcript(None, cwd, START, END)


def test_slug_and_defaults(tmp_path):
    cwd = tmp_path / ".orch-worktrees" / "beads-orch" / "beads-orch-6in.3"
    assert s.claude_slug(cwd) == re.sub("[^A-Za-z0-9]", "-", str(cwd.resolve()))
    assert s.claude_slug(cwd).endswith("-orch-worktrees-beads-orch-beads-orch-6in-3")
    for strategy in (s.Generic(), s.ClaudeCode(), s.Codex()):
        assert strategy.usage(tmp_path / "missing", START, END) is None
    assert s.Generic().transcript(SESSION, cwd, START, END) is None


def test_claude_lookup(tmp_path):
    strategy = s.ClaudeCode()
    path = claude_path(tmp_path)
    assert strategy.transcript(None, tmp_path, START, END) is None
    assert strategy.transcript(SESSION, tmp_path, START, END) is None
    path.parent.mkdir(parents=True)
    path.mkdir()
    assert strategy.transcript(SESSION, tmp_path, START, END) is None
    path.rmdir()
    path.write_bytes(b"{}")
    assert strategy.transcript(SESSION, tmp_path, START, END) == path


def test_home_fallbacks(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "")
    monkeypatch.delenv("CODEX_HOME")
    path = Path.home() / ".claude/projects" / s.claude_slug(tmp_path) / f"{SESSION}.jsonl"
    write(path)
    assert s.ClaudeCode().transcript(SESSION, tmp_path, START, END) == path
    path = Path.home() / ".codex/sessions" / START.strftime("%Y/%m/%d") / "a.jsonl"
    write(path, record())
    assert lookup(tmp_path) == path


@pytest.mark.skipif(os.name == "nt", reason="POSIX special files")
def test_req114_special_files(tmp_path):
    path = claude_path(tmp_path)
    path.parent.mkdir(parents=True)
    target = write(tmp_path / "target", b"{}\n")
    path.symlink_to(target)
    assert s.ClaudeCode().transcript(SESSION, tmp_path, START, END) is None
    assert s._open_regular(path) is None
    assert list(s.read_jsonl(path)) == []
    path.unlink()
    os.mkfifo(path)
    assert s.ClaudeCode().transcript(SESSION, tmp_path, START, END) is None
    assert s._open_regular(path) is None
    directory = codex_dir()
    directory.mkdir(parents=True)
    os.mkfifo(directory / "fifo.jsonl")
    (directory / "directory.jsonl").mkdir()
    (directory / "link.jsonl").symlink_to(target)
    assert lookup(tmp_path) is None
    good = write(directory / "good.jsonl", record())
    assert lookup(tmp_path) == good


def test_codex_window_cwd_and_latest(tmp_path):
    directory = codex_dir()
    early = write(directory / "early.jsonl", record(START - timedelta(seconds=5)))
    assert lookup(tmp_path) == early
    chosen = write(directory / "chosen.jsonl", record(START, {"cwd": str(tmp_path.resolve())}))
    write(directory / "outside.jsonl", record(START - timedelta(seconds=6)))
    write(directory / "after.jsonl", record(END + timedelta(seconds=1)))
    write(directory / "other.jsonl", record(END, {"cwd": str(tmp_path / "other")}))
    write(directory / "ignored.txt", record(END))
    write(directory / "nested" / "hidden.jsonl", record(END))
    assert lookup(tmp_path) == chosen
    chosen.unlink()
    early.unlink()
    assert lookup(tmp_path) is None


@pytest.mark.parametrize("payload", [None, [], {}, {"cwd": 42}])
def test_codex_optional_cwd(tmp_path, payload):
    path = write(codex_dir() / "a.jsonl", record(payload=payload))
    assert lookup(tmp_path) == path


@pytest.mark.parametrize(
    "content",
    [
        record("2026-10-17T12:00:00"),
        record("invalid"),
        record(None),
        b"[]\n",
        b"{}\n",
        b"broken\n",
        b"\xff\xfe\n",
        b"[" * 1023 + b"\n",
        b"9" * 5000 + b"\n",
        b"x" * (2**20 + 1),
        b"\n" + record(),
    ],
)
def test_req114_codex_invalid_first_line(tmp_path, content):
    write(codex_dir() / "a.jsonl", content)
    assert lookup(tmp_path) is None


def test_req114_codex_only_first_line(tmp_path):
    path = write(codex_dir() / "a.jsonl", record() + record(END))
    other = write(codex_dir() / "b.jsonl", record(START + timedelta(seconds=1)))
    assert lookup(tmp_path) == other
    assert path.read_bytes().endswith(record(END))


def test_req114_codex_file_limit(tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(s.util, "log", logs.append)
    for index in range(1000):
        write(codex_dir() / f"{index}.jsonl", record())
    assert lookup(tmp_path) is not None
    assert logs == []
    write(codex_dir() / "1000.jsonl", record())
    assert lookup(tmp_path) is None
    assert logs == ["codex transcript: too many session files"]


def test_codex_dates_are_local_and_utc_only(tmp_path, monkeypatch):
    class LocalDateTime(datetime):
        def astimezone(self, tz=None):
            return super().astimezone(timezone(timedelta(hours=-8)) if tz is None else tz)

    start = LocalDateTime(2026, 10, 17, 1, tzinfo=UTC)
    end = LocalDateTime(2026, 10, 18, 2, tzinfo=UTC)
    calls = []
    scandir = os.scandir

    def scan(path):
        calls.append(path)
        return scandir(path)

    monkeypatch.setattr(s.os, "scandir", scan)
    path = write(codex_dir(start) / "a.jsonl", record(start))
    assert s.Codex().transcript(None, tmp_path, start, end) == path
    assert calls == [codex_dir(datetime(2026, 10, day)) for day in (16, 17, 18)]


def test_req114_reader_limits_and_bad_lines(tmp_path):
    path = write(tmp_path / "data", b"x" * 8192)
    assert list(s.read_jsonl(path, max_bytes=4096, max_line=1024)) == []
    path.write_bytes(b"x" * 3072 + b"\n{}\n")
    assert list(s.read_jsonl(path, max_bytes=4096, max_line=1024)) == [{}]
    path.write_bytes(b"[" * 1023 + b"\n\xff\xfe\n[1]\nbad\n{}\n")
    assert list(s.read_jsonl(path, max_bytes=4096, max_line=1024)) == [{}]
    path.write_bytes(b"9" * 5000 + b"\n{}\n")
    assert list(s.read_jsonl(path, max_bytes=10000, max_line=6000)) == [{}]
    assert list(s.read_jsonl(tmp_path / "missing")) == []
    assert list(s.read_jsonl(tmp_path)) == []


def test_req114_reader_line_boundaries(tmp_path):
    path = write(tmp_path / "data", b" " * 10 + b"\n{}\n")
    assert list(s.read_jsonl(path, max_line=10)) == [{}]
    path.write_bytes(b" " * 9 + b"\n{}")
    assert list(s.read_jsonl(path, max_line=10)) == [{}]
    path.write_bytes(b"{}\n" * 3)
    assert list(s.read_jsonl(path, max_bytes=9)) == [{}, {}, {}]
    assert list(s.read_jsonl(path, max_bytes=0)) == []


class Endless(io.BytesIO):
    def __init__(self):
        super().__init__()
        self.total = 0
        self.sizes = []

    def read(self, size):
        self.sizes.append(size)
        self.total += size
        return b"x" * size


def test_req114_reader_growth_budget(tmp_path, monkeypatch):
    path = write(tmp_path / "data")
    stream = Endless()
    monkeypatch.setattr(s, "_open_regular", lambda _: stream)
    assert list(s.read_jsonl(path, max_bytes=4096, max_line=1024)) == []
    assert stream.total == 4096
    # buffer size read_jsonl picks for these limits: (1024 + 1) // 4 = 256
    assert max(stream.sizes) <= 256
    assert len(stream.sizes) <= 4096 // 256 + 1
    assert stream.closed


def test_req114_buffering_caps_raw_reads(tmp_path, monkeypatch):
    calls = []
    streams = []

    class CountedFile(io.FileIO):
        def read(self, size):
            calls.append(size)
            return super().read(size)

    def fdopen(fd, mode, buffering):
        assert mode == "rb"
        assert buffering == 0
        stream = CountedFile(fd, mode)
        streams.append(stream)
        return stream

    monkeypatch.setattr(s.os, "fdopen", fdopen)
    path = write(codex_dir() / "large.jsonl", b"x" * (4 * 2**20))
    assert list(s.read_jsonl(path)) == []
    # Chunk reads, including EOF, rather than millions of single-byte syscalls.
    assert len(calls) <= 66
    assert max(calls) <= 65536
    calls.clear()
    assert lookup(tmp_path) is None
    assert len(calls) <= 18
    assert sum(calls) == 2**20 + 1
    assert all(stream.closed for stream in streams)


def test_req114_buffered_growth_budget_is_exact(tmp_path, monkeypatch):
    path = write(tmp_path / "data")
    stream = Endless()
    monkeypatch.setattr(s, "_open_regular", lambda _: stream)
    # Not a multiple of the buffer size: even read-ahead must respect the cap.
    assert list(s.read_jsonl(path, max_bytes=70001, max_line=1024)) == []
    assert stream.total == 70001
    left = 70001
    for size in stream.sizes:
        assert size <= min(65536, left)
        left -= size
    assert left == 0
    assert stream.closed


def test_req114_limited_reader_stops_at_budget():
    with io.BytesIO(b"{}\nextra") as stream:
        with io.BufferedReader(s._LimitedReader(stream, 3), 65536) as buffered:
            assert buffered.readline() == b"{}\n"
            assert buffered.read() == b""
        assert stream.tell() == 3


def fail(*args, **kwargs):
    raise OSError("unreadable")


@pytest.mark.parametrize("operation", ["lstat", "open", "fstat", "fdopen"])
def test_req114_open_errors_close_descriptor(tmp_path, monkeypatch, operation):
    path = write(tmp_path / "data")
    closed = []
    real_close = os.close

    def close(fd):
        closed.append(fd)
        real_close(fd)

    with monkeypatch.context() as patch:  # undone before any fixture teardown reads os.fstat
        patch.setattr(s.os, "close", close)
        patch.setattr(s.os, operation, fail)
        assert s._open_regular(path) is None
    assert len(closed) == (1 if operation in ("fstat", "fdopen") else 0)


def test_req114_open_checks_descriptor_and_flags(tmp_path, monkeypatch):
    path = write(tmp_path / "data")
    real_open = os.open
    opened = []

    def tracked_open(path, flags):
        opened.append(flags)
        return real_open(path, flags)

    with monkeypatch.context() as patch:  # undone before any fixture teardown reads os.fstat
        patch.setattr(s.os, "open", tracked_open)
        patch.setattr(s.os, "fstat", lambda _: SimpleNamespace(st_mode=stat.S_IFIFO))
        assert s._open_regular(path) is None
    assert opened == [
        os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    ]


def test_req114_reader_open_failure(tmp_path, monkeypatch):
    path = write(tmp_path / "data")
    monkeypatch.setattr(s, "_open_regular", lambda _: None)
    assert list(s.read_jsonl(path)) == []


def test_req114_read_errors(tmp_path, monkeypatch):
    path = write(codex_dir() / "data.jsonl")

    class Broken(io.BytesIO):
        read = fail

    streams = []

    def broken(_):
        stream = Broken()
        streams.append(stream)
        return stream

    monkeypatch.setattr(s, "_open_regular", broken)
    assert list(s.read_jsonl(path)) == []
    assert lookup(tmp_path) is None
    assert all(stream.closed for stream in streams)


def test_req114_reader_stops_at_eof(tmp_path):
    path = write(tmp_path / "empty")
    assert list(s.read_jsonl(path)) == []
    path.write_bytes(b"{}\n")
    assert list(s.read_jsonl(path)) == [{}]


def test_req114_open_cleanup_error(tmp_path, monkeypatch):
    path = write(tmp_path / "data")
    real_close = os.close

    def close_then_fail(fd):
        real_close(fd)
        raise OSError("close failed")

    monkeypatch.setattr(s.os, "fdopen", fail)
    monkeypatch.setattr(s.os, "close", close_then_fail)
    assert s._open_regular(path) is None


def test_req114_reader_close_error(tmp_path, monkeypatch):
    path = write(tmp_path / "data")

    class CloseError(io.BytesIO):
        def close(self):
            super().close()
            raise OSError("close failed")

    stream = CloseError(b"{}\n")
    monkeypatch.setattr(s, "_open_regular", lambda _: stream)
    assert list(s.read_jsonl(path)) == [{}]
    assert stream.closed


def test_req114_codex_scandir_iteration_error(tmp_path, monkeypatch):
    class Entries:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def __iter__(self):
            raise OSError("iteration failed")

    monkeypatch.setattr(s.os, "scandir", lambda _: Entries())
    assert lookup(tmp_path) is None


def test_req114_codex_scan_limit_across_dates(tmp_path, monkeypatch):
    logs = []
    monkeypatch.setattr(s.util, "log", logs.append)
    end = START + timedelta(days=1)
    for day in (START, end):
        for index in range(501):
            write(codex_dir(day) / f"{index}.jsonl", record())
    assert s.Codex().transcript(None, tmp_path, START, end) is None
    assert logs == ["codex transcript: too many session files"]


def test_req114_lookup_and_reader_do_not_write_or_open_other_paths(tmp_path, monkeypatch):
    claude = write(claude_path(tmp_path), b"{}\n")
    codex = write(codex_dir() / "a.jsonl", record())
    write(tmp_path / "unrelated.jsonl", record())
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    opened = []
    real_open = os.open

    def tracked_open(path, flags, *args, **kwargs):
        assert flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC) == 0
        opened.append(Path(path))
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(s.os, "open", tracked_open)
    assert s.ClaudeCode().transcript(SESSION, tmp_path, START, END) == claude
    assert lookup(tmp_path) == codex
    assert list(s.read_jsonl(claude)) == [{}]
    assert opened == [codex, claude]
    after = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert after == before


def transcript_rows(tmp_path, *rows):
    return write(
        tmp_path / "usage.jsonl",
        b"".join(json.dumps(row).encode() + b"\n" for row in rows),
    )


def assistant(ident="one", timestamp=START, model="claude", usage=None):
    return {
        "type": "assistant",
        "timestamp": timestamp.isoformat() if isinstance(timestamp, datetime) else timestamp,
        "message": {"id": ident, "model": model, "usage": usage},
    }


def cost_row(usage, cost=1.87):
    return {"type": "cost-state", "modelUsage": usage, "totalCostUSD": cost}


def token_row(usage):
    return {"payload": {"type": "token_count", "info": {"total_token_usage": usage}}}


def expected(input=0, cached_input=0, cache_write=0, output=0, models=None, cost_usd=None):
    return {
        "input": input,
        "cached_input": cached_input,
        "cache_write": cache_write,
        "output": output,
        "models": models or [],
        "cost_usd": cost_usd,
    }


def test_claude_cost_state_last_and_summed(tmp_path):
    path = transcript_rows(
        tmp_path,
        {"timestamp": START.isoformat().replace("+00:00", "Z")},
        cost_row({"old": {"inputTokens": 999}}),
        cost_row(
            {
                "z": {
                    "inputTokens": 1,
                    "cacheReadInputTokens": 2,
                    "cacheCreationInputTokens": 3,
                    "outputTokens": 4,
                },
                "a": {
                    "inputTokens": 5,
                    "cacheReadInputTokens": 6,
                    "cacheCreationInputTokens": 7,
                    "outputTokens": 8,
                },
            }
        ),
    )
    assert s.ClaudeCode().usage(path, START, END) == expected(6, 8, 10, 12, ["a", "z"], 1.87)


def test_claude_assistant_last_message_wins(tmp_path):
    path = transcript_rows(
        tmp_path,
        assistant(usage={"input_tokens": 999}),
        assistant("two", model="other", usage={"output_tokens": 7}),
        assistant(
            usage={
                "input_tokens": 1,
                "cache_read_input_tokens": 2,
                "cache_creation_input_tokens": 3,
                "output_tokens": 4,
            }
        ),
    )
    assert s.ClaudeCode().usage(path, START, END) == expected(1, 2, 3, 11, ["claude", "other"])


def test_claude_resumed_window_and_earliest_record(tmp_path):
    path = transcript_rows(
        tmp_path,
        assistant(usage={"input_tokens": 1}),
        {"timestamp": (START - timedelta(hours=1)).isoformat()},
        assistant("old", START - timedelta(seconds=6), usage={"input_tokens": 999}),
        assistant("late", END + timedelta(seconds=6), usage={"input_tokens": 999}),
        assistant("lower", START - timedelta(seconds=5), usage={"input_tokens": 2}),
        assistant("upper", END + timedelta(seconds=5), usage={"input_tokens": 3}),
        cost_row({"old": {"inputTokens": 999}}),
    )
    assert s.ClaudeCode().usage(path, START, END) == expected(6, models=["claude"])


@pytest.mark.parametrize("cached,input", [(3, 7), (20, 0)])
def test_codex_last_totals_and_model(tmp_path, cached, input):
    path = transcript_rows(
        tmp_path,
        token_row({"input_tokens": 999}),
        {"type": "turn_context", "payload": {"model": "old"}},
        {"type": "turn_context", "payload": {"model": "gpt"}},
        token_row({"input_tokens": 10, "cached_input_tokens": cached, "output_tokens": 4, "": 999}),
    )
    assert s.Codex().usage(path, START, END) == expected(input, cached, 0, 4, ["gpt"])


@pytest.mark.parametrize("value", [True, False, -1, 1.5, "2", None, [], {}])
def test_req114_invalid_counts(tmp_path, value):
    path = transcript_rows(tmp_path, cost_row({"m": {"inputTokens": value, "outputTokens": 0}}))
    assert s.ClaudeCode().usage(path, START, END) == expected(models=["m"], cost_usd=1.87)
    path = transcript_rows(tmp_path, token_row({"input_tokens": value, "output_tokens": 0}))
    assert s.Codex().usage(path, START, END) == expected()


@pytest.mark.parametrize(
    "value", ["1.87", True, False, -1, float("nan"), float("inf"), -float("inf"), 10**400, None, {}]
)
def test_req114_invalid_costs(tmp_path, value):
    path = transcript_rows(tmp_path, cost_row({"m": {"inputTokens": 1}}, value))
    assert s.ClaudeCode().usage(path, START, END) == expected(1, models=["m"])


@pytest.mark.parametrize("value", [0, 2, 1.87])
def test_valid_costs(tmp_path, value):
    path = transcript_rows(tmp_path, cost_row({"m": {"inputTokens": 0}}, value))
    result = s.ClaudeCode().usage(path, START, END)
    assert result == expected(models=["m"], cost_usd=float(value))
    assert type(result["cost_usd"]) is float


@pytest.mark.parametrize("timestamp", [None, [], 42, "invalid", "2026-10-17T12:00:00"])
def test_req114_invalid_timestamps(tmp_path, timestamp):
    path = transcript_rows(tmp_path, assistant(timestamp=timestamp, usage={"input_tokens": 1}))
    assert s.ClaudeCode().usage(path, START, END) is None
    # Invalid timestamps cannot make a standalone transcript into a resumed run.
    with path.open("ab") as stream:
        stream.write(json.dumps(cost_row({"m": {"inputTokens": 2}})).encode() + b"\n")
    assert s.ClaudeCode().usage(path, START, END) == expected(2, models=["m"], cost_usd=1.87)


@pytest.mark.parametrize("strategy", [s.ClaudeCode(), s.Codex()])
@pytest.mark.parametrize(
    "rows",
    [
        [],
        [None, [], "text", 1],
        [{}, {"message": "text", "payload": "text"}],
        [cost_row([])],
        [cost_row({"m": []})],
        [cost_row({"m": {"inputTokens": True}})],
        [token_row([])],
        [{"payload": {"type": "token_count", "info": []}}],
    ],
)
def test_req114_no_usable_counts(tmp_path, strategy, rows):
    path = transcript_rows(tmp_path, *rows)
    assert strategy.usage(path, START, END) is None


def test_req114_malformed_parts_and_identifiers(tmp_path):
    path = transcript_rows(
        tmp_path,
        {"type": "assistant", "timestamp": START.isoformat(), "message": "text"},
        assistant([], usage={"input_tokens": 999}),
        assistant("", usage={"input_tokens": 999}),
        assistant(usage={"input_tokens": 999}),
        assistant(usage="bad"),  # Even an unusable last duplicate supersedes its predecessor.
        assistant("valid", usage={"input_tokens": 3}),
    )
    with path.open("ab") as stream:
        stream.write(b"invalid JSON\n")
    assert s.ClaudeCode().usage(path, START, END) == expected(3, models=["claude"])
    path = transcript_rows(tmp_path, token_row({"output_tokens": 3}), {"payload": []})
    assert s.Codex().usage(path, START, END) == expected(output=3)


def test_req114_model_names(tmp_path):
    names = ["z" * 101, "<synthetic>"] + [f"m{i:02}" for i in range(12)]
    path = transcript_rows(tmp_path, cost_row({name: {"inputTokens": 1} for name in names}))
    assert s.ClaudeCode().usage(path, START, END) == expected(
        14, models=sorted(names[2:])[:10], cost_usd=1.87
    )
    for name, models in [("z" * 101, ["z" * 100]), ("<synthetic>", []), ([], []), (None, [])]:
        path = transcript_rows(
            tmp_path,
            token_row({"output_tokens": 1}),
            {"type": "turn_context", "payload": {"model": name}},
        )
        assert s.Codex().usage(path, START, END) == expected(output=1, models=models)


@pytest.mark.parametrize("strategy", [s.ClaudeCode(), s.Codex()])
def test_req114_usage_file_limit(tmp_path, monkeypatch, strategy):
    reader = s.read_jsonl
    monkeypatch.setattr(s, "read_jsonl", lambda path: reader(path, max_bytes=8))
    path = transcript_rows(
        tmp_path, cost_row({"m": {"inputTokens": 1}}), token_row({"input_tokens": 1})
    )
    assert strategy.usage(path, START, END) is None


def test_req114_usage_only_opens_transcript(tmp_path, monkeypatch):
    sentinel = write(tmp_path / "sentinel", b"untouched")
    path = transcript_rows(
        tmp_path,
        cost_row({"m": {"inputTokens": 1, "path": str(sentinel)}}, cost=0),
        {"path": str(sentinel), "command": "anything", "env": {"HOME": "anything"}},
    )
    opened = []
    real_open = os.open

    def tracked_open(path, flags):
        assert flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC) == 0
        opened.append(Path(path))
        return real_open(path, flags)

    monkeypatch.setattr(s.os, "open", tracked_open)
    assert s.ClaudeCode().usage(path, START, END) == expected(1, models=["m"], cost_usd=0.0)
    assert s.Codex().usage(path, START, END) is None
    assert opened == [path, path]
    assert sentinel.read_bytes() == b"untouched"


@pytest.mark.parametrize(
    "last",
    [
        {"payload": {"type": "token_count", "info": None}},
        token_row({}),
        token_row({"input_tokens": -1}),
    ],
)
def test_codex_last_unusable_total_supersedes_previous(tmp_path, last):
    path = transcript_rows(tmp_path, token_row({"input_tokens": 10}), last)
    assert s.Codex().usage(path, START, END) is None


def test_claude_cost_at_lower_boundary_and_truncated_unique_models(tmp_path):
    path = transcript_rows(
        tmp_path,
        {"timestamp": (START - timedelta(seconds=5)).isoformat()},
        cost_row({"x" * 100 + "a": {"inputTokens": 1}, "x" * 100 + "b": {"inputTokens": 2}}),
    )
    assert s.ClaudeCode().usage(path, START, END) == expected(3, models=["x" * 100], cost_usd=1.87)


@pytest.mark.parametrize("strategy", [s.ClaudeCode(), s.Codex()])
def test_req114_reader_records_are_checked(tmp_path, monkeypatch, strategy):
    # Defensive checks also keep an overridden reader from leaking non-dicts.
    monkeypatch.setattr(s, "read_jsonl", lambda _: iter([None, [], "text"]))
    assert strategy.usage(tmp_path / "unused", START, END) is None


@pytest.mark.parametrize("source", ["assistant", "cost-state", "codex"])
def test_req114_oversized_counts_remain_serializable(tmp_path, source):
    huge = int("9" * 4300)
    if source == "assistant":
        rows = [
            assistant(ident, usage={"input_tokens": 1, "output_tokens": huge})
            for ident in ("one", "two")
        ]
        strategy = s.ClaudeCode()
        wanted = expected(input=2, models=["claude"])
    elif source == "cost-state":
        rows = [cost_row({name: {"inputTokens": 1, "outputTokens": huge} for name in ("a", "b")})]
        strategy = s.ClaudeCode()
        wanted = expected(input=2, models=["a", "b"], cost_usd=1.87)
    else:
        rows = [token_row({"input_tokens": huge, "cached_input_tokens": huge, "output_tokens": 1})]
        strategy = s.Codex()
        wanted = expected(output=1)
    path = transcript_rows(tmp_path, *rows)
    result = strategy.usage(path, START, END)
    assert result == wanted
    cleaned = journal.clean_usage(result)
    assert cleaned == wanted
    assert json.loads(json.dumps(cleaned)) == wanted


@pytest.mark.parametrize(
    "value,accepted", [(10**15 - 1, True), (10**15, True), (10**15 + 1, False)]
)
def test_req114_count_upper_bound(tmp_path, value, accepted):
    path = transcript_rows(tmp_path, assistant(usage={"output_tokens": value}))
    assert s.ClaudeCode().usage(path, START, END) == (
        expected(output=value, models=["claude"]) if accepted else None
    )


@pytest.mark.parametrize("source", ["assistant", "cost-state"])
def test_req114_aggregate_counts_are_capped(tmp_path, source):
    # Every individual count is valid; only their sum exceeds the limit.
    if source == "assistant":
        rows = [
            assistant(ident, usage={"input_tokens": 10**15, "output_tokens": 1})
            for ident in ("one", "two", "three")
        ]
        wanted = expected(input=10**15, output=3, models=["claude"])
    else:
        rows = [
            cost_row({name: {"inputTokens": 10**15, "outputTokens": 1} for name in ("a", "b", "c")})
        ]
        wanted = expected(input=10**15, output=3, models=["a", "b", "c"], cost_usd=1.87)
    path = transcript_rows(tmp_path, *rows)
    result = s.ClaudeCode().usage(path, START, END)
    assert result == wanted
    assert json.loads(json.dumps(journal.clean_usage(result))) == wanted
