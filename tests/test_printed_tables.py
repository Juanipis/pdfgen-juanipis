"""Tables that read well printed (0.2.4).

Each behaviour is checked on the PDF's own text layer, and each check is
also run against the previous behaviour (re-created with
``RenderOptions.css`` or by swapping the parser's helper) to prove it can
fail:

- numbers align right with tabular figures, header included, and the
  columns are recognised from their content in the document's notation;
- a short body table is never split, and a long one never leaves a single
  row at the top or the foot of a page;
- a column is never narrower than its longest word;
- a declared total / subtotal row is bold with a rule above it;
- a long grid of three columns or fewer is printed in two blocks side by
  side;
- a table's source note is never split across pages;
- a no-break space a producer put in a header survives the parser.
"""

from __future__ import annotations

import io
import math
import re
from typing import Dict, List, Tuple

import pytest

pytest.importorskip("weasyprint")
pypdf = pytest.importorskip("pypdf")

from lxml import html as lxml_html  # noqa: E402

import pdfgen_juanipis.pdf.parsing as parsing  # noqa: E402
from pdfgen_juanipis import HtmlRenderer, RenderOptions  # noqa: E402
from pdfgen_juanipis.pdf.parsing import HtmlParser  # noqa: E402
from pdfgen_juanipis.tables import (  # noqa: E402
    CELL_PAD_PT,
    is_number,
    longest_word_pt,
    numeric_columns,
    reference_widths_pt,
    text_width_pt,
)


# ────────────────────────── helpers ──────────────────────────────────────


def _pdf(html: str, css: str | None = None) -> bytes:
    return HtmlRenderer(options=RenderOptions(language="es-CO", css=css)).render_bytes(html)


def _pages(data: bytes) -> List[str]:
    reader = pypdf.PdfReader(io.BytesIO(data))
    return [page.extract_text() for page in reader.pages]


def _lines(data: bytes, page: int = 0) -> List[Tuple[float, List[float], str, List[str]]]:
    """``(y, [x of each text run], text, [font of each run])`` per printed
    line of ``page``. WeasyPrint shows each cell's text as its own run, so
    on a table row the x list holds one start per cell."""
    reader = pypdf.PdfReader(io.BytesIO(data))
    starts: Dict[float, List[float]] = {}
    texts: Dict[float, List[str]] = {}
    fonts: Dict[float, List[str]] = {}

    def before(op, args, cm, tm):
        if op in (b"Tj", b"TJ"):
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            y = round(tm[4] * cm[1] + tm[5] * cm[3] + cm[5], 1)
            starts.setdefault(y, []).append(x)

    def visit(text, cm, tm, font, size):
        if not text.strip():
            return
        y = round(tm[4] * cm[1] + tm[5] * cm[3] + cm[5], 1)
        texts.setdefault(y, []).append(text)
        fonts.setdefault(y, []).append(str((font or {}).get("/BaseFont", "")))

    reader.pages[page].extract_text(visitor_operand_before=before, visitor_text=visit)
    return [
        (y, starts[y], " ".join(" ".join(texts.get(y, [])).split()), fonts.get(y, []))
        for y in sorted(starts, reverse=True)
    ]


def _line(lines, first_word: str):
    for y, xs, text, fonts in lines:
        if text.split()[:1] == [first_word]:
            return y, xs, text, fonts
    raise AssertionError(f"no printed line starts with {first_word!r}: {[t for _y, _x, t, _f in lines]}")


# ────────────────────────── T1: numbers to the right ─────────────────────

NUMBERS_TABLE = (
    '<h2>Sección</h2><table class="{cls}"><thead><tr>'
    "<th>Grupo</th><th>Valor</th><th>Nota</th></tr></thead><tbody>"
    "<tr><td>Uno</td><td>1.234,5</td><td>alto</td></tr>"
    "<tr><td>Dos</td><td>56</td><td>bajo</td></tr>"
    "<tr><td>Tres</td><td>−7,25 %</td><td>medio</td></tr>"
    "</tbody></table>"
)

