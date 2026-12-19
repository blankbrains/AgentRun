from app.service import count_tokens


def test_count_tokens_handles_repeated_and_mixed_whitespace():
    assert count_tokens('red  green\tblue') == 3


def test_count_tokens_handles_blank_string():
    assert count_tokens("   \t  ") == 0
