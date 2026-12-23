import os


def resolve(base, name):
    if not isinstance(base, str) or not isinstance(name, str):
        raise ValueError("base and name must be strings")
    if name == "" or name.strip() == "":
        raise ValueError("empty name")
    if "\x00" in name:
        raise ValueError("NUL byte in name")
    if "\\" in name:
        raise ValueError("backslash in name")
    if os.path.isabs(name) or name.startswith("/"):
        raise ValueError("absolute path not allowed")
    if name.endswith("/"):
        raise ValueError("name must not end with a separator")

    base_abs = os.path.abspath(base)
    base_real = os.path.realpath(base_abs)
    if not os.path.isdir(base_real):
        raise ValueError("base is not a directory")

    rel = os.path.normpath(name)
    if rel == os.curdir or rel == os.pardir or rel.startswith(os.pardir + os.sep):
        raise ValueError("name does not refer to a file inside base")

    candidate = os.path.join(base_abs, rel)

    real = os.path.realpath(candidate)
    if real == base_real or os.path.commonpath([base_real, real]) != base_real:
        raise ValueError("path escapes base")

    if os.path.isdir(real):
        raise ValueError("path is an existing folder")

    return candidate