#: The cells before 0.2.4: body cells left, grid cells centred.
OLD_ALIGNMENT = (
    ".pdfgen-table th.num, .pdfgen-table td.num {text-align: center}"
    ".pdfgen-table.is-body th.num, .pdfgen-table.is-body td.num {text-align: left}"
)


@pytest.mark.parametrize("cls", ["body-table", ""], ids=["body", "grid"])
def test_numbers_align_right_header_included(cls):
    size = 8.5 if cls else 8.0
    lines = _lines(_pdf(NUMBERS_TABLE.format(cls=cls)))
    starts = {label: _line(lines, label)[1][1] for label in ("Uno", "Dos", "Tres")}
    ends = {
        "Uno": starts["Uno"] + text_width_pt("1.234,5", size) / 1.03,
        "Dos": starts["Dos"] + text_width_pt("56", size) / 1.03,
        "Tres": starts["Tres"] + text_width_pt("−7,25 %", size) / 1.03,
    }
    header = _line(lines, "Grupo")[1][1] + text_width_pt("Valor", size, bold=True) / 1.03
    # The right edges line up (within the estimate's error); the starts do not.
    assert max(ends.values()) - min(ends.values()) < 1.5, ends
    assert abs(header - ends["Uno"]) < 1.5, (header, ends)
    assert starts["Dos"] - starts["Uno"] > 10


@pytest.mark.parametrize("cls", ["body-table", ""], ids=["body", "grid"])
def test_the_old_alignment_fails_the_check(cls):
    lines = _lines(_pdf(NUMBERS_TABLE.format(cls=cls), css=OLD_ALIGNMENT))
    starts = [_line(lines, label)[1][1] for label in ("Uno", "Dos")]
    # Left or centred: the long and the short number do not share a right edge.
    size = 8.5 if cls else 8.0
    ends = [starts[0] + text_width_pt("1.234,5", size) / 1.03, starts[1] + text_width_pt("56", size) / 1.03]
    assert abs(ends[0] - ends[1]) > 3


def test_numeric_cells_use_tabular_figures():
    html = HtmlRenderer(options=RenderOptions(language="es-CO")).build_html(NUMBERS_TABLE.format(cls="body-table"))
    assert '<td class="num">1.234,5</td>' in html
    assert '<th class="col-num num">Valor</th>' in html
    from pdfgen_juanipis.pdf.renderer import STYLESHEET

    css = STYLESHEET.read_text(encoding="utf-8")
    rule = re.search(r"\.pdfgen-table td\.num,[^{]*\{([^}]*)\}", css).group(1)
    assert "text-align: right" in rule and "tabular-nums" in rule


class TestNumbersAreReadFromTheContent:
    def test_the_document_language_decides_the_notation(self):
        assert is_number("1.234,5", "es-CO") and not is_number("1.234,5", "en-US")
        assert is_number("1,234.5", "en-US") and not is_number("1,234.5", "es-CO")
        assert is_number("12,5 %", "es") and is_number("−3", "es") and is_number("+0,7", "es")
        assert not is_number("0-6", "es") and not is_number("2018-2022", "es")

    def test_a_column_is_numeric_by_its_cells_not_its_header(self):
        rows = [["Indicador", "Año", "Valor (%)", "Frente al país", "Meta"],
                ["Acueducto", "2018", "31,7", "peor", "—"],
                ["Alcantarillado", "2018", "5,5", "peor", "40,0"]]
        assert numeric_columns(rows, language="es-CO") == [False, True, True, False, True]

    def test_a_column_of_words_with_one_number_is_not_numeric(self):
        rows = [["Acción", "Horizonte"], ["Uno", "0-6"], ["Dos", "6"], ["Tres", "más de 18"]]
        assert numeric_columns(rows, language="es-CO") == [False, False]


# ────────────────────────── T2: no stranded rows ─────────────────────────


