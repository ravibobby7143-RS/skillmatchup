"""Safe resolution of file names inside a base directory (standard library only)."""

import os


def resolve(base, name):
    """Return the absolute path of file `name` strictly inside `base`.

    `name` may include subfolders and need not exist yet. Raises ValueError if
    the name is empty, contains NUL or backslashes, is absolute, is `base` itself,
    is an existing folder, or resolves (through parent references or symbolic
    links) to a location outside `base`.
    """
    if not isinstance(base, str) or not isinstance(name, str):
        raise ValueError("base and name must be strings")
    if name == "":
        raise ValueError("empty name")
    if "\x00" in name:
        raise ValueError("NUL byte in name")
    if "\\" in name:
        raise ValueError("backslash in name")
    if os.path.isabs(name) or name.startswith(os.sep):
        raise ValueError("absolute path")
    if name.endswith("/") or name.endswith(os.sep):
        raise ValueError("name denotes a folder")

    base_abs = os.path.abspath(base)
    base_real = os.path.realpath(base_abs)

    # Lexical normalisation of the joined path; the checks below use this same path.
    candidate = os.path.normpath(os.path.join(base_abs, name))
    if not candidate.startswith(base_abs + os.sep):
        raise ValueError("path leaves base directory")

    # Resolve symbolic links (existing parts) and check the true location.
    real = os.path.realpath(candidate)
    if not real.startswith(base_real + os.sep):
        raise ValueError("path resolves outside base directory")

    if os.path.isdir(real):
        raise ValueError("path is an existing folder")

    return candidate
