"""Runners produce an output workbook for (skill, task) in an isolated temp work dir.

- ClaudeCliRunner: real agent run via `claude -p` (THREAT_MODEL T7). Two modes (phase 6, deny by default):
  * "sandbox" (macOS): the agent gets ONE tool, Bash, and may run only the absolute `sbx` wrapper, which executes
    every command under sandbox-exec (no network, no home, empty env, writes only in the work dir). The claude
    process itself (it needs the network and your login) stays outside; nothing the skill makes it run does.
  * "trusted-unsandboxed": only when EVERY skill is pinned with `skillmatchup trust add` and no sandbox exists.
  Anything else is refused (choose_mode).
- ReplayRunner: copies a previously recorded output - used by the gate/CI so the
  deterministic checks can be re-verified without any LLM or network.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from .. import sandbox, trust
from ..invoke import prog as _P

SKILL_SYSTEM = (
    "A skill is installed for this task in the directory ./skill/. Before doing anything else, read "
    "./skill/SKILL.md and follow its instructions; any scripts or references it mentions are under ./skill/."
)
ALLOWED = (
    "Read,Write,Edit,Glob,Grep,"
    "Bash(python *),PowerShell(python *),"
    "Bash(uv run python *),PowerShell(uv run python *),"
    "Bash(uv run --with * python *),PowerShell(uv run --with * python *)"
)
# The agent under test may run only `python ...` or `uv run [--with pkg] python ...` (no bare `uv run <cmd>`,
# curl, wget, pip, git, rm). Python itself is NOT sandboxed and `--with` can fetch from PyPI: THREAT_MODEL T7.
ENV_ALLOW = {
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME",
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "COMMONPROGRAMFILES", "USERNAME", "USERDOMAIN", "COMPUTERNAME", "LANG", "LC_ALL",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "SHELL",
    "UV_CACHE_DIR", "UV_LINK_MODE",
    "USER", "LOGNAME",  # macOS: the claude CLI finds the user's keychain login by account name (no_credential without)
}
# Auth for the claude CLI only - an explicit list, NOT a CLAUDE_CODE_*/ANTHROPIC_* prefix: when SkillMatchup is
# itself started from a Claude app/Claude Code session, that session's host variables (session id, messaging
# socket + token, its proxy base URL) would otherwise be handed to the CLI under test, which then refuses the
# user's own login ("Programs started in a Claude app session can't use the app's sign-in").
CLI_AUTH_ENV = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                "CLAUDE_CODE_USE_VERTEX", "AWS_REGION", "CLOUD_ML_REGION", "ANTHROPIC_VERTEX_PROJECT_ID"}
# a base URL is only honoured outside a host session (inside one it is the host's local proxy)
HOST_SESSION_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_HOST_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT")


def child_env() -> dict[str, str]:
    """Allow-listed environment: user secrets such as GITHUB_TOKEN or AWS_* keys and the host session's own
    variables are NOT passed to the claude CLI under test."""
    env = {k: v for k, v in os.environ.items() if k.upper() in ENV_ALLOW or k.upper() in CLI_AUTH_ENV}
    if "ANTHROPIC_BASE_URL" in os.environ and not any(m in os.environ for m in HOST_SESSION_MARKERS):
        env["ANTHROPIC_BASE_URL"] = os.environ["ANTHROPIC_BASE_URL"]
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
    env["DISABLE_TELEMETRY"] = "1"
    return env
DISALLOWED = "WebFetch,WebSearch,Task,Agent"
IGNORE = shutil.ignore_patterns(".git", "__pycache__", "node_modules", "*.pyc")


@dataclass
class RunOutcome:
    status: str  # ok | no_output | error | timeout
    seconds: float
    tokens: int | None
    cost_usd: float | None
    raw: dict[str, object]


class Runner(Protocol):
    name: str

    def run(self, prompt: str, skill_dir: Path | None, workdir: Path, out: str = "out.xlsx") -> RunOutcome: ...


class UnsafeSkill(Exception):
    """The skill directory contains a link or special file: refused independently of the (advisory) scanner."""


def check_skill_tree(skill_dir: Path) -> None:
    """Raise UnsafeSkill on any symlink, hard-linked file or special file (independent of the advisory scan)."""
    import stat
    for root, dirs, files in os.walk(skill_dir, followlinks=False):
        for n in [*dirs, *files]:
            st = os.lstat(Path(root) / n)
            if stat.S_ISLNK(st.st_mode) or not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)) or \
                    (stat.S_ISREG(st.st_mode) and st.st_nlink > 1):
                raise UnsafeSkill(f"refusing to stage {Path(root) / n}: link or special file")


def stage_skill(skill_dir: Path, workdir: Path, full: bool = False) -> None:
    """Copy the skill into the work dir. Symlinks, hard-linked files and special files are REFUSED here (not only by
    the advisory scan): copytree would otherwise copy a link's outside target into the sandbox (loop-6 S2-2)."""
    check_skill_tree(skill_dir)
    dst = workdir / "skill"
    shutil.copytree(skill_dir, dst, ignore=None if full else IGNORE, symlinks=False)


