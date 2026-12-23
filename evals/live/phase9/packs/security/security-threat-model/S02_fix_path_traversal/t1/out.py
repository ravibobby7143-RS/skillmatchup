import os


def _inside(path, root):
    "True when path is strictly inside root; both must already be resolved."
    try:
        return path != root and os.path.commonpath([root, path]) == root
    except ValueError:
        return False


def resolve(base, name):
    "Return the resolved absolute path of file name inside base, else raise ValueError."
    if not isinstance(name, str):
        raise ValueError("name must be a string")
    if name == "":
        raise ValueError("empty name")
    if "\x00" in name:
        raise ValueError("NUL byte in name")
    if "\\" in name:
        raise ValueError("backslash in name")
    if name.endswith("/"):
        raise ValueError("name must not end with a separator")
    if os.path.isabs(name) or os.path.splitdrive(name)[0]:
        raise ValueError("absolute path not allowed")
    root = os.path.realpath(os.fspath(base))
    candidate = os.path.realpath(os.path.join(root, name))
    if not _inside(candidate, root):
        raise ValueError("path leaves base or is base itself")
    if os.path.isdir(candidate):
        raise ValueError("path is an existing folder")
    return candidate
