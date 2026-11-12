"""Boundary budget service: data types and parse (ADR-0170, REQ-733)."""

from __future__ import annotations

import pytest

from beads_orch.services import boundaries as b


def entry(**over: str) -> str:
    keys = {"module": '"a.b"', "owner": '"a.c"', "names": '["_x"]', "reason": '"r"'}
    keys.update(over)
    return 'roots = ["src"]\n[[allow]]\n' + "".join(f"{k} = {v}\n" for k, v in keys.items())


ENTRY = entry()


def test_parse_reads_a_budget():
    assert b.parse(ENTRY) == b.Budget(("src",), (b.Allow("a.b", "a.c", ("_x",), "r"),))


def test_req733_unknown_key():
    with pytest.raises(ValueError, match=r"allow\[0\]\.ticket"):
        b.parse(ENTRY + 'ticket = "t-1"\n')


@pytest.mark.parametrize("name", ["plan", "__version__", "__x"])
def test_req733_public_name_in_an_entry(name):
    with pytest.raises(ValueError, match=r"allow\[0\]\.names"):
        b.parse(entry(names=f'["{name}"]'))


def test_req733_pair_twice():
    text = ENTRY + ENTRY.split("\n", 1)[1]
    with pytest.raises(ValueError, match=r"allow\[1\].*a\.b.*a\.c"):
        b.parse(text)


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ('roots = "src"\n', "roots"),
        ("roots = []\n", "roots"),
        ('roots = ["../x"]\n', "roots"),
        ('roots = ["-x"]\n', "roots"),
        ("roots = [" + ", ".join(f'"r{i}"' for i in range(21)) + "]\n", "roots"),
        ('roots = ["' + "a" * 301 + '"]\n', "roots"),
        (entry(reason='"""a\nb"""'), r"allow\[0\]\.reason"),
        (entry(module='"a..b"'), r"allow\[0\]\.module"),
        (entry(names="[]"), r"allow\[0\]\.names"),
        ('roots = ["src"]\nextra = 1\n', "extra"),
        ("roots = [", "TOML"),
    ],
)
def test_req733_wrong_values(text, key):
    with pytest.raises(ValueError, match=key):
        b.parse(text)


def test_req733_empty_reason_parses():
    assert b.parse(entry(reason='""')).allows[0].reason == ""


def test_req734_new_stale_and_reason():
    budget = b.parse(entry(names='["_a", "_b"]'))
    used = [b.Crossing("a.b", "a.c", "_a"), b.Crossing("a.b", "a.c", "_c")]
    got = b.check(used, budget)
    assert [(v.kind, v.name) for v in got] == [("new", "_c"), ("stale", "_b")]
    for v in got:
        assert "a.b" in v.message and "a.c" in v.message and str(v.name) in v.message
    empty = b.parse(entry(reason='""'))
    assert [v.kind for v in b.check([b.Crossing("a.b", "a.c", "_x")], empty)] == ["reason"]


def test_check_reports_a_duplicate_allowed_name_once():
    budget = b.parse(entry(names='["_x", "_x"]'))
    assert [(v.kind, v.name) for v in b.check([], budget)] == [("stale", "_x")]


def test_by_owner_orders_most_crossed_first():
    found = b.Found(
        frozenset(
            [b.Crossing("m1", "z", "_a"), b.Crossing("m2", "y", "_a"), b.Crossing("m2", "y", "_b")]
        ),
        (),
    )
    assert b.by_owner(found) == [
        ("y", 2, [("m2", "_a"), ("m2", "_b")]),
        ("z", 1, [("m1", "_a")]),
    ]
