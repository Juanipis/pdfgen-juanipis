"""Table typography shared by the PDF parser and the Word exporter.

A printed table has three decisions the markup does not spell out, and
both exporters must take them the same way:

1. **Which columns are numeric.** Read from the CONTENT, never from a
   header word: a column whose non-empty cells are all numbers (with the
   document language's thousands and decimal marks, a sign, a percent) is
   numeric. Numbers align right with tabular figures, so units sit under
   units and the decimal marks line up; text aligns left.
2. **How wide each column is.** A column is never narrower than its
   longest word (a word wider than its cell is hyphenated, which in a
   header like «Horizonte» or a cell like «inmediata» is a defect the
   reader sees), and a numeric column is never narrower than its widest
   number (a figure is never broken across lines).
3. **Which rows close a block.** A row the producer marks as a total or a
   subtotal (``<tr class="total">`` / ``<tr class="subtotal">``) is drawn
   with a rule above it and in bold. The role is DECLARED by the producer;
   nothing here guesses it from the label's words.

Widths are estimated from per-character advance widths of a humanist sans
(the bundled families are metric-compatible with Calibri or close to it),
padded by a safety margin. The estimate only has to be good enough to
place floors: the browser engine still wraps the text.
"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, List, Optional, Sequence, Tuple

# ────────────────────────── row roles ────────────────────────────────────

#: Classes a producer puts on a ``<tr>`` to say what the row IS.
ROW_ROLES: Tuple[str, ...] = ("total", "subtotal")


def row_role(tr: Any) -> str:
    """``"total"``, ``"subtotal"`` or ``""`` for a ``<tr>`` element."""
    classes = str(getattr(tr, "attrib", {}).get("class") or "").split()
    for role in ROW_ROLES:
        if role in classes:
            return role
    return ""


# ────────────────────────── text normalisation ───────────────────────────

#: ASCII whitespace only. ``str.split()`` also splits on the no-break
#: space, which is exactly what a producer writes to keep «(< 5 años)»
#: on one line; collapsing it into a plain space undid that.
_ASCII_WS_RE = re.compile(r"[ \t\r\n\f\v]+")


def squash(text: Any) -> str:
    """Collapse runs of ASCII whitespace; keep no-break spaces."""
    return _ASCII_WS_RE.sub(" ", str(text or "")).strip()


# ────────────────────────── numbers ──────────────────────────────────────

#: Languages that group thousands with a comma and mark decimals with a
#: point. The library's default (``es-CO``) groups with a point.
_COMMA_GROUPING = frozenset({"en", "ja", "zh", "ko", "he", "th", "hi", "ms", "fil", "tl"})
#: Languages that group thousands with a (narrow) space.
_SPACE_GROUPING = frozenset({
    "fr", "ru", "pl", "cs", "sk", "sv", "fi", "nb", "nn", "no", "uk",
    "hu", "bg", "et", "lv", "lt", "kk",
})

_SPACES = "    "


def number_separators(language: Optional[str]) -> Tuple[str, str]:
    """``(thousands marks, decimal mark)`` of a BCP 47 language tag."""
    base = str(language or "es").split("-")[0].split("_")[0].lower()
    if base in _COMMA_GROUPING:
        return ",", "."
    if base in _SPACE_GROUPING:
        return _SPACES, ","
    return ".", ","


def _number_re(language: Optional[str]) -> "re.Pattern[str]":
    thousands, decimal = number_separators(language)
    group = "[" + re.escape(thousands) + "]"
    dec = re.escape(decimal)
    sign = r"[+\-−±]?"
    body = rf"(?:\d{{1,3}}(?:{group}\d{{3}})+|\d+)(?:{dec}\d+)?"
    unit = rf"(?:[{_SPACES}]?%)?"
    return re.compile(rf"^{sign}\s?{body}{unit}$")


_NUMBER_CACHE: dict = {}


def is_number(text: Any, language: Optional[str] = None) -> bool:
    """Is ``text`` one number in the language's own notation?"""
    key = number_separators(language)
    pattern = _NUMBER_CACHE.get(key)
    if pattern is None:
        pattern = _NUMBER_CACHE[key] = _number_re(language)
    return bool(pattern.match(squash(text)))


