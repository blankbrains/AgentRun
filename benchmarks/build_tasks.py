"""Generate AgentRun's offline Python bug-fixing benchmark.

The task format is inspired by SWE-bench:
  - repo/        : agent-visible repository snapshot (contains the bug)
  - tests/       : hidden FAIL_TO_PASS tests injected only at verification time
  - meta.json    : issue text, metadata, test command and deterministic mock plan

Each task starts from a buggy repository and the hidden tests fail until the
agent makes the source change. Run `python benchmarks/build_tasks.py --validate`
to regenerate the 30 easy tasks (py-fix-001..030) and check starter=fail /
fixed=pass. Medium (15) and hard (5) multi-file tasks live in
`build_advanced_tasks.py` and fill py-fix-031..050.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).parent
TASKS_DIR = ROOT / "tasks"


def _dedent(text: str) -> str:
    dedented = textwrap.dedent(text)
    return "\n".join(line.rstrip() for line in dedented.strip("\n").splitlines()) + "\n"


# ---------------------------------------------------------------------------
# Single-file bug categories (5 variants each). The first 6 are materialised as
# the 30 easy tasks; the remaining 4 are kept for extending the easy tier.


def build_boundary_condition(v: int) -> dict[str, Any]:
    variants = [
        ("sum_within_limit", [1, 5, 10, 12], 10),
        ("total_below_cap", [2, 4, 8, 9], 8),
        ("sum_at_most", [3, 6, 7, 15], 7),
        ("accumulate_up_to", [10, 20, 25], 20),
        ("sum_bounded", [4, 9, 11, 13], 9),
    ]
    fn, values, limit = variants[v]
    buggy = _dedent(
        f"""
        def {fn}(values, limit):
            \"\"\"Return the sum of all values that are at most limit.\"\"\"
            total = 0
            for value in values:
                if value < limit:
                    total += value
            return total
        """
    )
    fixed = buggy.replace("if value < limit:", "if value <= limit:")
    expected = sum(x for x in values if x <= limit)
    expected_above = sum(x for x in values if x > limit)
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_includes_values_equal_to_limit():
            assert {fn}({values!r}, {limit}) == {expected}


        def test_{fn}_excludes_values_above_limit():
            assert {fn}({values!r}, {limit}) == {sum(x for x in values if x <= limit)}
        """
    )
    return {
        "fn": fn,
        "title": f"Fix boundary off-by-one in {fn}",
        "category": "off_by_one",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(values, limit)` in `app/service.py` is supposed to sum all values that are less than or equal to "
            f"`limit`, but values exactly equal to the limit are dropped. For example, `{fn}({values!r}, {limit})` "
            f"returns {sum(x for x in values if x < limit)} instead of {expected}. "
            "Fix the boundary condition so values equal to the limit are included."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_includes_values_equal_to_limit", f"tests/test_service.py::test_{fn}_excludes_values_above_limit"],
    }


def build_mutable_default(v: int) -> dict[str, Any]:
    variants = [
        ("add_tag", "alpha", "beta"),
        ("append_label", "urgent", "later"),
        ("register_note", "first", "second"),
        ("collect_item", "apple", "pear"),
        ("enqueue_task", "build", "test"),
    ]
    fn, a, b = variants[v]
    buggy = _dedent(
        f"""
        def {fn}(item, bucket=[]):
            \"\"\"Append item to bucket and return the bucket.\"\"\"
            bucket.append(item)
            return bucket
        """
    )
    fixed = _dedent(
        f"""
        def {fn}(item, bucket=None):
            \"\"\"Append item to bucket and return the bucket.\"\"\"
            if bucket is None:
                bucket = []
            bucket.append(item)
            return bucket
        """
    )
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_calls_without_bucket_do_not_share_state():
            first = {fn}({a!r})
            second = {fn}({b!r})
            assert first == [{a!r}]
            assert second == [{b!r}]


        def test_{fn}_keeps_explicit_bucket():
            bucket = ["seed"]
            result = {fn}({a!r}, bucket)
            assert result == ["seed", {a!r}]
            assert bucket == ["seed", {a!r}]
        """
    )
    return {
        "fn": fn,
        "title": f"Fix shared mutable default argument in {fn}",
        "category": "mutable_default",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(item, bucket=[])` in `app/service.py` shares the same default list between calls, so results from "
            f"one call leak into later calls: calling `{fn}({a!r})` and then `{fn}({b!r})` accumulates both items. "
            "The default bucket must be fresh for every call, while a caller-provided bucket should still be used and mutated."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_calls_without_bucket_do_not_share_state", f"tests/test_service.py::test_{fn}_keeps_explicit_bucket"],
    }


