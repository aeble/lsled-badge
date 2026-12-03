"""Compose tests: overflow handling, page splitting and the error paths."""
import pytest

from lsled.app import compose
from lsled.core.i18n import LocalizedError
from lsled.drivers import DRIVERS

LSLED = DRIVERS["lsled"]


def test_empty_text():
    with pytest.raises(LocalizedError) as exc:
        compose("   ", "5x9", False, "static", "error", LSLED)
    assert exc.value.key == "err.empty_text"


def test_unsupported_mode():
    with pytest.raises(LocalizedError) as exc:
        compose("Hi", "5x9", False, "laser", "error", DRIVERS["timhodson"])
    assert exc.value.key == "err.mode_unsupported"


def test_too_wide_is_an_error_by_default():
    with pytest.raises(LocalizedError) as exc:
        compose("W" * 10, "5x9", False, "static", "error", LSLED)
    assert exc.value.key == "err.too_wide"


def test_overflow_scroll_switches_to_left():
    result = compose("W" * 10, "5x9", False, "static", "scroll", LSLED)
    assert result.mode == "left"
    assert result.autoscrolled
    assert result.usable_width is None
    assert len(result.pages) == 1


def test_overflow_pages_splits_at_spaces():
    result = compose("AAAA BBBB", "5x9", False, "static", "pages", LSLED)
    assert len(result.pages) == 2
    assert all(len(page[0]) == 44 for page in result.pages)


def test_word_too_wide_for_pages():
    with pytest.raises(LocalizedError) as exc:
        compose("W" * 20, "5x9", False, "static", "pages", LSLED)
    assert exc.value.key == "err.word_too_wide"


def test_too_many_pages():
    with pytest.raises(LocalizedError) as exc:
        compose("AAAA " * 9, "5x9", False, "static", "pages", LSLED)
    assert exc.value.key == "err.too_many_pages"


def test_short_text_is_centered_on_the_display():
    result = compose("Hi", "5x9", False, "static", "error", LSLED)
    assert len(result.pages) == 1
    assert len(result.pages[0]) == 11
    assert len(result.pages[0][0]) == 44
    assert result.usable_width == 44