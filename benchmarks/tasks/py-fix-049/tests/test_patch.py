import pytest

from app.context import PatchError
from app.diff import make_diff
from app.patch import apply_patch


def test_roundtrip_single_and_multi_hunk():
    old = "a\nb\nc\nd\ne\nf\n"
    new = "a\nB\nc\nd\ne\nF\n"
    patch = make_diff(old, new, context=1)
    assert apply_patch(old, patch) == new
    assert "@@" in patch and "-b" in patch and "+B" in patch


def test_patch_rejects_context_mismatch():
    old = "a\nb\nc\nd\ne\n"
    new = "a\nb\nX\nd\ne\n"
    patch = make_diff(old, new, context=1)
    with pytest.raises(PatchError):
        apply_patch("a\nb\nZ\nd\ne\n", patch)
    with pytest.raises(PatchError):
        apply_patch("a\nb\nc\nd\ne\n", "garbage patch\n")


def test_patch_handles_insertions_and_deletions():
    old = "x\ny\nz\n"
    new = "x\nnew1\nnew2\nz\n"
    assert apply_patch(old, make_diff(old, new, context=1)) == new
    new2 = "x\nz\n"
    assert apply_patch(old, make_diff(old, new2, context=1)) == new2
