"""REQ-110 (a): one_line makes untrusted text one printable line of at most n characters."""

from __future__ import annotations

from beads_orch.core.text import one_line


def test_req110_escape_sequence_and_second_line():
    assert one_line("a\x1b[2Jb\nsecond") == "a?[2Jb"


def test_req110_osc_sequence_has_no_control_bytes():
    out = one_line("\x1b]52;c;cm0gLXJm\x07x")
    assert "\x1b" not in out and "\x07" not in out
    assert out.endswith("x")


def test_req110_unicode_line_separator_ends_the_line():
    assert one_line("x y") == "x"


def test_req110_bidi_override_is_replaced():
    assert one_line("‮evil").startswith("?")


def test_req110_cut_to_80_characters():
    assert one_line("a" * 200) == "a" * 80


def test_req110_custom_length():
    assert one_line("abcdef", 3) == "abc"


def test_req110_none_is_empty():
    assert one_line(None) == ""


def test_req110_empty_and_newline_only():
    assert one_line("") == ""
    assert one_line("\n\nx") == ""


def test_req110_carriage_return_and_del():
    out = one_line("a\rb\x7fc")
    assert out == "a"  # splitlines treats \r as a line end
    assert one_line("b\x7fc") == "b?c"


def test_req110_non_string_values_are_printable():
    assert one_line(["a\x1b", 1]).isprintable()
    assert one_line(12345) == "12345"
    assert one_line({"k": "\x1b"}).isprintable()


def test_req110_output_never_has_control_characters():
    nasty = "".join(chr(i) for i in range(0x20)) + "\x7f\x80\x9b  ‮​"
    for cut in range(len(nasty) + 1):
        out = one_line(nasty[cut:])
        assert out.isprintable()