#: A cell that stands for an absent value: a dash, or one or two short
#: words without a digit («n. d.», «sin dato»). It neither makes a column
#: numeric nor stops it from being one.
def is_placeholder(text: Any) -> bool:
    value = squash(text)
    if not value:
        return True
    if any(ch.isdigit() for ch in value):
        return False
    return len(value) <= 12 and len(value.split()) <= 2


def numeric_columns(
    rows: Sequence[Sequence[Any]],
    *,
    language: Optional[str] = None,
    header_rows: int = 1,
) -> List[bool]:
    """Which columns of ``rows`` hold numbers, judged from the body cells.

    A column is numeric when at least one body cell is a number, numbers
    are at least half of its non-empty cells, and every other non-empty
    cell is a placeholder for an absent value.
    """
    count = max((len(row) for row in rows), default=0)
    body = list(rows[header_rows:])
    flags: List[bool] = []
    for j in range(count):
        cells = [squash(row[j]) for row in body if j < len(row)]
        filled = [c for c in cells if c]
        numbers = [c for c in filled if is_number(c, language)]
        others = [c for c in filled if not is_number(c, language)]
        flags.append(
            bool(numbers)
            and len(numbers) * 2 >= len(filled)
            and all(is_placeholder(c) for c in others)
        )
    return flags


# ────────────────────────── text widths ──────────────────────────────────

#: Advance widths in em of Carlito, the bundled body family (metric-
#: compatible with Calibri), regular and bold, read from the font files.
#: A character not listed takes the width of its base letter (accents),
#: or of an average letter.
_REGULAR_EM = dict(zip(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .,:;()-%/+<=>[]'!?\xa0\u202f–—−&*#$",
    (
     0.479, 0.525, 0.423, 0.525, 0.498, 0.305, 0.471, 0.525, 0.229, 0.239, 0.455, 0.229, 0.799,
     0.525, 0.527, 0.525, 0.525, 0.349, 0.391, 0.335, 0.525, 0.452, 0.715, 0.433, 0.453, 0.395,
     0.579, 0.544, 0.533, 0.615, 0.488, 0.459, 0.631, 0.623, 0.252, 0.319, 0.52, 0.42, 0.855,
     0.646, 0.662, 0.517, 0.673, 0.543, 0.459, 0.487, 0.642, 0.567, 0.89, 0.519, 0.487, 0.468,
     0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.226, 0.252, 0.25,
     0.268, 0.268, 0.303, 0.303, 0.306, 0.715, 0.386, 0.498, 0.498, 0.498, 0.498, 0.307, 0.307,
     0.221, 0.326, 0.463, 0.226, 0.226, 0.498, 0.905, 0.498, 0.682, 0.498, 0.498, 0.507,
    ),
    strict=True,
))
_BOLD_EM = dict(zip(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .,:;()-%/+<=>[]'!?\xa0\u202f–—−&*#$",
    (
     0.494, 0.537, 0.418, 0.537, 0.503, 0.316, 0.474, 0.537, 0.246, 0.255, 0.48, 0.246, 0.813,
     0.537, 0.538, 0.537, 0.537, 0.355, 0.399, 0.347, 0.537, 0.473, 0.745, 0.459, 0.474, 0.397,
     0.606, 0.561, 0.529, 0.63, 0.488, 0.459, 0.637, 0.631, 0.267, 0.331, 0.547, 0.423, 0.874,
     0.659, 0.676, 0.532, 0.686, 0.563, 0.473, 0.495, 0.653, 0.591, 0.906, 0.551, 0.52, 0.478,
     0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.507, 0.226, 0.267, 0.258,
     0.276, 0.276, 0.312, 0.312, 0.306, 0.729, 0.43, 0.498, 0.498, 0.498, 0.498, 0.325, 0.325,
     0.233, 0.326, 0.463, 0.226, 0.226, 0.498, 0.905, 0.498, 0.705, 0.498, 0.498, 0.507,
    ),
    strict=True,
))
_FALLBACK_EM = 0.52
#: Estimates are rounded up: a floor a hair too wide costs nothing, one a
#: hair too narrow hyphenates the word it exists to protect.
_SAFETY = 1.03


