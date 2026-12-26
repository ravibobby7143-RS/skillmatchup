"""Where an install command gets things from (ACCEPTANCE P14.4): one pass over the words of a line, no backtracking.

`git clone -b main https://gitee.com/a/b` is read as git, clone, a place. The host decides, read the way git and curl
read it: `https://github.com:x@other.example/` is other.example. Only commands are read, not plain sentences, and an
address that is only an argument of a program (`uv run fetch.py https://...`) is no place to install from."""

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
_SHORT = re.compile(r"(?:git\+)?(gitlab|bitbucket|gitee|codeberg):[\w.-]+/\S+", re.I)
_BARE = re.compile(r"((?:[a-z0-9-]+\.)+[a-z]{2,})(?::\d+)?(/.*)?", re.I | re.S)
_FILES = ("js", "json", "ts", "py", "md", "git", "txt", "yml", "yaml", "sh", "zip", "toml", "skill")
_TRIGGER = re.compile(r"\b(?:npx|pnpx|bunx|pnpm|yarn|bun|npm|skills?|plugin|git|gh|gemini|pip[\d.]*|pipx|uv|uvx|gem|"
                      r"cargo|go|brew|curl|wget|iwr|irm|invoke-webrequest|aria2c)(?![a-z])", re.I)
_CUT = re.compile(r"&&|\|\||[;|`]|\$\(|<\(|\\[nrt](?![a-z])|\s#\s")
_TAG = re.compile(r"</?(?:code|pre|kbd|samp|p|div|section|a|li|[uo]l|d[dlt]|h[1-6]|b|i|strong|em|small|span|br|"
                  r"t[adhrt]|table|button|summary|details)(?:\s[^<>]{0,200})?/?>", re.I)
_LIST = re.compile(r"[\"']\s*,\s*[\"']|[(\[]\s*[\"']")  # run(["git", "clone", "https://..."])
_STRIP = "\"'()[]{}<>*,!%"
_PROSE = frozenset(("then", "and", "or", "see", "open", "visit", "for", "with", "to", "learn", "if", "after", "before",
                    "which", "is", "are", "the", "a", "an", "this"))
_RUNNERS = frozenset(("npx", "pnpx", "bunx", "uvx"))
_HEADS = _RUNNERS | {"pnpm", "yarn", "bun", "npm", "git", "gh", "gemini", "pipx", "uv", "gem", "cargo", "go", "brew",
                     "plugin"}
_BY_NAME = frozenset(("skills", "plugin", "git", "gh", "gemini"))  # one place, not a list of packages
_NEXT = {"git": ("submodule",), "gh": ("repo", "skill", "extension"), "plugin": ("marketplace",), "uv": ("pip", "tool"),
         "yarn": ("global",),
         "gemini": ("extensions", "extension")}
_ADD = frozenset(("install", "add", "i"))
_YES = frozenset(("-y", "--yes", "-q", "--quiet", "--silent", "-s", "--no-install", "--bun", "--isolated",
                  "--frozen", "--locked", "--script", "--active", "--no-sync", "--no-project", "--no-dev", "--offline",
                  "--refresh", "--managed-python", "--all-extras", "--all-groups", "--exact", "--no-cache", "--cask"))
_FROM = frozenset(("--from", "--with", "--package", "-p", "--index-url", "--extra-index-url", "--index", "--registry",
                   "--default-index", "--find-links", "-f"))
_SKILLS_CLI = re.compile(r"(?:@[\w-]+/)?(?:add-)?skills?(?:@[\w.-]+)?", re.I)
SKILL_FOLDER = re.compile(r"\.[\w-]+(?:[/\\][\w-]+)?[/\\]skills?(?![\w-])", re.I)
_LOADERS = frozenset(("curl", "wget", "iwr", "irm", "invoke-webrequest", "aria2c"))
_INTO = frozenset(("-o", "--output", "--output-dir", "--output-document", "-p", "--directory-prefix", "-outfile", "-d",
                   "--dir", ">", ">>", ">|"))
_UNPACK = frozenset(("tar", "unzip", "bsdtar", "7z", "mv", "cp", "install", "tee", "rsync"))
_DATA = re.compile(r"\.(?:json|jsonl|csv|tsv|txt|html?|xml|log|png|jpe?g|gif|svg|webp|pdf|xlsx?|docx?|pptx?|"
                   r"parquet|db)$", re.I)  # what a skill fetches for its work, not a skill
