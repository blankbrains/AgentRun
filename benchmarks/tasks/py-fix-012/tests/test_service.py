from app.service import token_count


def test_token_count_handles_repeated_and_mixed_whitespace():
    assert token_count('alpha  beta\tgamma\n') == 3


def test_token_count_handles_blank_string():
    assert token_count("   \t  ") == 0
