"""Show the AI's Markdown (headings, **bold**, lists, `code`, $math$) nicely in a Tk text box.

Everything that needs no window is plain functions, so it is easy to test: `unmath` turns
LaTeX into ordinary Unicode symbols, `parse_inline` and `parse_blocks` split the text, and
`write` puts it into a Text widget using the tags that `configure` sets up.
"""

import re

SYMBOLS = {
    "times": "×", "div": "÷", "cdot": "·", "pm": "±", "mp": "∓", "dots": "…", "ldots": "…",
    "cdots": "⋯", "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "ne": "≠", "neq": "≠",
    "approx": "≈", "equiv": "≡", "sim": "∼", "infty": "∞", "to": "→", "rightarrow": "→",
    "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐", "leftrightarrow": "↔",
    "Leftrightarrow": "⇔", "iff": "⇔", "implies": "⇒", "in": "∈", "notin": "∉",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇", "cup": "∪", "cap": "∩",
    "emptyset": "∅", "varnothing": "∅", "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬",
    "land": "∧", "wedge": "∧", "lor": "∨", "vee": "∨", "oplus": "⊕", "otimes": "⊗",
    "sum": "∑", "prod": "∏", "int": "∫", "partial": "∂", "nabla": "∇", "mid": "∣",
    "perp": "⊥", "angle": "∠", "circ": "∘", "bullet": "•", "ast": "∗", "star": "⋆",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε",
    "zeta": "ζ", "eta": "η", "theta": "θ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ",
    "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "chi": "χ",
    "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ",
    "Sigma": "Σ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "langle": "⟨", "rangle": "⟩",
    "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "ll": "≪", "gg": "≫",
    "pmod": "mod", "bmod": "mod", "quad": "  ", "qquad": "    ", "ldotp": ".",
}
BLACKBOARD = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "P": "ℙ"}
SUPER = str.maketrans("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ")
SUB = str.maketrans("0123456789+-=()aeoxn", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₙ")


def _braced(text: str, start: int):
    """('inside', index after the closing brace) of the {...} that begins at `start`."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start + 1 : i], i + 1
    return text[start + 1 :], len(text)


def _script(body: str, table, marker: str) -> str:
    if all(ord(c) in table for c in body):
        return body.translate(table)
    return f"{marker}({body})" if len(body) > 1 else f"{marker}{body}"


def unmath(text: str) -> str:
    """LaTeX-style math in plain Unicode: \\times -> ×, 2^{10} -> 2¹⁰, x_1 -> x₁."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            m = re.match(r"\\([A-Za-z]+)", text[i:])
            if not m:
                out.append(text[i + 1])  # \\{ \\} \\% and similar
                i += 2
                continue
            name = m.group(1)
            i += len(m.group(0))
            if name in ("frac", "dfrac", "tfrac") and i < n and text[i] == "{":
                top, i = _braced(text, i)
                bottom = ""
                if i < n and text[i] == "{":
                    bottom, i = _braced(text, i)
                out.append(f"({unmath(top)})/({unmath(bottom)})")
            elif name == "sqrt" and i < n and text[i] == "{":
                inner, i = _braced(text, i)
                out.append(f"√({unmath(inner)})")
            elif name in ("text", "mathrm", "mathbf", "mathit", "operatorname", "textbf", "mbox") and i < n and text[i] == "{":
                inner, i = _braced(text, i)
                out.append(unmath(inner))
            elif name == "mathbb" and i < n and text[i] == "{":
                inner, i = _braced(text, i)
                out.append(BLACKBOARD.get(inner, inner))
            elif name in ("left", "right"):
                continue
            else:
                out.append(SYMBOLS.get(name, name))
            continue
        if c in "^_" and i + 1 < n:
            table, marker = (SUPER, "^") if c == "^" else (SUB, "_")
            if text[i + 1] == "{":
                body, i = _braced(text, i + 1)
            else:
                body, i = text[i + 1], i + 2
            body = unmath(body)
            out.append(_script(body, table, marker))
            continue
        out.append(c)
        i += 1
    return "".join(out).replace("{", "").replace("}", "")


INLINE = re.compile(
    r"(\*\*(?P<b>.+?)\*\*|__(?P<b2>.+?)__|`(?P<c>[^`\n]+)`|"
    r"\$\$(?P<m1>.+?)\$\$|\$(?P<m2>[^$\n]+?)\$|\\\((?P<m3>.+?)\\\)|"
    r"(?<![\w*])\*(?P<i>[^*\s][^*\n]*?)\*(?![\w*]))",
    re.S,
)


def parse_inline(text: str, tags: tuple = ()) -> list[tuple[str, tuple]]:
    """[(text, tags), ...]: **bold**, *italic*, `code` and $math$ become tagged pieces."""
    pieces, pos = [], 0
    for found in INLINE.finditer(text):
        if found.start() > pos:
            pieces.append((text[pos : found.start()], tags))
        pos = found.end()
        if found.group("b") is not None or found.group("b2") is not None:
            inner = found.group("b") if found.group("b") is not None else found.group("b2")
            pieces += parse_inline(inner, tags + ("b",))
        elif found.group("c") is not None:
            pieces.append((found.group("c"), tags + ("code",)))
        elif found.group("i") is not None:
            pieces += parse_inline(found.group("i"), tags + ("i",))
        else:
            math = found.group("m1") or found.group("m2") or found.group("m3") or ""
            pieces += _math_pieces(math, tags)
    if pos < len(text):
        pieces.append((text[pos:], tags))
    return [p for p in pieces if p[0]]


def _math_pieces(math: str, tags: tuple):
    """Math may hold \\boldsymbol-like bold; keep it simple: Unicode text in the math tag."""
    return [(unmath(math.strip()), tags + ("math",))]


RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
HEADING = re.compile(r"^\s*(#{1,6})\s+(.*?)\s*#*\s*$")
BULLET = re.compile(r"^(\s*)[*+\-•]\s+(.*)$")
NUMBERED = re.compile(r"^(\s*)(\d+)[.)]\s+(.*)$")


def parse_blocks(markdown: str) -> list[tuple]:
    """Lines as ('rule',), ('heading', level, text), ('bullet', depth, text),
    ('number', depth, '3.', text), ('quote', text), ('code', text), ('text', text), ('blank',)."""
    blocks, in_code = [], False
    for line in markdown.replace("\r\n", "\n").split("\n"):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            blocks.append(("code", line))
        elif not line.strip():
            blocks.append(("blank",))
        elif RULE.match(line):
            blocks.append(("rule",))
        elif HEADING.match(line):
            m = HEADING.match(line)
            blocks.append(("heading", len(m.group(1)), m.group(2)))
        elif BULLET.match(line):
            m = BULLET.match(line)
            blocks.append(("bullet", len(m.group(1).replace("\t", "    ")) // 2, m.group(2)))
        elif NUMBERED.match(line):
            m = NUMBERED.match(line)
            blocks.append(("number", len(m.group(1).replace("\t", "    ")) // 2, m.group(2) + ".", m.group(3)))
        elif line.lstrip().startswith(">"):
            blocks.append(("quote", line.lstrip()[1:].strip()))
        else:
            blocks.append(("text", line.strip()))
    return blocks


BULLETS = ["•", "◦", "▪"]


def configure(text, palette: dict, base_font, bold_font_, big_font, mono_font, italic_font) -> None:
    """Create the tags used by `write` on a Text widget."""
    text.tag_configure("b", font=bold_font_)
    text.tag_configure("i", font=italic_font)
    text.tag_configure("code", font=mono_font, background=palette.get("select", "#444"))
    text.tag_configure("math", font=italic_font, foreground=palette.get("accent", palette["fg"]))
    text.tag_configure("h1", font=big_font, spacing1=12, spacing3=4)
    text.tag_configure("h2", font=bold_font_, spacing1=10, spacing3=3)
    text.tag_configure("h3", font=bold_font_, spacing1=6, spacing3=2)
    text.tag_configure("rule", foreground=palette["muted"], spacing1=4, spacing3=4)
    text.tag_configure("quote", foreground=palette["muted"], lmargin1=14, lmargin2=14)
    text.tag_configure("codeblock", font=mono_font, background=palette.get("select", "#444"), lmargin1=10, lmargin2=10)
    for depth in range(4):
        indent = 14 + depth * 18
        text.tag_configure(f"li{depth}", lmargin1=indent, lmargin2=indent + 14, spacing1=1)


def write(text, markdown: str, index: str = "end-1c", base: tuple = ()) -> None:
    """Insert Markdown at `index` (the box must be editable)."""

    def put(pieces):
        for piece, tags in pieces:
            text.insert(index, piece, tags)

    for block in parse_blocks(markdown):
        kind = block[0]
        if kind == "blank":
            text.insert(index, "\n", base)
        elif kind == "rule":
            text.insert(index, "─" * 36 + "\n", base + ("rule",))
        elif kind == "heading":
            tag = f"h{min(block[1], 3)}"
            put(parse_inline(block[2], base + (tag,)))
            text.insert(index, "\n", base + (tag,))
        elif kind == "bullet":
            depth = min(block[1], 3)
            mark = BULLETS[min(depth, 2)]
            line = (f"{mark} ", base + (f"li{depth}",))
            put([line] + parse_inline(block[2], base + (f"li{depth}",)))
            text.insert(index, "\n", base + (f"li{depth}",))
        elif kind == "number":
            depth = min(block[1], 3)
            put([(f"{block[2]} ", base + (f"li{depth}",))] + parse_inline(block[3], base + (f"li{depth}",)))
            text.insert(index, "\n", base + (f"li{depth}",))
        elif kind == "quote":
            put(parse_inline(block[1], base + ("quote",)))
            text.insert(index, "\n", base + ("quote",))
        elif kind == "code":
            text.insert(index, block[1] + "\n", base + ("codeblock",))
        else:
            put(parse_inline(block[1], base))
            text.insert(index, "\n", base)
