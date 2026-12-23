"""Optional GitHub login: 5,000 requests an hour instead of 60. Nothing needs it.

The token comes from GITHUB_TOKEN or GH_TOKEN, or from the `gh` CLI when the user switched that on
(`config set github.login gh`). It lives in this process only: never written, logged, printed or put on a command
line. Only netguard asks for it, for requests to api.github.com."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ENV = ("GITHUB_TOKEN", "GH_TOKEN")
# a job started by launchd or cron has a short PATH: where gh's own installers put it
PLACES = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/home" "/linuxbrew/.linuxbrew/bin", "~/.local/bin",
          "C:/Program Files/GitHub CLI")
_SAFE = re.compile(r"[A-Za-z0-9_.\-]{1,4000}")  # nothing that could end a header line or raise with the token in it
_asked: dict[str, str] = {}  # what gh answered, once per process
_refused: dict[str, str] = {}  # tag of a token GitHub did not accept -> where it came from


def mode() -> str:
    from . import config
    return str(config.get("github.login"))


def gh_path() -> str | None:
    """An absolute path only: never a `gh` lying in the current folder (Windows looks there first)."""
    dirs = [d for d in os.environ.get("PATH", "").split(os.pathsep) if d and Path(d).is_absolute()]
    dirs += [str(Path(p).expanduser()) for p in PLACES]
    exe = shutil.which("gh.exe" if sys.platform.startswith("win") else "gh", path=os.pathsep.join(dirs))
    return exe if exe and Path(exe).is_absolute() and Path(exe).resolve().parent != Path.cwd().resolve() else None


def _from_gh() -> str:
    if "gh" not in _asked:
        exe, out = gh_path(), ""
        if exe:
            try:
                cp = subprocess.run([exe, "auth", "token", "--hostname", "github.com"], capture_output=True, text=True,
                                    timeout=15, check=False, stdin=subprocess.DEVNULL,
                                    env={**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"})
                out = cp.stdout.strip() if cp.returncode == 0 else ""
            except subprocess.TimeoutExpired:
                _asked["late"] = "gh did not answer in 15 seconds"
            except (OSError, ValueError, subprocess.SubprocessError):
                out = ""
        _asked["gh"] = out
    return _asked["gh"]


def tag(token: str) -> str:
    """A short one-way mark, to keep the limits of two identities apart."""
    return hashlib.sha256(token.encode()).hexdigest()[:8]


def find() -> tuple[str, str]:
    """(token, where it comes from); ("", why not) without one."""
    how = mode()
    if how == "off":
        return "", "switched off (github.login off)"
    for name in ENV:
        t = os.environ.get(name, "").strip()
        if t:
            if not _SAFE.fullmatch(t):
                return "", f"{name} is set but does not look like a token, so it is not used"
            return ("", f"GitHub refused {name}") if tag(t) in _refused else (t, name)
    if how != "gh":
        return "", "no GITHUB_TOKEN or GH_TOKEN set"
    t = _from_gh()
    if not t:
        return "", _asked.get("late") or (
            "gh is not signed in to github.com" if gh_path() else "the gh command was not found")
    if not _SAFE.fullmatch(t):
        return "", "gh gave no usable token"
    return ("", "GitHub refused gh's login") if tag(t) in _refused else (t, "gh")


def token() -> str:
    return find()[0]


def refuse(t: str, where: str) -> None:
    """GitHub answered 401: go on without it, and say so once."""
    if tag(t) not in _refused:
        _refused[tag(t)] = where
        print(f"note: {problem()}", file=sys.stderr)


def problem() -> str:
    """What the user should know about a login that is wanted but not in use; '' when all is well."""
    where, how = find()[1], mode()
    if find()[0] or how == "off" or where.startswith("no GITHUB_TOKEN"):
        return ""
    return f"{where}: going on without a GitHub login (60 requests an hour)"


def reset() -> None:
    """Forget what this process learned (tests)."""
    _asked.clear()
    _refused.clear()
