import tkinter as tk

import pytest

from studykit import richtext


def test_math_becomes_plain_symbols():
    assert richtext.unmath(r"1 \times 2^{10} + x_1 \le \frac{a}{b}") == "1 × 2¹⁰ + x₁ ≤ (a)/(b)"
    assert richtext.unmath(r"10^0, 10^1, \dots") == "10⁰, 10¹, …"
    assert richtext.unmath(r"13 \div 2 = 6") == "13 ÷ 2 = 6"
    assert richtext.unmath(r"\mathbb{R} \subseteq \sqrt{2}") == "ℝ ⊆ √(2)"
    assert richtext.unmath("x^{ab}") == "x^(ab)"  # no superscript letters for these


def test_inline_bold_code_and_math():
    pieces = richtext.parse_inline("Uses **bold $2^3$** and `x`")
    assert ("bold ", ("b",)) in pieces
    assert ("2³", ("b", "math")) in pieces
    assert ("x", ("code",)) in pieces
    assert richtext.parse_inline("2 * 3 * 4") == [("2 * 3 * 4", ())]


def test_blocks():
    blocks = richtext.parse_blocks("### Hi\n* a\n   * b\n---\n1. x\n```\ncode\n```\n> q")
    assert blocks == [
        ("heading", 3, "Hi"),
        ("bullet", 0, "a"),
        ("bullet", 1, "b"),
        ("rule",),
        ("number", 0, "1.", "x"),
        ("code", "code"),
        ("quote", "q"),
    ]


def test_write_into_a_text_box():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    try:
        box = tk.Text(root)
        richtext.configure(box, {"fg": "#fff", "muted": "#888", "select": "#444"}, None, None, None, None, None)
        richtext.write(box, "## Title\n* **one** $x_2$\n---")
        text = box.get("1.0", "end")
        assert "Title" in text and "• one x₂" in text and "─" in text
        assert "**" not in text and "$" not in text
    finally:
        root.destroy()
