"""REQ-132 (c): the summary text is masked, then cut at the limit with the note (kinds, approval).

The end-to-end case `test_req132_c_a_long_summary_with_escapes_is_cleaned_and_cut_everywhere`
shows the same two steps on the real path (comment, `orch pending`, notification).
"""

from __future__ import annotations

from beads_orch.app.kinds import summary
from beads_orch.core import approval as core_approval

NOTE = f"\n[cut by orch at {core_approval.SUMMARY_MAX} characters]"


def _summary_text(raw: str) -> str:
    """What kinds.summarize stores for an agent summary `raw` (clean first, then cut)."""
    return summary._cut(core_approval.clean(raw), core_approval.SUMMARY_MAX, NOTE)


def test_req132_c_bidi_zero_width_nul_and_cr_are_masked():
    raw = "pre‮ fix​ mid\r\nnul\x00end\tTab\x7f\x9b!"
    assert core_approval.clean(raw) == "pre? fix? mid\nnul?end Tab??!"


def test_req132_c_the_limit_itself_is_not_cut_and_one_over_gets_the_note():
    limit = core_approval.SUMMARY_MAX
    assert _summary_text("y" * limit) == "y" * limit
    assert _summary_text("y" * (limit + 1)) == "y" * limit + NOTE


def test_req132_c_a_cut_in_the_middle_of_masked_text_is_still_clean():
    assert _summary_text("‮" * 5000) == "?" * core_approval.SUMMARY_MAX + NOTE
