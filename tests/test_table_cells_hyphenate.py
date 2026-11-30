"""A word too wide for its table cell is split by syllable, with a hyphen.

`overflow-wrap: break-word` alone cut such words at whatever letter hit the
cell edge, with no hyphen ("Complementació|n", "Coordinac|ión"). The cells
now hyphenate in the document's language and keep the letter cut only as a
last resort; a word that fits the cell is never hyphenated.

Each check is also run against the old behaviour (re-created with
``RenderOptions.css``) to prove it can fail.
"""

from __future__ import annotations

import io
import re

import pytest

pytest.importorskip("weasyprint")
pypdf = pytest.importorskip("pypdf")

from pdfgen_juanipis import HtmlRenderer, RenderOptions  # noqa: E402

#: Wider than a seventh of the text width at the body-table font size.
LONG_WORDS = ("Interinstitucionalidad", "Corresponsabilidad", "Descentralización")
#: Each fits its cell, but not next to the word before it.
FITTING_WORDS = ("inmediata", "oportuna", "estructural")

#: The cell CSS before the fix: break at any letter, never hyphenate.
OLD_CELLS = ".pdfgen-table th, .pdfgen-table td { hyphens: manual; }"
#: Hyphenation without the limit zone: fills lines by splitting words that fit.
GREEDY_CELLS = ".pdfgen-table th, .pdfgen-table td { hyphenate-limit-zone: 0; }"

HYPHENS = "-\u2010\u00ad"


#: A compact data grid (wide label column) and a body table (prose in a grid).
VARIANTS = ("", "body-table")


#: Columns of short words that crowd the line. Since 0.2.4 a column is as
#: wide as its longest word whenever the line has room, so the long words
#: only hyphenate when the table really has more words than width. The
#: compact grid is set smaller and, with many columns, with tighter
#: padding: it takes more crowding to run out of width.
CROWD = {
    "": ["Uno dos", "Tres", "Cuatro", "Cinco", "Seis", "Siete"],
    "body-table": ["Uno dos", "Tres", "Cuatro", "Cinco"],
}


def _html(variant: str) -> str:
    cells = ["Fila"] + list(LONG_WORDS) + [
        "Atención inmediata",
        "Respuesta oportuna",
        "Ajuste estructural",
        "Sí",
    ] + CROWD[variant]
    # A header too wide for its column is hyphenated like a cell.
    head = "".join(f"<th>{LONG_WORDS[1] if i == 1 else f'C{i}'}</th>"
                   for i in range(len(cells)))
    row = "".join(f"<td>{c}</td>" for c in cells)
    return (f'<h2>Sección</h2><p>Texto.</p><table class="{variant}"><thead><tr>{head}</tr></thead>'
            f"<tbody><tr>{row}</tr></tbody></table>")


def _text(variant: str, css: str | None = None) -> str:
    data = HtmlRenderer(options=RenderOptions(language="es-CO", css=css)).render_bytes(_html(variant))
    reader = pypdf.PdfReader(io.BytesIO(data))
    return " ".join(page.extract_text() for page in reader.pages)


def _breaks(word: str, text: str) -> list[str]:
    """How ``word`` is broken across lines wherever it is printed: the end
    of every line it spans but the last (``[]`` when printed whole)."""
    gap = rf"[{HYPHENS}]?\s+"
    pattern = f"(?:{gap})?".join(re.escape(ch) for ch in word)
    found = []
    for match in re.finditer(pattern, text):
        found.extend(match.group(0).split()[:-1])
    return found


def _cut_without_hyphen(text: str) -> list[str]:
    return [b for w in LONG_WORDS for b in _breaks(w, text) if b[-1] not in HYPHENS]


def _hyphenated(text: str, words) -> list[str]:
    return [b for w in words for b in _breaks(w, text) if b[-1] in HYPHENS]


@pytest.fixture(scope="module", params=VARIANTS, ids=["grid", "body"])
def variant(request) -> str:
    return request.param


@pytest.fixture(scope="module")
def text(variant) -> str:
    return _text(variant)


def test_a_long_word_is_split_with_a_hyphen(text):
    assert {w for w in LONG_WORDS if _hyphenated(text, [w])} == set(LONG_WORDS)


def test_a_long_word_is_never_cut_without_a_hyphen(text):
    assert _cut_without_hyphen(text) == []


def test_a_word_that_fits_its_cell_is_not_split(text):
    for word in FITTING_WORDS + ("Sí",):
        assert word in text
    assert _hyphenated(text, FITTING_WORDS) == []


def test_the_old_cells_cut_words_without_a_hyphen(variant):
    """The check above catches the defect it was written for."""
    old = _text(variant, css=OLD_CELLS)
    assert _cut_without_hyphen(old)
    assert _hyphenated(old, LONG_WORDS) == []


def test_greedy_hyphenation_would_split_words_that_fit(variant):
    """Without the limit zone, the fitting-word check fails."""
    assert _hyphenated(_text(variant, css=GREEDY_CELLS), FITTING_WORDS)


def test_a_regional_tag_hyphenates_with_its_language_dictionary():
    html = HtmlRenderer(options=RenderOptions(language="es-CO")).build_html("<p>x</p>")
    assert '<html lang="es">' in html
    pyphen = pytest.importorskip("pyphen")
    assert pyphen.language_fallback("es-CO") == "es"
    assert pyphen.Pyphen(lang="es").inserted("Complementación") == "Com-ple-men-ta-ción"