def _filler(n: int) -> str:
    return "".join(f"<p>Párrafo de relleno número {i} para empujar la tabla.</p>" for i in range(n))


def _table(rows: int, cls: str = "body-table", caption: str = "") -> str:
    body = "".join(f"<tr><td>fila{i:02d}</td><td>{i * 37}</td><td>texto de la fila</td></tr>"
                   for i in range(1, rows + 1))
    note = f'<div class="table-caption">{caption}</div>' if caption else ""
    return (f'<table class="{cls}"><caption>Tabla 1. Prueba</caption><thead><tr>'
            f"<th>Fila</th><th>Valor</th><th>Texto</th></tr></thead><tbody>{body}</tbody></table>{note}")


def _rows_per_page(data: bytes, rows: int) -> List[int]:
    counts = []
    for text in _pages(data):
        found = set(re.findall(r"fila(\d\d)", text))
        counts.append(len([r for r in found if 1 <= int(r) <= rows]))
    return [c for c in counts if c]


#: Paragraph counts that bring a table to the foot of the first page.
FILLERS = range(26, 37)

#: The breaking rules before 0.2.4: every body table may break anywhere.
OLD_BREAKS = (
    ".table-wrap.wrap-keep {page-break-inside: auto; break-inside: auto}"
    ".pdfgen-table tbody.rows-lead, .pdfgen-table tbody.rows-tail"
    " {page-break-inside: auto; break-inside: auto}"
)


def _segments(rows: int, css: str | None = None) -> List[List[int]]:
    return [
        _rows_per_page(_pdf("<h2>S</h2>" + _filler(n) + _table(rows), css=css), rows)
        for n in FILLERS
    ]


def test_a_short_body_table_is_never_split():
    for segments in _segments(6):
        assert segments == [6], segments


def test_the_old_breaks_split_a_short_table():
    assert any(len(s) > 1 for s in _segments(6, css=OLD_BREAKS))


def test_a_long_table_never_opens_or_closes_a_page_with_one_row():
    for segments in _segments(14):
        assert sum(segments) == 14
        assert min(segments) >= 2, segments


def test_the_old_breaks_strand_a_single_row():
    assert any(min(s) == 1 for s in _segments(14, css=OLD_BREAKS))


def test_the_table_note_is_never_split():
    # A long note under a long table, at the positions where the previous
    # stylesheet let it run onto the next page.
    note = " ".join(
        f"Fuente parte{i:02d}: una nota de fuente larga que ocupa varias líneas al pie de la tabla."
        for i in range(12)
    )

    def pages_with_note(n: int, css: str | None = None) -> int:
        data = _pdf("<h2>S</h2>" + _filler(n) + _table(30, caption=note), css=css)
        return sum(1 for text in _pages(data) if re.search(r"parte\d\d", text))

    old = ".table-caption {page-break-inside: auto !important; break-inside: auto !important}"
    assert [pages_with_note(n) for n in range(0, 4)] == [1, 1, 1, 1]
    assert any(pages_with_note(n, css=old) > 1 for n in range(0, 4))


# ────────────────────────── T3/T4: column widths ─────────────────────────


def _old_body_widths(rows, *, total_width_pt, **_kw):
    """Column widths before 0.2.4: square root of the longest cell, no floor."""
    count = max(len(r) for r in rows)
    weights = [math.sqrt(max(12, min(360, max(len(str(r[i])) for r in rows if i < len(r)))))
               for i in range(count)]
    return [w / sum(weights) * total_width_pt for w in weights]


PLAN = (
    '<h2>S</h2><table class="body-table"><thead><tr><th>Acción</th><th>Tipo</th>'
    "<th>Horizonte (meses)</th><th>Lidera</th><th>Concurre (en qué)</th><th>Cómo se mide el avance</th>"
    "<th>Alcance territorial</th></tr></thead><tbody><tr>"
    "<td>Activar rutas de atención nutricional y seguimiento de niñas y niños en necesidad</td>"
    "<td>Atención inmediata</td><td>0-6</td>"
    "<td>Entidades administradoras de planes de beneficios (EAPB) y su red de instituciones prestadoras</td>"
    "<td>Secretaría departamental de salud: coordinación de rutas</td>"
    "<td>Seguimiento de niñas y niños en necesidad</td>"
    "<td>El municipio con más niñas y niños en necesidad del departamento</td></tr></tbody></table>"
)
HYPHENS = "-‐­"