def _char_em(ch: str, table: dict) -> float:
    if ch in table:
        return table[ch]
    base = unicodedata.normalize("NFD", ch)[:1]
    if base in table:
        return table[base]
    return _FALLBACK_EM


def text_width_pt(text: Any, size_pt: float, *, bold: bool = False) -> float:
    """Estimated printed width of ``text`` on one line, in points."""
    value = squash(text)
    if not value:
        return 0.0
    table = _BOLD_EM if bold else _REGULAR_EM
    em = sum(_char_em(ch, table) for ch in value)
    return em * size_pt * _SAFETY


def longest_word_pt(text: Any, size_pt: float, *, bold: bool = False) -> float:
    """Width of the widest unbreakable run of ``text`` (no-break spaces join)."""
    words = [w for w in re.split(r"[ \t\r\n\f\v]+", squash(text)) if w]
    return max((text_width_pt(w, size_pt, bold=bold) for w in words), default=0.0)


def wrapped_lines(text: Any, width_pt: float, size_pt: float, *, bold: bool = False) -> int:
    """Lines ``text`` takes in a box ``width_pt`` wide, breaking at spaces."""
    words = [w for w in re.split(r"[ \t\r\n\f\v]+", squash(text)) if w]
    if not words:
        return 1
    space = (_BOLD_EM if bold else _REGULAR_EM)[" "] * size_pt * _SAFETY
    lines, current = 1, 0.0
    for word in words:
        w = text_width_pt(word, size_pt, bold=bold)
        if current and current + space + w > width_pt:
            lines += 1
            current = w
        else:
            current = current + space + w if current else w
    return lines


def width_for_lines(
    text: Any, max_lines: int, size_pt: float, *, bold: bool = False, floor: float = 0.0,
) -> float:
    """Narrowest box (content width, points) that sets ``text`` in at most
    ``max_lines`` lines, never below ``floor``."""
    full = text_width_pt(text, size_pt, bold=bold)
    width = max(floor, longest_word_pt(text, size_pt, bold=bold))
    while width < full and wrapped_lines(text, width, size_pt, bold=bold) > max_lines:
        width += 1.0
    return min(max(width, floor), max(full, floor))


# ────────────────────────── column widths ────────────────────────────────

#: Horizontal padding + rules of a cell (``padding: … 4pt``, 0.6pt rules).
CELL_PAD_PT = 9.5
#: Gap between the two blocks of a table laid out side by side.
SPLIT_GAP_PT = 14.0


def _column(rows: Sequence[Sequence[Any]], j: int) -> List[str]:
    return [squash(row[j]) if j < len(row) else "" for row in rows]


def column_floors(
    rows: Sequence[Sequence[Any]],
    numeric: Sequence[bool],
    *,
    font_size_pt: float,
    header_rows: int = 1,
    cell_pad_pt: float = CELL_PAD_PT,
) -> List[float]:
    """Narrowest width each column may take, in points.

    The longest word of every cell (bold in the header), and for a numeric
    column its widest number whole.
    """
    count = max((len(row) for row in rows), default=0)
    floors: List[float] = []
    for j in range(count):
        cells = _column(rows, j)
        word = max(
            (longest_word_pt(c, font_size_pt, bold=i < header_rows) for i, c in enumerate(cells)),
            default=0.0,
        )
        if j < len(numeric) and numeric[j]:
            word = max([word] + [text_width_pt(c, font_size_pt) for c in cells[header_rows:]])
        floors.append(word + cell_pad_pt)
    return floors


