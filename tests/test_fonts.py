"""Font tests: the name whitelist, rendering and bold."""
import pytest

from lsled.core.fonts import load_font, render_text
from lsled.core.i18n import LocalizedError
from lsled.core.render import text_width


@pytest.mark.parametrize("name", ["../../../../etc/passwd", "/etc/passwd", "..", "no-such-font"])
def test_font_names_outside_the_whitelist_are_rejected(name):
    with pytest.raises(LocalizedError) as exc:
        load_font(name)
    assert exc.value.key == "err.unknown_font"


def test_known_font_loads():
    font = load_font("5x9")
    assert font.glyph("A") is not None


def test_bold_adds_one_column_per_glyph():
    font = load_font("5x9")
    plain = text_width(render_text("H", font))
    assert text_width(render_text("H", font, bold=True)) == plain + 1


def test_missing_glyph_is_an_error():
    with pytest.raises(LocalizedError) as exc:
        render_text("\U0001F600", load_font("5x9"))
    assert exc.value.key == "err.missing_glyphs"