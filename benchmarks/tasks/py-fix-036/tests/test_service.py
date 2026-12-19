from app.service import load_ids


def test_load_ids_strips_whitespace_and_skips_blank_lines(tmp_path):
    path = tmp_path / "ids.txt"
    path.write_text("alpha  \n\n  beta\ngamma\n   \n", encoding="utf-8")
    assert load_ids(path) == ["alpha", "beta", "gamma"]


def test_load_ids_empty_file_returns_empty_list(tmp_path):
    path = tmp_path / "ids.txt"
    path.write_text("", encoding="utf-8")
    assert load_ids(path) == []
