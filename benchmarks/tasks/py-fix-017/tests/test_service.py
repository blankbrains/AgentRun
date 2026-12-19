from app.service import clean_payload


def test_clean_payload_keeps_falsy_non_none_values():
    data = {'title': 'Report', 'retries': 0, "empty": ""}
    assert clean_payload(data) == data


def test_clean_payload_drops_none_values():
    data = {"keep": 0, "drop": None, "flag": False}
    assert clean_payload(data) == {"keep": 0, "flag": False}
