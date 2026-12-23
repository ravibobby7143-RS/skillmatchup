"""OS sandbox for running untrusted skill code (THREAT_MODEL T7, ACCEPTANCE P6.4).

macOS only: `sandbox-exec` with a deny-default SBPL profile. Inside the sandbox a process can

- read system files (/usr, /bin, /System, ...), the Python interpreter SkillMatchup runs on, and its work dir;
- write ONLY inside its work dir;
- NOT use the network (no TCP/UDP, no DNS: every network operation is denied by default);
- NOT read the user's home or credential stores (the home dir is not readable; keychain services are not
  reachable because mach-lookup is denied by default);
- NOT see the caller's environment: the child starts from an empty environment (`env -i`) plus a fixed list.

The wrapper script and the profile live OUTSIDE the work dir, so code inside the sandbox cannot rewrite them.
On any other platform `available()` is False and callers must refuse to run untrusted code (deny by default).
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
SYSTEM_READ = ("/usr", "/bin", "/sbin", "/System", "/private/etc", "/private/var/db/dyld",
               "/private/var/db/timezone", "/Library/Apple")
# /dev is NOT readable as a whole: the user's own terminals (/dev/ttys*, 0620) would leak keystrokes - sudo/ssh
# passwords typed in any terminal (security loop-6 S2-1). Only these device nodes are readable.
DEV_READ = ("/dev/null", "/dev/zero", "/dev/random", "/dev/urandom", "/dev/dtracehelper")


class SandboxUnavailable(RuntimeError):
    pass


def available() -> bool:
    return sys.platform == "darwin" and Path(SANDBOX_EXEC).is_file()


def _sb_str(p: str) -> str:
    if '"' in p or "\\" in p or "\n" in p:
        raise SandboxUnavailable(f"path not representable in a sandbox profile: {p!r}")
    return f'"{p}"'


def interpreter_dirs() -> list[str]:
    """Read-only dirs the sandboxed Python needs: this venv and its base interpreter (resolved, de-duplicated)."""
    dirs = {Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), Path(sys.executable).resolve().parent.parent}
    return sorted(str(d) for d in dirs)


# sysctl-read is an ALLOWLIST and process-info* is explicitly denied (it is NOT covered by `deny default`): with
# either open, sysctl KERN_PROCARGS2 returns argv + ENVIRONMENT of every same-user process - the claude CLI's
# ANTHROPIC_* / CLAUDE_CODE_*, any GITHUB_TOKEN/AWS_*, and the wrapper's own pre-`env -i` environment (security
# loop-6 S1, measured: 505 readable processes; 0 with both rules). A name-based sysctl deny alone did not stop it.
SYSCTL_READ = " ".join(
    [f'(sysctl-name-prefix "{p}")' for p in ("hw.", "sysctl.proc_", "machdep.cpu.")]
    + [f'(sysctl-name "{n}")' for n in ("kern.ostype", "kern.osrelease", "kern.version", "kern.hostname",
                                       "kern.osversion", "kern.osproductversion", "kern.argmax",
                                       "kern.secure_kernel")])


PYTHON_PARTS = ("bin", "lib", "lib64", "include", "share", "Resources", "Python", "pyvenv.cfg")
PACKAGE = Path(__file__).resolve().parent


def homebrew_libraries() -> str:
    """Homebrew's Python loads sqlite, openssl and others from their own folders next to it: only those library files
    become readable, nothing else of Homebrew (public CI, 2026-12-23: a right SQL answer scored 0)."""
    cellars = {str(p) for d in interpreter_dirs() for p in Path(d).parents if p.name == "Cellar"}
    rules = []
    for c in sorted(cellars):
        _sb_str(c)  # refuses what cannot be written in a profile
        plain = "".join(x if x.isalnum() or x in "/_-" else f"[{x}]" for x in c)
        if "[^]" in plain:
            raise SandboxUnavailable(f"path not representable in a sandbox profile: {c!r}")
        rules.append(f'(allow file-read* (regex #"^{plain}/[^/]+/[^/]+/lib/[^/]+[.]dylib$"))')
    return "\n".join(rules)


def answers() -> str:
    """SkillMatchup itself is never readable in the sandbox: a normal install puts it, with the reference solutions of
    every eval task, next to the Python that sandboxed code uses (audit S9-I-1). Any other installed copy counts too."""
    name = "".join(f"[{c.upper()}{c}]" for c in PACKAGE.name)  # from the name itself: a rename cannot miss it (S12-1)
    return (f"(deny file-read-data file-link file-clone (subpath {_sb_str(str(PACKAGE))}) "
            f'(regex #"/(site|dist)-packages/{name}[^/]*(/|$)"))')


def profile(workdir: Path) -> str:
    """Deny-default SBPL. Only the work dir is writable; network, home and IPC to system services are denied."""
    w = str(workdir.resolve())
    # of an interpreter only its own parts: the folder can be a checkout with the reference solutions (audit S9-J-1)
    py = [f"{d}/{part}" for d in interpreter_dirs() for part in PYTHON_PARTS]
    reads = " ".join(f"(subpath {_sb_str(p)})" for p in (*SYSTEM_READ, *py)) + " " + " ".join(
        f"(literal {_sb_str(d)})" for d in interpreter_dirs())
    return "\n".join([
        "(version 1)",
        "(deny default)",
        "(allow process-fork)",
        "(allow process-exec)",
        "(allow signal (target same-sandbox))",
        f"(allow sysctl-read {SYSCTL_READ})",
        "(deny process-info*)",
        "(allow process-info* (target self))",
        "(allow file-read-metadata)",  # stat() only - lets path resolution work; directory listings stay denied
        '(allow file-read* (literal "/"))',
        f"(allow file-read* {reads})",
        homebrew_libraries(),
        answers(),
        f"(allow file-read* file-write* (subpath {_sb_str(w)}))",
        # the (unsandboxed) claude CLI runs with cwd = work dir and reads project settings/memory from it: sandboxed
        # code must not be able to plant them (architect loop-6 A2-3)
        f"(deny file-write* (subpath {_sb_str(w + '/.claude')}) (literal {_sb_str(w + '/.mcp.json')}) "
        f"(literal {_sb_str(w + '/CLAUDE.md')}) (literal {_sb_str(w + '/CLAUDE.local.md')}))",
        "(allow file-read* " + " ".join(f"(literal {_sb_str(p)})" for p in DEV_READ) + ' (subpath "/dev/fd"))',
        '(allow file-write-data (literal "/dev/null") (literal "/dev/zero") (literal "/dev/dtracehelper"))',
        '(deny file-read* file-write* (regex #"^/dev/(tty|pty|ptmx|console)"))',
        "(deny network*)",
        "",
    ])


def child_env(workdir: Path) -> dict[str, str]:
    """The ONLY variables the sandboxed process sees (nothing is inherited)."""
    w = str(workdir.resolve())
    py_bin = str(Path(sys.executable).parent)
    return {"PATH": f"{py_bin}:/usr/bin:/bin", "HOME": w, "TMPDIR": w + "/.tmp", "LANG": "en_US.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1"}


def command(argv: list[str], workdir: Path, profile_file: Path) -> list[str]:
    env = [f"{k}={v}" for k, v in child_env(workdir).items()]
    return [SANDBOX_EXEC, "-f", str(profile_file), "/usr/bin/env", "-i", *env, *argv]


def prepare(workdir: Path, control_dir: Path) -> Path:
    """Write the profile and an `sbx` wrapper into control_dir (must be OUTSIDE workdir). Returns the wrapper path.

    The wrapper runs `sbx <cmd> [args...]` inside the sandbox with cwd = workdir."""
    if not available():
        raise SandboxUnavailable("no supported OS sandbox on this platform (macOS sandbox-exec required)")
    wd, cd = workdir.resolve(), control_dir.resolve()
    if cd.is_relative_to(wd) or wd.is_relative_to(cd):
        raise SandboxUnavailable("control dir must not overlap the work dir")
    (wd / ".tmp").mkdir(parents=True, exist_ok=True)
    cd.mkdir(parents=True, exist_ok=True)
    prof = cd / "skill.sb"
    sbx = cd / "sbx"
    for f in (prof, sbx):  # re-preparing the same control dir: our own read-only files are rewritten
        if f.exists():
            f.chmod(0o644)
    prof.write_text(profile(wd), encoding="utf-8")
    pre = " ".join(shlex.quote(x) for x in command([], wd, prof))
    sbx.write_text(f'#!/bin/sh\ncd {shlex.quote(str(wd))} || exit 97\nexec {pre} "$@"\n', encoding="utf-8")
    sbx.chmod(0o555)
    prof.chmod(0o444)
    return sbx


# ---- PreToolUse guard (architect loop-6 A4) ------------------------------------------------------------------
# The claude CLI runs OUTSIDE the sandbox and hands each Bash command to an (unsandboxed) shell. `--allowedTools
# Bash(<sbx> *)` relies on Claude Code's permission matcher; this guard is a second, independent layer that we
# can test offline: a command is accepted only if, for ANY POSIX shell or zsh, it is inert outside the wrapper -
# the wrapper path followed by words made solely of literal-safe characters, single-quoted strings and \'.
# No $, `, ;, &, |, <, >, (, ), {, }, *, ?, [, ~, #, !, newline (outside quotes) or leading `=` (zsh) - so no
# substitution, redirection, chaining, globbing or expansion can happen before sandbox-exec takes over.
_SAFE = r"[A-Za-z0-9_./:,@%+=-]"
_WORD = rf"(?:{_SAFE}|'[^']*'|\\')+"


def command_ok(cmd: str, sbx: str) -> bool:
    import re as _re
    m = _re.fullmatch(rf"{_re.escape(sbx)}((?:[ \t]+{_WORD})+)[ \t]*", cmd, _re.S)
    if not m:
        return False
    words = _re.findall(rf"{_WORD}", m.group(1), _re.S)
    # zsh EQUALS expansion also fires after empty quotes: ''=cmd (security loop-6 S2-3)
    return all(not _re.match(r"^(?:''|\\')*=|^(?:'')+=", w) and not w.startswith("=") for w in words)


_GUARD = """import json, re, sys
SBX = {sbx!r}
SAFE = {safe!r}
WORD = {word!r}
def ok(cmd):
    m = re.fullmatch(re.escape(SBX) + r"((?:[ \\t]+" + WORD + r")+)[ \\t]*", cmd, re.S)
    return bool(m) and all(not w.startswith("=") and not re.match(r"^(?:'')+=", w)
                           for w in re.findall(WORD, m.group(1), re.S))
