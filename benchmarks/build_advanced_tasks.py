"""Medium / hard multi-file bug-fix tasks for the AgentRun benchmark.

Each builder returns a task spec compatible with ``build_tasks.py``:
  - files: {relative path -> content} written into the agent-visible repo
  - tests: {relative path -> content} hidden FAIL_TO_PASS tests
  - fail_to_pass: test node ids
  - mock_plan: deterministic tool script for the MockProvider

Difficulty tiers:
  - 30 easy   (single file, one obvious defect; generated in build_tasks.py)
  - 15 medium (two modules, interacting requirements, subtle edge cases)
  -  5 hard   (three modules, real algorithm / state machine semantics)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from build_tasks import TASKS_DIR, _dedent


# ---------------------------------------------------------------------------
# helpers


def _spec(
    *,
    title: str,
    category: str,
    difficulty: str,
    issue: str,
    files: dict[str, str],
    test_file: str,
    tests: str,
    fail_to_pass: list[str],
    search_pattern: str,
    mock_plan: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "title": title,
        "category": category,
        "difficulty": difficulty,
        "issue": issue,
        "files": {path: _dedent(content) for path, content in files.items()},
        "tests": {test_file: _dedent(tests)},
        "fail_to_pass": fail_to_pass,
        "search_pattern": search_pattern,
        "mock_plan": mock_plan,
    }


def _edit(path: str, buggy: str, fixed: str) -> dict[str, Any]:
    return {
        "tool": "edit_file",
        "arguments": {
            "path": path,
            "mode": "replace",
            "old_str": _dedent(buggy),
            "new_str": _dedent(fixed),
        },
    }


def _read(path: str) -> dict[str, Any]:
    return {"tool": "read_file", "arguments": {"path": path}}


def _search(pattern: str) -> dict[str, Any]:
    return {"tool": "search_code", "arguments": {"pattern": pattern, "path": "app", "max_results": 10}}


# ---------------------------------------------------------------------------
# MEDIUM 1/15: duration parsing across units + parser


def build_m01_duration_parse() -> dict[str, Any]:
    units_buggy = """
        SUPPORTED_UNITS = {"h": 3600, "m": 60, "s": 1}
    """
    units_fixed = """
        SUPPORTED_UNITS = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    """
    parser_buggy = """
        import re

        from .units import SUPPORTED_UNITS


        def parse_duration(text):
            \"\"\"Parse a compact duration such as '1h30m', '45s' or '2d' into seconds.\"\"\"
            if not text:
                raise ValueError("empty duration")
            parts = re.findall(r"(\\d+)([a-z]+)", text)
            if not parts or "".join(f"{n}{u}" for n, u in parts) != text:
                raise ValueError(f"invalid duration: {text!r}")
            total = 0
            for number, unit in parts:
                if unit not in SUPPORTED_UNITS:
                    raise ValueError(f"unsupported unit: {unit}")
                total += int(number) * SUPPORTED_UNITS[unit]
            return total
    """
    parser_fixed = """
        import re

        from .units import SUPPORTED_UNITS


        def parse_duration(text):
            \"\"\"Parse a compact duration such as '1h30m', '45s' or '2d' into seconds.\"\"\"
            raw = (text or "").strip().lower()
            if not raw:
                raise ValueError("empty duration")
            parts = re.findall(r"(\\d+)([a-z]+)", raw)
            if not parts or "".join(f"{n}{u}" for n, u in parts) != raw:
                raise ValueError(f"invalid duration: {text!r}")
            seen = set()
            total = 0
            for number, unit in parts:
                if unit not in SUPPORTED_UNITS:
                    raise ValueError(f"unsupported unit: {unit}")
                if unit in seen:
                    raise ValueError(f"duplicate unit: {unit}")
                seen.add(unit)
                total += int(number) * SUPPORTED_UNITS[unit]
            return total
    """
    tests = """
        import pytest

        from app.timeparse import parse_duration


        def test_parse_duration_mixed_units():
            assert parse_duration("1h30m") == 5400


        def test_parse_duration_days_and_whitespace():
            assert parse_duration(" 2d ") == 172800


        def test_parse_duration_rejects_bad_input():
            for bad in ("", "   ", "90", "1h2h", "5x", "1m30"):
                with pytest.raises(ValueError):
                    parse_duration(bad)
    """
    return _spec(
        title="Support days and reject duplicate units in parse_duration",
        category="multi_file",
        difficulty="medium",
        issue=(
            "`parse_duration(text)` in `app/timeparse.py` is documented to parse compact durations made of `d`, `h`, `m` "
            "and `s` units, e.g. `1h30m` -> 5400. It currently rejects `2d` because `app/units.py` is missing the day "
            "unit, accepts repeated units such as `1h2h`, and rejects inputs with surrounding whitespace. Fix both files "
            "so days and whitespace are accepted and duplicate or malformed units raise `ValueError`."
        ),
        files={"app/__init__.py": "", "app/units.py": units_buggy, "app/timeparse.py": parser_buggy},
        test_file="tests/test_timeparse.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_timeparse.py::test_parse_duration_mixed_units",
            "tests/test_timeparse.py::test_parse_duration_days_and_whitespace",
            "tests/test_timeparse.py::test_parse_duration_rejects_bad_input",
        ],
        search_pattern="def parse_duration",
        mock_plan=[
            _search("def parse_duration"),
            _read("app/units.py"),
            _read("app/timeparse.py"),
            _edit("app/units.py", units_buggy, units_fixed),
            _edit("app/timeparse.py", parser_buggy, parser_fixed),
            {"final": "Updated units and parse_duration to handle days, whitespace and duplicate units."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 2/15: quoted CSV fields


def build_m02_csv_quotes() -> dict[str, Any]:
    escaping_buggy = """
        def unescape_quotes(field):
            \"\"\"Decode CSV escaped quotes inside an already-unwrapped field.\"\"\"
            return field.replace('\\\\"', '"')
    """
    escaping_fixed = """
        def unescape_quotes(field):
            \"\"\"Decode CSV escaped quotes inside an already-unwrapped field.\"\"\"
            return field.replace('""', '"')
    """
    parser_buggy = """
        from .escaping import unescape_quotes


        def split_row(line, sep=","):
            \"\"\"Split one CSV row, honouring double-quoted fields.\"\"\"
            return [part.strip() for part in line.split(sep)]
    """
    parser_fixed = """
        from .escaping import unescape_quotes


        def split_row(line, sep=","):
            \"\"\"Split one CSV row, honouring double-quoted fields.\"\"\"
            fields = []
            buf = []
            in_quotes = False
            i = 0
            while i < len(line):
                ch = line[i]
                if in_quotes:
                    if ch == '"':
                        if i + 1 < len(line) and line[i + 1] == '"':
                            buf.append('""')
                            i += 2
                            continue
                        in_quotes = False
                    else:
                        buf.append(ch)
                elif ch == '"' and not buf:
                    in_quotes = True
                elif ch == sep:
                    fields.append(unescape_quotes("".join(buf)))
                    buf = []
                else:
                    buf.append(ch)
                i += 1
            if in_quotes:
                raise ValueError("unterminated quoted field")
            fields.append(unescape_quotes("".join(buf)))
            return fields
    """
    tests = """
        import pytest

        from app.parsers import split_row


        def test_split_row_quoted_separator():
            assert split_row('a,"b,c",d') == ["a", "b,c", "d"]


        def test_split_row_doubled_quotes_and_trailing_empty():
            assert split_row('"he said ""hi""\",2') == ['he said "hi"', "2"]
            assert split_row("a,") == ["a", ""]


        def test_split_row_unterminated_quote_raises():
            with pytest.raises(ValueError):
                split_row('a,"open')
    """
    return _spec(
        title="Parse quoted CSV fields and doubled quotes in split_row",
        category="multi_file",
        difficulty="medium",
        issue=(
            "`split_row(line, sep=',')` in `app/parsers.py` must split a CSV row while keeping separators inside "
            "double-quoted fields intact and decoding doubled quotes (`\"\"` -> `\"`). It currently performs a plain "
            "`str.split`, and `unescape_quotes` in `app/escaping.py` looks for `\\\"` instead of `\"\"`. Fix both "
            "modules so quoted fields (including escaped quotes and trailing empty fields) work, and an unterminated "
            "quote raises `ValueError`."
        ),
        files={
            "app/__init__.py": "",
            "app/escaping.py": escaping_buggy,
            "app/parsers.py": parser_buggy,
        },
        test_file="tests/test_parsers.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_parsers.py::test_split_row_quoted_separator",
            "tests/test_parsers.py::test_split_row_doubled_quotes_and_trailing_empty",
            "tests/test_parsers.py::test_split_row_unterminated_quote_raises",
        ],
        search_pattern="def split_row",
        mock_plan=[
            _search("def split_row"),
            _read("app/escaping.py"),
            _read("app/parsers.py"),
            _edit("app/escaping.py", escaping_buggy, escaping_fixed),
            _edit("app/parsers.py", parser_buggy, parser_fixed),
            {"final": "Implemented quoted CSV parsing and fixed quote unescaping."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 3/15: TTL cache with injected clock


def build_m03_ttl_cache() -> dict[str, Any]:
    cache_buggy = """
        class TTLCache:
            \"\"\"Tiny cache whose entries expire after ttl seconds (clock is injected).\"\"\"

            def __init__(self, ttl, clock):
                if ttl <= 0:
                    raise ValueError("ttl must be positive")
                self.ttl = ttl
                self.clock = clock
                self._data = {}

            def set(self, key, value):
                self._data[key] = value

            def get(self, key, default=None):
                return self._data.get(key, default)

            def pop_expired(self):
                return 0

            def __len__(self):
                return len(self._data)
    """
    cache_fixed = """
        class TTLCache:
            \"\"\"Tiny cache whose entries expire after ttl seconds (clock is injected).\"\"\"

            def __init__(self, ttl, clock):
                if ttl <= 0:
                    raise ValueError("ttl must be positive")
                self.ttl = ttl
                self.clock = clock
                self._data = {}

            def set(self, key, value):
                self._data[key] = (value, self.clock() + self.ttl)

            def get(self, key, default=None):
                entry = self._data.get(key)
                if entry is None:
                    return default
                value, expires_at = entry
                if self.clock() >= expires_at:
                    del self._data[key]
                    return default
                return value

            def pop_expired(self):
                now = self.clock()
                expired = [k for k, (_v, expires_at) in self._data.items() if now >= expires_at]
                for key in expired:
                    del self._data[key]
                return len(expired)

            def __len__(self):
                return len(self._data)
    """
    tests = """
        import pytest

        from app.cache import TTLCache


        class FakeClock:
            def __init__(self):
                self.t = 0.0

            def now(self):
                return self.t


        def test_ttl_cache_expires_entries():
            clock = FakeClock()
            cache = TTLCache(ttl=10, clock=clock.now)
            cache.set("a", 1)
            assert cache.get("a") == 1
            clock.t = 9.0
            assert cache.get("a") == 1
            clock.t = 10.0
            assert cache.get("a") is None
            assert len(cache) == 0


        def test_ttl_cache_pop_expired_reports_count():
            clock = FakeClock()
            cache = TTLCache(ttl=5, clock=clock.now)
            cache.set("a", 1)
            clock.t = 3.0
            cache.set("b", 2)
            clock.t = 6.0
            assert cache.pop_expired() == 1
            assert cache.get("b") == 2


        def test_ttl_cache_rejects_non_positive_ttl():
            with pytest.raises(ValueError):
                TTLCache(ttl=0, clock=lambda: 0.0)
    """
    return _spec(
        title="Implement TTL expiry in TTLCache",
        category="stateful_cache",
        difficulty="medium",
        issue=(
            "`TTLCache(ttl, clock)` in `app/cache.py` is documented as a cache with a TTL: `set` stores a value for "
            "`ttl` seconds, `get` returns a default once the entry has expired (and removes it), and `pop_expired()` "
            "removes and counts expired entries. The current implementation never stores timestamps, so entries never "
            "expire and `pop_expired` always returns 0. Implement expiry using the injected `clock` callable."
        ),
        files={"app/__init__.py": "", "app/cache.py": cache_buggy},
        test_file="tests/test_cache.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_cache.py::test_ttl_cache_expires_entries",
            "tests/test_cache.py::test_ttl_cache_pop_expired_reports_count",
            "tests/test_cache.py::test_ttl_cache_rejects_non_positive_ttl",
        ],
        search_pattern="class TTLCache",
        mock_plan=[
            _search("class TTLCache"),
            _read("app/cache.py"),
            _edit("app/cache.py", cache_buggy, cache_fixed),
            {"final": "TTLCache now stores expiry timestamps and evicts expired entries."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 4/15: retry decorator + exponential backoff


def build_m04_retry_backoff() -> dict[str, Any]:
    backoff_buggy = """
        def delay_for(attempt, base, max_delay):
            \"\"\"Delay before retry number `attempt` (1-based): base * 2**(attempt-1), capped.\"\"\"
            return min(max_delay, base * attempt)
    """
    backoff_fixed = """
        def delay_for(attempt, base, max_delay):
            \"\"\"Delay before retry number `attempt` (1-based): base * 2**(attempt-1), capped.\"\"\"
            return min(max_delay, base * (2 ** (attempt - 1)))
    """
    retry_buggy = """
        import time

        from .backoff import delay_for


        def retry(attempts=3, base=0.1, max_delay=5.0, exceptions=(Exception,), sleep=time.sleep):
            \"\"\"Call the wrapped function up to `attempts` times, retrying only `exceptions`.\"\"\"
            def deco(fn):
                def wrapper(*args, **kwargs):
                    last = None
                    for attempt in range(1, attempts + 1):
                        try:
                            return fn(*args, **kwargs)
                        except Exception as exc:
                            last = exc
                            if attempt == attempts:
                                raise
                            sleep(delay_for(attempt, base, max_delay))
                    raise last
                return wrapper
            return deco
    """
    retry_fixed = """
        import time

        from .backoff import delay_for


        def retry(attempts=3, base=0.1, max_delay=5.0, exceptions=(Exception,), sleep=time.sleep):
            \"\"\"Call the wrapped function up to `attempts` times, retrying only `exceptions`.\"\"\"
            if attempts < 1:
                raise ValueError("attempts must be >= 1")

            def deco(fn):
                def wrapper(*args, **kwargs):
                    last = None
                    for attempt in range(1, attempts + 1):
                        try:
                            return fn(*args, **kwargs)
                        except exceptions as exc:
                            last = exc
                            if attempt == attempts:
                                raise
                            sleep(delay_for(attempt, base, max_delay))
                    raise last
                return wrapper
            return deco
    """
    tests = """
        import pytest

        from app.backoff import delay_for
        from app.retry import retry


        def test_backoff_is_exponential_and_capped():
            assert delay_for(1, 0.1, 5.0) == pytest.approx(0.1)
            assert delay_for(2, 0.1, 5.0) == pytest.approx(0.2)
            assert delay_for(3, 0.1, 5.0) == pytest.approx(0.4)
            assert delay_for(10, 0.1, 5.0) == pytest.approx(5.0)


        def test_retry_only_selected_exceptions():
            slept = []
            calls = []

            @retry(attempts=3, base=0.1, exceptions=(IOError,), sleep=slept.append)
            def flaky():
                calls.append(1)
                if len(calls) < 3:
                    raise IOError("transient")
                return "ok"

            assert flaky() == "ok"
            assert slept == [pytest.approx(0.1), pytest.approx(0.2)]

            calls.clear()
            slept.clear()

            @retry(attempts=3, base=0.1, exceptions=(IOError,), sleep=slept.append)
            def bad():
                calls.append(1)
                raise ValueError("not retryable")

            with pytest.raises(ValueError):
                bad()
            assert len(calls) == 1
            assert slept == []


        def test_retry_gives_up_after_attempts():
            calls = []

            @retry(attempts=2, base=0.5, sleep=lambda _d: None, exceptions=(IOError,))
            def always_fails():
                calls.append(1)
                raise IOError("nope")

            with pytest.raises(IOError):
                always_fails()
            assert len(calls) == 2
    """
    return _spec(
        title="Fix exponential backoff and exception filtering in retry",
        category="resilience",
        difficulty="medium",
        issue=(
            "`retry(...)` in `app/retry.py` should retry only the exception types listed in `exceptions`, with delays "
            "computed by `delay_for` in `app/backoff.py`. Today the backoff is linear instead of exponential and the "
            "decorator swallows every `Exception`, retrying non-retryable errors such as `ValueError`. Fix both files "
            "so delays double each attempt (capped by `max_delay`) and only `exceptions` are retried."
        ),
        files={"app/__init__.py": "", "app/backoff.py": backoff_buggy, "app/retry.py": retry_buggy},
        test_file="tests/test_retry.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_retry.py::test_backoff_is_exponential_and_capped",
            "tests/test_retry.py::test_retry_only_selected_exceptions",
            "tests/test_retry.py::test_retry_gives_up_after_attempts",
        ],
        search_pattern="def retry",
        mock_plan=[
            _search("def retry"),
            _read("app/backoff.py"),
            _read("app/retry.py"),
            _edit("app/backoff.py", backoff_buggy, backoff_fixed),
            _edit("app/retry.py", retry_buggy, retry_fixed),
            {"final": "Backoff is exponential and retry only catches the configured exceptions."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 5/15: cursor pagination


def build_m05_cursor_pagination() -> dict[str, Any]:
    cursors_buggy = """
        import base64


        def encode_cursor(offset):
            \"\"\"Encode a non-negative offset as an opaque cursor.\"\"\"
            if offset < 0:
                raise ValueError("offset must be >= 0")
            return base64.urlsafe_b64encode(f"v1:{offset}".encode()).decode()


        def decode_cursor(cursor):
            \"\"\"Decode an opaque cursor back to an offset; invalid cursors raise ValueError.\"\"\"
            raw = base64.urlsafe_b64decode(cursor.encode()).decode()
            return int(raw)
    """
    cursors_fixed = """
        import base64


        def encode_cursor(offset):
            \"\"\"Encode a non-negative offset as an opaque cursor.\"\"\"
            if offset < 0:
                raise ValueError("offset must be >= 0")
            return base64.urlsafe_b64encode(f"v1:{offset}".encode()).decode()


        def decode_cursor(cursor):
            \"\"\"Decode an opaque cursor back to an offset; invalid cursors raise ValueError.\"\"\"
            try:
                raw = base64.urlsafe_b64decode(cursor.encode()).decode()
            except Exception as exc:
                raise ValueError("malformed cursor") from exc
            if not raw.startswith("v1:"):
                raise ValueError("unsupported cursor version")
            try:
                offset = int(raw[3:])
            except ValueError as exc:
                raise ValueError("malformed cursor") from exc
            if offset < 0:
                raise ValueError("malformed cursor")
            return offset
    """
    pagination_buggy = """
        from .cursors import decode_cursor, encode_cursor


        def paginate(items, cursor=None, limit=10):
            \"\"\"Return `(page, next_cursor)` over a list; next_cursor is None on the last page.\"\"\"
            offset = decode_cursor(cursor) if cursor else 0
            page = items[offset: offset + limit]
            next_cursor = encode_cursor(offset + limit) if offset + limit < len(items) else None
            return page, next_cursor
    """
    pagination_fixed = """
        from .cursors import decode_cursor, encode_cursor


        def paginate(items, cursor=None, limit=10):
            \"\"\"Return `(page, next_cursor)` over a list; next_cursor is None on the last page.\"\"\"
            if limit < 1:
                raise ValueError("limit must be >= 1")
            offset = decode_cursor(cursor) if cursor else 0
            page = items[offset: offset + limit]
            next_cursor = encode_cursor(offset + limit) if offset + limit < len(items) else None
            return page, next_cursor
    """
    tests = """
        import pytest

        from app.cursors import decode_cursor, encode_cursor
        from app.pagination import paginate


        def test_paginate_walks_all_items_without_duplicates():
            items = list(range(10))
            pages = []
            cursor = None
            while True:
                page, cursor = paginate(items, cursor, limit=3)
                pages.append(page)
                if cursor is None:
                    break
            assert pages == [[0, 1, 2], [3, 4, 5], [6, 7, 8], [9]]
            assert [x for page in pages for x in page] == items


        def test_paginate_rejects_bad_cursor_and_limit():
            with pytest.raises(ValueError):
                paginate([1, 2, 3], cursor="not-a-cursor", limit=2)
            with pytest.raises(ValueError):
                paginate([1, 2, 3], limit=0)


        def test_cursor_roundtrip():
            assert decode_cursor(encode_cursor(7)) == 7
            with pytest.raises(ValueError):
                encode_cursor(-1)
    """
    return _spec(
        title="Validate cursors and limit in cursor pagination",
        category="pagination",
        difficulty="medium",
        issue=(
            "`paginate(items, cursor=None, limit=10)` in `app/pagination.py` returns a page and an opaque cursor built "
            "by `app/cursors.py`. `decode_cursor` currently raises raw decoding errors (or accepts arbitrary text) "
            "instead of raising `ValueError`, and `paginate` accepts non-positive limits. Fix both modules so "
            "malformed cursors (wrong prefix, bad base64, negative offset) and `limit < 1` raise `ValueError`, while "
            "a full walk still yields every item once with `next_cursor=None` on the last page."
        ),
        files={
            "app/__init__.py": "",
            "app/cursors.py": cursors_buggy,
            "app/pagination.py": pagination_buggy,
        },
        test_file="tests/test_pagination_cursor.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_pagination_cursor.py::test_paginate_walks_all_items_without_duplicates",
            "tests/test_pagination_cursor.py::test_paginate_rejects_bad_cursor_and_limit",
            "tests/test_pagination_cursor.py::test_cursor_roundtrip",
        ],
        search_pattern="def paginate",
        mock_plan=[
            _search("def paginate"),
            _read("app/cursors.py"),
            _read("app/pagination.py"),
            _edit("app/cursors.py", cursors_buggy, cursors_fixed),
            _edit("app/pagination.py", pagination_buggy, pagination_fixed),
            {"final": "Cursors are validated and pagination rejects invalid limits."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 6/15: aggregate report ignoring None


def build_m06_report_aggregate() -> dict[str, Any]:
    aggregate_buggy = """
        def mean(values):
            \"\"\"Return the arithmetic mean of non-None values, or 0.0 when there are none.\"\"\"
            values = list(values)
            if not values:
                return 0.0
            return sum(v for v in values if v is not None) / len(values)
    """
    aggregate_fixed = """
        def mean(values):
            \"\"\"Return the arithmetic mean of non-None values, or 0.0 when there are none.\"\"\"
            present = [v for v in values if v is not None]
            if not present:
                return 0.0
            return sum(present) / len(present)
    """
    reports_buggy = """
        from .aggregate import mean


        def summarize(rows, key, value):
            \"\"\"Group rows by `key`; per group report count (rows), sum and avg of non-None `value`.\"\"\"
            grouped = {}
            for row in rows:
                grouped.setdefault(row.get(key), []).append(row.get(value))
            return {
                k: {
                    "count": len(vs),
                    "sum": sum(vs),
                    "avg": mean(vs),
                }
                for k, vs in grouped.items()
            }
    """
    reports_fixed = """
        from .aggregate import mean


        def summarize(rows, key, value):
            \"\"\"Group rows by `key`; per group report count (rows), sum and avg of non-None `value`.\"\"\"
            grouped = {}
            for row in rows:
                grouped.setdefault(row.get(key), []).append(row.get(value))
            return {
                k: {
                    "count": len(vs),
                    "sum": sum(v for v in vs if v is not None),
                    "avg": mean(vs),
                }
                for k, vs in grouped.items()
            }
    """
    tests = """
        from app.aggregate import mean
        from app.reports import summarize


        def test_mean_ignores_none():
            assert mean([2, None, 4]) == 3.0
            assert mean([None, None]) == 0.0
            assert mean([]) == 0.0


        def test_summarize_handles_missing_values():
            rows = [
                {"team": "a", "score": 10},
                {"team": "a", "score": None},
                {"team": "b", "score": 4},
                {"team": "c"},
            ]
            result = summarize(rows, "team", "score")
            assert result["a"] == {"count": 2, "sum": 10, "avg": 10.0}
            assert result["b"] == {"count": 1, "sum": 4, "avg": 4.0}
            assert result["c"] == {"count": 1, "sum": 0, "avg": 0.0}
    """
    return _spec(
        title="Ignore None values in report aggregation",
        category="data_grouping",
        difficulty="medium",
        issue=(
            "`summarize(rows, key, value)` in `app/reports.py` groups rows and reports `count`, `sum` and `avg` per "
            "group, where `count` is the number of rows and `sum`/`avg` must only consider non-None values (0.0 when "
            "no numbers exist). It crashes on None values, and `mean` in `app/aggregate.py` divides by the total "
            "number of values including None. Fix both modules."
        ),
        files={"app/__init__.py": "", "app/aggregate.py": aggregate_buggy, "app/reports.py": reports_buggy},
        test_file="tests/test_reports.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_reports.py::test_mean_ignores_none",
            "tests/test_reports.py::test_summarize_handles_missing_values",
        ],
        search_pattern="def summarize",
        mock_plan=[
            _search("def summarize"),
            _read("app/aggregate.py"),
            _read("app/reports.py"),
            _edit("app/aggregate.py", aggregate_buggy, aggregate_fixed),
            _edit("app/reports.py", reports_buggy, reports_fixed),
            {"final": "Aggregation now handles of None values and missing fields."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 7/15: deep merge semantics


def build_m07_deep_merge() -> dict[str, Any]:
    merge_buggy = """
        def deep_merge(base, override):
            \"\"\"Recursively merge override into base.

            - nested dicts merge recursively (base is never mutated)
            - lists and scalars in override replace the base value
            - a None value in override leaves the base value unchanged
            \"\"\"
            result = dict(base)
            for key, value in override.items():
                if isinstance(value, dict) and isinstance(result.get(key), dict):
                    result[key] = deep_merge(result[key], value)
                elif isinstance(value, list) and isinstance(result.get(key), list):
                    result[key] = result[key] + value
                else:
                    result[key] = value
            return result
    """
    merge_fixed = """
        def deep_merge(base, override):
            \"\"\"Recursively merge override into base.

            - nested dicts merge recursively (base is never mutated)
            - lists and scalars in override replace the base value
            - a None value in override leaves the base value unchanged
            \"\"\"
            result = {}
            for key, value in base.items():
                result[key] = deep_merge(value, {}) if isinstance(value, dict) else (list(value) if isinstance(value, list) else value)
            for key, value in override.items():
                if value is None:
                    result.setdefault(key, None)
                    continue
                if isinstance(value, dict) and isinstance(result.get(key), dict):
                    result[key] = deep_merge(result[key], value)
                elif isinstance(value, dict):
                    result[key] = deep_merge({}, value)
                elif isinstance(value, list):
                    result[key] = list(value)
                else:
                    result[key] = value
            return result
    """
    normalize_buggy = """
        from .merge import deep_merge


        def merge_all(*configs):
            \"\"\"Merge configs left-to-right; later configs win.\"\"\"
            result = {}
            for cfg in reversed(configs):
                result = deep_merge(result, cfg)
            return result
    """
    normalize_fixed = """
        from .merge import deep_merge


        def merge_all(*configs):
            \"\"\"Merge configs left-to-right; later configs win.\"\"\"
            result = {}
            for cfg in configs:
                result = deep_merge(result, cfg)
            return result
    """
    tests = """
        from app.merge import deep_merge
        from app.normalize import merge_all


        def test_deep_merge_semantics():
            base = {"a": {"x": 1, "y": 2}, "tags": ["a"], "keep": "yes"}
            merged = deep_merge(base, {"a": {"y": 3}, "tags": ["b"], "keep": None})
            assert merged == {"a": {"x": 1, "y": 3}, "tags": ["b"], "keep": "yes"}
            assert base == {"a": {"x": 1, "y": 2}, "tags": ["a"], "keep": "yes"}


        def test_merge_all_later_wins():
            assert merge_all({"a": 1}, {"a": 2, "b": 1}, {"a": 3}) == {"a": 3, "b": 1}
    """
    return _spec(
        title="Fix deep merge precedence, list and None handling",
        category="config_merge",
        difficulty="medium",
        issue=(
            "`deep_merge(base, override)` in `app/merge.py` must merge nested dicts recursively without mutating "
            "`base`, replace lists and scalars instead of concatenating them, and treat a `None` value in `override` "
            "as 'leave the base value unchanged'. `merge_all(*configs)` in `app/normalize.py` must merge left to "
            "right so later configs win. Both currently behave wrong; fix them."
        ),
        files={"app/__init__.py": "", "app/merge.py": merge_buggy, "app/normalize.py": normalize_buggy},
        test_file="tests/test_merge.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_merge.py::test_deep_merge_semantics",
            "tests/test_merge.py::test_merge_all_later_wins",
        ],
        search_pattern="def deep_merge",
        mock_plan=[
            _search("def deep_merge"),
            _read("app/merge.py"),
            _read("app/normalize.py"),
            _edit("app/merge.py", merge_buggy, merge_fixed),
            _edit("app/normalize.py", normalize_buggy, normalize_fixed),
            {"final": "Fixed deep merge semantics and left-to-right precedence."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 8/15: word wrapping with paragraphs and hard splits


def build_m08_word_wrap() -> dict[str, Any]:
    wrap_buggy = """
        def wrap_text(text, width):
            \"\"\"Wrap each paragraph to at most `width` characters.

            Existing newlines start new paragraphs (blank lines are preserved).
            Long words are hard-split when they do not fit in `width`.
            \"\"\"
            if not text:
                return ""
            words = text.split(" ")
            lines = []
            current = ""
            for word in words:
                if len(current) + len(word) + (1 if current else 0) <= width:
                    current = f"{current} {word}".strip()
                else:
                    if current:
                        lines.append(current)
                    current = word
            if current:
                lines.append(current)
            return "\\n".join(lines)
    """
    wrap_fixed = """
        def wrap_text(text, width):
            \"\"\"Wrap each paragraph to at most `width` characters.

            Existing newlines start new paragraphs (blank lines are preserved).
            Long words are hard-split when they do not fit in `width`.
            \"\"\"
            if width <= 0:
                raise ValueError("width must be positive")
            if not text:
                return ""
            out_lines = []
            for paragraph in text.split("\\n"):
                if paragraph == "":
                    out_lines.append("")
                    continue
                current = ""
                for word in paragraph.split(" "):
                    while len(word) > width:
                        if current:
                            out_lines.append(current)
                            current = ""
                        out_lines.append(word[:width])
                        word = word[width:]
                    if not current:
                        current = word
                    elif len(current) + 1 + len(word) <= width:
                        current = f"{current} {word}"
                    else:
                        out_lines.append(current)
                        current = word
                if current:
                    out_lines.append(current)
            return "\\n".join(out_lines)
    """
    tests = """
        import pytest

        from app.wrap import wrap_text


        def test_wrap_words_and_paragraphs():
            assert wrap_text("hello world foo", 10) == "hello\\nworld foo"
            assert wrap_text("a\\n\\nb c", 5) == "a\\n\\nb c"


        def test_wrap_hard_splits_long_words():
            assert wrap_text("abcdefgh", 3) == "abc\\ndef\\ngh"


        def test_wrap_edge_cases():
            assert wrap_text("", 5) == ""
            with pytest.raises(ValueError):
                wrap_text("hi", 0)
    """
    return _spec(
        title="Fix word wrapping for paragraphs and long words",
        category="string_parsing",
        difficulty="medium",
        issue=(
            "`wrap_text(text, width)` in `app/wrap.py` must wrap each paragraph (existing `\\n` starts a new paragraph "
            "and blank lines are preserved) to at most `width` characters, and hard-split words longer than `width`. "
            "The current implementation collapses newlines, never splits long words, and accepts `width <= 0`. "
            "Fix it so `width <= 0` raises `ValueError` and the documented behavior holds."
        ),
        files={"app/__init__.py": "", "app/wrap.py": wrap_buggy},
        test_file="tests/test_wrap.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_wrap.py::test_wrap_words_and_paragraphs",
            "tests/test_wrap.py::test_wrap_hard_splits_long_words",
            "tests/test_wrap.py::test_wrap_edge_cases",
        ],
        search_pattern="def wrap_text",
        mock_plan=[
            _search("def wrap_text"),
            _read("app/wrap.py"),
            _edit("app/wrap.py", wrap_buggy, wrap_fixed),
            {"final": "wrap_text now preserves paragraphs and hard-splits long words."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 9/15: semantic version compare


def build_m09_semver_compare() -> dict[str, Any]:
    parsing_buggy = """
        import re

        _VERSION_RE = re.compile(r"^(\\d+)\\.(\\d+)\\.(\\d+)$")


        def parse_version(text):
            \"\"\"Parse 'major.minor.patch[-prerelease][+build]' into (int, int, int, prerelease|None).\"\"\"
            match = _VERSION_RE.match(text.strip())
            if not match:
                raise ValueError(f"invalid version: {text!r}")
            major, minor, patch = match.groups()
            return (major, minor, patch, None)
    """
    parsing_fixed = """
        import re

        _VERSION_RE = re.compile(r"^(\\d+)\\.(\\d+)\\.(\\d+)(?:-([0-9A-Za-z.-]+))?(?:\\+([0-9A-Za-z.-]+))?$")


        def parse_version(text):
            \"\"\"Parse 'major.minor.patch[-prerelease][+build]' into (int, int, int, prerelease|None).\"\"\"
            match = _VERSION_RE.match(text.strip())
            if not match:
                raise ValueError(f"invalid version: {text!r}")
            major, minor, patch, pre, _build = match.groups()
            return (int(major), int(minor), int(patch), pre)
    """
    semver_buggy = """
        from .parsing import parse_version


        def compare(a, b):
            \"\"\"Compare two semantic versions: return -1, 0 or 1. Build metadata is ignored.\"\"\"
            va = parse_version(a)
            vb = parse_version(b)
            if va < vb:
                return -1
            if va > vb:
                return 1
            return 0
    """
    semver_fixed = """
        from .parsing import parse_version


        def _prerelease_key(pre):
            if pre is None:
                return (1, [])
            parts = []
            for token in pre.split("."):
                if token.isdigit():
                    parts.append((0, int(token), ""))
                else:
                    parts.append((1, 0, token))
            return (0, parts)


        def compare(a, b):
            \"\"\"Compare two semantic versions: return -1, 0 or 1. Build metadata is ignored.\"\"\"
            va = parse_version(a)
            vb = parse_version(b)
            core_a, core_b = va[:3], vb[:3]
            if core_a != core_b:
                return -1 if core_a < core_b else 1
            pa, pb = va[3], vb[3]
            if pa == pb:
                return 0
            if pa is None:
                return 1
            if pb is None:
                return -1
            ka, kb = _prerelease_key(pa), _prerelease_key(pb)
            if ka == kb:
                return 0
            return -1 if ka < kb else 1
    """
    tests = """
        import pytest

        from app.parsing import parse_version
        from app.semver import compare


        def test_parse_version_fields():
            assert parse_version("1.2.10-alpha.1+build5") == (1, 2, 10, "alpha.1")
            with pytest.raises(ValueError):
                parse_version("1.2")


        def test_compare_numeric_and_prerelease():
            assert compare("1.10.0", "1.9.0") == 1
            assert compare("1.0.0", "1.0.0") == 0
            assert compare("1.0.0-alpha", "1.0.0") == -1
            assert compare("1.0.0-alpha.10", "1.0.0-alpha.2") == 1
            assert compare("1.0.0+build5", "1.0.0") == 0
    """
    return _spec(
        title="Fix semantic version parsing and comparison",
        category="string_parsing",
        difficulty="medium",
        issue=(
            "`parse_version` in `app/parsing.py` must accept `major.minor.patch[-prerelease][+build]`, return integer "
            "core components and keep the prerelease tag (build metadata is ignored). `compare(a, b)` in "
            "`app/semver.py` must order versions numerically, treat prereleases as lower than the release, compare "
            "numeric prerelease identifiers numerically, and ignore build metadata. Fix both modules."
        ),
        files={"app/__init__.py": "", "app/parsing.py": parsing_buggy, "app/semver.py": semver_buggy},
        test_file="tests/test_semver.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_semver.py::test_parse_version_fields",
            "tests/test_semver.py::test_compare_numeric_and_prerelease",
        ],
        search_pattern="def compare",
        mock_plan=[
            _search("def compare"),
            _read("app/parsing.py"),
            _read("app/semver.py"),
            _edit("app/parsing.py", parsing_buggy, parsing_fixed),
            _edit("app/semver.py", semver_buggy, semver_fixed),
            {"final": "Fixed semver parsing and comparison."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 10/15: sliding-window rate limiter


def build_m10_sliding_window() -> dict[str, Any]:
    limiter_buggy = """
        class SlidingWindowLimiter:
            \"\"\"Allow at most `limit` calls per rolling `window` seconds.\"\"\"

            def __init__(self, limit, window, clock):
                if limit < 1 or window <= 0:
                    raise ValueError("limit and window must be positive")
                self.limit = limit
                self.window = window
                self.clock = clock
                self._hits = {}

            def allow(self):
                now = self.clock()
                bucket = int(now // self.window)
                hits = self._hits.setdefault(bucket, 0)
                if hits >= self.limit:
                    return False
                self._hits[bucket] = hits + 1
                return True

            def retry_after(self):
                return 0.0
    """
    limiter_fixed = """
        from collections import deque


        class SlidingWindowLimiter:
            \"\"\"Allow at most `limit` calls per rolling `window` seconds.\"\"\"

            def __init__(self, limit, window, clock):
                if limit < 1 or window <= 0:
                    raise ValueError("limit and window must be positive")
                self.limit = limit
                self.window = window
                self.clock = clock
                self._hits = deque()

            def _prune(self, now):
                while self._hits and now - self._hits[0] >= self.window:
                    self._hits.popleft()

            def allow(self):
                now = self.clock()
                self._prune(now)
                if len(self._hits) >= self.limit:
                    return False
                self._hits.append(now)
                return True

            def retry_after(self):
                now = self.clock()
                self._prune(now)
                if len(self._hits) < self.limit:
                    return 0.0
                return max(0.0, self.window - (now - self._hits[0]))
    """
    tests = """
        from app.limiter import SlidingWindowLimiter


        class FakeClock:
            def __init__(self):
                self.t = 0.0

            def now(self):
                return self.t


        def test_sliding_window_blocks_across_boundary():
            clock = FakeClock()
            limiter = SlidingWindowLimiter(limit=2, window=10, clock=clock.now)
            clock.t = 9.0
            assert limiter.allow() is True
            assert limiter.allow() is True
            clock.t = 10.0
            assert limiter.allow() is False


        def test_sliding_window_retry_after_and_expiry():
            clock = FakeClock()
            limiter = SlidingWindowLimiter(limit=1, window=10, clock=clock.now)
            assert limiter.allow() is True
            clock.t = 4.0
            assert limiter.allow() is False
            assert limiter.retry_after() == 6.0
            clock.t = 10.0
            assert limiter.allow() is True
    """
    return _spec(
        title="Replace fixed-window limiter with a true sliding window",
        category="resilience",
        difficulty="medium",
        issue=(
            "`SlidingWindowLimiter(limit, window, clock)` in `app/limiter.py` uses fixed time buckets, so it allows "
            "`2 * limit` calls across a bucket boundary and `retry_after()` always returns 0. Replace it with a true "
            "sliding window: only calls newer than `now - window` count, and `retry_after()` returns the seconds until "
            "the oldest active call leaves the window (0.0 if a call would be allowed now)."
        ),
        files={"app/__init__.py": "", "app/limiter.py": limiter_buggy},
        test_file="tests/test_limiter.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_limiter.py::test_sliding_window_blocks_across_boundary",
            "tests/test_limiter.py::test_sliding_window_retry_after_and_expiry",
        ],
        search_pattern="class SlidingWindowLimiter",
        mock_plan=[
            _search("class SlidingWindowLimiter"),
            _read("app/limiter.py"),
            _edit("app/limiter.py", limiter_buggy, limiter_fixed),
            {"final": "Implemented a true sliding-window limiter with retry_after."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 11/15: dedupe keep last occurrence


def build_m11_dedupe_latest() -> dict[str, Any]:
    normalize_buggy = """
        def key_of(item, key):
            \"\"\"Normalize an item key for case-insensitive, whitespace-trimmed comparisons.\"\"\"
            return item[key]
    """
    normalize_fixed = """
        def key_of(item, key):
            \"\"\"Normalize an item key for case-insensitive, whitespace-trimmed comparisons.\"\"\"
            return str(item.get(key, "")).strip().lower()
    """
    dedupe_buggy = """
        from .normalize import key_of


        def dedupe_latest(items, key):
            \"\"\"Keep only the last occurrence of each key, ordered by where those last occurrences appear.\"\"\"
            seen = {}
            for item in items:
                seen[key_of(item, key)] = item
            return list(seen.values())
    """
    dedupe_fixed = """
        from .normalize import key_of


        def dedupe_latest(items, key):
            \"\"\"Keep only the last occurrence of each key, ordered by where those last occurrences appear.\"\"\"
            seen = set()
            result = []
            for item in reversed(items):
                k = key_of(item, key)
                if k in seen:
                    continue
                seen.add(k)
                result.append(item)
            result.reverse()
            return result
    """
    tests = """
        from app.dedupe import dedupe_latest
        from app.normalize import key_of


        def test_key_of_normalizes_case_and_space():
            assert key_of({"id": "  AbC "}, "id") == "abc"


        def test_dedupe_latest_keeps_last_and_orders_by_last_occurrence():
            items = [
                {"id": "A", "v": 1},
                {"id": "b", "v": 2},
                {"id": " a ", "v": 3},
            ]
            assert dedupe_latest(items, "id") == [
                {"id": "b", "v": 2},
                {"id": " a ", "v": 3},
            ]
    """
    return _spec(
        title="Deduplicate by normalized key keeping the last occurrence",
        category="data_grouping",
        difficulty="medium",
        issue=(
            "`dedupe_latest(items, key)` in `app/dedupe.py` must keep only the last occurrence of each key (where keys "
            "are compared case-insensitively with surrounding whitespace stripped via `key_of` in `app/normalize.py`), "
            "and the result must be ordered by where those surviving last occurrences appear in the input. Currently "
            "keys are not normalized and results are ordered by first occurrence instead of last. Fix both files."
        ),
        files={"app/__init__.py": "", "app/normalize.py": normalize_buggy, "app/dedupe.py": dedupe_buggy},
        test_file="tests/test_dedupe.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_dedupe.py::test_key_of_normalizes_case_and_space",
            "tests/test_dedupe.py::test_dedupe_latest_keeps_last_and_orders_by_last_occurrence",
        ],
        search_pattern="def dedupe_latest",
        mock_plan=[
            _search("def dedupe_latest"),
            _read("app/normalize.py"),
            _read("app/dedupe.py"),
            _edit("app/normalize.py", normalize_buggy, normalize_fixed),
            _edit("app/dedupe.py", dedupe_buggy, dedupe_fixed),
            {"final": "Fixed key normalization and last-occurrence ordering."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 12/15: glob matching with ** and *


def build_m12_glob_match() -> dict[str, Any]:
    paths_buggy = """
        def split_segments(path):
            \"\"\"Normalize a path into non-empty segments (handles './' and duplicate slashes).\"\"\"
            return [part for part in path.split("/") if part]
    """
    paths_fixed = """
        def split_segments(path):
            \"\"\"Normalize a path into non-empty segments (handles './' and duplicate slashes).\"\"\"
            normalized = (path or "").replace("\\\\", "/")
            parts = []
            for part in normalized.split("/"):
                if part in ("", "."):
                    continue
                parts.append(part)
            return parts
    """
    globmatch_buggy = """
        import fnmatch

        from .paths import split_segments


        def matches(path, pattern):
            \"\"\"Return True if `path` matches `pattern`; `*` stays within a segment, `**` crosses segments.\"\"\"
            return fnmatch.fnmatchcase(path, pattern)
    """
    globmatch_fixed = """
        from .paths import split_segments


        def _match_segments(path_parts, pattern_parts):
            if not pattern_parts:
                return not path_parts
            head = pattern_parts[0]
            if head == "**":
                # '**' matches zero or more whole segments
                for i in range(len(path_parts) + 1):
                    if _match_segments(path_parts[i:], pattern_parts[1:]):
                        return True
                return False
            if not path_parts:
                return False
            name = path_parts[0]
            if len(head) == 0 or ("*" not in head and "?" not in head):
                if head != name:
                    return False
            else:
                if not _wildcard_match(name, head):
                    return False
            return _match_segments(path_parts[1:], pattern_parts[1:])


        def _wildcard_match(name, pattern):
            # segment-level wildcard: '*' matches any run of chars, '?' one char
            import re

            regex = "^" + "".join(
                ".*" if ch == "*" else "." if ch == "?" else re.escape(ch) for ch in pattern
            ) + "$"
            return re.match(regex, name) is not None


        def matches(path, pattern):
            \"\"\"Return True if `path` matches `pattern`; `*` stays within a segment, `**` crosses segments.\"\"\"
            path_parts = split_segments(path)
            pattern_parts = split_segments(pattern)
            return _match_segments(path_parts, pattern_parts)
    """
    tests = """
        from app.globmatch import matches


        def test_star_does_not_cross_segments():
            assert matches("app/service.py", "app/*.py") is True
            assert matches("app/sub/x.py", "app/*.py") is False


        def test_double_star_matches_zero_or_more_segments():
            assert matches("app/sub/x.py", "app/**/*.py") is True
            assert matches("x.py", "**/*.py") is True
            assert matches("app/service.py", "app/**/*.py") is True


        def test_paths_are_normalized():
            assert matches("./app//service.py", "app/*.py") is True
    """
    return _spec(
        title="Fix glob matching so * stays within a path segment",
        category="string_parsing",
        difficulty="medium",
        issue=(
            "`matches(path, pattern)` in `app/globmatch.py` must match paths segment by segment: `*` and `?` only "
            "match inside one segment, `**` matches zero or more whole segments, and paths/patterns are normalized "
            "(leading `./`, duplicate slashes, backslashes) by `split_segments` in `app/paths.py`. It currently uses "
            "fnmatch on the whole string, so `*` leaks across `/` and `**` fails for zero segments. Fix both modules."
        ),
        files={"app/__init__.py": "", "app/paths.py": paths_buggy, "app/globmatch.py": globmatch_buggy},
        test_file="tests/test_globmatch.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_globmatch.py::test_star_does_not_cross_segments",
            "tests/test_globmatch.py::test_double_star_matches_zero_or_more_segments",
            "tests/test_globmatch.py::test_paths_are_normalized",
        ],
        search_pattern="def matches",
        mock_plan=[
            _search("def matches"),
            _read("app/paths.py"),
            _read("app/globmatch.py"),
            _edit("app/paths.py", paths_buggy, paths_fixed),
            _edit("app/globmatch.py", globmatch_buggy, globmatch_fixed),
            {"final": "Implemented segment-aware glob matching with ** support."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 13/15: dot/bracket path lookup


def build_m13_json_path() -> dict[str, Any]:
    tokens_buggy = """
        import re


        def split_path(path):
            \"\"\"Split 'a.b[1].c' or 'a\\\\.b' into lookup tokens (strings and integer indexes).\"\"\"
            return [part for part in path.split(".") if part]
    """
    tokens_fixed = """
        import re

        _TOKEN_RE = re.compile(r"(\\\\.|[^.\\\\])+|\\[(\\d+)\\]")


        def split_path(path):
            \"\"\"Split 'a.b[1].c' or 'a\\\\.b' into lookup tokens (strings and integer indexes).\"\"\"
            tokens = []
            buf = []
            i = 0
            n = len(path)

            def flush():
                if buf:
                    tokens.append("".join(buf))
                    buf.clear()

            while i < n:
                ch = path[i]
                if ch == ".":
                    flush()
                    i += 1
                    continue
                if ch == "\\\\":
                    if i + 1 >= n:
                        raise ValueError(f"dangling escape in {path!r}")
                    buf.append(path[i + 1])
                    i += 2
                    continue
                if ch == "[":
                    end = path.find("]", i)
                    if end == -1:
                        raise ValueError(f"unterminated index in {path!r}")
                    body = path[i + 1: end]
                    if not body.isdigit():
                        raise ValueError(f"invalid index in {path!r}")
                    flush()
                    tokens.append(int(body))
                    i = end + 1
                    continue
                buf.append(ch)
                i += 1
            flush()
            return tokens
    """
    lookup_buggy = """
        from .tokens import split_path


        def get_path(data, path, default=None):
            \"\"\"Resolve a dotted/bracketed path against nested dicts and lists.\"\"\"
            current = data
            for token in split_path(path):
                current = current[token]
            return current
    """
    lookup_fixed = """
        from .tokens import split_path


        def get_path(data, path, default=None):
            \"\"\"Resolve a dotted/bracketed path against nested dicts and lists.\"\"\"
            current = data
            try:
                for token in split_path(path):
                    if isinstance(current, list) and isinstance(token, int):
                        current = current[token]
                    elif isinstance(current, dict) and isinstance(token, str):
                        current = current[token]
                    else:
                        return default
                return current
            except (KeyError, IndexError, TypeError, ValueError):
                return default
    """
    tests = """
        from app.jsonlookup import get_path
        from app.tokens import split_path


        def test_split_path_handles_index_and_escaped_dot():
            assert split_path("a.b[1].c") == ["a", "b", 1, "c"]
            assert split_path("x\\\\.y") == ["x.y"]


        def test_get_path_resolves_and_falls_back():
            data = {"a": {"b": [10, {"c": 5}]}, "x.y": 1}
            assert get_path(data, "a.b[1].c") == 5
            assert get_path(data, "x\\\\.y") == 1
            assert get_path(data, "a.missing", "fallback") == "fallback"
            assert get_path(data, "a.b[9]", None) is None
            assert get_path(data, "a.b[0].c", None) is None
    """
    return _spec(
        title="Resolve dotted and indexed lookup paths safely",
        category="string_parsing",
        difficulty="medium",
        issue=(
            "`get_path(data, path, default=None)` in `app/jsonlookup.py` resolves paths like `a.b[1].c` and escaped "
            "literal dots like `x\\.y` against nested dicts/lists and returns `default` when anything is missing or "
            "of the wrong type. It currently crashes on failures and `split_path` in `app/tokens.py` ignores escapes "
            "and brackets. Fix both modules."
        ),
        files={"app/__init__.py": "", "app/tokens.py": tokens_buggy, "app/jsonlookup.py": lookup_buggy},
        test_file="tests/test_jsonlookup.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_jsonlookup.py::test_split_path_handles_index_and_escaped_dot",
            "tests/test_jsonlookup.py::test_get_path_resolves_and_falls_back",
        ],
        search_pattern="def get_path",
        mock_plan=[
            _search("def get_path"),
            _read("app/tokens.py"),
            _read("app/jsonlookup.py"),
            _edit("app/tokens.py", tokens_buggy, tokens_fixed),
            _edit("app/jsonlookup.py", lookup_buggy, lookup_fixed),
            {"final": "Implemented path tokenization and safe lookups."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 14/15: business days


def build_m14_business_days() -> dict[str, Any]:
    dates_buggy = """
        from datetime import date


        def parse_date(text):
            \"\"\"Parse an ISO date 'YYYY-MM-DD' into a date object.\"\"\"
            return date.fromisoformat(text)


        def is_weekend(day):
            \"\"\"Return True for Saturday and Sunday.\"\"\"
            return day.weekday() in (4, 5)
    """
    dates_fixed = """
        from datetime import date


        def parse_date(text):
            \"\"\"Parse an ISO date 'YYYY-MM-DD' into a date object.\"\"\"
            return date.fromisoformat(text)


        def is_weekend(day):
            \"\"\"Return True for Saturday and Sunday.\"\"\"
            return day.weekday() in (5, 6)
    """
    daterange_buggy = """
        from datetime import timedelta

        from .dates import is_weekend, parse_date


        def business_days(start, end, holidays=None):
            \"\"\"Count weekdays in the inclusive range [start, end], skipping `holidays`.\"\"\"
            cur = parse_date(start)
            last = parse_date(end)
            count = 0
            while cur < last:
                count += 1
                cur += timedelta(days=1)
            return count
    """
    daterange_fixed = """
        from datetime import timedelta

        from .dates import is_weekend, parse_date


        def business_days(start, end, holidays=None):
            \"\"\"Count weekdays in the inclusive range [start, end], skipping `holidays`.\"\"\"
            cur = parse_date(start)
            last = parse_date(end)
            skip = {parse_date(h) for h in (holidays or set())}
            if cur > last:
                return 0
            count = 0
            while cur <= last:
                if not is_weekend(cur) and cur not in skip:
                    count += 1
                cur += timedelta(days=1)
            return count
    """
    tests = """
        import pytest

        from app.daterange import business_days
        from app.dates import is_weekend, parse_date


        def test_is_weekend_matches_calendar():
            assert is_weekend(parse_date("2024-01-06")) is True   # Saturday
            assert is_weekend(parse_date("2024-01-07")) is True   # Sunday
            assert is_weekend(parse_date("2024-01-05")) is False  # Friday


        def test_business_days_inclusive_and_holidays():
            assert business_days("2024-01-05", "2024-01-08") == 2
            assert business_days("2024-01-05", "2024-01-08", holidays={"2024-01-08"}) == 1
            assert business_days("2024-01-08", "2024-01-05") == 0


        def test_business_days_rejects_bad_date():
            with pytest.raises(ValueError):
                business_days("2024-13-01", "2024-12-31")
    """
    return _spec(
        title="Fix weekend detection and inclusive business-day counting",
        category="date_logic",
        difficulty="medium",
        issue=(
            "`business_days(start, end, holidays=None)` in `app/daterange.py` must count weekdays in the inclusive "
            "range `[start, end]`, skipping weekend days and any ISO dates in `holidays`. `is_weekend` in "
            "`app/dates.py` currently treats Friday/Saturday as the weekend, and `business_days` excludes the end date "
            "and ignores holidays. Fix both modules; invalid dates should raise `ValueError`."
        ),
        files={"app/__init__.py": "", "app/dates.py": dates_buggy, "app/daterange.py": daterange_buggy},
        test_file="tests/test_daterange.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_daterange.py::test_is_weekend_matches_calendar",
            "tests/test_daterange.py::test_business_days_inclusive_and_holidays",
            "tests/test_daterange.py::test_business_days_rejects_bad_date",
        ],
        search_pattern="def business_days",
        mock_plan=[
            _search("def business_days"),
            _read("app/dates.py"),
            _read("app/daterange.py"),
            _edit("app/dates.py", dates_buggy, dates_fixed),
            _edit("app/daterange.py", daterange_buggy, daterange_fixed),
            {"final": "Fixed weekend detection and inclusive business day counting."},
        ],
    )


# ---------------------------------------------------------------------------
# MEDIUM 15/15: cents ledger with overdraft protection


def build_m15_cents_ledger() -> dict[str, Any]:
    money_buggy = """
        def to_cents(amount):
            \"\"\"Convert a decimal amount (e.g. 19.99) to integer cents, rounding half up.\"\"\"
            return int(float(amount) * 100)


        def format_cents(cents):
            \"\"\"Format integer cents as a decimal string, e.g. 1230 -> '12.30'.\"\"\"
            return f"{cents / 100:.2f}"
    """
    money_fixed = """
        from decimal import Decimal, ROUND_HALF_UP


        def to_cents(amount):
            \"\"\"Convert a decimal amount (e.g. 19.99) to integer cents, rounding half up.\"\"\"
            value = (Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            return int(value)


        def format_cents(cents):
            \"\"\"Format integer cents as a decimal string, e.g. 1230 -> '12.30'.\"\"\"
            sign = "-" if cents < 0 else ""
            cents = abs(int(cents))
            return f"{sign}{cents // 100}.{cents % 100:02d}"
    """
    ledger_buggy = """
        from .money import format_cents, to_cents


        class Ledger:
            \"\"\"Apply deposit/withdraw transactions per account; balances are returned in integer cents.\"\"\"

            def __init__(self):
                self.balances = {}

            def apply(self, transactions):
                \"\"\"Apply deposit/withdraw transactions; withdrawing more than the balance raises ValueError.\"\"\"
                for txn in transactions:
                    account = txn["account"]
                    amount = to_cents(txn["amount"])
                    if txn["type"] == "deposit":
                        self.balances[account] = self.balances.get(account, 0) + amount
                    elif txn["type"] == "withdraw":
                        self.balances[account] = self.balances.get(account, 0) - amount
                    else:
                        raise ValueError(f"unknown transaction type: {txn['type']!r}")
                return dict(self.balances)
    """
    ledger_fixed = """
        from .money import format_cents, to_cents


        class Ledger:
            \"\"\"Apply deposit/withdraw transactions per account; balances are returned in integer cents.\"\"\"

            def __init__(self):
                self.balances = {}

            def apply(self, transactions):
                \"\"\"Apply deposit/withdraw transactions; withdrawing more than the balance raises ValueError.\"\"\"
                working = dict(self.balances)
                for txn in transactions:
                    account = txn["account"]
                    amount = to_cents(txn["amount"])
                    if amount < 0:
                        raise ValueError("amount must not be negative")
                    if txn["type"] == "deposit":
                        working[account] = working.get(account, 0) + amount
                    elif txn["type"] == "withdraw":
                        current = working.get(account, 0)
                        if amount > current:
                            raise ValueError(f"insufficient funds for {account}")
                        working[account] = current - amount
                    else:
                        raise ValueError(f"unknown transaction type: {txn['type']!r}")
                self.balances = working
                return dict(self.balances)
    """
    tests = """
        import pytest

        from app.ledger import Ledger
        from app.money import format_cents, to_cents


        def test_money_converts_cents_exactly():
            assert to_cents(19.99) == 1999
            assert to_cents("0.01") == 1
            assert to_cents(2.675) == 268
            assert format_cents(1230) == "12.30"
            assert format_cents(-5) == "-0.05"


        def test_ledger_balances_and_overdraft_is_atomic():
            ledger = Ledger()
            out = ledger.apply([
                {"account": "a", "amount": 19.99, "type": "deposit"},
                {"account": "a", "amount": 0.01, "type": "deposit"},
            ])
            assert out == {"a": 2000}

            with pytest.raises(ValueError):
                ledger.apply([
                    {"account": "a", "amount": 5.00, "type": "withdraw"},
                    {"account": "a", "amount": 100.00, "type": "withdraw"},
                ])
            # failed batch must not partially apply
            assert ledger.balances == {"a": 2000}
    """
    return _spec(
        title="Fix cent conversion and atomic overdraft checks in Ledger",
        category="stateful_ledger",
        difficulty="medium",
        issue=(
            "`to_cents` in `app/money.py` must convert decimal amounts to integer cents without float error (round "
            "half up) and `format_cents` must format integer cents exactly. `Ledger.apply` in `app/ledger.py` must "
            "apply a batch of deposit/withdraw transactions atomically: if any withdrawal overdraws its account, "
            "raise `ValueError` and leave balances unchanged. Currently float rounding loses a cent and overdrafts "
            "are allowed and partially applied. Fix both modules."
        ),
        files={"app/__init__.py": "", "app/money.py": money_buggy, "app/ledger.py": ledger_buggy},
        test_file="tests/test_ledger.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_ledger.py::test_money_converts_cents_exactly",
            "tests/test_ledger.py::test_ledger_balances_and_overdraft_is_atomic",
        ],
        search_pattern="class Ledger",
        mock_plan=[
            _search("class Ledger"),
            _read("app/money.py"),
            _read("app/ledger.py"),
            _edit("app/money.py", money_buggy, money_fixed),
            _edit("app/ledger.py", ledger_buggy, ledger_fixed),
            {"final": "Fixed exact cent conversion and atomic overdraft checks."},
        ],
    )


# ---------------------------------------------------------------------------
# HARD 1/5: LRU + TTL cache with stats


def build_h01_lru_ttl() -> dict[str, Any]:
    clock_buggy = """
        class ManualClock:
            \"\"\"Deterministic clock for tests; call() returns current seconds.\"\"\"

            def __init__(self, start=0.0):
                self.now = float(start)

            def call(self):
                return self.now

            def advance(self, seconds):
                self.now += float(seconds)
    """
    clock_fixed = clock_buggy  # unchanged in this task (kept as a module to read)
    lru_buggy = """
        class LRUCache:
            \"\"\"Bounded cache with TTL and LRU eviction.

            - capacity must be >= 1 (else ValueError)
            - get(key) returns default when missing; expired entries are removed and
              counted in stats["expirations"]; hits/misses are tracked
            - get() on a live entry marks it most-recently-used
            - peek(key) reads without changing recency or stats
            - set() inserts or updates (refreshing TTL), then purges expired entries
              and evicts the least-recently-used entry when over capacity
              (counting in stats["evictions"])
            - stats["hits"], stats["misses"], stats["evictions"], stats["expirations"]
            \"\"\"

            def __init__(self, capacity, ttl, clock):
                if capacity < 1:
                    raise ValueError("capacity must be >= 1")
                if ttl <= 0:
                    raise ValueError("ttl must be positive")
                self.capacity = capacity
                self.ttl = ttl
                self.clock = clock
                self._data = {}
                self.stats = {"hits": 0, "misses": 0, "evictions": 0, "expirations": 0}

            def _drop_expired(self):
                return 0

            def set(self, key, value):
                self._data[key] = value

            def get(self, key, default=None):
                return self._data.get(key, default)

            def peek(self, key, default=None):
                return self._data.get(key, default)

            def __len__(self):
                return len(self._data)
    """
    lru_fixed = """
        from collections import OrderedDict


        class LRUCache:
            \"\"\"Bounded cache with TTL and LRU eviction.

            - capacity must be >= 1 (else ValueError)
            - get(key) returns default when missing; expired entries are removed and
              counted in stats["expirations"]; hits/misses are tracked
            - get() on a live entry marks it most-recently-used
            - peek(key) reads without changing recency or stats
            - set() inserts or updates (refreshing TTL), then purges expired entries
              and evicts the least-recently-used entry when over capacity
              (counting in stats["evictions"])
            - stats["hits"], stats["misses"], stats["evictions"], stats["expirations"]
            \"\"\"

            def __init__(self, capacity, ttl, clock):
                if capacity < 1:
                    raise ValueError("capacity must be >= 1")
                if ttl <= 0:
                    raise ValueError("ttl must be positive")
                self.capacity = capacity
                self.ttl = ttl
                self.clock = clock
                self._data = OrderedDict()
                self.stats = {"hits": 0, "misses": 0, "evictions": 0, "expirations": 0}

            def _drop_expired(self):
                now = self.clock()
                expired = [k for k, (_v, exp) in self._data.items() if now >= exp]
                for k in expired:
                    del self._data[k]
                self.stats["expirations"] += len(expired)
                return len(expired)

            def set(self, key, value):
                self._drop_expired()
                now = self.clock()
                if key in self._data:
                    del self._data[key]
                self._data[key] = (value, now + self.ttl)
                while len(self._data) > self.capacity:
                    self._data.popitem(last=False)
                    self.stats["evictions"] += 1

            def get(self, key, default=None):
                self._drop_expired()
                entry = self._data.get(key)
                if entry is None:
                    self.stats["misses"] += 1
                    return default
                value, expires_at = entry
                if self.clock() >= expires_at:
                    del self._data[key]
                    self.stats["expirations"] += 1
                    self.stats["misses"] += 1
                    return default
                self._data.move_to_end(key)
                self.stats["hits"] += 1
                return value

            def peek(self, key, default=None):
                entry = self._data.get(key)
                if entry is None:
                    return default
                value, expires_at = entry
                if self.clock() >= expires_at:
                    return default
                return value

            def __len__(self):
                return len(self._data)
    """
    tests = """
        import pytest

        from app.clock import ManualClock
        from app.lru import LRUCache


        def test_lru_eviction_respects_recency_and_zero_capacity():
            clock = ManualClock()
            cache = LRUCache(capacity=2, ttl=100, clock=clock.call)
            cache.set("a", 1)
            cache.set("b", 2)
            assert cache.get("a") == 1          # a becomes most-recently-used
            cache.set("c", 3)                    # evicts b
            assert cache.get("b") is None
            assert cache.get("a") == 1
            assert cache.get("c") == 3
            assert cache.stats["evictions"] == 1
            with pytest.raises(ValueError):
                LRUCache(capacity=0, ttl=10, clock=clock.call)


        def test_ttl_expiry_and_stats():
            clock = ManualClock()
            cache = LRUCache(capacity=5, ttl=10, clock=clock.call)
            cache.set("k", "v")
            clock.advance(10)
            assert cache.get("k") is None
            assert cache.stats["expirations"] == 1
            assert cache.stats["misses"] == 1
            assert len(cache) == 0


        def test_peek_does_not_change_recency_or_stats():
            clock = ManualClock()
            cache = LRUCache(capacity=2, ttl=100, clock=clock.call)
            cache.set("a", 1)
            cache.set("b", 2)
            assert cache.peek("a") == 1
            assert cache.stats == {"hits": 0, "misses": 0, "evictions": 0, "expirations": 0}
            cache.set("c", 3)                    # a is still LRU -> evicted
            assert cache.peek("a") is None
            assert cache.get("b") == 2
    """
    return _spec(
        title="Implement LRU+TTL cache with hit/miss and eviction stats",
        category="stateful_cache",
        difficulty="hard",
        issue=(
            "`LRUCache(capacity, ttl, clock)` in `app/lru.py` must combine bounded LRU eviction with TTL expiry: "
            "`get` removes expired entries (incrementing `stats['expirations']`) and tracks hits/misses while marking "
            "live entries most-recently-used; `peek` reads without touching recency or stats; `set` refreshes TTL, "
            "purges expired entries first and evicts the least-recently-used entry (incrementing `stats['evictions']`) "
            "when over capacity. The current skeleton ignores TTL, recency and stats entirely. Implement it."
        ),
        files={"app/__init__.py": "", "app/clock.py": clock_fixed, "app/lru.py": lru_buggy},
        test_file="tests/test_lru.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_lru.py::test_lru_eviction_respects_recency_and_zero_capacity",
            "tests/test_lru.py::test_ttl_expiry_and_stats",
            "tests/test_lru.py::test_peek_does_not_change_recency_or_stats",
        ],
        search_pattern="class LRUCache",
        mock_plan=[
            _search("class LRUCache"),
            _read("app/clock.py"),
            _read("app/lru.py"),
            _edit("app/lru.py", lru_buggy, lru_fixed),
            {"final": "Implemented LRU+TTL cache with eviction, expiry and stats."},
        ],
    )


# ---------------------------------------------------------------------------
# HARD 2/5: deterministic topological sort + cycle detection


def build_h02_toposort() -> dict[str, Any]:
    heap_buggy = """
        class MinHeap:
            \"\"\"Push/pop-min helpers; a plain list used here is fine for tiny inputs.\"\"\"

            def __init__(self):
                self.items = []

            def push(self, item):
                self.items.append(item)

            def pop(self):
                return self.items.pop(0)

            def __bool__(self):
                return bool(self.items)
    """
    heap_fixed = """
        import heapq


        class MinHeap:
            \"\"\"Push/pop-min helpers (heapq).\"\"\"

            def __init__(self):
                self.items = []

            def push(self, item):
                heapq.heappush(self.items, item)

            def pop(self):
                return heapq.heappop(self.items)

            def __bool__(self):
                return bool(self.items)
    """
    graph_buggy = """
        from .heap import MinHeap


        def topo_sort(graph):
            \"\"\"Return a deterministic topological order of `graph` ({node: [dependencies]}).

            Ready nodes are emitted in lexicographic order. Raises ValueError on cycles
            (message contains the involved nodes) or unknown dependencies.
            \"\"\"
            order = []
            state = {}

            def visit(node):
                if state.get(node) == 2:
                    return
                if state.get(node) == 1:
                    raise ValueError(f"cycle detected at {node}")
                state[node] = 1
                for dep in graph.get(node, []):
                    visit(dep)
                state[node] = 2
                order.append(node)

            for node in graph:
                visit(node)
            return order
    """
    graph_fixed = """
        from .heap import MinHeap


        def topo_sort(graph):
            \"\"\"Return a deterministic topological order of `graph` ({node: [dependencies]}).

            Ready nodes are emitted in lexicographic order. Raises ValueError on cycles
            (message contains the involved nodes) or unknown dependencies.
            \"\"\"
            nodes = set(graph)
            for deps in graph.values():
                for dep in deps:
                    if dep not in nodes:
                        raise ValueError(f"unknown dependency: {dep}")
            indegree = {n: len(set(graph.get(n, []))) for n in nodes}
            dependents = {n: set() for n in nodes}
            for node, deps in graph.items():
                for dep in set(deps):
                    dependents[dep].add(node)
            heap = MinHeap()
            for node in sorted(n for n, deg in indegree.items() if deg == 0):
                heap.push(node)
            order = []
            while heap:
                node = heap.pop()
                order.append(node)
                for nxt in dependents[node]:
                    indegree[nxt] -= 1
                    if indegree[nxt] == 0:
                        heap.push(nxt)
            if len(order) != len(nodes):
                stuck = sorted(n for n, deg in indegree.items() if deg > 0)
                raise ValueError("cycle detected involving: " + ", ".join(stuck))
            return order
    """
    tests = """
        import pytest

        from app.graph import topo_sort


        def test_topo_sort_dependencies_before_dependents():
            graph = {"c": ["a", "b"], "a": ["b"], "b": []}
            assert topo_sort(graph) == ["b", "a", "c"]


        def test_topo_sort_is_lexicographically_deterministic():
            graph = {"c": ["a"], "b": [], "a": []}
            assert topo_sort(graph) == ["a", "b", "c"]
            graph2 = {"d": ["a"], "b": [], "a": []}
            assert topo_sort(graph2) == ["a", "b", "d"]


        def test_topo_sort_detects_cycle_and_unknown_dependency():
            with pytest.raises(ValueError) as exc:
                topo_sort({"a": ["b"], "b": ["a"]})
            assert "a" in str(exc.value) and "b" in str(exc.value)
            with pytest.raises(ValueError):
                topo_sort({"a": ["missing"]})
    """
    return _spec(
        title="Implement deterministic topological sort with cycle detection",
        category="graph_algorithm",
        difficulty="hard",
        issue=(
            "`topo_sort(graph)` in `app/graph.py` takes `{node: [dependencies]}` and must return an order where every "
            "dependency appears before its dependent, breaking ties lexicographically, using a proper min-heap from "
            "`app/heap.py` (currently a FIFO list). Cycles must raise `ValueError` whose message names the involved "
            "nodes, and unknown dependencies must raise `ValueError`. Fix both modules."
        ),
        files={"app/__init__.py": "", "app/heap.py": heap_buggy, "app/graph.py": graph_buggy},
        test_file="tests/test_graph.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_graph.py::test_topo_sort_dependencies_before_dependents",
            "tests/test_graph.py::test_topo_sort_is_lexicographically_deterministic",
            "tests/test_graph.py::test_topo_sort_detects_cycle_and_unknown_dependency",
        ],
        search_pattern="def topo_sort",
        mock_plan=[
            _search("def topo_sort"),
            _read("app/heap.py"),
            _read("app/graph.py"),
            _edit("app/heap.py", heap_buggy, heap_fixed),
            _edit("app/graph.py", graph_buggy, graph_fixed),
            {"final": "Implemented Kahn topological sort with heap tie-break and cycle reporting."},
        ],
    )


# ---------------------------------------------------------------------------
# HARD 3/5: predicate expression evaluator (precedence, parens, null semantics)


def build_h03_predicate_eval() -> dict[str, Any]:
    lexer_buggy = """
        OPS = ("==", "!=", ">=", "<=", ">", "<", "(", ")")


        def tokenize(text):
            \"\"\"Tokenize a predicate expression into identifiers, literals and operators.\"\"\"
            return text.split()
    """
    lexer_fixed = """
        OPS = ("==", "!=", ">=", "<=", ">", "<", "(", ")")


        def tokenize(text):
            \"\"\"Tokenize a predicate expression into identifiers, literals and operators.\"\"\"
            tokens = []
            i = 0
            n = len(text)
            while i < n:
                ch = text[i]
                if ch.isspace():
                    i += 1
                    continue
                if ch in ("'", '"'):
                    quote = ch
                    i += 1
                    buf = []
                    while i < n and text[i] != quote:
                        buf.append(text[i])
                        i += 1
                    if i >= n:
                        raise ValueError("unterminated string")
                    tokens.append("".join(buf))
                    i += 1
                    continue
                matched = False
                for op in OPS:
                    if text.startswith(op, i):
                        tokens.append(op)
                        i += len(op)
                        matched = True
                        break
                if matched:
                    continue
                if ch in "()":
                    tokens.append(ch)
                    i += 1
                    continue
                start = i
                while i < n and (text[i].isalnum() or text[i] in "_."):
                    i += 1
                if start == i:
                    raise ValueError(f"unexpected character: {ch!r}")
                tokens.append(text[start:i])
            return tokens
    """
    parser_buggy = """
        def parse(tokens):
            \"\"\"Parse tokens into an AST; supports or/and/not, parentheses and comparisons.\"\"\"
            pos = 0

            def peek():
                return tokens[pos] if pos < len(tokens) else None

            def take():
                nonlocal pos
                token = tokens[pos]
                pos += 1
                return token

            def primary():
                token = take()
                if token == "not":
                    return ("not", primary())
                if token == "(":
                    node = parse_or()
                    if take() != ")":
                        raise ValueError("expected )")
                    return node
                ident = token
                op = take()
                value = take()
                return ("cmp", ident, op, value)

            def parse_and():
                node = primary()
                while peek() == "and":
                    take()
                    node = ("and", node, primary())
                return node

            def parse_or():
                node = parse_and()
                while peek() == "or":
                    take()
                    node = ("or", node, parse_and())
                return node

            return parse_or()
    """
    # The buggy parser above actually implements precedence correctly; introduce
    # the intended defect explicitly: flat left-to-right chain without precedence
    # or parentheses support.
    parser_buggy = """
        def parse(tokens):
            \"\"\"Parse tokens into an AST; supports or/and/not, parentheses and comparisons.\"\"\"
            pos = 0

            def take():
                nonlocal pos
                if pos >= len(tokens):
                    raise ValueError("unexpected end of expression")
                token = tokens[pos]
                pos += 1
                return token

            def atom():
                token = take()
                if token == "not":
                    return ("not", atom())
                ident = token
                op = take()
                value = take()
                return ("cmp", ident, op, value)

            node = atom()
            while pos < len(tokens):
                op = take()
                if op == "or":
                    node = ("or", node, atom())
                elif op == "and":
                    node = ("and", node, atom())
                else:
                    raise ValueError(f"unexpected token: {op!r}")
            return node
    """
    parser_fixed = """
        def parse(tokens):
            \"\"\"Parse tokens into an AST; supports or/and/not, parentheses and comparisons.\"\"\"
            pos = 0

            def peek():
                return tokens[pos] if pos < len(tokens) else None

            def take():
                nonlocal pos
                if pos >= len(tokens):
                    raise ValueError("unexpected end of expression")
                token = tokens[pos]
                pos += 1
                return token

            def primary():
                token = take()
                if token == "not":
                    return ("not", primary())
                if token == "(":
                    node = parse_or()
                    if take() != ")":
                        raise ValueError("expected ')'")
                    return node
                ident = token
                op = take()
                if op not in ("==", "!=", ">", ">=", "<", "<="):
                    raise ValueError(f"expected comparison operator, got {op!r}")
                value = take()
                return ("cmp", ident, op, value)

            def parse_and():
                node = primary()
                while peek() == "and":
                    take()
                    node = ("and", node, primary())
                return node

            def parse_or():
                node = parse_and()
                while peek() == "or":
                    take()
                    node = ("or", node, parse_and())
                return node

            ast = parse_or()
            if pos != len(tokens):
                raise ValueError(f"unexpected trailing token: {tokens[pos]!r}")
            return ast
    """
    evaluator_buggy = """
        from .lexer import tokenize


        def _literal(token):
            if token == "true":
                return True
            if token == "false":
                return False
            if token == "null":
                return None
            try:
                return int(token)
            except ValueError:
                return token


        def evaluate(expr, context):
            \"\"\"Evaluate a predicate such as `age >= 18 and (city == 'Paris' or vip == true)`.\"\"\"
            tokens = tokenize(expr)
            from .parser import parse

            ast = parse(tokens)

            def run(node):
                kind = node[0]
                if kind == "and":
                    return run(node[1]) and run(node[2])
                if kind == "or":
                    return run(node[1]) or run(node[2])
                if kind == "not":
                    return not run(node[1])
                _, ident, op, raw = node
                left = context.get(ident)
                right = _literal(raw)
                if left is None or right is None:
                    if op == "==":
                        return left == right
                    if op == "!=":
                        return left != right
                    return False
                if op == "==":
                    return left == right
                if op == "!=":
                    return left != right
                if type(left) is not type(right):
                    return False
                if op == ">":
                    return left > right
                if op == ">=":
                    return left >= right
                if op == "<":
                    return left < right
                if op == "<=":
                    return left <= right
                raise ValueError(f"unknown operator: {op!r}")

            return bool(run(ast))
    """
    evaluator_fixed = evaluator_buggy  # unchanged; the bugs live in lexer + parser
    tests = """
        import pytest

        from app.evaluator import evaluate


        def test_precedence_and_parentheses():
            ctx1 = {"age": 20, "city": "New York", "vip": False}
            assert evaluate("age >= 18 and (city == 'New York' or vip == true)", ctx1) is True
            ctx2 = {"age": 17, "city": "New York", "vip": True}
            assert evaluate("age >= 18 and (city == 'New York' or vip == true)", ctx2) is False
            # and binds tighter than or: 10 > 5 or (10 > 5 and 0 > 5) -> True
            # (a flat left-to-right parser would evaluate (True or True) and False -> False)
            assert evaluate("a > 5 or b > 5 and c > 5", {"a": 10, "b": 10, "c": 0}) is True
            assert evaluate("a > 5 or b > 5 and c > 5", {"a": 1, "b": 10, "c": 1}) is False


        def test_null_and_missing_semantics():
            assert evaluate("missing > 1", {}) is False
            assert evaluate("missing == null", {}) is True
            assert evaluate("not active == false", {"active": True}) is True


        def test_invalid_expression_raises():
            with pytest.raises(ValueError):
                evaluate("age >= ", {})
            with pytest.raises(ValueError):
                evaluate("(age >= 18", {})
    """
    return _spec(
        title="Build a predicate evaluator with precedence, parentheses and null semantics",
        category="expression_eval",
        difficulty="hard",
        issue=(
            "`evaluate(expr, context)` in `app/evaluator.py` evaluates boolean predicates over a dict: comparisons "
            "`== != > >= < <=` against int, string, `true`, `false`, `null` literals, combined with `not`, `and`, `or` "
            "and parentheses (`and` binds tighter than `or`; `not` applies to the following comparison). Missing "
            "fields are `None`; ordering comparisons with `None` are False while equality works. Malformed input must "
            "raise `ValueError`. The lexer in `app/lexer.py` currently only splits on spaces (breaking quoted strings "
            "with spaces and operators without spaces) and the parser in `app/parser.py` is flat left-to-right with "
            "no parentheses. Fix both modules."
        ),
        files={
            "app/__init__.py": "",
            "app/lexer.py": lexer_buggy,
            "app/parser.py": parser_buggy,
            "app/evaluator.py": evaluator_fixed,
        },
        test_file="tests/test_predicate.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_predicate.py::test_precedence_and_parentheses",
            "tests/test_predicate.py::test_null_and_missing_semantics",
            "tests/test_predicate.py::test_invalid_expression_raises",
        ],
        search_pattern="def evaluate",
        mock_plan=[
            _search("def evaluate"),
            _read("app/lexer.py"),
            _read("app/parser.py"),
            _read("app/evaluator.py"),
            _edit("app/lexer.py", lexer_buggy, lexer_fixed),
            _edit("app/parser.py", parser_buggy, parser_fixed),
            {"final": "Implemented lexer and precedence-aware parser for predicates."},
        ],
    )


# ---------------------------------------------------------------------------
# HARD 4/5: unified diff and applying patches with context verification


def build_h04_patch_engine() -> dict[str, Any]:
    context_buggy = """
        class PatchError(Exception):
            \"\"\"Raised when a patch does not apply cleanly.\"\"\"
    """
    context_fixed = context_buggy
    diff_buggy = """
        import difflib


        def make_diff(old_text, new_text, context=1):
            \"\"\"Return a unified diff string between old_text and new_text with `context` lines.\"\"\"
            old_lines = old_text.splitlines(keepends=True)
            new_lines = new_text.splitlines(keepends=True)
            return "".join(
                difflib.unified_diff(old_lines, new_lines, fromfile="a", tofile="b", n=context)
            )
    """
    diff_fixed = diff_buggy  # difflib is fine; the bug lives in the patch applier
    patch_buggy = """
        from .context import PatchError


        def apply_patch(old_text, patch_text):
            \"\"\"Apply a unified diff to old_text, verifying every context/removed line.

            Raises PatchError when the patch does not match. A multi-hunk patch must
            produce the same result as applying each change to the original text.
            \"\"\"
            if not patch_text:
                return old_text
            old_lines = old_text.splitlines(keepends=True)
            result = []
            old_idx = 0
            lines = patch_text.splitlines(keepends=True)
            i = 0
            while i < len(lines):
                line = lines[i]
                if line.startswith("---") or line.startswith("+++") or line.startswith("@@") or line.startswith("\\\\"):
                    i += 1
                    continue
                if line.startswith(" "):
                    result.append(old_lines[old_idx])
                    old_idx += 1
                elif line.startswith("-"):
                    old_idx += 1
                elif line.startswith("+"):
                    result.append(line[1:])
                i += 1
            return "".join(result)
    """
    patch_fixed = """
        from .context import PatchError


        def _parse_hunks(lines):
            hunks = []
            current = None
            for line in lines:
                if line.startswith("---") or line.startswith("+++") or line.startswith("\\\\"):
                    continue
                if line.startswith("@@"):
                    current = []
                    hunks.append(current)
                    continue
                if current is None:
                    raise PatchError("patch has content before the first hunk")
                current.append(line)
            if not hunks:
                raise PatchError("patch has no hunks")
            return hunks


        def apply_patch(old_text, patch_text):
            \"\"\"Apply a unified diff to old_text, verifying every context/removed line.

            Raises PatchError when the patch does not match. A multi-hunk patch must
            produce the same result as applying each change to the original text.
            \"\"\"
            if not patch_text:
                return old_text
            old_lines = old_text.splitlines(keepends=True)
            lines = patch_text.splitlines(keepends=True)
            hunks = _parse_hunks(lines)
            out = []
            old_idx = 0
            for hunk in hunks:
                # locate the hunk in the remaining original lines (context-aware)
                match_at = None
                search_from = old_idx
                while search_from <= len(old_lines):
                    if _hunk_matches(old_lines, search_from, hunk):
                        match_at = search_from
                        break
                    search_from += 1
                if match_at is None:
                    raise PatchError("hunk does not apply cleanly: context mismatch")
                out.extend(old_lines[old_idx:match_at])
                old_idx = match_at
                for line in hunk:
                    if line.startswith(" "):
                        out.append(line[1:])
                        old_idx += 1
                    elif line.startswith("-"):
                        old_idx += 1
                    elif line.startswith("+"):
                        out.append(line[1:])
                    else:
                        raise PatchError("malformed hunk line")
            out.extend(old_lines[old_idx:])
            return "".join(out)


        def _hunk_matches(old_lines, start, hunk):
            idx = start
            for line in hunk:
                if line.startswith("+") or line.startswith("\\\\"):
                    continue
                if not (line.startswith(" ") or line.startswith("-")):
                    return False
                if idx >= len(old_lines):
                    return False
                if old_lines[idx] != line[1:]:
                    return False
                idx += 1
            return True
    """
    tests = """
        import pytest

        from app.context import PatchError
        from app.diff import make_diff
        from app.patch import apply_patch


        def test_roundtrip_single_and_multi_hunk():
            old = "a\\nb\\nc\\nd\\ne\\nf\\n"
            new = "a\\nB\\nc\\nd\\ne\\nF\\n"
            patch = make_diff(old, new, context=1)
            assert apply_patch(old, patch) == new
            assert "@@" in patch and "-b" in patch and "+B" in patch


        def test_patch_rejects_context_mismatch():
            old = "a\\nb\\nc\\nd\\ne\\n"
            new = "a\\nb\\nX\\nd\\ne\\n"
            patch = make_diff(old, new, context=1)
            with pytest.raises(PatchError):
                apply_patch("a\\nb\\nZ\\nd\\ne\\n", patch)
            with pytest.raises(PatchError):
                apply_patch("a\\nb\\nc\\nd\\ne\\n", "garbage patch\\n")


        def test_patch_handles_insertions_and_deletions():
            old = "x\\ny\\nz\\n"
            new = "x\\nnew1\\nnew2\\nz\\n"
            assert apply_patch(old, make_diff(old, new, context=1)) == new
            new2 = "x\\nz\\n"
            assert apply_patch(old, make_diff(old, new2, context=1)) == new2
    """
    return _spec(
        title="Implement a unified-diff patch applier with context verification",
        category="patch_engine",
        difficulty="hard",
        issue=(
            "`make_diff(old_text, new_text, context=1)` in `app/diff.py` produces a unified diff; `apply_patch(old_text, "
            "patch_text)` in `app/patch.py` must reconstruct the new text from that diff. Today `apply_patch` ignores "
            "hunk headers and context, blindly walking lines, so mismatched context is not detected and multi-hunk "
            "patches corrupt the result. Implement a proper applier that verifies every context/removed line against "
            "the original (raising `PatchError` from `app/context.py` on mismatch, empty patch content, or malformed "
            "input), handles insertions/deletions and multiple hunks, and round-trips with `make_diff`."
        ),
        files={
            "app/__init__.py": "",
            "app/context.py": context_buggy,
            "app/diff.py": diff_buggy,
            "app/patch.py": patch_buggy,
        },
        test_file="tests/test_patch.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_patch.py::test_roundtrip_single_and_multi_hunk",
            "tests/test_patch.py::test_patch_rejects_context_mismatch",
            "tests/test_patch.py::test_patch_handles_insertions_and_deletions",
        ],
        search_pattern="def apply_patch",
        mock_plan=[
            _search("def apply_patch"),
            _read("app/context.py"),
            _read("app/diff.py"),
            _read("app/patch.py"),
            _edit("app/patch.py", patch_buggy, patch_fixed),
            {"final": "Implemented a context-verifying unified diff applier."},
        ],
    )


# ---------------------------------------------------------------------------
# HARD 5/5: HTTP-like router with typed params, precedence and 405


def build_h05_router() -> dict[str, Any]:
    errors_buggy = """
        class RouteError(Exception):
            \"\"\"Base class for routing errors.\"\"\"


        class NotFound(RouteError):
            \"\"\"No route matched the path.\"\"\"


        class MethodNotAllowed(RouteError):
            \"\"\"Path exists but the method is not supported.\"\"\"

            def __init__(self, allowed):
                self.allowed = sorted(allowed)
                super().__init__("method not allowed: " + ", ".join(self.allowed))
    """
    errors_fixed = errors_buggy
    params_buggy = """
        def convert(value, type_name):
            \"\"\"Convert a path segment to the declared type: 'str' (default), 'int' or 'uuid'.\"\"\"
            return value
    """
    params_fixed = """
        import uuid


        def convert(value, type_name):
            \"\"\"Convert a path segment to the declared type: 'str' (default), 'int' or 'uuid'.\"\"\"
            if type_name in (None, "str"):
                return value
            if type_name == "int":
                try:
                    return int(value)
                except ValueError as exc:
                    raise ValueError(f"invalid int segment: {value!r}") from exc
            if type_name == "uuid":
                try:
                    return uuid.UUID(value)
                except ValueError as exc:
                    raise ValueError(f"invalid uuid segment: {value!r}") from exc
            raise ValueError(f"unsupported param type: {type_name!r}")
    """
    router_buggy = """
        from .errors import MethodNotAllowed, NotFound
        from .params import convert


        class Router:
            \"\"\"Tiny request router.

            Patterns use `{name}` or `{name:int}` / `{name:uuid}` segments; static
            segments take precedence over parameter segments at the same position,
            and a path that exists for another method raises MethodNotAllowed with
            the allowed methods.
            \"\"\"

            def __init__(self):
                self._routes = []

            def add(self, method, pattern, handler):
                self._routes.append((method.upper(), pattern, handler))

            def match(self, method, path):
                path = path.rstrip("/") or "/"
                segments = [s for s in path.split("/") if s]
                for route_method, pattern, handler in self._routes:
                    pattern_segments = [s for s in pattern.split("/") if s]
                    if len(pattern_segments) != len(segments):
                        continue
                    params = {}
                    ok = True
                    for pat, seg in zip(pattern_segments, segments):
                        if pat.startswith("{") and pat.endswith("}"):
                            params[pat[1:-1].split(":")[0]] = seg
                        elif pat != seg:
                            ok = False
                            break
                    if ok and route_method == method.upper():
                        return handler, params
                raise NotFound(path)
    """
    router_fixed = """
        from .errors import MethodNotAllowed, NotFound
        from .params import convert


        class Router:
            \"\"\"Tiny request router.

            Patterns use `{name}` or `{name:int}` / `{name:uuid}` segments; static
            segments take precedence over parameter segments at the same position,
            and a path that exists for another method raises MethodNotAllowed with
            the allowed methods.
            \"\"\"

            def __init__(self):
                self._routes = []

            def add(self, method, pattern, handler):
                self._routes.append((method.upper(), pattern, handler))

            @staticmethod
            def _segments(path):
                cleaned = (path or "").strip()
                if not cleaned.startswith("/"):
                    cleaned = "/" + cleaned
                return [s for s in cleaned.split("/") if s]

            @staticmethod
            def _parts(pattern):
                parts = []
                for seg in Router._segments(pattern):
                    if seg.startswith("{") and seg.endswith("}"):
                        body = seg[1:-1]
                        name, _, type_name = body.partition(":")
                        parts.append(("param", name, type_name or "str"))
                    else:
                        parts.append(("static", seg, ""))
                return parts

            def _try_match(self, parts, segments):
                params = {}
                for pat, seg in zip(parts, segments):
                    if pat[0] == "static":
                        if pat[1] != seg:
                            return None
                    else:
                        try:
                            params[pat[1]] = convert(seg, pat[2])
                        except ValueError:
                            return None
                return params

            def match(self, method, path):
                segments = self._segments(path)
                method = method.upper()
                candidates = []
                for route_method, pattern, handler in self._routes:
                    parts = self._parts(pattern)
                    if len(parts) != len(segments):
                        continue
                    params = self._try_match(parts, segments)
                    if params is None:
                        continue
                    # rank: static segments beat params, earlier static wins
                    rank = tuple(0 if p[0] == "static" else 1 for p in parts)
                    candidates.append((rank, route_method, handler, params))
                if candidates:
                    candidates.sort(key=lambda c: c[0])
                    best_rank = candidates[0][0]
                    routed = [c for c in candidates if c[0] == best_rank]
                    for _rank, route_method, handler, params in routed:
                        if route_method == method:
                            return handler, params
                    allowed = {c[1] for c in routed}
                    raise MethodNotAllowed(allowed)
                raise NotFound(path)
    """
    tests = """
        import uuid

        import pytest

        from app.errors import MethodNotAllowed, NotFound
        from app.router import Router


        def make_router():
            r = Router()
            r.add("GET", "/users/me", lambda: "me")
            r.add("GET", "/users/{id:int}", lambda: "user")
            r.add("POST", "/users/{id:int}", lambda: "create")
            r.add("GET", "/items/{item_id:uuid}", lambda: "item")
            r.add("GET", "/files/{name}", lambda: "file")
            return r


        def test_static_beats_param_and_int_convert():
            r = make_router()
            handler, params = r.match("GET", "/users/me")
            assert handler() == "me"
            handler, params = r.match("GET", "/users/42/")
            assert handler() == "user" and params == {"id": 42}
            with pytest.raises(NotFound):
                r.match("GET", "/users/abc")


        def test_method_not_allowed_reports_allowed_methods():
            r = make_router()
            with pytest.raises(MethodNotAllowed) as exc:
                r.match("DELETE", "/users/42")
            assert exc.value.allowed == ["GET", "POST"]
            with pytest.raises(NotFound):
                r.match("GET", "/nope")


        def test_uuid_and_string_params():
            r = make_router()
            value = str(uuid.uuid4())
            handler, params = r.match("GET", f"/items/{value}")
            assert handler() == "item" and params["item_id"] == uuid.UUID(value)
            with pytest.raises(NotFound):
                r.match("GET", "/items/not-a-uuid")
            handler, params = r.match("GET", "/files/report.txt")
            assert handler() == "file" and params == {"name": "report.txt"}
    """
    return _spec(
        title="Build a typed router with static precedence and 405 detection",
        category="routing",
        difficulty="hard",
        issue=(
            "`Router.match(method, path)` in `app/router.py` routes requests over patterns such as `/users/{id:int}` "
            "using typed converters from `app/params.py` (`str`, `int`, `uuid`; invalid segments do not match). "
            "Static segments must take precedence over parameter segments at the same position, trailing slashes are "
            "ignored, a path that exists for other methods must raise `MethodNotAllowed` (with `allowed` sorted list) "
            "and no match raises `NotFound` (both from `app/errors.py`). Current code matches in registration order, "
            "returns raw strings for params, and ignores method mismatches. Fix both modules."
        ),
        files={
            "app/__init__.py": "",
            "app/errors.py": errors_buggy,
            "app/params.py": params_buggy,
            "app/router.py": router_buggy,
        },
        test_file="tests/test_router.py",
        tests=tests,
        fail_to_pass=[
            "tests/test_router.py::test_static_beats_param_and_int_convert",
            "tests/test_router.py::test_method_not_allowed_reports_allowed_methods",
            "tests/test_router.py::test_uuid_and_string_params",
        ],
        search_pattern="class Router",
        mock_plan=[
            _search("class Router"),
            _read("app/errors.py"),
            _read("app/params.py"),
            _read("app/router.py"),
            _edit("app/params.py", params_buggy, params_fixed),
            _edit("app/router.py", router_buggy, router_fixed),
            {"final": "Implemented typed routing with precedence and 405 reporting."},
        ],
    )


MEDIUM_BUILDERS = [
    build_m01_duration_parse,
    build_m02_csv_quotes,
    build_m03_ttl_cache,
    build_m04_retry_backoff,
    build_m05_cursor_pagination,
    build_m06_report_aggregate,
    build_m07_deep_merge,
    build_m08_word_wrap,
    build_m09_semver_compare,
    build_m10_sliding_window,
    build_m11_dedupe_latest,
    build_m12_glob_match,
    build_m13_json_path,
    build_m14_business_days,
    build_m15_cents_ledger,
]

HARD_BUILDERS = [
    build_h01_lru_ttl,
    build_h02_toposort,
    build_h03_predicate_eval,
    build_h04_patch_engine,
    build_h05_router,
]


# ---------------------------------------------------------------------------
# assembly / validation / writing


MEDIUM_ID_START = 31  # py-fix-031 .. py-fix-045
HARD_ID_START = 46  # py-fix-046 .. py-fix-050


def build_specs() -> list[dict[str, Any]]:
    """Build the 15 medium + 5 hard tasks that occupy py-fix-031..050."""
    specs: list[dict[str, Any]] = []
    for offset, builder in enumerate(MEDIUM_BUILDERS):
        spec = builder()
        spec["id"] = f"py-fix-{MEDIUM_ID_START + offset:03d}"
        specs.append(spec)
    for offset, builder in enumerate(HARD_BUILDERS):
        spec = builder()
        spec["id"] = f"py-fix-{HARD_ID_START + offset:03d}"
        specs.append(spec)
    return specs


def apply_mock_plan(files: dict[str, str], plan: list[dict[str, Any]]) -> dict[str, str]:
    """Replay the edit_file steps of a mock plan the way the sandbox tool does.

    Raises ``ValueError`` when a plan edits a missing file, misses its anchor or
    matches several places without ``replace_all`` — the MockProvider would hit
    the same failure at runtime, so validation catches it up front.
    """
    patched = dict(files)
    for index, step in enumerate(plan):
        if step.get("tool") != "edit_file":
            continue
        args = step.get("arguments") or {}
        path = str(args.get("path") or "")
        if path not in patched:
            raise ValueError(f"plan step {index}: edit_file targets unknown file {path!r}")
        old = args.get("old_str") or ""
        new = args.get("new_str") or ""
        content = patched[path]
        occurrences = content.count(old)
        if occurrences == 0:
            raise ValueError(f"plan step {index}: old_str not found in {path}")
        if occurrences > 1 and not args.get("replace_all"):
            raise ValueError(f"plan step {index}: old_str occurs {occurrences} times in {path}")
        patched[path] = content.replace(old, new) if args.get("replace_all") else content.replace(old, new, 1)
    return patched


def _run_pytest(workdir: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        timeout=120,
    )
    return proc.returncode, (proc.stdout + proc.stderr)[-1200:]


def _write_workdir(work: Path, files: dict[str, str], tests: dict[str, str]) -> None:
    for rel, content in {**files, **tests}.items():
        target = work / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _validate_one(spec: dict[str, Any]) -> tuple[str, bool, str]:
    for node in spec.get("fail_to_pass") or []:
        file_part, _, func = node.partition("::")
        content = spec["tests"].get(file_part, "")
        if f"def {func}(" not in content:
            return spec["id"], False, f"fail_to_pass node not found in tests: {node}"

    work = Path(tempfile.mkdtemp(prefix=f"agentrun-{spec['id']}-"))
    try:
        _write_workdir(work, spec["files"], spec["tests"])
        starter_rc, starter_out = _run_pytest(work)
        try:
            fixed_files = apply_mock_plan(spec["files"], spec["mock_plan"])
        except ValueError as exc:
            return spec["id"], False, str(exc)
        _write_workdir(work, fixed_files, spec["tests"])
        fixed_rc, fixed_out = _run_pytest(work)
        ok = starter_rc != 0 and fixed_rc == 0
        detail = f"starter_rc={starter_rc} fixed_rc={fixed_rc}"
        if not ok:
            detail += f"\nstarter: {starter_out}\nfixed: {fixed_out}"
        return spec["id"], ok, detail
    finally:
        shutil.rmtree(work, ignore_errors=True)


def validate(specs: list[dict[str, Any]]) -> bool:
    failures: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_validate_one, spec) for spec in specs]
        for future in concurrent.futures.as_completed(futures):
            task_id, ok, detail = future.result()
            if not ok:
                failures.append(f"{task_id}: {detail}")
    print(f"validated {len(specs)} medium/hard tasks, failures={len(failures)}")
    for failure in failures:
        print(failure)
    return not failures


def write_tasks(specs: list[dict[str, Any]]) -> None:
    TASKS_DIR.mkdir(parents=True, exist_ok=True)
    for spec in specs:
        task_dir = TASKS_DIR / spec["id"]
        if task_dir.exists():
            shutil.rmtree(task_dir)
        repo_dir = task_dir / "repo"
        tests_dir = task_dir / "tests"
        for rel, content in spec["files"].items():
            target = repo_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        for rel, content in spec["tests"].items():
            # Hidden tests are stored flat under tests/ (mirrors verify_task injection).
            rel_name = rel[len("tests/") :] if rel.startswith("tests/") else rel
            target = tests_dir / rel_name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        readme = repo_dir / "README.md"
        if not readme.exists():
            listed = ", ".join(f"`{p}`" for p in sorted(spec["files"]) if not p.endswith("__init__.py"))
            readme.write_text(
                f"# {spec['title']}\n\nA small Python repository. Source lives in {listed}.\n",
                encoding="utf-8",
            )
        meta = {
            "id": spec["id"],
            "title": spec["title"],
            "category": spec["category"],
            "difficulty": spec["difficulty"],
            "issue": spec["issue"],
            "test_command": "pytest -q",
            "timeout_seconds": 180 if spec["difficulty"] == "hard" else 120,
            "tags": ["python", "synthetic", spec["category"], spec["difficulty"]],
            "fail_to_pass": spec["fail_to_pass"],
            "mock_plan": spec["mock_plan"],
        }
        (task_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build medium/hard AgentRun benchmark tasks")
    parser.add_argument("--validate", action="store_true", help="verify starter fails and mock_plan solution passes")
    args = parser.parse_args()
    specs = build_specs()
    if args.validate:
        if not validate(specs):
            sys.exit(1)
    write_tasks(specs)
    tiers: dict[str, int] = {}
    for spec in specs:
        tiers[spec["difficulty"]] = tiers.get(spec["difficulty"], 0) + 1
    print(f"wrote {len(specs)} medium/hard tasks to {TASKS_DIR}")
    print("tiers:", json.dumps(tiers, ensure_ascii=False))


if __name__ == "__main__":
    main()
