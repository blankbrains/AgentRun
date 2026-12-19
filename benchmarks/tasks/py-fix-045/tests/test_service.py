from app.service import read_preferences


def test_read_preferences_returns_default_for_missing_file(tmp_path):
    fallback = {"mode": "safe"}
    assert read_preferences(tmp_path / "missing.json", fallback) == fallback


def test_read_preferences_returns_default_for_invalid_json(tmp_path):
    path = tmp_path / "prefs.json"
    path.write_text("{broken", encoding="utf-8")
    assert read_preferences(path, {}) == {}


def test_read_preferences_reads_valid_json(tmp_path):
    path = tmp_path / "prefs.json"
    path.write_text('{"enabled": true, "retries": 3}', encoding="utf-8")
    assert read_preferences(path, {}) == {"enabled": True, "retries": 3}