def build_whitespace_split(v: int) -> dict[str, Any]:
    variants = [
        ("count_words", "  hello   world\tagain  ", 3),
        ("token_count", "alpha  beta\tgamma\n", 3),
        ("word_count", "one   two   three four", 4),
        ("count_tokens", "red  green\tblue", 3),
        ("split_count", " a   b   c   d ", 4),
    ]
    fn, text, expected = variants[v]
    buggy = _dedent(
        f"""
        def {fn}(text):
            \"\"\"Return the number of whitespace-separated words in text.\"\"\"
            if not text:
                return 0
            return len(text.split(" "))
        """
    )
    fixed = _dedent(
        f"""
        def {fn}(text):
            \"\"\"Return the number of whitespace-separated words in text.\"\"\"
            if not text:
                return 0
            return len(text.split())
        """
    )
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_handles_repeated_and_mixed_whitespace():
            assert {fn}({text!r}) == {expected}


        def test_{fn}_handles_blank_string():
            assert {fn}("   \\t  ") == 0
        """
    )
    return {
        "fn": fn,
        "title": f"Fix whitespace tokenization in {fn}",
        "category": "string_parsing",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(text)` in `app/service.py` over-counts words when the input contains repeated spaces, tabs or newlines, "
            f"because it splits only on single spaces. For example, `{fn}({text!r})` should return {expected}, but it returns "
            f"{len(text.split(' '))}. Blank/whitespace-only text must return 0. Fix it to split on any amount of whitespace."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_handles_repeated_and_mixed_whitespace", f"tests/test_service.py::test_{fn}_handles_blank_string"],
    }


def build_falsy_values(v: int) -> dict[str, Any]:
    variants = [
        ("normalize_record", "name", "Alice", "count", 0),
        ("clean_payload", "title", "Report", "retries", 0),
        ("compact_row", "label", "item", "enabled", False),
        ("sanitize_entry", "user", "bob", "score", 0.0),
        ("filter_fields", "kind", "note", "pinned", False),
    ]
    fn, k1, v1, k2, v2 = variants[v]
    buggy = _dedent(
        f"""
        def {fn}(data):
            \"\"\"Return a copy of data with None-valued fields removed.\"\"\"
            result = {{}}
            for key, value in data.items():
                if value:
                    result[key] = value
            return result
        """
    )
    fixed = buggy.replace("if value:", "if value is not None:")
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_keeps_falsy_non_none_values():
            data = {{{k1!r}: {v1!r}, {k2!r}: {v2!r}, "empty": ""}}
            assert {fn}(data) == data


        def test_{fn}_drops_none_values():
            data = {{"keep": 0, "drop": None, "flag": False}}
            assert {fn}(data) == {{"keep": 0, "flag": False}}
        """
    )
    return {
        "fn": fn,
        "title": f"Preserve falsy values in {fn}",
        "category": "falsy_check",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(data)` in `app/service.py` is documented to remove only `None`-valued fields, but it uses a truthiness "
            f"check and therefore drops valid falsy values such as `0`, `False`, `0.0` and `\"\"`. For example, "
            f"`{fn}({{{k1!r}: {v1!r}, {k2!r}: {v2!r}}})` loses fields it must keep. Fix it to filter only when the value is None."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_keeps_falsy_non_none_values", f"tests/test_service.py::test_{fn}_drops_none_values"],
    }


