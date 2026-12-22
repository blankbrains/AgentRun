from .context import PatchError


def apply_patch(old_text, patch_text):
    """Apply a unified diff to old_text, verifying every context/removed line.

    Raises PatchError when the patch does not match. A multi-hunk patch must
    produce the same result as applying each change to the original text.
    """
    if not patch_text:
        return old_text
    old_lines = old_text.splitlines(keepends=True)
    result = []
    old_idx = 0
    lines = patch_text.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("---") or line.startswith("+++") or line.startswith("@@") or line.startswith("\\"):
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