def _one_line_widths(
    rows: Sequence[Sequence[Any]], *, font_size_pt: float, header_rows: int,
    cell_pad_pt: float = CELL_PAD_PT,
) -> List[float]:
    count = max((len(row) for row in rows), default=0)
    return [
        max(
            (text_width_pt(c, font_size_pt, bold=i < header_rows)
             for i, c in enumerate(_column(rows, j))),
            default=0.0,
        ) + cell_pad_pt
        for j in range(count)
    ]


def _fit(floors: List[float], total: float) -> Optional[List[float]]:
    """``floors`` brought down to ``total`` when they do not fit, else ``None``.

    The width is taken from the WIDEST floors first (a common cap): their
    long words will be hyphenated either way, while scaling every column
    would hyphenate the short words that fit too.
    """
    need = sum(floors)
    if need <= total or need <= 0:
        return None
    ordered = sorted(floors)
    rest = total
    cap = 0.0
    for i, value in enumerate(ordered):
        left = len(ordered) - i
        if value * left >= rest:
            cap = rest / left
            break
        rest -= value
    else:  # pragma: no cover - need > total guarantees a break
        cap = ordered[-1]
    return [min(f, cap) for f in floors]


def body_widths_pt(
    rows: Sequence[Sequence[Any]],
    *,
    total_width_pt: float,
    font_size_pt: float = 8.5,
    numeric: Optional[Sequence[bool]] = None,
    language: Optional[str] = None,
    header_rows: int = 1,
) -> List[float]:
    """Column widths of a body table (prose in a grid), in points.

    Every column starts at its floor (:func:`column_floors`). The rest of
    the line goes to the columns whose text still wraps, weighted by the
    square root of their longest cell so one long cell cannot squeeze the
    others, and never past the width the column needs to print its
    longest cell on one line. Whatever is left after that goes to the text
    columns, in proportion to their widths (a body table spans the text
    column, and a stretched numeric column pulls its figures away from
    their labels).
    """
    count = max((len(row) for row in rows), default=0)
    if not count:
        return []
    if numeric is None:
        numeric = numeric_columns(rows, language=language, header_rows=header_rows)
    floors = column_floors(rows, numeric, font_size_pt=font_size_pt, header_rows=header_rows)
    fitted = _fit(floors, total_width_pt)
    if fitted is not None:
        return fitted
    natural = _one_line_widths(rows, font_size_pt=font_size_pt, header_rows=header_rows)
    caps = [max(f, n) for f, n in zip(floors, natural, strict=True)]
    # A numeric column stops growing once its header sits on two lines:
    # past that, the width only pulls its figures away from their labels.
    for j in range(count):
        if numeric[j]:
            header = " ".join(_column(rows, j)[:header_rows])
            caps[j] = max(
                floors[j],
                width_for_lines(header, 2, font_size_pt, bold=True) + CELL_PAD_PT,
            )
    weights = []
    for j in range(count):
        # A numeric column's header wraps happily over its figures: its
        # claim on the spare width comes from the figures, not the header.
        source = _column(rows, j)[header_rows:] if numeric[j] else _column(rows, j)
        longest = max((len(c) for c in source), default=0)
        weights.append(math.sqrt(max(12, min(360, longest))))
    widths = list(floors)

    def share(spare: float, limits: List[float]) -> float:
        """Hand ``spare`` to the columns below ``limits`` by weight."""
        for _ in range(count + 1):
            open_cols = [j for j in range(count) if widths[j] < limits[j] - 0.01]
            if spare <= 0.01 or not open_cols:
                break
            weight = sum(weights[j] for j in open_cols)
            handed = 0.0
            for j in open_cols:
                give = min(spare * weights[j] / weight, limits[j] - widths[j])
                widths[j] += give
                handed += give
            spare -= handed
        return spare

    spare = share(total_width_pt - sum(widths), caps)
    # Room left: a numeric header may then sit on one line.
    spare = share(spare, [max(c, n) if numeric[j] else c
                          for j, (c, n) in enumerate(zip(caps, natural, strict=True))])
    if spare > 0.01:
        # Every column prints on one line and there is width to spare. It
        # goes to the TEXT columns: a right-aligned figure in a stretched
        # column drifts away from the label it belongs to.
        takers = [j for j in range(count) if not numeric[j]] or list(range(count))
        current = sum(widths[j] for j in takers)
        for j in takers:
            widths[j] += spare * widths[j] / current
    return widths


