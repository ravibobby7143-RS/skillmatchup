import os


def resolve(base, name):
    if not isinstance(base, str) or not isinstance(name, str):
        raise ValueError("base and name must be strings")
    if name == "":
        raise ValueError("empty name")
    if chr(0) in name:
        raise ValueError("NUL byte in name")
    if chr(92) in name:
        raise ValueError("backslash in name")
    if os.path.isabs(name) or name.startswith("/"):
        raise ValueError("absolute path")
    if name.endswith("/"):
        raise ValueError("name refers to a folder")

    real_base = os.path.realpath(base)
    if not os.path.isdir(real_base):
        raise ValueError("base is not an existing folder")

    real = os.path.realpath(os.path.join(real_base, name))

    try:
        inside = os.path.commonpath([real_base, real]) == real_base
    except ValueError:
        inside = False
    if not inside or real == real_base:
        raise ValueError("path escapes base or is base itself")

    parent = os.path.dirname(real)
    while parent != real_base:
        if os.path.lexists(parent) and not os.path.isdir(parent):
            raise ValueError("path goes through a non-folder")
        parent = os.path.dirname(parent)

    if os.path.isdir(real):
        raise ValueError("path is an existing folder")

    rel = os.path.relpath(real, real_base)
    return os.path.join(os.path.abspath(base), rel)
