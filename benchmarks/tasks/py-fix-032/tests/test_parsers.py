import pytest

from app.parsers import split_row


def test_split_row_quoted_separator():
    assert split_row('a,"b,c",d') == ["a", "b,c", "d"]


def test_split_row_doubled_quotes_and_trailing_empty():
    assert split_row('"he said ""hi""",2') == ['he said "hi"', "2"]
    assert split_row("a,") == ["a", ""]


def test_split_row_unterminated_quote_raises():
    with pytest.raises(ValueError):
        split_row('a,"open')
