"""Where an install command gets things from (ACCEPTANCE P14.4): one pass over the words of a line, no backtracking.

`git clone -b main https://gitee.com/a/b` is read as git, clone, a place. The host decides, read the way git and curl
read it: `https://github.com:x@other.example/` is other.example. Only commands are read, not plain sentences."""

from __future__ import annotations

import re
from collections.abc import Iterator

HOSTS = frozenset((
    "github.com", "www.github.com", "ssh.github.com", "gist.github.com", "raw.githubusercontent.com",
    "gist.githubusercontent.com", "objects.githubusercontent.com", "codeload.github.com", "api.github.com",
    "npm.pkg.github.com", "skills.sh", "www.skills.sh",
    # package registries
    "pypi.org", "www.pypi.org", "test.pypi.org", "files.pythonhosted.org", "download.pytorch.org",
    "registry.npmjs.org", "www.npmjs.com", "npmjs.com", "registry.yarnpkg.com", "jsr.io", "npm.jsr.io",
    "rubygems.org", "www.rubygems.org", "crates.io", "index.crates.io", "static.crates.io", "proxy.golang.org"))
_DOCS = re.compile(r"(?:.+\.)?example(?:\.(?:com|org|net))?|(?:.+\.)?localhost|127\.0\.0\.1|\[::1\]")
_URL = re.compile(r"(?<![a-z])(?:https?|ssh|git|ftps?)://(.*)", re.I | re.S)
_SCP = re.compile(r"(?:[\w.+-]+@)?((?:[\w-]+\.)+[a-z]{2,}):(?!/)[^\s:]*[\w/]", re.I)
_BARE = re.compile(r"((?:[a-z0-9-]+\.)+[a-z]{2,})(?::\d+)?(/.*)?", re.I | re.S)
_FILES = ("js", "json", "ts", "py", "md", "git", "txt", "yml", "yaml", "sh", "zip", "toml", "skill")
_TRIGGER = re.compile(r"\b(?:npx|pnpx|bunx|pnpm|yarn|bun|npm|skills?|plugin|git|gh|pip|pipx|uv|uvx|gem|cargo|go|brew|"
                      r"curl|wget)(?![a-z])", re.I)
_CUT = re.compile(r"&&|\|\||[;|`]|\$\(|<\(|\\[nrt](?![a-z])|\s#\s")
_LIST = re.compile(r"[\"']\s*,\s*[\"']|[(\[]\s*[\"']")  # ["git", "clone", "https://..."]
_STRIP = "\"'()[]{}<>*,"
_PROSE = frozenset(("then", "and", "or", "see", "open", "visit", "for", "with", "to", "learn", "if", "after", "before",
                    "which", "is", "are", "the", "a", "an", "this"))
_HEADS = frozenset(("npx", "pnpx", "bunx", "uvx", "pnpm", "yarn", "bun", "npm", "git", "gh", "pipx", "uv", "gem",
                    "cargo", "go", "brew", "plugin", "/plugin", "curl", "wget"))
_RUNNERS = frozenset(("npx", "pnpx", "bunx", "uvx"))
_ADD = frozenset(("install", "add", "i"))
_SKILLS_CLI = re.compile(r"(?:add-)?skills?(?:@[\w.-]+)?|(?:@[\w-]+/)?(?:add-)?skills?(?:@[\w.-]+)?", re.I)
SKILL_FOLDER = re.compile(r"\.[\w-]+(?:[/\\][\w-]+)?[/\\]skills?(?![\w-])", re.I)
_CD = re.compile(r"^\W*(?:cd|pushd)\s+\S*\.[\w-]+(?:[/\\][\w-]+)?[/\\]skills?(?:[/\\][\w.-]*)?/?[\"']?\s*$", re.I)


def host(word: str) -> str | None:
    """The host of an address in this word, lower case; "" for one that cannot be told, None for no address."""
    m = _URL.search(word)
    if not m:
        return None
    where = re.split(r"[/?#]", m[1], maxsplit=1)[0]
    if not where.strip("."):  # "https://..."
        return None
    if "\\" in where:  # read in different ways by different programs
        return ""
    where = re.sub(r":\d*$", "", where.rsplit("@", 1)[-1])
    return where.lower().rstrip(".,;:!)\"'")


def elsewhere(h: str | None) -> bool:
    if h is None or h[:1] in tuple("<{$["):  # a placeholder names no place ([::1] is this computer)
        return False
    return h not in HOSTS and not _DOCS.fullmatch(h)


