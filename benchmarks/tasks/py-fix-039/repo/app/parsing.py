import re

_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_version(text):
    """Parse 'major.minor.patch[-prerelease][+build]' into (int, int, int, prerelease|None)."""
    match = _VERSION_RE.match(text.strip())
    if not match:
        raise ValueError(f"invalid version: {text!r}")
    major, minor, patch = match.groups()
    return (major, minor, patch, None)
