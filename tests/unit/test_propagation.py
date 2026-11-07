"""The pure carry policy (ADR-0145 Decision 1)."""

from __future__ import annotations

import pytest

from beads_orch.services.propagation import (
    ARCHIVE,
    BUG_BATCH_EPIC,
    CHANGE_TICKET,
    PLAN,
    PLANNED,
    PROPOSE,
    RESOLUTION,
    TEST_DEBT,
    Carry,
    Parent,
    Source,
    carry,
    raised,
)


def mark(i: str, kind: str = "ticket") -> dict[str, object]:
    return {"db": "app", "kind": kind, "id": i, "since": "t"}


@pytest.mark.parametrize(
    ("role", "parent", "sources", "expected"),
    [
        (
            CHANGE_TICKET,
            Parent("p"),
            [Source("a", 3), Source("b", 1, "true")],
            Carry(1, "set", False, None, "b"),
        ),
        (CHANGE_TICKET, Parent("p"), [Source("a")], Carry(2, "set", False, None, None)),
        (PROPOSE, Parent("c", 3), [], Carry(2, "set", False, None, None)),
        (PLAN, Parent("c", 0), [], Carry(0, "set", False, None, None)),
        (PLANNED, Parent("c", 1), [], Carry(1, "raise", False, None, None)),
        (PLANNED, Parent("c", "x"), [], Carry(None, "raise", False, None, None)),
        *[
            (r, Parent("c", merge=(3, [1, 4], False)), [], Carry(1, "set", True, None, None))
            for r in (ARCHIVE, TEST_DEBT, RESOLUTION)
        ],
        (ARCHIVE, Parent("c", merge=(3, [], True)), [], Carry(0, "set", True, None, None)),
        (
            BUG_BATCH_EPIC,
            Parent("b"),
            [Source("m1", 4), Source("m2", 2, "true"), Source("m3", 0, "true")],
            Carry(0, "set", False, None, "m2"),
        ),
    ],
)
def test_req669_policy_table(role, parent, sources, expected):
    assert carry(role, parent, sources) == expected


def test_req669_p1_candidate():
    got = carry(CHANGE_TICKET, Parent("p"), [Source("a", 1), Source("b", 3)])
    assert got.priority == 1
    assert carry(PROPOSE, Parent("c", 1), []).priority == 1


def test_req669_never_lowered():
    assert carry(PLAN, Parent("c", 3), []).priority == 1
    assert raised(1, 3) is None
    assert raised(3, 1) == 1
    assert raised(None, 2) == 2
    assert raised("x", 2) == 2
    assert raised(1, None) is None


@pytest.mark.parametrize("bad", [True, "1", 5, -1, None])
def test_req669_unusable_priorities_ignored(bad):
    assert carry(CHANGE_TICKET, Parent("p"), [Source("a", bad)]).priority == 2
    assert carry(CHANGE_TICKET, Parent("p"), [Source("a", bad), Source("b", 3)]).priority == 3
    assert carry(PROPOSE, Parent("c", bad), []).priority == 2
    assert carry(PLANNED, Parent("c", bad), []).priority is None


def test_req670_expedited_candidate():
    marks = [mark("app-1"), mark("app-3"), mark("app-2")]
    srcs = [Source("app-3"), Source("app-2")]
    got = carry(CHANGE_TICKET, Parent("p"), srcs, marks, db="app", target="app-9")
    assert got.expedite == "app-3"
    marks.append(mark("app-9"))
    assert carry(CHANGE_TICKET, Parent("p"), srcs, marks, db="app", target="app-9").expedite is None
    # change marks, other dbs and malformed marks do not count
    other = [mark("app-3", "change"), {"db": "x", "kind": "ticket", "id": "app-3", "since": "t"}]
    other.append({"db": "app", "kind": "ticket", "id": "app-3"})
    assert carry(CHANGE_TICKET, Parent("p"), srcs, other, db="app").expedite is None


def test_req671_flagged_candidate():
    srcs = [Source("a"), Source("b", release="true"), Source("c", release="true")]
    assert carry(CHANGE_TICKET, Parent("p"), srcs).release == "b"
    for bad in ("True", True, "yes", None):
        assert carry(CHANGE_TICKET, Parent("p"), [Source("a", release=bad)]).release is None
    assert carry(CHANGE_TICKET, Parent("p"), []).release is None


def test_unknown_role():
    with pytest.raises(ValueError):
        carry("nope", Parent(None), [])


@pytest.mark.parametrize("bad", [True, False, "1", 5, -1, 1.0, None, [1], {}])
def test_req669_untrusted_priority_values_never_reach_a_write(bad):
    for role in (CHANGE_TICKET, BUG_BATCH_EPIC):
        got = carry(role, Parent("p"), [Source("a", bad)])
        assert got.priority == 2
    assert carry(PLANNED, Parent("c", bad), []).priority is None
    assert carry(ARCHIVE, Parent("c", merge=(bad, [bad], False)), []).priority in (None, 2)
    assert raised(bad, 1) == 1  # an unusable current priority never blocks a valid rise


@pytest.mark.parametrize("role", [CHANGE_TICKET, PROPOSE, PLAN, PLANNED, BUG_BATCH_EPIC])
@pytest.mark.parametrize("wanted", [0, 1, 2, 3, 4])
def test_req669_a_target_at_p0_stays_p0(role, wanted):
    assert raised(0, wanted) is None


@pytest.mark.parametrize("role", [ARCHIVE, TEST_DEBT, RESOLUTION])
def test_req669_merge_role_target_at_p0_stays_p0_when_source_lowered(role):
    high = carry(role, Parent("c", merge=(0, [0], False)), []).priority
    low = carry(role, Parent("c", merge=(3, [4], False)), []).priority
    assert high == 0
    assert raised(high, low) is None
    assert raised(1, low) is None


def test_req669_a_source_lowered_later_does_not_lower_the_target():
    first = carry(CHANGE_TICKET, Parent("p"), [Source("a", 1)]).priority
    later = carry(CHANGE_TICKET, Parent("p"), [Source("a", 4)]).priority
    assert (first, later) == (1, 4)
    assert raised(first, later) is None


@pytest.mark.parametrize("bad", ["True", " true", "true ", "TRUE", "yes", "1", True, 1, None, ""])
def test_req671_only_the_exact_string_true_carries(bad):
    for role in (CHANGE_TICKET, BUG_BATCH_EPIC):
        assert carry(role, Parent("p"), [Source("a", release=bad)]).release is None


@pytest.mark.parametrize("bad", ["True", " true", "yes", "false", "1", None])
def test_req671_source_rows_with_untrusted_metadata_carry_no_flag(bad):
    from beads_orch.app.propagation import source_of

    row = {"priority": 2, "metadata": {"release_after_merge": bad}}
    assert source_of(row, "a").release is None
    assert source_of(None, "a") == Source("a", None, None)
    assert source_of({"priority": "1", "metadata": "{not json"}, "a").release is None
