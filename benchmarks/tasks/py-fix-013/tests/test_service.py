from app.service import word_count


def test_word_count_handles_repeated_and_mixed_whitespace():
    assert word_count('one   two   three four') == 4


def test_word_count_handles_blank_string():
    assert word_count("   \t  ") == 0