try:
    ev = json.load(sys.stdin)
except Exception:
    print("skillmatchup guard: unreadable hook input", file=sys.stderr); sys.exit(2)
tool, cmd = ev.get("tool_name"), (ev.get("tool_input") or {{}}).get("command")
if tool == "Bash" and isinstance(cmd, str) and ok(cmd):
    sys.exit(0)
print("skillmatchup guard: refused. Only `" + SBX + " <words>` is allowed, where each word is plain "
      "(letters, digits, _./:,@%+=-) or single-quoted; no pipes, redirects, $, ;, &&, globs or heredocs.",
      file=sys.stderr)
sys.exit(2)
"""


def write_guard(control_dir: Path, sbx: Path) -> Path:
    """Write guard.py + a Claude Code settings file whose PreToolUse hook runs it for EVERY tool call. Returns the
    settings path (pass with --settings). Both files are read-only and live outside the work dir."""
    import json as _json
    cd = control_dir.resolve()
    guard, settings = cd / "guard.py", cd / "settings.json"
    for f in (guard, settings):
        if f.exists():
            f.chmod(0o644)
    guard.write_text(_GUARD.format(sbx=str(sbx), safe=_SAFE, word=_WORD), encoding="utf-8")
    hook = f"{shlex.quote(sys.executable)} -I {shlex.quote(str(guard))}"
    settings.write_text(_json.dumps({"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": hook}]}]}}), encoding="utf-8")
    guard.chmod(0o444)
    settings.chmod(0o444)
    return settings


def run(argv: list[str], workdir: Path, control_dir: Path, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    """Run argv inside the sandbox (no shell on our side). Raises SandboxUnavailable where unsupported."""
    sbx = prepare(workdir, control_dir)
    return subprocess.run([str(sbx), *argv], cwd=workdir, env={"PATH": "/usr/bin:/bin"}, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          stdin=subprocess.DEVNULL, check=False)


MAX_DISK, MAX_ENTRIES = 50_000_000, 5000


def _too_big(d: Path) -> bool:
    n = size = 0
    for root, _dirs, files in os.walk(d):
        for f in files:
            n += 1
            try:
                size += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                continue
            if size > MAX_DISK or n > MAX_ENTRIES:
                return True
    return False


def run_capped(argv: list[str], workdir: Path, control_dir: Path, timeout: float, limit: int) -> tuple[int, str, str]:
    """Like `run`, for code we grade: output goes to files (so a process limit on file size caps it) and at most
    `limit` bytes of each are read back; the whole process group is stopped at the end."""
    import signal
    sbx = prepare(workdir, control_dir)
    so, se = control_dir / "stdout", control_dir / "stderr"
    with so.open("wb") as fo, se.open("wb") as fe:
        proc = subprocess.Popen([str(sbx), *argv], cwd=workdir, env={"PATH": "/usr/bin:/bin"}, stdout=fo, stderr=fe,
                                stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            end = time.monotonic() + timeout
            while True:
                try:
                    rc = proc.wait(0.1)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() > end or _too_big(workdir):  # disk use is capped too (audit S9-B-6)
                        raise
        finally:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (OSError, AttributeError):
                pass  # already gone
            proc.wait()

    def read(f: Path) -> str:
        with f.open("rb") as fh:
            return fh.read(limit).decode("utf-8", errors="replace")
    return rc, read(so), read(se)


__all__ = ["SandboxUnavailable", "available", "child_env", "command", "command_ok", "prepare", "profile", "run",
           "run_capped", "write_guard"]
_ = os  # os kept for platform helpers used by callers via this module
