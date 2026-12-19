from app.service import parse_names


def test_parse_names_strips_whitespace_and_skips_blank_lines(tmp_path):
    path = tmp_path / "names.txt"
    path.write_text("alpha  \n\n  beta\ngamma\n   \n", encoding="utf-8")
    assert parse_names(path) == ["alpha", "beta", "gamma"]


def test_parse_names_empty_file_returns_empty_list(tmp_path):
    path = tmp_path / "names.txt"
    path.write_text("", encoding="utf-8")
    assert parse_names(path) == []
