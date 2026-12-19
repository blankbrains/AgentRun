from app.service import load_manifest


def test_load_manifest_returns_default_for_missing_file(tmp_path):
    fallback = {"mode": "safe"}
    assert load_manifest(tmp_path / "missing.json", fallback) == fallback


def test_load_manifest_returns_default_for_invalid_json(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text("{broken", encoding="utf-8")
    assert load_manifest(path, {}) == {}


def test_load_manifest_reads_valid_json(tmp_path):
    path = tmp_path / "manifest.json"
    path.write_text('{"enabled": true, "retries": 3}', encoding="utf-8")
    assert load_manifest(path, {}) == {"enabled": True, "retries": 3}
