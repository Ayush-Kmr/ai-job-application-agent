"""Make a resume fill its page: centre the text area so the top and bottom margins match, enlarge the bullet text while
it still fits, then spread what is left between the sections. Only spacing commands are added after \\begin{document}; the preamble and every word stay.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

from pypdf import PdfReader

BEGIN, END = "\\begin{document}", "\\end{document}"
MAX_SIZE, MAX_LEADING, STEPS = 10.0, 1.28, 16  # bullets never grow past the 10pt body text
BOTTOM = 5  # points added below the last line, like the space many templates leave above the name
# Templates that zero \headsep after loading geometry end up with the name at the paper's edge and a gap at the bottom
CENTRE = ("\\setlength{\\topmargin}{\\dimexpr(\\paperheight-\\textheight)/2-1in-\\voffset-\\headheight-\\headsep\\relax}\n")
LINE = 12.5  # rough height of one bullet line, to tell the writer how much is missing
_BULLET_FONT = re.compile(r"\\newcommand\{\\bulletfont\}\{\s*\\fontsize\{([\d.]+)\}\{([\d.]+)\}")
_NEXT_JOB = re.compile(r"(\\resumeItemListEnd\s*(?:%.*\s*)*)(\\resumeSubheading\b)")  # its heading would touch the last point
logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # it warns about fonts it doesn't need to read


def bottom_gap(pdf: Path) -> float | None:
    """Points between the last line of text and the bottom edge of the last page."""
    if not pdf.exists():
        return None
    ys: list[float] = []

    def visit(text, cm, tm, *_):
        if text.strip():
            ys.append(tm[4] * cm[1] + tm[5] * cm[3] + cm[5])

    PdfReader(str(pdf)).pages[-1].extract_text(visitor_text=visit)
    return min(ys) if ys else None


def _arrange(tex: str, step: int, stretch: bool) -> str:
    head, body = tex.split(BEGIN, 1)
    body, tail = body.rsplit(END, 1)
    font = ""
    if m := _BULLET_FONT.search(head):
        size, lead = float(m[1]), float(m[2])
        ratio, s = lead / size, step / STEPS
        size += max(0.0, MAX_SIZE - size) * s
        ratio += max(0.0, MAX_LEADING - ratio) * s
        font = f"\\renewcommand{{\\bulletfont}}{{\\fontsize{{{size:.2f}}}{{{size * ratio:.2f}}}\\selectfont}}\n"
    body = _NEXT_JOB.sub(r"\1\\vspace{4pt}\n\2", body)
    if stretch:
        body = re.sub(r"(?m)^([ \t]*\\section\*?\{)", r"\\vfill\n\1", body)
    return f"{head}{BEGIN}\n{CENTRE}{font}{body.rstrip()}\n\\vspace*{{{BOTTOM}pt}}\n{END}{tail}"


def fill_page(tex: str, out_pdf: Path, compiler, max_pages: int = 1) -> tuple[str, int, float]:
    """(document as compiled to out_pdf, pages, points that only stretching could fill). Too long: returned unchanged."""
    pages = compiler(tex, out_pdf)
    if pages != max_pages or bottom_gap(out_pdf) is None:
        return tex, pages, 0.0
    low, high = -1, STEPS if _BULLET_FONT.search(tex) else 0
    while low < high:  # the largest text that still fits
        mid = (low + high + 1) // 2
        if compiler(_arrange(tex, mid, False), out_pdf) <= max_pages:
            low = mid
        else:
            high = mid - 1
    if low < 0:  # already full to the edge
        return tex, compiler(tex, out_pdf), 0.0
    compiler(_arrange(tex, low, False), out_pdf)
    loose = bottom_gap(out_pdf) or 0.0
    final = _arrange(tex, low, True)
    pages = compiler(final, out_pdf)
    return final, pages, max(0.0, loose - (bottom_gap(out_pdf) or 0.0))
