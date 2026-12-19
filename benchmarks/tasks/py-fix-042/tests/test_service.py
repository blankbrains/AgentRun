from app.service import read_settings


def test_read_settings_returns_default_for_missing_file(tmp_path):
    fallback = {"mode": "safe"}
    assert read_settings(tmp_path / "missing.json", fallback) == fallback


def test_read_settings_returns_default_for_invalid_json(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{broken", encoding="utf-8")
    assert read_settings(path, {}) == {}


def test_read_settings_reads_valid_json(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"enabled": true, "retries": 3}', encoding="utf-8")
    assert read_settings(path, {}) == {"enabled": True, "retries": 3}
