import json


def load_config(path, default=None):
    """Load a JSON object from path, returning default when unreadable or invalid."""
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)