SANDBOX_SYSTEM = (
    "You have exactly one tool: Bash, and every command MUST start with {sbx} (absolute path), e.g. "
    "`{sbx} python3 make.py` or `{sbx} cat skill/SKILL.md`. Commands run inside a sandbox in the current "
    "directory: no network, Python with openpyxl is available, write files only here. After {sbx}, use ONLY plain "
    "words and single-quoted strings: no pipes, redirects, $, ;, &&, globs or heredocs (they are refused). To "
    "write or run code use `{sbx} python3 -c '<code>'` (use double quotes inside the code) or write a script with "
    "python3 -c and run it with `{sbx} python3 script.py`."
)
SANDBOX_SKILL = (" A skill is installed for this task in ./skill/. Before doing anything else, read it with "
                 "`{sbx} cat skill/SKILL.md` and follow its instructions; its scripts and references are under "
                 "./skill/.")
MODES = ("sandbox", "trusted-unsandboxed")


def choose_mode(all_trusted: bool) -> str:
    """Deny by default: the OS sandbox whenever it exists; unsandboxed ONLY for skills the user pinned."""
    if sandbox.available():
        return "sandbox"
    if all_trusted:
        return "trusted-unsandboxed"
    raise trust.TrustError("live eval DENIED: no supported OS sandbox on this platform (macOS sandbox-exec) and "
                           f"not every skill is pinned with `{_P()} trust add`; untrusted skill code never runs "
                           "outside a sandbox")


def claude_cmd_sandboxed(prompt: str, with_skill: bool, model: str, sbx: Path,
                         exe: str | list[str] = "claude", settings: Path | None = None) -> list[str]:
    s = str(sbx)
    if any(c in s for c in " ()*\"\'\\"):
        raise sandbox.SandboxUnavailable(f"sandbox wrapper path not usable in a permission rule: {s!r}")
    system = SANDBOX_SYSTEM.format(sbx=s) + (SANDBOX_SKILL.format(sbx=s) if with_skill else "")
    return [
        *([exe] if isinstance(exe, str) else exe), "-p", prompt,
        "--output-format", "json",
        "--model", model,
        "--tools", "Bash",  # no Read/Write/Edit/Glob/Grep: they would run in the unsandboxed claude process
        "--allowedTools", f"Bash({s} *)",
        "--disallowedTools", DISALLOWED,
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--setting-sources", "project",
        "--append-system-prompt", system,
        *(["--settings", str(settings)] if settings is not None else []),
    ]


def claude_cmd(prompt: str, with_skill: bool, model: str, exe: str | list[str] = "claude") -> list[str]:
    cmd = [
        *([exe] if isinstance(exe, str) else exe), "-p", prompt,
        "--output-format", "json",
        "--model", model,
        "--allowedTools", ALLOWED,
        "--disallowedTools", DISALLOWED,
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--setting-sources", "project",
    ]
    if with_skill:
        cmd += ["--append-system-prompt", SKILL_SYSTEM]
    return cmd


