import re

from .units import SUPPORTED_UNITS


def parse_duration(text):
    """Parse a compact duration such as '1h30m', '45s' or '2d' into seconds."""
    if not text:
        raise ValueError("empty duration")
    parts = re.findall(r"(\d+)([a-z]+)", text)
    if not parts or "".join(f"{n}{u}" for n, u in parts) != text:
        raise ValueError(f"invalid duration: {text!r}")
    total = 0
    for number, unit in parts:
        if unit not in SUPPORTED_UNITS:
            raise ValueError(f"unsupported unit: {unit}")
        total += int(number) * SUPPORTED_UNITS[unit]
    return total