def _bare(word: str) -> str | None:
    """`gitee.com/a/b` or `open.example.io`, where a command also takes a host without https://."""
    m = _BARE.fullmatch(word)
    return m[1].lower() if m and (m[2] or m[1].rsplit(".", 1)[1].lower() not in _FILES) else None


def _segment(seg: str) -> Iterator[str]:
    """The places outside GitHub and the registries that the commands of one segment install from."""
    head, kind, skip, after_option = "", "", False, False
    for raw in _LIST.sub(" ", seg).split():
        word = raw.strip(_STRIP)
        low = word.lower()
        if not word:
            continue
        name = low.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe") if "://" not in low else ""
        if (low if low == "/plugin" else name) in _HEADS and kind != "url" or re.fullmatch(r"pip[\d.]*", name):
            head, kind, skip, after_option = low.lstrip("/") if low == "/plugin" else name, "", False, False
            head = "pip" if head.startswith("pip") and head != "pipx" else head
            kind = "run" if head in _RUNNERS else ""
            continue
        if _SKILLS_CLI.fullmatch(low) and kind != "place":
            head, kind, after_option = "skills", "place" if low.startswith("add-skill") else "", False
            continue
        if not head:
            continue
        if word.startswith("-"):
            h = host(word)
            if kind and h is not None and "proxy" not in low and "trusted-host" not in low and elsewhere(h):
                yield word
            skip, after_option = "proxy" in low and "=" not in low, "=" not in low
            continue
        if skip:
            skip = after_option = False
            continue
        if not kind:  # still looking for the verb
            if head in ("git",) and low == "clone" or head == "gh" and low == "clone":
                kind = "place"
            elif head == "git" and low == "submodule" or head == "gh" and low in ("repo", "skill", "extension") \
                    or head == "plugin" and low == "marketplace" or head == "uv" and low in ("pip", "tool"):
                pass
            elif low in ("dlx", "x", "exec") and head in ("pnpm", "yarn", "bun", "npm"):
                kind = "run"
            elif low in _ADD or head == "brew" and low == "tap" or head == "uv" and low == "run":
                kind = "place" if head in ("skills", "plugin", "git", "gh") else "url"
            elif not after_option:
                head = ""
            after_option = False
            continue
        if kind == "url" and raw[0] in "([" and "://" in raw:  # `npm install react (https://react.dev)`
            head = kind = ""
            continue
        h = host(word) if kind != "url" or "](" not in word else None  # a link in a sentence
        if h is None and head == "git" and (m := _SCP.fullmatch(word)):
            h = m[1].lower()
        if h is None and head in ("skills", "plugin", "gh") and kind == "place":
            h = _bare(word)
        if h is not None and elsewhere(h):
            yield word
        if kind in ("place", "run") and (h is not None or not after_option):
            head = kind = ""  # the first plain word is the place, or the program that is run
        elif kind == "url" and h is None and (low in _PROSE or raw[-1] in ".:;!" or raw[0] in "([" or raw[-1] == ","):
            head = kind = ""
        after_option = False


def _fetches(seg: str, line: str, inside: bool) -> str:
    """The foreign place a download into a skills folder comes from."""
    from .security import _DOWNLOADER, _written_files
    if not _DOWNLOADER.match(re.sub(r"^\W*(?:\$|>)?\s*", "", seg)):
        return ""
    places = [w.strip(_STRIP) for w in seg.split() if elsewhere(host(w))]
    if not places:
        return ""
    rest = " ".join(w for w in seg.split() if "://" not in w)
    into = re.search(r"(?:-[a-z]*o|--output(?:-dir|-document)?|-p|--directory-prefix|-outfile|>>?)[=\s]*[\"']?\S*"
                     + SKILL_FOLDER.pattern, rest, re.I)
    return places[0] if into or inside and _written_files(seg) else ""


def foreign(line: str) -> list[str]:
    """Every place outside GitHub and the package registries that a command in this line installs something from."""
    if not _TRIGGER.search(line):
        return []
    out: list[str] = []
    inside, fetched = False, ""
    for seg in _CUT.split(line):
        out += _segment(seg)
        if _CD.match(seg):
            inside = True
        elif into := _fetches(seg, line, inside):
            out.append(into)
        elif fetched and re.match(r"\W*(?:sudo\s+)?(?:tar|unzip|bsdtar|mv|cp|install)\b", seg) and (
                SKILL_FOLDER.search(seg)):
            out.append(fetched)
        fetched = fetched or next((w.strip(_STRIP) for w in seg.split() if elsewhere(host(w))), "") \
            if re.search(r"\b(?:curl|wget)\b", seg) else fetched
    return list(dict.fromkeys(out))
