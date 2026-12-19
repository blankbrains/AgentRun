from app.service import count_words


def test_count_words_handles_repeated_and_mixed_whitespace():
    assert count_words('  hello   world\tagain  ') == 3


def test_count_words_handles_blank_string():
    assert count_words("   \t  ") == 0