def build_grouping_overwrite(v: int) -> dict[str, Any]:
    variants = [
        ("group_by", "team"),
        ("bucket_by", "dept"),
        ("categorize", "kind"),
        ("index_by", "type"),
        ("partition_items", "region"),
    ]
    fn, key_name = variants[v]
    buggy = _dedent(
        f"""
        def {fn}(items, key_fn):
            \"\"\"Group items into lists by key_fn(item).\"\"\"
            grouped = {{}}
            for item in items:
                key = key_fn(item)
                grouped[key] = [item]
            return grouped
        """
    )
    fixed = _dedent(
        f"""
        def {fn}(items, key_fn):
            \"\"\"Group items into lists by key_fn(item).\"\"\"
            grouped = {{}}
            for item in items:
                key = key_fn(item)
                grouped.setdefault(key, []).append(item)
            return grouped
        """
    )
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_keeps_all_items_per_key():
            items = [{{"{key_name}": "a", "value": 1}}, {{"{key_name}": "b", "value": 2}}, {{"{key_name}": "a", "value": 3}}]
            assert {fn}(items, lambda item: item["{key_name}"]) == {{
                "a": [{{"{key_name}": "a", "value": 1}}, {{"{key_name}": "a", "value": 3}}],
                "b": [{{"{key_name}": "b", "value": 2}}],
            }}


        def test_{fn}_empty_input():
            assert {fn}([], lambda item: item) == {{}}
        """
    )
    return {
        "fn": fn,
        "title": f"Fix grouping overwrite in {fn}",
        "category": "data_grouping",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(items, key_fn)` in `app/service.py` is meant to group all items into lists by `key_fn(item)`, but it "
            f"overwrites the list on every occurrence, so only the last item per {key_name} survives. "
            "Fix it so every item is preserved in its group while keeping insertion order."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_keeps_all_items_per_key", f"tests/test_service.py::test_{fn}_empty_input"],
    }


def build_pagination_offset(v: int) -> dict[str, Any]:
    variants = [
        ("paginate", 3),
        ("page_items", 4),
        ("get_page", 2),
        ("slice_page", 5),
        ("page_slice", 3),
    ]
    fn, size = variants[v]
    data = list(range(1, 11))
    buggy = _dedent(
        f"""
        def {fn}(items, page, size):
            \"\"\"Return one page of items. Pages are 1-based.\"\"\"
            if page < 1 or size < 1:
                raise ValueError("page and size must be positive")
            start = page * size
            return items[start:start + size]
        """
    )
    fixed = buggy.replace("start = page * size", "start = (page - 1) * size")
    page1 = data[:size]
    page2 = data[size : 2 * size]
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_first_page_is_one_based():
            assert {fn}({data!r}, 1, {size}) == {page1!r}


        def test_{fn}_second_page_continues_after_first():
            assert {fn}({data!r}, 2, {size}) == {page2!r}
        """
    )
    return {
        "fn": fn,
        "title": f"Fix 1-based pagination offset in {fn}",
        "category": "pagination",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(items, page, size)` in `app/service.py` documents 1-based pages but computes the slice offset as "
            f"`page * size`, so requesting page 1 skips the first {size} items. For `{fn}({data!r}, 1, {size})` the result "
            f"must be {page1!r}. Fix the offset calculation."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_first_page_is_one_based", f"tests/test_service.py::test_{fn}_second_page_continues_after_first"],
    }


def build_boolean_logic(v: int) -> dict[str, Any]:
    variants = [
        ("is_valid_score", 0, 100),
        ("in_range", 10, 20),
        ("is_within_bounds", 1, 5),
        ("score_allowed", 50, 75),
        ("fits_window", -10, 10),
    ]
    fn, low, high = variants[v]
    mid = (low + high) // 2
    buggy = _dedent(
        f"""
        def {fn}(value, low, high):
            \"\"\"Return True when low <= value <= high.\"\"\"
            return value >= low or value <= high
        """
    )
    fixed = buggy.replace("return value >= low or value <= high", "return value >= low and value <= high")
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_accepts_value_in_range():
            assert {fn}({mid}, {low}, {high}) is True


        def test_{fn}_rejects_values_outside_range():
            assert {fn}({high + 1}, {low}, {high}) is False
            assert {fn}({low - 1}, {low}, {high}) is False
        """
    )
    return {
        "fn": fn,
        "title": f"Fix always-true range check in {fn}",
        "category": "boolean_logic",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(value, low, high)` in `app/service.py` is supposed to return True only when `low <= value <= high`, "
            f"but it uses `or` instead of `and`, so it returns True for almost every value including {high + 1} and {low - 1}. "
            "Fix the boolean logic."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_accepts_value_in_range", f"tests/test_service.py::test_{fn}_rejects_values_outside_range"],
    }