def _hyphenated_words(text: str) -> List[str]:
    return re.findall(rf"(\w+)[{HYPHENS}]\n", text)


def test_no_word_is_split_when_the_line_has_room():
    assert _hyphenated_words(_pages(_pdf(PLAN))[0]) == []


def test_the_old_widths_split_words_that_fit(monkeypatch):
    monkeypatch.setattr(parsing, "body_widths_pt", _old_body_widths)
    assert _hyphenated_words(_pages(_pdf(PLAN))[0])


def test_every_column_is_at_least_as_wide_as_its_longest_word():
    block = HtmlParser().table_block(lxml_html.fromstring(PLAN.split("</h2>")[1]))["table"]
    header = [block["dep_header"], *block["headers"]]
    cells = [[r["dep"], *r["vals"]] for r in block["rows"]]
    for j, width in enumerate(block["column_widths"]):
        need = max([longest_word_pt(header[j], 8.5, bold=True)] +
                   [longest_word_pt(row[j], 8.5) for row in cells])
        assert width >= need + CELL_PAD_PT - 0.01, (header[j], width, need)


def test_a_narrow_grid_takes_the_width_it_needs():
    rows = [["Departamento", "Puntaje del índice (0 a 100)"]] + [[f"Dep {i}", f"{i},5"] for i in range(10)]
    widths, table = reference_widths_pt(rows, total_width_pt=442.0, font_size_pt=8.0)
    assert table < 0.6 * 442.0
    # The label column follows its labels, not a constant of 120pt.
    assert widths[0] < 120.0


# ────────────────────────── T5: totals ───────────────────────────────────

TOTALS = (
    '<h2>S</h2><table class="body-table"><thead><tr><th>Grupo</th><th>Participación (%)</th></tr></thead>'
    "<tbody><tr><td>Alfa</td><td>58,9</td></tr><tr><td>Beta</td><td>28,1</td></tr>"
    '<tr class="subtotal"><td>Alfa + Beta</td><td>87,0</td></tr>'
    '<tr><td>Gama</td><td>13,0</td></tr><tr class="total"><td>Todos</td><td>100,0</td></tr>'
    "</tbody></table>"
)


def _bold(data: bytes, start: str) -> bool:
    """Is the printed row that starts with ``start`` set in bold?"""
    for _y, _xs, text, fonts in _lines(data):
        if text.startswith(start):
            return all("Bold" in f for f in fonts)
    raise AssertionError(f"no row starts with {start!r}")


def test_a_declared_total_and_subtotal_print_bold():
    data = _pdf(TOTALS)
    assert _bold(data, "Todos") and _bold(data, "Alfa + Beta")
    assert not _bold(data, "Alfa 58") and not _bold(data, "Beta") and not _bold(data, "Gama")


def test_without_the_role_rule_they_print_regular():
    old = ".pdfgen-table tr.row-total td, .pdfgen-table tr.row-subtotal td {font-weight: 400 !important}"
    assert not _bold(_pdf(TOTALS, css=old), "Todos")


def test_the_role_is_read_from_the_row_class_and_drawn_with_a_rule():
    html = HtmlRenderer(options=RenderOptions(language="es-CO")).build_html(TOTALS)
    assert '<tr class="row-total">' in html and '<tr class="row-subtotal">' in html
    from pdfgen_juanipis.pdf.renderer import STYLESHEET

    css = STYLESHEET.read_text(encoding="utf-8")
    assert re.search(r"tr\.row-total td\s*\{[^}]*border-top:", css)
    assert re.search(r"tr\.row-subtotal td\s*\{[^}]*border-top:", css)