_PROGRAM = re.compile(r"\.(?:py|m?js|ts|sh)$")
_SHORT_O = re.compile(r"-[fsSLkgiIjJlnNpqRvVaBG0-6#Z]*O[OfsSLkgiIjJlnNpqRvVaBG0-6#Z]*")  # `curl -OL`: its own name
_CODE = re.compile(r"\.(?:md|zip|tar|t?gz|tgz|skill|sh|py|m?js|ts)$", re.I)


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
    if h is None or h[:1] in tuple("<{$[") and not re.fullmatch(r"\[[0-9a-f:.]+\]", h):  # a placeholder names no place
        return False
    return h not in HOSTS and not _DOCS.fullmatch(h)


def _place(word: str, head: str) -> str | None:
    """The host this word names for this command, also without https:// where the command takes that."""
    h = host(word)
    if h is None and (m := _SHORT.fullmatch(word)):
        return f"{m[1].lower()}.{'org' if m[1].lower() in ('bitbucket', 'codeberg') else 'com'}"
    if h is None and head in _BY_NAME and (m := _SCP.fullmatch(word)):
        return m[1].lower()
    if h is None and head in ("npm", "pnpm", "yarn", "bun", "npx", "bunx") and "@" in word and (
            m := _SCP.fullmatch(word)):
        return m[1].lower()
    if h is None and head in ("skills", "plugin", "gh") and (m := _BARE.fullmatch(word)) and (
            m[2] or m[1].rsplit(".", 1)[1].lower() not in _FILES):
        return m[1].lower()
    return h


def _name(word: str) -> str:
    """The program a word names: `/usr/bin/git`, `git.exe`, `/plugin`."""
    last = "" if "://" in word else word.lower().replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")
    return m[1] if (m := re.fullmatch(r"\w+:(\w+)", last)) else last  # `run:git clone ...`


def _segment(seg: str) -> Iterator[tuple[str, str]]:
    """The places outside GitHub and the registries that the commands of one segment install from: (host, address)."""
    head = kind = option = ""  # the program; "place", "packages" or "run" once its verb was read; an open option
    early: list[tuple[str, str]] = []  # a place named before the verb: `npm --registry https://... install x`
    for raw in _LIST.sub(" ", seg).split():
        word = raw.strip(_STRIP)
        low, name = word.lower(), _name(word)
        if not word:
            continue
        if kind != "packages" and name in _HEADS or re.fullmatch(r"pip[\d.]*", name):
            early = early if head == "uv" else []  # `uv --index-url https://... pip install x`
            head, kind, option = "pip" if re.fullmatch(r"pip[\d.]*", name) else name, "", ""
            kind = "run" if head in _RUNNERS else ""
            continue
        if _SKILLS_CLI.fullmatch(low) and kind != "place":
            head, kind, option = "skills", "place" if "add-skill" in low else "", ""
            continue
        if not head:
            continue
        if word.startswith("-"):
            key, _, value = low.partition("=")
            if "proxy" in key or "trusted-host" in key:
                option = "" if value else "proxy"
                continue
            h = host(word)
            if h is not None and elsewhere(h) and (kind != "run" or key in _FROM):
                if kind:
                    yield h, word
                else:
                    early.append((h, word))
            option = "" if value or low in _YES else key
            continue
        used, option = option, ""
        if used == "proxy":
            continue
        h = _place(word, head)
        odd = h is not None and elsewhere(h)
        if not kind:  # still looking for the verb
            if odd and used:
                early.append((str(h), word))
            elif head in ("git", "gh") and low == "clone" or low in _ADD or (head, low) in (
                    ("npm", "ci"), ("brew", "tap")):
                head = "tap" if low == "tap" else head
                kind = "place" if head in _BY_NAME else "packages"
                yield from early
            elif head in ("pnpm", "yarn", "bun", "npm") and low in ("dlx", "x", "exec") or (head, low) == ("uv", "run"):
                kind = "run"
            elif low not in _NEXT.get(head, ()) and not used:
                head = ""
            continue
        if kind == "packages" and (raw[0] in "([" or "](" in word):  # `npm install react (https://react.dev)`
            head = kind = ""
            continue
        if kind == "run" and (used in ("-m", "--module") or _PROGRAM.search(low) and h is None):
            head = kind = ""  # what follows are its own arguments
            continue
        if odd and head == "brew" and h is not None and not re.split(r"[?#]", low)[0].endswith((".rb", ".git")):
            continue  # `brew install docker https://docker.com`
        if odd and (kind != "run" or not used or used in _FROM):
            yield str(h), word
        if kind != "packages" and (h is not None and used not in _FROM or not used):
            head = kind = ""  # the first plain word is the place, or the program that is run
        elif kind == "packages" and h is None and (low in _PROSE or raw[-1] in ".:;!,"):
            head = kind = ""


