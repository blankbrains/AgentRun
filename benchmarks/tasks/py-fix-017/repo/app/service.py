def clean_payload(data):
    """Return a copy of data with None-valued fields removed."""
    result = {}
    for key, value in data.items():
        if value:
            result[key] = value
    return result
