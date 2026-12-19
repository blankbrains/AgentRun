from app.service import parse_profile


def test_parse_profile_returns_default_for_missing_file(tmp_path):
    fallback = {"mode": "safe"}
    assert parse_profile(tmp_path / "missing.json", fallback) == fallback


def test_parse_profile_returns_default_for_invalid_json(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text("{broken", encoding="utf-8")
    assert parse_profile(path, {}) == {}


def test_parse_profile_reads_valid_json(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text('{"enabled": true, "retries": 3}', encoding="utf-8")
    assert parse_profile(path, {}) == {"enabled": True, "retries": 3}
