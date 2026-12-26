"""Topics worth watching, inferred on this computer from what you have (ACCEPTANCE P13.1-P13.3).

Proposals only: nothing here writes or uses the network. Every topic and every marker comes from the fixed lists
below. The names and contents of your files never leave this module: its output is read by whoever runs it, and that can
be an agent whose provider sees every word."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import stat
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import discovery, gap, inventory
from .inventory import Installed
from .invoke import safe

# topic -> file names that show it (one is enough)
FILES: dict[str, tuple[str, ...]] = {
    "docker": ("Dockerfile", "Containerfile", "docker-compose.yml", "docker-compose.yaml", "compose.yml",
               "compose.yaml"),
    "kubernetes": ("Chart.yaml", "kustomization.yaml", "helmfile.yaml"),
    "ansible": ("ansible.cfg",),
    "python": ("pyproject.toml", "requirements.txt", "setup.py"),
    "typescript": ("tsconfig.json",),
    "javascript": ("package.json",),
    "rust": ("Cargo.toml",),
    "golang": ("go.mod",),
    "maven": ("pom.xml",),
    "gradle": ("build.gradle", "build.gradle.kts"),
    "swift": ("Package.swift",),
    "ruby": ("Gemfile",),
    "php": ("composer.json",),
    "flutter": ("pubspec.yaml",),
    "dbt": ("dbt_project.yml",),
}
# topic -> file endings that show it (from ENOUGH files on: one stray PDF is no field of work)
ENDINGS: dict[str, tuple[str, ...]] = {
    "terraform": ("*.tf",),
    "python": ("*.py",),
    "swift": ("*.swift",),
    "kotlin": ("*.kt",),
    "dotnet": ("*.csproj",),
    "jupyter": ("*.ipynb",),
    "latex": ("*.tex",),
    "excel": ("*.xlsx", "*.xlsm"),
    "docs": ("*.docx", "*.pdf"),
    "data": ("*.sql", "*.parquet"),
}
ENOUGH = 3
# topic -> packages that package.json, pyproject.toml or requirements.txt can name
PACKAGES: dict[str, tuple[str, ...]] = {
    "react": ("react",), "nextjs": ("next",), "vue": ("vue",), "svelte": ("svelte",), "angular": ("@angular/core",),
    "tailwind": ("tailwindcss",), "playwright": ("playwright", "@playwright/test", "pytest-playwright"),
    "django": ("django",), "fastapi": ("fastapi",), "flask": ("flask",),
    "postgres": ("pg", "psycopg", "psycopg2", "psycopg2-binary", "asyncpg"),
    "machine learning": ("torch", "tensorflow", "scikit-learn", "transformers"),
    "data": ("pandas", "polars", "duckdb"), "excel": ("openpyxl", "xlsxwriter", "exceljs"),
    "trading": ("ccxt", "backtrader", "vectorbt", "yfinance"), "crypto": ("web3", "ethers"),
    "stripe": ("stripe",), "aws": ("boto3", "aws-cdk-lib"),
}
MANIFESTS = ("package.json", "pyproject.toml", "requirements.txt")
# words in the name or description of an installed skill; the built-in categories are matched by name as everywhere else
WORDS = tuple(t for t in dict.fromkeys([*FILES, *ENDINGS, *PACKAGES, "github actions", "graphql", "figma", "seo"])
              if t not in gap.CATEGORIES)

SKIP = {"node_modules", "vendor", "venv", "env", "site-packages", "dist", "build", "target", "__pycache__", "Pods",
        "Library"}
MOST = 12  # shown with their evidence; the others are only named
MAX_DEPTH = 6
MAX_FILES = 100_000
MAX_MANIFEST = 500_000


class ProjectsError(ValueError):
    pass


@dataclass
class Proposal:
    topic: str  # as `watch add` takes it
    evidence: list[str] = field(default_factory=list)
    weight: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {"topic": self.topic, "evidence": self.evidence, "searched_as": searched_as(self.topic)}


def searched_as(topic: str) -> list[str]:
    """The very words a search for the topic sends to skills.sh and GitHub."""
    return list(gap.category(gap.category_id(topic)).queries)


# also everyday words: in a description only the proper name counts, "React" and not "react to a customer" (audit Q13-5)
PROPER = {"react": "React(?! to)", "swift": "Swift", "rust": "Rust", "ruby": "Ruby", "flask": "Flask", "maven": "Maven",
          "flutter": "Flutter", "latex": "LaTeX", "stripe": "Stripe", "angular": "Angular", "svelte": "Svelte"}
_NOT = re.compile(r"\b(?:not|never|without|no|except)\b(?!-| only)|n['\u2019]t\b", re.I)


def _named(topic: str, name: str, description: str) -> str:
    """Where an installed skill names a technology: in its "name" or "description", or "" if it does not."""
    word, end = re.escape(topic).replace(r"\ ", r"[\s-]+"), r"(?!\w|-free)"
    plain = re.sub(r"[-_:/]+", " ", name)
    if any(re.search(rf"(?<!\w){word}{end}", n, re.I) for n in (plain, gap.words(plain))):
        return "name"
    proper, description = PROPER.get(topic), description[:5000]
    for m in re.finditer(rf"(?<![\w-]){proper or word}{end}", description, 0 if proper else re.I):
        # the sentence before it, and not far back: other people write these texts (audit S13-9)
        if not _NOT.search(re.split(r"[.;!?\n]", description[max(0, m.start() - 200):m.start()])[-1]):
            return "description"
    return ""


def from_skills(items: list[Installed]) -> dict[str, Proposal]:
    out: dict[str, Proposal] = {}
    names: dict[str, dict[str, str]] = {}
    for s in items:
        for cid in discovery.topics_of([s]):
            names.setdefault(cid, {})[s.name] = "name"
        for t in WORDS:
            if where := _named(t, s.name, s.doc.description):
                names.setdefault(t, {})[s.name] = where
    for t, found in names.items():
        some = ", ".join(safe(n)[:60] for n in list(found)[:3])
        more = f" and {len(found) - 3} more" if len(found) > 3 else ""
        where = "in the " + " or ".join(w for w in ("name", "description") if w in found.values())
        out[t] = Proposal(t, [f"{len(found)} installed skill{'s' if len(found) > 1 else ''} ({where}): {some}{more}"],
                          len(found))
    return out


def _packages(name: str, text: str) -> set[str]:
    """Names of the packages a manifest asks for. A file that cannot be read as what it is names none."""
    if name == "package.json":
        d = json.loads(text)
        d = d if isinstance(d, dict) else {}
        groups = [d.get(k) for k in ("dependencies", "devDependencies", "peerDependencies")]
        return {str(k).lower() for g in groups if isinstance(g, dict) for k in g}
    if name == "pyproject.toml":
        d = tomllib.loads(text)
        project, poetry = d.get("project") or {}, ((d.get("tool") or {}).get("poetry") or {})
        lists = [project.get("dependencies"), *(project.get("optional-dependencies") or {}).values(),
                 *(d.get("dependency-groups") or {}).values()]
        lines = [x for g in lists if isinstance(g, list) for x in g if isinstance(x, str)]
        lines += list(poetry.get("dependencies") or {})
    else:
        lines = text.splitlines()
    return {m[0].lower().replace("_", "-") for x in lines if (m := re.match(r"[A-Za-z0-9][\w.-]*", x.strip()))}


def _unquoted(text: str) -> str:
    text = text.strip()
    return text[1:-1].strip() if len(text) > 1 and text[0] == text[-1] and text[0] in "\"'" else text


def project_folder(text: str) -> Path:
    """The folder the user named. Not a whole home folder or disk: that is far more than their projects. No message
    names a folder: a link can lead to one the user did not type (audit S13-4)."""
    text = _unquoted(text)
    if not text:  # an unset variable is not the current folder (audit Q13-3)
        raise ProjectsError("that is no folder: name the one that holds your projects")
    try:
        p = Path(os.path.expanduser(text)).resolve()
        if not p.is_dir():
            raise ProjectsError("that is not a folder on this computer")
        homes = {Path.home().resolve(), inventory._user_home().resolve()}
        big = {Path(p.anchor), *homes, *(x for h in homes for x in h.parents)}
        # by identity: another spelling of the home folder is the home folder (audit S13-3); on macOS the disk is also
        # at /System/Volumes/Data (audit S13-10)
        big |= {Path("/System"), Path("/System/Volumes")} | {p for h in homes if (p / h.relative_to(h.anchor)).is_dir()
                                                             and os.path.samefile(p / h.relative_to(h.anchor), h)}
        if any(x.is_dir() and os.path.samefile(p, x) for x in big):
            raise ProjectsError("that is your whole home folder or disk; name the folder that holds your projects")
    except (OSError, RuntimeError) as e:
        raise ProjectsError("that folder cannot be opened") from e
    except ValueError as e:
        raise e if isinstance(e, ProjectsError) else ProjectsError("that is not a folder on this computer") from e
    return p


def _read(path: str) -> str:
    """A manifest, unless it is a link, a device or too large; judged on the open file, not on its name before."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_MANIFEST or os.path.islink(path):
            raise OSError("not a manifest")
        return f.read(MAX_MANIFEST + 1).decode("utf-8")


