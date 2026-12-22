import pytest

from app.wrap import wrap_text


def test_wrap_words_and_paragraphs():
    assert wrap_text("hello world foo", 10) == "hello\nworld foo"
    assert wrap_text("a\n\nb c", 5) == "a\n\nb c"


def test_wrap_hard_splits_long_words():
    assert wrap_text("abcdefgh", 3) == "abc\ndef\ngh"


def test_wrap_edge_cases():
    assert wrap_text("", 5) == ""
    with pytest.raises(ValueError):
        wrap_text("hi", 0)
