from app.service import read_topics


def test_read_topics_strips_whitespace_and_skips_blank_lines(tmp_path):
    path = tmp_path / "topics.txt"
    path.write_text("alpha  \n\n  beta\ngamma\n   \n", encoding="utf-8")
    assert read_topics(path) == ["alpha", "beta", "gamma"]


def test_read_topics_empty_file_returns_empty_list(tmp_path):
    path = tmp_path / "topics.txt"
    path.write_text("", encoding="utf-8")
    assert read_topics(path) == []