def from_projects(folders: list[Path]) -> tuple[dict[str, Proposal], list[str]]:
    """(proposals, what was not read). Reads file names, and of files only the three MANIFESTS. Hidden and generated
    folders are left out and links are not followed."""
    named: dict[str, Counter[str]] = {}
    ending: dict[str, Counter[str]] = {}
    package: dict[str, Counter[str]] = {}
    notes: list[str] = []
    n = shut = 0

    def refused(_: OSError) -> None:
        nonlocal shut
        shut += 1
    seen: set[str] = set()
    for root in folders:
        top = os.path.realpath(root)
        for at, dirs, files in os.walk(root, onerror=refused):
            real = os.path.realpath(at)
            n += 1
            # two folders, one inside the other; or it became a link out of the folder just now (audit S13-6)
            if real in seen or not Path(real).is_relative_to(top):
                dirs[:] = []
                continue
            seen.add(real)
            if len(Path(at).parts) - len(root.parts) >= MAX_DEPTH:
                dirs[:] = []
            if ".github" in dirs and os.path.isdir(os.path.join(at, ".github", "workflows")):
                named.setdefault("github actions", Counter())[".github/workflows"] += 1
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP)
            for f in files:
                n += 1
                for t, names in FILES.items():
                    if f in names:
                        named.setdefault(t, Counter())[f] += 1
                for t, pats in ENDINGS.items():
                    for pat in pats:
                        if fnmatch.fnmatchcase(f.lower(), pat):
                            ending.setdefault(t, Counter())[pat] += 1
                if f in MANIFESTS:
                    try:
                        wanted = _packages(f, _read(os.path.join(at, f)))
                    except (OSError, ValueError, AttributeError, TypeError, RecursionError):
                        continue
                    for t, pkgs in PACKAGES.items():
                        for pkg in wanted & set(pkgs):
                            package.setdefault(t, Counter())[pkg] += 1
            if n >= MAX_FILES:
                break
        if n >= MAX_FILES:
            notes.append(f"stopped after {MAX_FILES:,} files and folders; the rest was not looked at")
            break
    if shut:
        notes.append(f"{shut} folder(s) could not be opened and were not looked at")
    out: dict[str, Proposal] = {}

    def add(t: str, k: int, said: str) -> None:
        p = out.setdefault(t, Proposal(t))
        p.weight += k
        p.evidence.append(said)
    for t, c in named.items():
        for x, k in c.most_common(3):
            add(t, k, f"your projects: {x} ({k}x)")
    for t, c in package.items():
        for x, k in c.most_common(3):
            add(t, k, f"your projects: the package {x} ({k}x)")
    for t, c in ending.items():
        if sum(c.values()) >= ENOUGH:
            for x, k in c.most_common(2):
                add(t, 1, f"your projects: {x} files ({k}x)")
    return out, notes


