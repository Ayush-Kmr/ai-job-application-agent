import shutil

import pytest

from agent.layout import bottom_gap, fill_page
from agent.tailor import compile_tex

from .conftest import FIXTURES

pytestmark = [pytest.mark.latex, pytest.mark.skipif(not shutil.which("tectonic"), reason="tectonic not installed")]


@pytest.mark.parametrize("name", ["resume_sample.tex", "resume_macros.tex"])
def test_page_is_full_and_words_are_untouched(name, tmp_path):
    src, pdf = (FIXTURES / name).read_text(), tmp_path / "r.pdf"
    compile_tex(src, pdf)
    before = bottom_gap(pdf)
    tex, pages, spare = fill_page(src, pdf, compile_tex)
    assert pages == 1 and 10 <= bottom_gap(pdf) <= 70 < before and spare > 45
    assert tex.split("\\begin{document}")[0] == src.split("\\begin{document}")[0]
    assert all(line in tex for line in src.splitlines() if line.strip())


def test_too_long_is_left_for_the_writer(tmp_path):
    src = (FIXTURES / "resume_sample.tex").read_text()
    long = src.replace("\\end{document}", "Text. " * 3000 + "\\end{document}")
    tex, pages, _ = fill_page(long, tmp_path / "r.pdf", compile_tex)
    assert pages > 1 and tex == long
