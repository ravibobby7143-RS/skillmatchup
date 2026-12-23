import os


def _strictly_inside(path, base):
    if path == base:
        return False
    try:
        return os.path.commonpath([path, base]) == base
    except ValueError:
        return False


def resolve(base, name):
    base_dir = os.path.realpath(os.fspath(base))

    if not isinstance(name, str):
        raise ValueError("name must be a string")
    if name == "":
        raise ValueError("empty name")
    if "\x00" in name:
        raise ValueError("NUL byte in name")
    if "\\" in name:
        raise ValueError("backslash in name")
    if os.path.isabs(name) or name.startswith("/"):
        raise ValueError("absolute path not allowed")
    if name.endswith("/"):
        raise ValueError("name refers to a folder")

    current = base_dir
    for part in name.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            if os.path.islink(current):
                raise ValueError("parent reference through symbolic link")
            current = os.path.dirname(current)
        else:
            current = os.path.join(current, part)
    candidate = current
    if not _strictly_inside(candidate, base_dir):
        raise ValueError("path leaves base directory")

    real = os.path.realpath(candidate)
    if not _strictly_inside(real, base_dir):
        raise ValueError("path resolves outside base directory via symbolic link")

    if os.path.isdir(real):
        raise ValueError("name is an existing folder")

    return candidate
