"""How the user calls SkillMatchup, and safe display of author-controlled text (phase 7 audit loop 2).

Every command SkillMatchup prints is built with `prog()` where the message is written (never by rewriting output,
so user data is never touched): `uv run skillmatchup` from a checkout, the bare name for an installed shim or an
activated venv, `python -m skillmatchup.cli` otherwise. `safe()` escapes control and invisible formatting characters
so a skill's folder or frontmatter name can never draw fake lines or reorder text in a terminal or digest file.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
import unicodedata
from pathlib import Path

# all C0 (fields are one line), DEL, C1, zero-width / bidi / invisible format characters (Unicode Cf), plus the
# rest of what can hide or fake text (audit S8-4): Unicode categories Cc Cf Zl Zp Co Cn, and default-ignorable
# fillers / variation selectors that are not Cf (Hangul fillers, U+034F, U+115F/1160/3164/FFA0, VS1-256)
_CTRL = re.compile("[\x00-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ufff9-\ufffb]")
_IGNORABLE = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u3164\ufe00-\ufe0f\uffa0"
                        "\U0001d173-\U0001d17a\U000e0000-\U000e0fff]")


def _bad(ch: str) -> bool:
    return bool(_CTRL.match(ch) or _IGNORABLE.match(ch)) or (ord(ch) > 0x7f and (
        unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp", "Zs", "Co", "Cn") or ch == "\u2800"))


def _project() -> Path | None:
    """The source checkout this code runs from (an editable `uv sync` install), wherever its venv lives
    (`.venv` or `UV_PROJECT_ENVIRONMENT`)."""
    proj = Path(__file__).resolve().parents[2]
    return proj if (proj / "pyproject.toml").is_file() and (proj / "src" / "skillmatchup").is_dir() else None


def prog() -> str:
    """The command prefix that works in the user's own shell."""
    exe = shutil.which("skillmatchup")
    venv_bin = Path(sys.prefix) / ("Scripts" if sys.platform.startswith("win") else "bin")
    if exe and Path(exe).parent.resolve() != venv_bin.resolve():
        return "skillmatchup"  # an installed shim (pipx, uv tool, pip --user) on the normal PATH
    if exe and not os.environ.get("UV") and os.environ.get("VIRTUAL_ENV") \
            and Path(os.environ["VIRTUAL_ENV"]).resolve() == Path(sys.prefix).resolve():
        return "skillmatchup"  # the user activated this venv themselves
    proj = _project()
    if proj is not None:
        try:
            here = Path.cwd().resolve()
        except OSError:  # the working directory was deleted
            here = Path("/")
        return "uv run skillmatchup" if here == proj or proj in here.parents else \
            f"uv run --project {shlex.quote(str(proj))} skillmatchup"
    return shlex.join([sys.executable, "-P", "-m", "skillmatchup.cli"])


def safe(text: str) -> str:
    """Escape, in ONE display field, every character that can draw, hide or reorder text: C0 (incl. newline/tab),
    DEL, C1, line/paragraph separators, bidi controls, zero-width and other invisible/format characters."""
    return "".join((f"\\x{ord(c):02x}" if ord(c) < 0x100 else f"\\u{ord(c):04x}" if ord(c) < 0x10000
                    else f"\\U{ord(c):08x}") if _bad(c) else c for c in text)


def unsafe(text: str) -> bool:
    return any(_bad(c) for c in text)


def unsafe_names(folder: Path) -> list[str]:
    """Escaped names of the folder itself and of every file/folder in it that contain control, bidi or zero-width
    characters: such a skill can spoof the file list you are asked to review, so it is never planned or pinned."""
    def spoof(rel: str) -> bool:
        # blank-padded names ('SKILL.md ' looks like 'SKILL.md', audit S8-L2-4) and any non-ASCII name inside the
        # skill: lookalike letters/punctuation ('SKILL\u2024md', Cyrillic '\u0405KILL.md') read as another file in
        # the review list (audit S8-L3-3); a skill to pin must use plain ASCII file names
        return unsafe(rel) or not rel.isascii() or any(part != part.strip() for part in rel.split("/"))

    def show(rel: str) -> str:  # escaped, so the lookalike is visible
        return "".join(c if c.isascii() and c.isprintable() else
                       (f"\\u{ord(c):04x}" if ord(c) < 0x10000 else f"\\U{ord(c):08x}") for c in repr(rel))
    bad = [safe(str(folder))] if unsafe(str(folder)) else []
    return bad + [show(p.relative_to(folder).as_posix())
                  for p in sorted(folder.rglob("*")) if spoof(p.relative_to(folder).as_posix())]