def test_a_row_is_never_a_total_by_its_words():
    markup = TOTALS.split("</h2>")[1].replace(' class="total"', "")
    rows = HtmlParser().table_block(lxml_html.fromstring(markup))["table"]["rows"]
    assert [r["role"] for r in rows] == ["", "", "subtotal", "", ""]


# ────────────────────────── T8: long narrow grids ────────────────────────


def _annex(rows: int) -> str:
    body = "".join(f"<tr><td>Municipio {i:03d}</td><td>{i * 13}</td><td>{i},5</td></tr>"
                   for i in range(1, rows + 1))
    return ("<h2>Anexo</h2><table><thead><tr><th>Municipio</th><th>Personas</th>"
            f"<th>Puntaje (0 a 100)</th></tr></thead><tbody>{body}</tbody></table>")


def _side_by_side(data: bytes) -> bool:
    """Two rows of the grid printed on one line: the blocks sit side by side."""
    reader = pypdf.PdfReader(io.BytesIO(data))
    return any(
        len(re.findall(r"Municipio \d{3}", text)) == 2
        for page in range(len(reader.pages))
        for _y, _x, text, _f in _lines(data, page)
    )


def test_a_long_narrow_grid_prints_in_two_blocks_side_by_side(monkeypatch):
    data = _pdf(_annex(125))
    assert _side_by_side(data)
    monkeypatch.setattr(parsing, "SPLIT_MIN_ROWS", 10_000)
    single = _pdf(_annex(125))
    assert not _side_by_side(single)
    assert len(_pages(data)) < len(_pages(single))


def test_every_row_is_printed_once_in_the_blocks():
    text = " ".join(_pages(_pdf(_annex(125))))
    assert sorted(set(re.findall(r"Municipio (\d{3})", text))) == [f"{i:03d}" for i in range(1, 126)]


# ────────────────────────── no-break spaces in headers ───────────────────

NBSP_HEADER = (
    '<h2>S</h2><table><thead><tr><th>Departamento</th><th>Casos 2025 (&lt; 5 años)</th>'
    "<th>Casos 2026 (&lt; 5 años)</th></tr></thead><tbody>"
    "<tr><td>Uno</td><td>12</td><td>13</td></tr></tbody></table>"
)


def test_the_parser_keeps_the_no_break_space_of_a_header():
    block = HtmlParser().table_block(lxml_html.fromstring(NBSP_HEADER.split("</h2>")[1]))["table"]
    assert block["headers"][0] == "Casos 2025 (< 5 años)"


def test_the_parenthesis_prints_on_one_line():
    text = _pages(_pdf(NBSP_HEADER))[0]
    assert "(< 5 años)" in text.replace(" ", " ")


# ────────────────────────── the Word file says the same ──────────────────


def test_word_aligns_numbers_right_and_marks_the_total(tmp_path):
    docx = pytest.importorskip("docx")
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn

    from pdfgen_juanipis.docx_export import DocxRenderer

    out = DocxRenderer(options=RenderOptions(language="es-CO")).render(TOTALS, tmp_path / "t.docx")
    table = docx.Document(str(out.output_path)).tables[0]
    rows = {row.cells[0].text: row for row in table.rows}
    assert rows["Alfa"].cells[1].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.RIGHT
    assert rows["Alfa"].cells[0].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.LEFT
    assert rows["Grupo"].cells[1].paragraphs[0].alignment == WD_ALIGN_PARAGRAPH.RIGHT
    total = rows["Todos"].cells[1]
    assert all(run.bold for run in total.paragraphs[0].runs)
    assert total._tc.tcPr.find(qn("w:tcBorders")).find(qn("w:top")) is not None
    assert not any(run.bold for run in rows["Gama"].cells[1].paragraphs[0].runs)
    assert rows["Gama"].cells[1]._tc.tcPr is None or rows["Gama"].cells[1]._tc.tcPr.find(qn("w:tcBorders")) is None