def _raise_to_level(floors: Sequence[float], total: float) -> List[float]:
    """``max(floor, L)`` per column with the level ``L`` that fills ``total``:
    the narrowest columns grow first, so value columns end up as even as
    their floors allow. Floors that do not fit are returned as they are."""
    widths = list(floors)
    if not widths or sum(widths) >= total:
        return widths
    low, high = 0.0, total
    for _ in range(60):
        level = (low + high) / 2
        if sum(max(w, level) for w in widths) > total:
            high = level
        else:
            low = level
    return [max(w, low) for w in widths]


#: A grid with this many columns or more is set with tighter cell padding
#: (report.css ``.pdfgen-table.is-dense``).
DENSE_COLUMNS = 7
DENSE_CELL_PAD_PT = 6.5


def reference_widths_pt(
    rows: Sequence[Sequence[Any]],
    *,
    total_width_pt: float,
    font_size_pt: float = 8.0,
    numeric: Optional[Sequence[bool]] = None,
    language: Optional[str] = None,
    header_rows: int = 1,
    fill: bool = False,
) -> Tuple[List[float], float]:
    """``(column widths, table width)`` of a compact data grid, in points.

    The first (label) column is as wide as nine in ten of its labels need
    on one line (the longest name may wrap), within a cap; the value
    columns start at their floor and the narrowest grow first, so they end
    up as even as their content allows. A grid of three columns or fewer
    is not stretched across the page: it is as wide as its content
    (``fill`` stretches it to ``total_width_pt``, which is what a block
    laid out side by side with its twin needs).
    """
    count = max((len(row) for row in rows), default=0)
    if not count:
        return [], total_width_pt
    if numeric is None:
        numeric = numeric_columns(rows, language=language, header_rows=header_rows)
    pad = DENSE_CELL_PAD_PT if count >= DENSE_COLUMNS else CELL_PAD_PT
    floors = column_floors(
        rows, numeric, font_size_pt=font_size_pt, header_rows=header_rows, cell_pad_pt=pad,
    )
    natural = _one_line_widths(
        rows, font_size_pt=font_size_pt, header_rows=header_rows, cell_pad_pt=pad,
    )
    headers = [squash(rows[0][j]) if rows and j < len(rows[0]) else "" for j in range(count)]

    if count <= 3:
        label = min(natural[0], max(floors[0], 0.45 * total_width_pt))
        # A value column is as wide as its header needs to sit on two
        # lines (a narrow column stacked «Puntaje del / IVANI (0 a / 100)»).
        values = [
            min(
                max(
                    floors[j],
                    width_for_lines(headers[j], 2, font_size_pt, bold=True) + pad,
                    48.0,
                ),
                max(floors[j], 0.3 * total_width_pt),
            )
            for j in range(1, count)
        ]
        widths = [max(label, floors[0])] + values
        fitted = _fit(widths, total_width_pt)
        if fitted is not None:
            return fitted, total_width_pt
        table = sum(widths)
        if fill and table < total_width_pt:
            widths[0] += total_width_pt - table
            table = total_width_pt
        return widths, table

    fitted = _fit(floors, total_width_pt)
    if fitted is not None:
        return fitted, total_width_pt
    labels = sorted(
        text_width_pt(c, font_size_pt) + pad for c in _column(rows, 0)[header_rows:] if c
    )
    typical = labels[min(len(labels) - 1, int(0.9 * len(labels)))] if labels else floors[0]
    value_floor = sum(floors[1:])
    label = min(typical, 0.30 * total_width_pt)
    label = max(floors[0], min(label, total_width_pt - value_floor))
    values = _raise_to_level(floors[1:], total_width_pt - label)
    return [label] + values, total_width_pt


