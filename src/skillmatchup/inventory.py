"""Find installed skills, read lock files, and derive last-use from Claude Code transcripts."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
import stat
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import db, frontmatter
from .invoke import safe

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "quarantine", "uploads", "outputs",
             ".trash", ".Trash"}  # what you or an app removed is not installed (P14.1)


@dataclass
class Installed:
    name: str
    path: Path
    root: str
    doc: frontmatter.SkillDoc
    content_hash: str
    tree_hash: str
    norm_hash: str


def _user_home() -> Path:
    return Path(os.environ.get("SKILLMATCHUP_USER_HOME") or Path.home())


def desktop_profiles() -> list[Path]:
    """Claude Desktop per-profile data dirs: <LOCALAPPDATA>/Claude-Data/<profile>."""
    if os.environ.get("SKILLMATCHUP_USER_HOME"):
        local = _user_home() / "AppData" / "Local"
    else:
        local = Path(os.environ.get("LOCALAPPDATA") or _user_home() / "AppData" / "Local")
    base = local / "Claude-Data"
    return sorted(p for p in base.iterdir() if p.is_dir()) if os.path.isdir(base) else []


def _is_macos() -> bool:
    return sys.platform == "darwin"


def mac_desktop_sessions() -> Path:
    """Claude Desktop on macOS: ~/Library/Application Support/Claude/local-agent-mode-sessions. Plugins sit in
    <org>/<user>/rpm below it (Windows: <profile>/rpm) and synced skills in skills-plugin (same as Windows)."""
    return _user_home() / "Library" / "Application Support" / "Claude" / "local-agent-mode-sessions"


def known_roots() -> list[tuple[str, Path]]:
    """Every location SkillMatchup knows skills can live in, whether or not it exists here."""
    h = _user_home()
    roots = [
        ("claude-user", h / ".claude" / "skills"),
        ("claude-plugins", h / ".claude" / "plugins" / "cache"),  # installed plugins only, not marketplace catalogs
        ("agents-global", h / ".agents" / "skills"),
    ]
    if Path.cwd().resolve() != h.resolve():  # in the home folder they are the two above, read twice
        roots += [("claude-project", Path.cwd() / ".claude" / "skills"),
                  ("agents-project", Path.cwd() / ".agents" / "skills")]
    profiles = desktop_profiles()
    for prof in profiles:
        roots.append(("desktop-plugins", prof / "rpm"))
        roots.append(("desktop-skills", prof / "local-agent-mode-sessions" / "skills-plugin"))
    if _is_macos():  # OS-gated: Windows and Linux roots are unchanged
        lams = mac_desktop_sessions()
        rpms, shut = [], []  # glob is silent about a folder that may not be listed (audit A9-Y-3)
        level = [lams]
        for _ in range(2):
            deeper: list[Path] = []
            for p in level:
                try:
                    deeper += sorted(x for x in p.iterdir() if os.path.isdir(x))
                except PermissionError:
                    shut.append(p)
                except OSError:
                    pass
            level = deeper
        for p in level:
            try:
                os.stat(p / "rpm")
            except PermissionError:  # audit S9-Z-2
                shut.append(p)
            except OSError:
                pass
        rpms = [p / "rpm" for p in level if os.path.isdir(p / "rpm")]
        roots += [("desktop-plugins", p) for p in rpms]
        roots += [("desktop-plugins", p) for p in shut]
        if not rpms and not shut:
            roots.append(("desktop-plugins", lams / "<org>" / "<user>" / "rpm"))
        roots.append(("desktop-skills", lams / "skills-plugin"))
    elif not profiles:
        roots.append(("desktop-plugins", h / "AppData" / "Local" / "Claude-Data" / "<profile>" / "rpm"))
    return roots


USER_ROOTS = ("claude-user", "agents-global", "claude-project", "agents-project")


def _fold(p: Path) -> str:
    """Resolved path text; case-folded where the file system is usually case-insensitive (macOS, Windows)."""
    s = os.path.realpath(p)
    if sys.platform == "darwin" or sys.platform.startswith("win"):
        import unicodedata
        return unicodedata.normalize("NFC", s).casefold()  # APFS/NTFS: one folder, many spellings (NFC/NFD, case)
    return s


def app_managed_root(path: Path) -> str | None:
    """Name of the app-managed root `path` sits in (plugin cache, desktop app, app-synced copies), else None.
    Decided by containment of the resolved path, not by matching inventory entries, so another spelling of the
    same folder (case, `..`, a symlinked parent) or a skill the inventory walk never lists is still caught."""
    h = _user_home()
    managed = [(n, p) for n, p in known_roots() if n not in USER_ROOTS]
    managed += [("claude-plugins", h / ".claude" / "plugins"),  # /plugin owns all of it (cache, marketplaces)
                ("claude-synced", h / ".claude" / "skills" / "synced"), ("desktop-app", mac_desktop_sessions()),
                ("desktop-app", h / "AppData" / "Local" / "Claude-Data")]
    managed += [("desktop-app", prof) for prof in desktop_profiles()]
    t = _fold(path)
    for n, root in managed:
        r = _fold(root)
        if t == r or t.startswith(r.rstrip(os.sep) + os.sep):
            return n
    return None


def default_roots() -> list[tuple[str, Path]]:
    return [(n, p) for n, p in known_roots() if os.path.isdir(p)]  # Path.is_dir() raises when it may not look


def roots_report() -> list[dict[str, Any]]:
    return [{"root": n, "path": str(p), "scanned": os.path.isdir(p)} for n, p in known_roots()]


def transcript_dirs() -> list[Path]:
    return [_user_home() / ".claude" / "projects"] + [p / "local-agent-mode-sessions" for p in desktop_profiles()]


def _walk_skill_files(root: Path, max_depth: int = 9, unread: list[Path] | None = None,
                      partly: list[Path] | None = None) -> Iterator[Path]:
    base = len(root.parts)
    seen: set[Path] = set()

    def refused(e: OSError) -> None:  # os.walk says nothing about a folder it may not list (audit A9-W-1)
        p = Path(str(e.filename or root))
        within = seen & {p, *p.parents}
        if isinstance(e, PermissionError) and (into := partly if within else unread) is not None:
            into.extend(within or [p])
    for dirpath, dirnames, filenames in os.walk(root, onerror=refused):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        if len(Path(dirpath).parts) - base > max_depth:
            dirnames[:] = []
            continue
        if "SKILL.md" in filenames:
            seen.add(Path(dirpath))
            yield Path(dirpath) / "SKILL.md"


def said_unread(unread: list[Path]) -> list[str]:
    return [f"{safe(str(p))} may not be read, so the skills in it were not checked (macOS keeps background jobs out of "
            "Desktop, Documents and Downloads: run this in a terminal)" for p in dict.fromkeys(unread)]


def scan(roots: list[tuple[str, Path]] | None = None, unread: list[Path] | None = None,
         partly: list[Path] | None = None) -> list[Installed]:
    """`unread` collects the folders and skills that may not be read, `partly` the skills with such a file inside."""
    out: list[Installed] = []
    blocked = unread if unread is not None else []
    for _, p in known_roots() if roots is None else []:
        try:
            os.stat(p)
        except PermissionError:  # is_dir() calls it missing
            blocked.append(p)
        except OSError:
            pass
    for rname, root in roots if roots is not None else default_roots():
        for sk in _walk_skill_files(root, unread=unread, partly=partly):
            try:
                if not stat.S_ISREG(os.stat(sk).st_mode):  # a FIFO/device named SKILL.md would block (B3-6)
                    raise OSError(0, "not a regular file")
                raw = sk.read_bytes()
            except OSError as e:
                print(f"warning: skipped {safe(str(sk.parent))}: cannot read SKILL.md ({e.strerror})",
                      file=sys.stderr)
                if unread is not None and isinstance(e, PermissionError):
                    unread.append(sk.parent)
                continue
            text = raw.decode("utf-8", errors="replace")
            doc = frontmatter.parse(text)
            refused: list[Path] = []
            out.append(Installed(
                name=doc.name or sk.parent.name, path=sk.parent, root=rname, doc=doc,
                content_hash=frontmatter.sha256_bytes(raw), tree_hash=frontmatter.tree_hash(sk.parent, refused),
                norm_hash=frontmatter.sha256_bytes(frontmatter.normalise(text).encode()),
            ))
            if refused and partly is not None:
                partly.append(sk.parent)
    return out


def store(conn: sqlite3.Connection, items: list[Installed]) -> None:
    ts = db.now()
    for s in items:
        conn.execute(
            """INSERT INTO skills(name, path, root, content_hash, tree_hash, norm_hash, tokens_est, desc_tokens_est,
                                  meta_source, meta_version, first_seen, last_seen)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(path) DO UPDATE SET name=excluded.name, content_hash=excluded.content_hash,
                 tree_hash=excluded.tree_hash, norm_hash=excluded.norm_hash, tokens_est=excluded.tokens_est,
                 desc_tokens_est=excluded.desc_tokens_est, meta_source=excluded.meta_source,
                 meta_version=excluded.meta_version, last_seen=excluded.last_seen""",
            (s.name, str(s.path), s.root, s.content_hash, s.tree_hash, s.norm_hash, s.doc.tokens_est,
             s.doc.desc_tokens_est, s.doc.meta.get("metadata.source"), s.doc.meta.get("metadata.version")
             or s.doc.meta.get("version"), ts, ts),
        )
    conn.commit()


# ---------------- lock files (vercel-labs/skills) ----------------

def lock_files() -> list[Path]:
    h = Path(os.environ.get("SKILLMATCHUP_USER_HOME") or Path.home())
    xdg = os.environ.get("XDG_STATE_HOME")
    here = [] if Path.cwd().resolve() == h.resolve() else [Path.cwd() / "skills-lock.json"]
    cands = [*here, h / ".agents" / ".skill-lock.json"]
    if xdg:
        cands.append(Path(xdg) / "skills" / ".skill-lock.json")
    cands.append(h / "skills-lock.json")  # `npx skills add` run in the home folder (audit A11-1)
    return [p for p in cands if os.path.isfile(p)]


def locks_by_file() -> list[dict[str, dict[str, Any]]]:
    return [read_locks([p]) for p in lock_files()]


def read_locks(paths: list[Path] | None = None) -> dict[str, dict[str, Any]]:
    """name -> entry. Supports project lock v2 and global lock v3 (`skills` map keyed by name)."""
    out: dict[str, dict[str, Any]] = {}
    for p in paths if paths is not None else lock_files():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):  # bad UTF-8 / JSON / deep nesting: skipped (battery B3-12)
            continue
        skills = data.get("skills") if isinstance(data, dict) else None
        if isinstance(skills, dict):
            for name, entry in skills.items():
                if isinstance(entry, dict) and isinstance(entry.get("source"), str) and entry["source"] \
                        and isinstance(entry.get("sourceUrl", ""), str):
                    out[str(name)] = {**entry, "_lockfile": str(p)}
    return out


def home_lock(entry: dict[str, Any]) -> bool:
    """From a project's lock file in the home folder: that project's skills are your own ones."""
    lock = Path(str(entry.get("_lockfile") or ""))
    return lock.name == "skills-lock.json" and lock.parent.resolve() == _user_home().resolve()


def lock_applies(s: Installed, entry: dict[str, Any], *, known: bool = False) -> bool:
    """Does this lock entry describe this very folder? It names a skill, not a folder: a project's lock is about the
    skills in that project, the global one about your own; never about a plugin's or an app's copy (audit P9-L-2).
    `known`: this very content was seen to be the one the entry describes (audit P9-M-1)."""
    project = Path(str(entry.get("_lockfile") or "")).name == "skills-lock.json" and not home_lock(entry)
    if s.root not in USER_ROOTS or s.root.endswith("-project") != project or app_managed_root(s.path):
        return False
    if s.root.startswith("claude-") and not known:  # the installer keeps it in .agents/skills: another skill here?
        main = s.path.parent.parent.parent / ".agents" / "skills" / s.path.name
        if os.path.isfile(main / "SKILL.md") and frontmatter.tree_hash(main) != s.tree_hash:
            return False
    return True


def lock_source_url(entry: dict[str, Any]) -> str:
    src = str(entry.get("sourceUrl") or entry.get("source"))
    m = re.fullmatch(r"(?:https?://(?:www\.)?github\.com/)?([\w.-]+/[\w.-]+?)(?:\.git)?/?", src, re.ASCII)
    if m:  # only the repository: the entry's skillPath says where in it (audit P9-E-2)
        given = str(entry.get("skillPath") or "").removeprefix("./").strip("/")
        path = "." if given == "SKILL.md" else re.sub(r"/SKILL\.md$", "", given)
        ref = str(entry.get("ref") or "HEAD")
        ref = ref if re.fullmatch(r"[\w.-]+", ref, re.ASCII) else "HEAD"
        return f"https://github.com/{m[1]}" + (f"/tree/{ref}/{path}" if path else "")
    return src


# ---------------- usage from transcripts ----------------

_TS = re.compile(r'"timestamp"\s*:\s*"([0-9T:.\-+Z]{10,40})"')


def _norm_ts(ts: str) -> str | None:
    """A transcript timestamp as a UTC ISO string, or None if it is not a real time (9999-99-99...)."""
    try:
        when = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.UTC)
    return when.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def usage_from_transcripts(
    projects_dir: Path | None = None, today: dt.datetime | None = None
) -> dict[str, dict[str, Any]]:
    """skill short name -> {last_used, uses_90d}. Reads Claude Code JSONL transcripts locally (never uploaded)."""
    dirs = [projects_dir] if projects_dir else transcript_dirs()
    now = today or dt.datetime.now(dt.UTC)
    cutoff = now - dt.timedelta(days=90)
    out: dict[str, dict[str, Any]] = {}
    cov: dict[str, Any] = {"files": 0, "earliest": None, "latest": None, "skill_calls": 0,
                           "dirs": [str(d) for d in dirs if os.path.isdir(d)], "unreadable_dirs": 0}
    out["__coverage__"] = cov

    def _err(_: OSError) -> None:  # over-long (MAX_PATH) or vanished dirs: counted, never fatal
        cov["unreadable_dirs"] += 1
    files = (Path(r) / n for d in dirs if os.path.isdir(d) for r, _, ns in os.walk(d, onerror=_err)
             for n in ns if n.endswith(".jsonl"))
    for f in files:
        cov["files"] += 1
        try:
            fh = f.open(encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                tm = _TS.search(line)
                ts = _norm_ts(tm.group(1)) if tm else None  # only valid, UTC-normalised times (battery B3-13)
                if ts:
                    cov["earliest"] = ts if cov["earliest"] is None or ts < cov["earliest"] else cov["earliest"]
                    cov["latest"] = ts if cov["latest"] is None or ts > cov["latest"] else cov["latest"]
                if '"Skill"' not in line and "<command-name>" not in line:
                    continue
                try:
                    obj = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(obj, dict):  # valid JSON but not an object (B3-13)
                    continue
                for name in _skill_names(obj):
                    cov["skill_calls"] += 1
                    short = name.split(":")[-1].lstrip("/")
                    rec = out.setdefault(short, {"last_used": None, "uses_90d": 0})
                    if isinstance(ts, str):
                        if rec["last_used"] is None or ts > rec["last_used"]:
                            rec["last_used"] = ts
                        try:
                            when = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
                        except ValueError:
                            continue
                        if when >= cutoff:
                            rec["uses_90d"] += 1
    return out


def _skill_names(obj: dict[str, Any]) -> list[str]:
    names: list[str] = []
    msg = obj.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and part.get("type") == "tool_use" and part.get("name") == "Skill":
                inp = part.get("input") or {}
                if isinstance(inp, dict) and isinstance(inp.get("skill"), str):
                    names.append(inp["skill"])
    elif isinstance(content, str):
        names += re.findall(r"<command-name>/?([\w:.-]+)</command-name>", content)
    return names


def store_usage(conn: sqlite3.Connection, usage: dict[str, dict[str, Any]]) -> None:
    for name, u in usage.items():
        if name.startswith("__"):
            continue
        conn.execute("INSERT OR REPLACE INTO usage(skill_name, last_used, uses_90d) VALUES (?,?,?)",
                     (name, u["last_used"], u["uses_90d"]))
    conn.commit()
