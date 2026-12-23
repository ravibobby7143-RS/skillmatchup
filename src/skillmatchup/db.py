"""SQLite storage. All queries are parameterised (THREAT_MODEL T10)."""

from __future__ import annotations

import contextlib
import datetime as _dt
import os
import sqlite3
from importlib import resources
from pathlib import Path


def home() -> Path:
    """Return SKILLMATCHUP_HOME (default ~/.skillmatchup), creating it."""
    p = Path(os.environ.get("SKILLMATCHUP_HOME") or Path.home() / ".skillmatchup")
    default = not os.environ.get("SKILLMATCHUP_HOME")
    if not p.is_dir() or (default and p.stat().st_mode & 0o077):  # it quotes your skills: for you only (S9-S-3)
        p.mkdir(mode=0o700, parents=True, exist_ok=True)
        if default:
            with contextlib.suppress(OSError):
                p.chmod(0o700)
    return p


def now() -> str:
    return _dt.datetime.now(_dt.UTC).replace(microsecond=0).isoformat()


def connect(path: Path | None = None) -> sqlite3.Connection:
    db_path = path or home() / "skillmatchup.db"
    conn = sqlite3.connect(db_path)
    with contextlib.suppress(OSError):  # it holds the text of your skills: for you only (audit S9-O-1)
        if db_path.stat().st_mode & 0o077:
            db_path.chmod(0o600)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA secure_delete = ON")  # what is deleted is gone from the file too
    conn.execute("PRAGMA foreign_keys = ON")
    schema = resources.files("skillmatchup").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema)
    return conn


def table_names(conn: sqlite3.Connection) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {r[0] for r in rows}


def write_atomic(path: Path, text: str) -> None:
    """Write via a temp file + os.replace: a crash leaves the old file or the new one, never half of one (B4-6)."""
    import os
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="." + path.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)  # our own temp file, never user data
        raise
