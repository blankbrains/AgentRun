from app.service import split_count


def test_split_count_handles_repeated_and_mixed_whitespace():
    assert split_count(' a   b   c   d ') == 4


def test_split_count_handles_blank_string():
    assert split_count("   \t  ") == 0