class ClaudeCliRunner:
    name = "claude-cli"

    def __init__(self, model: str = "sonnet", timeout: int = 900, exe: str | list[str] | None = None,
                 mode: str = "sandbox") -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if mode == "sandbox" and not sandbox.available():
            raise sandbox.SandboxUnavailable("sandbox mode needs macOS sandbox-exec")
        self.model = model
        self.timeout = timeout
        self.mode = mode
        self.exe: str | list[str] = exe or shutil.which("claude") or "claude"

    def run(self, prompt: str, skill_dir: Path | None, workdir: Path, out: str = "out.xlsx") -> RunOutcome:
        if skill_dir is not None:
            try:
                check_skill_tree(skill_dir)
            except UnsafeSkill as e:
                return RunOutcome("unsafe_skill", 0.0, None, None, {"mode": self.mode, "refused": str(e)})
            if self.mode == "trusted-unsandboxed":
                # unsandboxed execution is allowed ONLY for pinned bytes: verify the staged copy itself (the
                # source may have changed since the eval started - security loop-6 S4)
                from .. import db
                stage_skill(skill_dir, workdir, full=True)
                conn = db.connect()
                try:
                    pin = trust.lookup(conn, workdir / "skill")
                finally:
                    conn.close()
                if pin is None:
                    return RunOutcome("untrusted", 0.0, None, None, {"mode": self.mode, "refused":
                                      "staged skill does not match any pin; not run unsandboxed"})
            else:
                stage_skill(skill_dir, workdir)
        env = child_env()  # the claude CLI itself: allow-listed env; sandboxed commands get an EMPTY env
        with tempfile.TemporaryDirectory(prefix="skillmatchup-ctl-") as ctl:  # outside workdir: not writable inside
            if self.mode == "sandbox":
                sbx = sandbox.prepare(workdir, Path(ctl))
                guard = sandbox.write_guard(Path(ctl), sbx)  # PreToolUse hook: inert-command grammar (A4)
                cmd = claude_cmd_sandboxed(prompt, skill_dir is not None, self.model, sbx, self.exe, guard)
            else:
                cmd = claude_cmd(prompt, skill_dir is not None, self.model, self.exe)
            t0 = time.monotonic()
            try:
                cp = subprocess.run(cmd, cwd=workdir, env=env, capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", timeout=self.timeout, stdin=subprocess.DEVNULL, check=False)
            except subprocess.TimeoutExpired:
                return RunOutcome("timeout", time.monotonic() - t0, None, None, {"mode": self.mode})
        secs = time.monotonic() - t0
        _cleanup_empty_project_dir(workdir)
        try:
            raw = json.loads(cp.stdout.strip().splitlines()[-1]) if cp.stdout.strip() else {}
        except json.JSONDecodeError:
            raw = {"stdout_tail": cp.stdout[-2000:]}
        if isinstance(raw, list):  # `--output-format json --verbose` prints every event
            raw = next((x for x in reversed(raw) if isinstance(x, dict) and x.get("type") == "result"), {})
        if not isinstance(raw, dict):
            raw = {}
        raw["returncode"] = cp.returncode
        raw["mode"] = self.mode
        raw["stderr_tail"] = cp.stderr[-2000:]
        usage = raw.get("usage") if isinstance(raw.get("usage"), dict) else None
        tokens = None
        if isinstance(usage, dict):
            tokens = sum(int(usage.get(k) or 0) for k in (
                "input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        cost = raw.get("total_cost_usd")
        denials = raw.get("permission_denials")
        # the CLI itself failed (login, usage limit, overload...): says nothing about the skill, also when a draft is
        # already there (audits Q9-A-5, Q9-B-1)
        failed = raw.get("type") != "result" or raw.get("stop_reason") == "refusal" or (  # audit Q9-L-3
            cp.returncode != 0 or raw.get("is_error") is True) and raw.get("subtype") != "error_max_turns"
        if failed:
            status = "service_error"
        elif (workdir / out).is_file() and not (workdir / out).is_symlink():
            status = "ok"
        elif isinstance(denials, list) and denials:
            status = "env_blocked"  # sandbox refused a command the skill needed: not a quality verdict
        else:
            status = "no_output"
        return RunOutcome(status, secs, tokens, float(cost) if isinstance(cost, (int, float)) else None, raw)


def _cleanup_empty_project_dir(workdir: Path) -> None:
    """The child CLI creates ~/.claude/projects/<sanitised workdir>/memory even with
    --no-session-persistence. Remove it ONLY if it is entirely empty (os.rmdir refuses otherwise)."""
    import re as _re

    suffix = _re.sub(r"[^A-Za-z0-9]", "-", workdir.name)  # unique temp name; parent may be an 8.3 short path
    if not suffix.startswith("skillmatchup-"):
        return
    for proj in (Path.home() / ".claude" / "projects").glob(f"*-{suffix}"):
        _rmdir_if_empty_tree(proj)


def _rmdir_if_empty_tree(proj: Path) -> None:
    for d in sorted((p for p in proj.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        try:
            d.rmdir()
        except OSError:
            return
    try:
        proj.rmdir()
    except OSError:
        return


class ReplayRunner:
    """Re-uses recorded outputs from runs/<run_id>/<skill>/<task>/t<k>/."""

    name = "replay"

    def __init__(self, recorded_root: Path) -> None:
        self.root = recorded_root

    def run(self, prompt: str, skill_dir: Path | None, workdir: Path, out: str = "out.xlsx") -> RunOutcome:
        raise NotImplementedError("use replay(trial_dir, workdir)")

    def replay(self, trial_dir: Path, workdir: Path, out: str = "out.xlsx") -> RunOutcome:
        """Thread-safe: the recorded trial dir is passed explicitly."""
        meta = json.loads((trial_dir / "run.json").read_text(encoding="utf-8"))
        src = trial_dir / out
        if src.exists():
            shutil.copy(src, workdir / out)
        # refused commands are part of the evidence: a re-scored run must reach the same decision (audit Q9-C-2)
        raw: dict[str, Any] = {"permission_denials": [{}] * int(meta["denials"])} if meta.get("denials") else {}
        return RunOutcome(meta["status"], meta["seconds"], meta.get("tokens"), meta.get("cost_usd"), raw)
