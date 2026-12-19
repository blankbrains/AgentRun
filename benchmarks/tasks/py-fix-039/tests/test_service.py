from app.service import load_users


def test_load_users_strips_whitespace_and_skips_blank_lines(tmp_path):
    path = tmp_path / "users.txt"
    path.write_text("alpha  \n\n  beta\ngamma\n   \n", encoding="utf-8")
    assert load_users(path) == ["alpha", "beta", "gamma"]


def test_load_users_empty_file_returns_empty_list(tmp_path):
    path = tmp_path / "users.txt"
    path.write_text("", encoding="utf-8")
    assert load_users(path) == []