# ────────────────────────── height estimate ──────────────────────────────


def estimated_height_pt(
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    font_size_pt: float,
    line_height: float,
    row_padding_pt: float,
    header_rows: int = 1,
) -> float:
    """Rough printed height of a grid: lines per row from the widths."""
    total = 0.0
    for i, row in enumerate(rows):
        lines = 1
        for j, cell in enumerate(row):
            if j >= len(widths):
                break
            room = max(1.0, widths[j] - CELL_PAD_PT)
            text = text_width_pt(cell, font_size_pt, bold=i < header_rows)
            # Lines break at words, not at the exact edge: 15% slack.
            lines = max(lines, math.ceil(text * 1.15 / room) if text else 1)
        total += lines * font_size_pt * line_height + row_padding_pt
    return total


def row_heights_pt(
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    font_size_pt: float,
    line_height: float,
    row_padding_pt: float,
) -> List[float]:
    """Estimated height of each body row (no header), in points."""
    return [
        estimated_height_pt(
            [row], widths, font_size_pt=font_size_pt, line_height=line_height,
            row_padding_pt=row_padding_pt, header_rows=0,
        )
        for row in rows
    ]


def pair_blocks(heights: Sequence[float], *, budget_pt: float) -> List[List[List[int]]]:
    """Row indices in pairs of blocks laid side by side.

    Blocks are filled in reading order up to ``budget_pt`` of rows each and
    paired left/right; the last pair is balanced so its two blocks end at
    the same height (one block never sits beside an empty twin).
    """
    blocks: List[List[int]] = []
    current: List[int] = []
    height = 0.0
    for index, value in enumerate(heights):
        if current and height + value > budget_pt:
            blocks.append(current)
            current, height = [], 0.0
        current.append(index)
        height += value
    if current:
        blocks.append(current)
    if not blocks:
        return []
    pairs = [blocks[i:i + 2] for i in range(0, len(blocks), 2)]
    last = [i for block in pairs[-1] for i in block]
    cut = (len(last) + 1) // 2
    pairs[-1] = [last[:cut], last[cut:]] if len(last) > 1 else [last]
    return pairs


def split_rows(items: Sequence[Any], *, lead: int = 2, tail: int = 2) -> List[Tuple[str, List[Any]]]:
    """``[(group, rows)]``: the first and last rows grouped so a page break
    never leaves fewer than ``lead`` rows at the start of a table or
    ``tail`` rows at its end."""
    rows = list(items)
    if len(rows) < lead + tail:
        return [("rows", rows)]
    groups: List[Tuple[str, List[Any]]] = [("lead", rows[:lead])]
    middle = rows[lead:len(rows) - tail]
    if middle:
        groups.append(("rows", middle))
    groups.append(("tail", rows[len(rows) - tail:]))
    return groups


__all__ = [
    "CELL_PAD_PT",
    "DENSE_COLUMNS",
    "DENSE_CELL_PAD_PT",
    "ROW_ROLES",
    "SPLIT_GAP_PT",
    "body_widths_pt",
    "column_floors",
    "estimated_height_pt",
    "is_number",
    "is_placeholder",
    "longest_word_pt",
    "number_separators",
    "numeric_columns",
    "pair_blocks",
    "row_heights_pt",
    "reference_widths_pt",
    "row_role",
    "split_rows",
    "squash",
    "text_width_pt",
    "width_for_lines",
    "wrapped_lines",
]
