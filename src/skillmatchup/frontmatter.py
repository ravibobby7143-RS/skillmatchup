"""Minimal, safe SKILL.md frontmatter parser (no YAML library, no code execution)."""

from __future__ import annotations

import hashlib
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path


def _split(text: str) -> tuple[str, str] | None:
    """(frontmatter, body) exactly as the old regex `\\A---\\s*\\n(.*?)\\n---\\s*\\n?(.*)\\Z` (re.S) read them, but
    in LINEAR time (battery B3-2: that regex backtracked quadratically, so one large SKILL.md stalled every
    command)."""
    if not text.startswith("---"):
        return None
    ws_end = 3
    while ws_end < len(text) and text[ws_end].isspace():
        ws_end += 1
    nls = [k for k in range(3, ws_end) if text[k] == "\n"]  # newlines in the whitespace after the opening dashes
    if not nls:
        return None
    start = nls[-1] + 1  # greedy `\s*` gives back only to its last newline
    close = text.find("\n---", start)
    if close < 0:  # backtracking: the closing dashes are the ones right after the whitespace run
        if len(nls) < 2 or not text.startswith("---", nls[-1] + 1):
            return None
        start, close = nls[-2] + 1, nls[-1]
    return text[start:close], text[close + 4:].lstrip()


@dataclass
class SkillDoc:
    name: str
    description: str
    body: str
    meta: dict[str, str] = field(default_factory=dict)
    raw: str = ""

    @property
    def tokens_est(self) -> int:
        return estimate_tokens(self.raw)

    @property
    def desc_tokens_est(self) -> int:
        return estimate_tokens(self.description)


def estimate_tokens(text: str) -> int:
    """Rough token estimate (chars/4). Labelled as an estimate everywhere it is shown."""
    return (len(text) + 3) // 4


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v.replace('\\"', '"')


def parse(text: str) -> SkillDoc:
    text = text.replace("\r\n", "\n").removeprefix("\ufeff")  # a UTF-8 BOM keeps its frontmatter (B3-15)
    split = _split(text)
    if split is None:
        return SkillDoc(name="", description="", body=text, raw=text)
    head, body = split
    meta: dict[str, str] = {}
    section = ""
    lines = head.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if ":" not in line:
            continue
        key, _, val = line.strip().partition(":")
        key = key.strip()
        val = val.strip()
        if indent == 0:
            section = key if val == "" else ""
            full = key
        else:
            full = f"{section}.{key}" if section else key
        if val in ("|", ">", "|-", ">-"):
            block: list[str] = []
            while i < len(lines) and (lines[i].startswith(" ") or not lines[i].strip()):
                block.append(lines[i].strip())
                i += 1
            sep = "\n" if val.startswith("|") else " "
            val = sep.join(b for b in block if b)
        if val != "" or indent > 0:
            meta[full] = _unquote(val)
    return SkillDoc(
        name=meta.get("name", ""),
        description=meta.get("description", ""),
        body=body,
        meta=meta,
        raw=text,
    )


def normalise(text: str) -> str:
    """Normalise for copy detection: drop frontmatter whitespace noise, case, punctuation runs."""
    t = text.replace("\r\n", "\n").lower()
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n", t)
    return t.strip()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def tree_hash(root: Path, refused: list[Path] | None = None) -> str:
    """Hash every regular file under root (path + bytes), order-independent of OS listing. `refused` collects files
    that may not be read."""
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        data = b""
        try:
            if not stat.S_ISREG(os.stat(p).st_mode):
                continue
            data = hashlib.sha256(p.read_bytes()).digest()
        except PermissionError as e:  # one unreadable file never stops inventory/check/digest (battery B3-6); it
            data = f"unreadable:{e.errno}".encode()  # still counts, so a later readable change voids any pin
            if refused is not None:
                refused.append(p)
        except OSError as e:
            if not os.path.isfile(p):
                continue
            data = f"unreadable:{e.errno}".encode()
        h.update(p.relative_to(root).as_posix().encode())
        h.update(b"\0")
        h.update(data)
    return h.hexdigest()