def merge(*found: dict[str, Proposal]) -> list[Proposal]:
    """One list, the best supported first."""
    out: dict[str, Proposal] = {}
    for group in found:
        for t, p in group.items():
            q = out.setdefault(t, Proposal(t))
            q.evidence += p.evidence
            q.weight += p.weight
    return sorted(out.values(), key=lambda p: (-p.weight, p.topic))


def pick(answer: str, offered: list[Proposal]) -> list[str]:
    """Topic ids for what the user typed: numbers of the list, `all`, or own words, separated by commas."""
    out: list[str] = []
    if re.fullmatch(r"[0-9]+(\s+[0-9]+)+", answer.strip()):  # "1 2"
        answer = ",".join(answer.split())
    for part in (_unquoted(x) for x in answer.split(",")):
        if not part:
            continue
        if part.lower() == "all":
            if not offered:
                raise ValueError("`all` belongs to the list of proposals; name the topics")
            out += [gap.category_id(p.topic) for p in offered]
        elif re.fullmatch(r"[0-9]{1,9}", part):
            if not 1 <= int(part) <= len(offered):
                raise ValueError(f"there is no number {part} in the list")
            out.append(gap.category_id(offered[int(part) - 1].topic))
        else:
            out.append(gap.category_id(part))
    return list(dict.fromkeys(out))
