from app.service import load_config


def test_load_config_returns_default_for_missing_file(tmp_path):
    fallback = {"mode": "safe"}
    assert load_config(tmp_path / "missing.json", fallback) == fallback


def test_load_config_returns_default_for_invalid_json(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{broken", encoding="utf-8")
    assert load_config(path, {}) == {}


def test_load_config_reads_valid_json(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"enabled": true, "retries": 3}', encoding="utf-8")
    assert load_config(path, {}) == {"enabled": True, "retries": 3}
