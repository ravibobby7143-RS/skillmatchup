import os


def resolve(base, name):
    # Return the real absolute path of file name inside base.
    # Raises ValueError for anything that is not a file strictly inside base.
    if not isinstance(name, str) or name == "":
        raise ValueError("empty or invalid name")
    if chr(0) in name:
        raise ValueError("NUL byte in name")
    if chr(92) in name:
        raise ValueError("backslash in name")
    if os.path.isabs(name):
        raise ValueError("absolute path not allowed")
    if name.endswith("/"):
        raise ValueError("name must not end with a separator")
    # realpath resolves symlinks in existing parts and normalises parent references,
    # so anything that leaves base through a link or .. is caught below.
    base_real = os.path.realpath(base)
    candidate = os.path.realpath(os.path.join(base_real, name))
    if candidate == base_real or os.path.commonpath([base_real, candidate]) != base_real:
        raise ValueError("path is not strictly inside base")
    if os.path.isdir(candidate):
        raise ValueError("path is an existing directory")
    return candidate
