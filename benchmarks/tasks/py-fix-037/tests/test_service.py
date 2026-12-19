from app.service import read_entries


def test_read_entries_strips_whitespace_and_skips_blank_lines(tmp_path):
    path = tmp_path / "entries.txt"
    path.write_text("alpha  \n\n  beta\ngamma\n   \n", encoding="utf-8")
    assert read_entries(path) == ["alpha", "beta", "gamma"]


def test_read_entries_empty_file_returns_empty_list(tmp_path):
    path = tmp_path / "entries.txt"
    path.write_text("", encoding="utf-8")
    assert read_entries(path) == []