def build_file_io_strip(v: int) -> dict[str, Any]:
    variants = [
        ("load_ids", "ids.txt"),
        ("read_entries", "entries.txt"),
        ("parse_names", "names.txt"),
        ("load_users", "users.txt"),
        ("read_topics", "topics.txt"),
    ]
    fn, filename = variants[v]
    buggy = _dedent(
        f"""
        def {fn}(path):
            \"\"\"Read non-empty lines from a text file and return stripped values.\"\"\"
            with open(path, "r", encoding="utf-8") as handle:
                lines = handle.readlines()
            return [line for line in lines if line]
        """
    )
    fixed = _dedent(
        f"""
        def {fn}(path):
            \"\"\"Read non-empty lines from a text file and return stripped values.\"\"\"
            with open(path, "r", encoding="utf-8") as handle:
                lines = handle.readlines()
            return [line.strip() for line in lines if line.strip()]
        """
    )
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_strips_whitespace_and_skips_blank_lines(tmp_path):
            path = tmp_path / "{filename}"
            path.write_text("alpha  \\n\\n  beta\\ngamma\\n   \\n", encoding="utf-8")
            assert {fn}(path) == ["alpha", "beta", "gamma"]


        def test_{fn}_empty_file_returns_empty_list(tmp_path):
            path = tmp_path / "{filename}"
            path.write_text("", encoding="utf-8")
            assert {fn}(path) == []
        """
    )
    return {
        "fn": fn,
        "title": f"Strip whitespace and skip blank lines in {fn}",
        "category": "file_io",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(path)` in `app/service.py` reads a text file but returns raw lines with trailing newlines and also "
            f"includes whitespace-only lines. For a file containing `alpha  \\n\\n  beta\\ngamma\\n   \\n`, it should return "
            f"`[\"alpha\", \"beta\", \"gamma\"]`. Fix it to strip each line and skip blank lines."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_strips_whitespace_and_skips_blank_lines", f"tests/test_service.py::test_{fn}_empty_file_returns_empty_list"],
    }


def build_error_handling(v: int) -> dict[str, Any]:
    variants = [
        ("load_config", "config.json"),
        ("read_settings", "settings.json"),
        ("load_manifest", "manifest.json"),
        ("parse_profile", "profile.json"),
        ("read_preferences", "prefs.json"),
    ]
    fn, filename = variants[v]
    buggy = _dedent(
        f"""
        import json


        def {fn}(path, default=None):
            \"\"\"Load a JSON object from path, returning default when unreadable or invalid.\"\"\"
            with open(path, "r", encoding="utf-8") as handle:
                return json.load(handle)
        """
    )
    fixed = _dedent(
        f"""
        import json


        def {fn}(path, default=None):
            \"\"\"Load a JSON object from path, returning default when unreadable or invalid.\"\"\"
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    return json.load(handle)
            except (OSError, json.JSONDecodeError):
                return default
        """
    )
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_returns_default_for_missing_file(tmp_path):
            fallback = {{"mode": "safe"}}
            assert {fn}(tmp_path / "missing.json", fallback) == fallback


        def test_{fn}_returns_default_for_invalid_json(tmp_path):
            path = tmp_path / "{filename}"
            path.write_text("{{broken", encoding="utf-8")
            assert {fn}(path, {{}}) == {{}}


        def test_{fn}_reads_valid_json(tmp_path):
            path = tmp_path / "{filename}"
            path.write_text('{{"enabled": true, "retries": 3}}', encoding="utf-8")
            assert {fn}(path, {{}}) == {{"enabled": True, "retries": 3}}
        """
    )
    return {
        "fn": fn,
        "title": f"Handle missing or invalid JSON in {fn}",
        "category": "error_handling",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(path, default=None)` in `app/service.py` is supposed to load JSON settings and fall back to `default` "
            f"when the file does not exist or contains invalid JSON. Currently it raises exceptions instead of returning the "
            f"default. Fix it to handle file errors and JSON decoding errors gracefully."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_returns_default_for_missing_file", f"tests/test_service.py::test_{fn}_returns_default_for_invalid_json", f"tests/test_service.py::test_{fn}_reads_valid_json"],
    }


def build_order_preservation(v: int) -> dict[str, Any]:
    variants = [
        ("unique_items", [3, 1, 2, 3, 1]),
        ("dedupe_keep_order", [5, 4, 5, 6, 4]),
        ("unique_stable", [9, 7, 9, 8]),
        ("distinct_in_order", [2, 5, 2, 4, 5]),
        ("unique_preserve", [8, 6, 7, 8]),
    ]
    fn, data = variants[v]
    expected = list(dict.fromkeys(data))
    buggy = _dedent(
        f"""
        def {fn}(items):
            \"\"\"Return unique items, preserving first-seen order.\"\"\"
            return list(set(items))
        """
    )
    fixed = _dedent(
        f"""
        def {fn}(items):
            \"\"\"Return unique items, preserving first-seen order.\"\"\"
            return list(dict.fromkeys(items))
        """
    )
    tests = _dedent(
        f"""
        from app.service import {fn}


        def test_{fn}_preserves_first_seen_order():
            assert {fn}({data!r}) == {expected!r}


        def test_{fn}_works_on_strings():
            assert {fn}(["beta", "alpha", "beta", "gamma"]) == ["beta", "alpha", "gamma"]
        """
    )
    return {
        "fn": fn,
        "title": f"Preserve insertion order in {fn}",
        "category": "order_preservation",
        "difficulty": "easy",
        "issue": (
            f"`{fn}(items)` in `app/service.py` is documented to return unique items preserving first-seen order, but it "
            f"converts the input to a set and loses the order. `{fn}({data!r})` must return {expected!r}. "
            "Fix it while keeping deduplication behavior."
        ),
        "buggy": buggy,
        "fixed": fixed,
        "tests": tests,
        "fail_to_pass": [f"tests/test_service.py::test_{fn}_preserves_first_seen_order", f"tests/test_service.py::test_{fn}_works_on_strings"],
    }


CATEGORIES: list[tuple[str, Callable[[int], dict[str, Any]]]] = [
    ("boundary_condition", build_boundary_condition),
    ("mutable_default", build_mutable_default),
    ("whitespace_split", build_whitespace_split),
    ("falsy_values", build_falsy_values),
    ("grouping_overwrite", build_grouping_overwrite),
    ("pagination_offset", build_pagination_offset),
    ("boolean_logic", build_boolean_logic),
    ("file_io_strip", build_file_io_strip),
    ("error_handling", build_error_handling),
    ("order_preservation", build_order_preservation),
]


def build_specs() -> list[dict[str, Any]]:
    # 30 easy tasks: the first 6 single-file categories x 5 variants.
    # Categories 7-10 stay defined below but are not materialised; the remaining
    # 20 slots are medium/hard tasks from build_advanced_tasks.py.
    specs: list[dict[str, Any]] = []
    counter = 0
    for _, builder in CATEGORIES[:6]:
        for v in range(5):
            counter += 1
            spec = builder(v)
            spec["id"] = f"py-fix-{counter:03d}"
            specs.append(spec)
    return specs


def write_tasks(specs: list[dict[str, Any]]) -> None:
    TASKS_DIR.mkdir(parents=True, exist_ok=True)
    for spec in specs:
        task_dir = TASKS_DIR / spec["id"]
        if task_dir.exists():
            shutil.rmtree(task_dir)
        repo_dir = task_dir / "repo"
        tests_dir = task_dir / "tests"
        (repo_dir / "app").mkdir(parents=True)
        tests_dir.mkdir(parents=True)
        (repo_dir / "app" / "__init__.py").write_text("", encoding="utf-8")
        (repo_dir / "app" / "service.py").write_text(spec["buggy"], encoding="utf-8")
        (repo_dir / "README.md").write_text(
            f"# {spec['title']}\n\nA small Python service repository. Source code lives in `app/service.py`.\n",
            encoding="utf-8",
        )
        (tests_dir / "test_service.py").write_text(spec["tests"], encoding="utf-8")
        meta = {
            "id": spec["id"],
            "title": spec["title"],
            "category": spec["category"],
            "difficulty": spec["difficulty"],
            "issue": spec["issue"],
            "test_command": "pytest -q",
            "timeout_seconds": 120,
            "tags": ["python", "synthetic", spec["category"]],
            "fail_to_pass": spec["fail_to_pass"],
            "mock_plan": [
                {
                    "tool": "search_code",
                    "arguments": {"pattern": f"def {spec['fn']}", "path": "app", "max_results": 10},
                },
                {"tool": "read_file", "arguments": {"path": "app/service.py"}},
                {
                    "tool": "edit_file",
                    "arguments": {
                        "path": "app/service.py",
                        "mode": "replace",
                        "old_str": spec["buggy"],
                        "new_str": spec["fixed"],
                    },
                },
                {"final": f"Fixed {spec['fn']} in app/service.py so it matches the expected behavior."},
            ],
        }
        (task_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def _run_pytest(workdir: Path) -> tuple[int, str]:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests"],
        cwd=str(workdir),
        capture_output=True,
        text=True,
        timeout=60,
    )
    return proc.returncode, (proc.stdout + proc.stderr)[-800:]


def _validate_one(spec: dict[str, Any]) -> tuple[str, bool, str]:
    with tempfile.TemporaryDirectory(prefix="agentrun-task-") as tmp:
        work = Path(tmp)
        (work / "app").mkdir()
        (work / "app" / "__init__.py").write_text("", encoding="utf-8")
        (work / "app" / "service.py").write_text(spec["buggy"], encoding="utf-8")
        (work / "tests").mkdir()
        (work / "tests" / "test_service.py").write_text(spec["tests"], encoding="utf-8")
        starter_rc, starter_out = _run_pytest(work)
        (work / "app" / "service.py").write_text(spec["fixed"], encoding="utf-8")
        fixed_rc, fixed_out = _run_pytest(work)
        ok = starter_rc != 0 and fixed_rc == 0
        detail = f"starter_rc={starter_rc} fixed_rc={fixed_rc}"
        if not ok:
            detail += f"\nstarter: {starter_out}\nfixed: {fixed_out}"
        return spec["id"], ok, detail


def validate(specs: list[dict[str, Any]]) -> bool:
    failures: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_validate_one, spec) for spec in specs]
        for future in concurrent.futures.as_completed(futures):
            task_id, ok, detail = future.result()
            if not ok:
                failures.append(f"{task_id}: {detail}")
    print(f"validated {len(specs)} tasks, failures={len(failures)}")
    for failure in failures:
        print(failure)
    return not failures


def main() -> None:
    parser = argparse.ArgumentParser(description="Build AgentRun benchmark tasks")
    parser.add_argument("--validate", action="store_true", help="verify starter fails and fixed solution passes")
    args = parser.parse_args()
    specs = build_specs()
    if args.validate:
        ok = validate(specs)
        if not ok:
            sys.exit(1)
    write_tasks(specs)
    categories: dict[str, int] = {}
    for spec in specs:
        categories[spec["category"]] = categories.get(spec["category"], 0) + 1
    print(f"wrote {len(specs)} tasks to {TASKS_DIR}")
    print("categories:", json.dumps(categories, ensure_ascii=False))


if __name__ == "__main__":
    main()