def _loads(words: list[str]) -> tuple[list[tuple[str, str]], list[str]] | None:
    """What a download command in these words reads from elsewhere, and where it writes: (places, files)."""
    at = next((i for i, w in enumerate(words) if _name(w.strip(_STRIP + "$:")) in _LOADERS), -1)
    if at < 0:
        return None
    rest, places, files, names = words[at + 1:], [], [], False
    for i, raw in enumerate(rest):
        word = raw.strip(_STRIP)
        low = raw.lower()
        if (h := host(word)) is not None:
            if elsewhere(h):
                places.append((h, word))
            continue
        after = rest[i + 1].strip(_STRIP) if i + 1 < len(rest) else ""
        if _name(words[at]) == "curl" and _SHORT_O.fullmatch(raw):
            names = True
        elif low in ("-d", "--dir") and _name(words[at]) != "aria2c":
            continue  # curl: what it sends
        elif low in _INTO or re.fullmatch(r"-[a-z]*o", low):
            if raw == "-O" or re.fullmatch(r"-[a-zA-Z]*O", raw):  # curl: the name in the address; wget: a file
                names = True
            if raw != "-O" or _name(words[at]) != "curl":
                files.append(after)
        elif re.match(r"[1&]?>", raw):  # `>file`, `1> file`
            files.append(raw.lstrip("1&>|") or after)
        elif low.startswith("--") and "=" in low and low.split("=")[0] in _INTO:
            files.append(raw.split("=", 1)[1].strip(_STRIP))
        elif low == "--remote-name" or low.startswith("-o") and len(low) > 2:
            names = names or low == "--remote-name"
            files += [raw[2:].strip(_STRIP)] if low != "--remote-name" else []
    if names or _name(words[at]) == "wget" and not files:
        files += [re.split(r"[?#]", w)[0].rstrip("/") for _, w in places]
    return places, files


def foreign(line: str) -> list[tuple[str, str]]:
    """Every place outside GitHub and the package registries that a command in this line installs something from, as
    (host, as written)."""
    if not _TRIGGER.search(line):
        return []
    out: list[tuple[str, str]] = []
    inside, loaded = False, []  # type: bool, list[tuple[str, str]]
    for seg in _CUT.split(_TAG.sub(" ", line)):
        out += _segment(seg)
        words = seg.split()
        first = [_name(w.strip(_STRIP + "$")) for w in words[:3]]
        if "cd" in first or "pushd" in first:
            m = SKILL_FOLDER.search(seg)
            inside = m is not None and len(re.split(r"[/\\]", seg[m.end():].strip().strip("\"'/\\"))) < 3
        elif found := _loads(words):
            places, files = found
            loaded += places
            if any(SKILL_FOLDER.search(f) and not _DATA.search(f) or inside and _CODE.search(f) for f in files):
                out += places[:1]
        elif loaded and inside and {"tar", "bsdtar", "unzip", "7z"} & set(first):
            at = next((i for i, w in enumerate(words) if _name(w.strip(_STRIP)).endswith("tar")), None)
            if at is None or any(re.fullmatch(r"-\w*x\w*|--extract|--get" if i else r"-?\w*x\w*|--extract|--get", w)
                                 for i, w in enumerate(words[at + 1:])):  # not `tar tz`: a list
                out += loaded[:1]
        elif loaded and _UNPACK & set(first) and (m := SKILL_FOLDER.search(seg)) and not _DATA.search(seg.rstrip()):
            out += loaded[:1]
    return list(dict.fromkeys(out))
