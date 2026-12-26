"""Category discovery across skills.sh + GitHub. All HTTP goes through netguard."""

from __future__ import annotations

import base64
import dataclasses
import datetime as dt
import functools
import hashlib
import heapq
import json
import os
import re
import shutil
import sqlite3
import statistics
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from . import config, db, frontmatter, gap, netguard, rubric, security, trust
from .inventory import Installed
from .invoke import safe, unsafe

MAX_FILES = 80
MAX_TREE_BYTES = 12_000_000  # the file list of a large repository (file contents stay capped at MAX_BYTES)
FOREVER = 10 * 365 * 86_400  # a git blob is addressed by its content: it can never change
SAFE_SEG = re.compile(r"^[A-Za-z0-9._\- ]+\Z")


@dataclass
class Candidate:
    repo: str
    skill_path: str  # directory in repo containing SKILL.md
    ref: str = "main"
    installs: int | None = None
    stars: int | None = None
    license: str | None = None
    last_commit: str | None = None
    committed: str = ""  # ...with its time
    about: dict[str, Any] = field(default_factory=dict)  # its repository, see about_repo
    local_dir: Path | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    score: rubric.Score | None = None
    findings: list[security.Finding] = field(default_factory=list)
    clash: list[str] = field(default_factory=list)  # files whose names differ only in upper/lower case
    gap_rows: list[gap.GapRow] = field(default_factory=list)
    commit: str | None = None  # last commit that touched the skill's folder (provenance)
    files_total: int = 0  # text files of the skill upstream
    files_read: int = 0  # ...of which this many were read (and scanned)
    meta_known: bool = False
    missing: list[str] = field(default_factory=list)  # files upstream that this copy does not have
    unread: set[str] = field(default_factory=set)  # the same as plain relative paths
    flagged: list[str] = field(default_factory=list)  # files with a finding that blocks (also from an earlier read)
    as_of: float | None = None  # when the repository's file list was fetched: how old everything shown here is

    twins: list[str] = field(default_factory=list)  # other folders of the same name in this repository
    copied_from: list[str] = field(default_factory=list)  # blocked skills this one appeared as a later copy of
    copies: list[str] = field(default_factory=list)  # those of them that ever held the same SKILL.md
    blob: str = ""  # git hash of its SKILL.md
    shas: dict[str, str] = field(default_factory=dict)  # its files and their git hashes
    near: list[str] | None = None  # hashes of what the folders that may be copies held (None: too many to keep)
    exact: bool = False  # `skill_path` is a full path, not only a folder name from a search index
    like: str | None = None  # text of the installed copy: what a folder of the same name must resemble

    @property
    def prefix(self) -> str:
        """What its files' paths start with; '.' is the top of the repository (audit A9-F-3)."""
        return "" if self.skill_path == "." else self.skill_path.rstrip("/") + "/"

    @property
    def folder_name(self) -> str:
        return PurePosixPath(self.skill_path).name or self.repo.split("/")[-1]

    @property
    def pinned_url(self) -> str:
        """The exact version that was looked at, when its commit is known."""
        return f"https://github.com/{self.repo}/tree/{self.commit or self.ref}/{urllib.parse.quote(self.skill_path)}"

    @property
    def id(self) -> str:
        return f"{self.repo}/{self.skill_path}"

    @property
    def url(self) -> str:
        # a "%" in a folder's name is no encoding (audit S9-M-2)
        return f"https://github.com/{self.repo}/tree/{self.ref}/{self.skill_path.replace('%', '%25')}"

    @property
    def raw_url(self) -> str:
        return f"https://raw.githubusercontent.com/{self.repo}/{self.ref}/{self.prefix}SKILL.md"


Ask = Callable[[str, str], bool]


def _rows(data: object, key: str) -> list[dict[str, Any]]:
    """data[key] as a list of objects; any other shape is an empty list (audit S9-A-5)."""
    v = data.get(key) if isinstance(data, dict) else None
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _int(v: object) -> int:
    return int(v) if isinstance(v, (int, float)) and abs(v) < 1e12 else 0


SH_TOP, GH_TOP = 100, 10  # how many hits skills.sh sends at most, and how many are asked of GitHub


def search_skills_sh(conn: sqlite3.Connection, query: str, *, offline: bool, ask: Ask | None) -> list[dict[str, Any]]:
    url = "https://skills.sh/api/search?q=" + urllib.parse.quote(query)
    return _rows(netguard.get_json(conn, url, offline=offline, ask=ask), "skills")


def search_github(conn: sqlite3.Connection, query: str, *, offline: bool, ask: Ask | None) -> list[dict[str, Any]]:
    """GitHub repository search (unauthenticated-capable) for repos that ship agent skills."""
    q = urllib.parse.quote(f"{query} skill in:name,description,topics" + PUBLIC)
    data = netguard.get_json(conn, f"https://api.github.com/search/repositories?q={q}&per_page={GH_TOP}",
                             offline=offline, ask=ask)
    return [i for i in _rows(data, "items")
            if str(i.get("full_name", "")).count("/") == 1 and not i.get("private")]


# Signed in, GitHub also searches the user's private repositories: those are nobody's candidates. Always sent, so that
# an answer fetched with a login is found in the cache without one (audit Q11-1)
PUBLIC = " is:public"
PRIVATE = "a private repository"


def relevant(cat: gap.Category, name: str, text: str = "", about: str | None = None) -> bool:
    """`about`: the skill's description, where it is known; it settles a word that several fields use (P14.2)."""
    split = gap.words(name)
    hay = f"{name} {split} {text}"
    # require a word-boundary relevance hit so "excellence" never matches "excel"
    return any(re.search(p, hay, re.I) for p in cat.relevance) or bool(cat.weak and cat.weak.fits(split, about))


def batch_meta(conn: sqlite3.Connection, repos: list[str], *, offline: bool, ask: Ask | None) -> dict[str, Any]:
    """Stars / license / branch of many repositories through the SEARCH quota (one request per ~6 repositories)
    instead of one request each from the hourly core quota. Repositories not returned are simply absent."""
    out: dict[str, Any] = {}
    todo = sorted({r for r in repos if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", r)})
    while todo:
        q = ""
        batch: list[str] = []
        while todo and len(batch) < 6 and len(q) + len(todo[0]) + 6 <= 240:
            batch.append(todo.pop(0))
            q = " ".join(f"repo:{r}" for r in batch)
        if not batch:
            todo.pop(0)
            continue
        try:
            d = netguard.get_json(conn, "https://api.github.com/search/repositories?q="
                                  + urllib.parse.quote(q + PUBLIC)
                                  + "&per_page=30", offline=offline, ask=ask)
        except netguard.ConsentRequired:
            raise
        except netguard.NetError:
            continue
        for i in _rows(d, "items"):
            if "stargazers_count" in i and not i.get("private"):
                out[str(i.get("full_name", "")).lower()] = i
    facts = _facts()
    if not offline and out:
        facts = {**{k: v for k, v in facts.items() if k not in out}, **{
            k: {**{f: v.get(f) for f in ("full_name", "stargazers_count", "default_branch", "license", "archived",
                                         "description", "created_at", "fork")},
                "owner": {"type": about_repo(v)["owner"]}}
            for k, v in out.items()}}
        db.write_atomic(db.home() / "repositories.json", json.dumps(dict(list(facts.items())[-3000:])))
    # the answers are cached per group of repositories, and an offline run groups them differently (audit P9-J-2)
    return {**{r.lower(): facts[r.lower()] for r in repos if offline and r.lower() in facts}, **out}


def _facts() -> dict[str, dict[str, Any]]:
    try:
        d = json.loads((db.home() / "repositories.json").read_text(encoding="utf-8"))
        return {str(k): v for k, v in d.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError, RecursionError):
        return {}


def about_repo(repo: dict[str, Any]) -> dict[str, Any]:
    """What a repository says about its origin (for the copycat warnings and the provenance of a finding)."""
    who = repo.get("owner")
    return {"owner": str(who.get("type") or "") if isinstance(who, dict) else "",
            "created": str(repo.get("created_at") or "")[:10], "description": str(repo.get("description") or "")[:300],
            "archived": repo.get("archived") is True, "fork": repo.get("fork") is True}


def github_meta(conn: sqlite3.Connection, c: Candidate, *, offline: bool, ask: Ask | None,
                known: dict[str, Any] | None = None) -> None:
    repo: object = (known or {}).get(c.repo.lower())
    if repo is None:
        repo = netguard.get_json(conn, f"https://api.github.com/repos/{c.repo}", offline=offline, ask=ask)
    if isinstance(repo, dict):
        if repo.get("private"):  # only the login sees it; skills.sh can still list it (audits S11-1, S11-B-1)
            netguard.forget(f"https://api.github.com/repos/{c.repo}")
            raise netguard.NetError(f"{PRIVATE} is not read (https://github.com/{c.repo})")
        c.meta_known, c.about = True, about_repo(repo)
        c.stars = _int(repo.get("stargazers_count"))
        lic = repo.get("license") or {}
        spdx = lic.get("spdx_id") if isinstance(lic, dict) else None
        c.license = spdx if isinstance(spdx, str) and spdx else None
        if c.license == "NOASSERTION":
            c.license = None
        c.ref = _ref({c.repo.lower(): repo}, c.repo)  # a branch such as release/2 cannot be told from a folder


def _commit_url(c: Candidate) -> str:
    return f"https://api.github.com/repos/{c.repo}/commits?per_page=1" + (
        f"&path={urllib.parse.quote(c.skill_path)}" if c.prefix else "")


def path_commit(conn: sqlite3.Connection, c: Candidate, *, offline: bool, ask: Ask | None) -> None:
    url = _commit_url(c)
    # never an answer from before the file list was fetched: it could name an older commit than the files shown
    ttl = None if c.as_of is None else max(1.0, time.time() - c.as_of + 1)
    commits = netguard.get_json(conn, url, offline=offline, ask=ask, ttl=ttl)
    if isinstance(commits, list) and commits and isinstance(commits[0], dict):
        info = commits[0].get("commit")
        who = info.get("committer") if isinstance(info, dict) else None
        full = str(who.get("date") or "") if isinstance(who, dict) else ""
        day = full[:10]
        c.last_commit = day if re.fullmatch(r"\d{4}-\d\d-\d\d", day, re.ASCII) else None
        c.committed = full if c.last_commit else ""
        sha = str(commits[0].get("sha") or "")
        c.commit = sha if re.fullmatch(r"[0-9a-f]{40}", sha) and _same_state(url, full, c.as_of) else None


def _same_state(commit_url: str, committed: str, tree_at: float | None) -> bool:
    """Is this commit the one the file list shows? Not when it was made after the list was fetched, or looked up
    before it (audit A9-B-1): then the commit is said to be unknown."""
    at = netguard.cached_at(commit_url)
    if tree_at is None or at is None:
        return True
    try:
        made = dt.datetime.fromisoformat(committed.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return False
    return at >= tree_at - 1 and made <= tree_at


# instead of a git hash: entries SkillMatchup does not download, so a copy without them is not complete (audit S9-B-2)
LINK, SUBMODULE, CUT_OFF = "link", "submodule", "list cut off"


def _tree_url(repo: str, ref: str) -> str:
    return f"https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"


def repo_blobs(conn: sqlite3.Connection, repo: str, ref: str, *, offline: bool, ask: Ask | None) -> dict[str, str]:
    """{path: git blob sha} of every file in the repository."""
    t = netguard.get_json(conn, _tree_url(repo, ref), offline=offline, ask=ask, max_bytes=MAX_TREE_BYTES)
    out = {str(e.get("path") or ""): LINK if str(e.get("mode")) == "120000" else str(e.get("sha") or "")
           for e in _rows(t, "tree") if e.get("type") == "blob"}
    out.update({str(e.get("path") or ""): SUBMODULE for e in _rows(t, "tree") if e.get("type") == "commit"})
    if isinstance(t, dict) and t.get("truncated"):
        out[CUT_OFF] = CUT_OFF
    return out


def repo_tree(conn: sqlite3.Connection, repo: str, ref: str, *, offline: bool, ask: Ask | None) -> list[str]:
    return [p for p, sha in repo_blobs(conn, repo, ref, offline=offline, ask=ask).items()
            if sha not in (LINK, SUBMODULE, CUT_OFF)]


def blob_bytes(conn: sqlite3.Connection, repo: str, sha: str, *, offline: bool, ask: Ask | None) -> bytes:
    """One file through the GitHub API, verified against its own git hash."""
    d = netguard.get_json(conn, f"https://api.github.com/repos/{repo}/git/blobs/{sha}", offline=offline, ask=ask,
                          ttl=FOREVER, max_bytes=int(1.5 * netguard.MAX_BYTES))  # base64 is a third longer
    try:
        raw = base64.b64decode(str(d["content"]) if isinstance(d, dict) else "")
    except (KeyError, ValueError) as e:
        raise netguard.NetError(f"unexpected file response for {repo} {sha[:12]}") from e
    if hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest() != sha:
        raise netguard.NetError(f"{repo}: file content does not match its git hash {sha[:12]}")
    return raw


def locate_skill(paths: list[str], skill_id: str) -> str | None:
    """Find the dir of SKILL.md whose folder name equals skill_id (shortest path wins)."""
    hits = [p for p in paths if p.endswith("SKILL.md") and PurePosixPath(p).parent.name == skill_id]
    if not hits:
        return None
    return str(PurePosixPath(sorted(hits, key=len)[0]).parent)


def _cached_file(conn: sqlite3.Connection, repo: str, sha: str, raw_url: str) -> bytes | None:
    """A file already on this machine from an earlier read, if it is exactly this git blob. Sends nothing."""
    try:
        return blob_bytes(conn, repo, sha, offline=True, ask=None)
    except netguard.NetError:
        pass
    try:
        t = netguard.get_text(conn, raw_url, offline=True)
    except netguard.NetError:
        return None
    return t.encode() if _is_blob(t, sha) else None


def _is_blob(text: str, sha: str) -> bool:
    raw = text.encode("utf-8")
    return hashlib.sha1(b"blob %d\0" % len(raw) + raw, usedforsecurity=False).hexdigest() == sha


def _raw_file(conn: sqlite3.Connection, repo: str, sha: str | None, url: str, *, offline: bool,
              ask: Ask | None) -> bytes:
    """One file from raw.githubusercontent.com, but only if it is exactly the blob the file list names: the copy on
    this machine first, then the download; if the branch moved on in between, that blob through the API. Files of two
    versions are never mixed (audit A9-B-1), and a file that is not UTF-8 stays byte for byte (audit A9-C-3)."""
    if not sha:
        return netguard.get_text(conn, url, offline=offline, ask=ask).encode()
    if (have := _cached_file(conn, repo, sha, url)) is not None:
        return have
    if offline:
        raise netguard.NetError(f"offline and this version is not cached: {url}")
    t = netguard.get_text(conn, url, ask=ask, ttl=0)
    return t.encode() if _is_blob(t, sha) else blob_bytes(conn, repo, sha, offline=False, ask=ask)


NOT_READ = "  (not read yet)"


def folder_of(cid: str) -> Path:
    """Where the downloaded copy of a candidate lies. No two candidates share a folder, or the scan of a clean one would
    speak for the other (audit S10-B-1): "a b", "a~b", "a/b", and "A" and "a" on a disk that ignores case."""
    name = re.sub(r"[^A-Za-z0-9._-]", "__", cid)
    path = cid.split("/", 2)[-1]
    if re.search(r"[^A-Za-z0-9._/-]|__|_/|/_", cid) or path != path.lower() or name.endswith(
            (".new", ".skipped.txt", ".scan.json")):  # SkillMatchup's own names next to it (audit S9-B-3)
        name += "__" + hashlib.sha256(cid.encode("utf-8", "replace")).hexdigest()[:12]
    return db.home() / "candidates" / name


def stored_commit(conn: sqlite3.Connection, folder: Path) -> str:
    """The commit of a downloaded candidate, if `folder` is one of SkillMatchup's own copies."""
    at = Path(os.path.realpath(folder))
    if at.parent != Path(os.path.realpath(db.home() / "candidates")):
        return ""
    for name, rj in conn.execute("SELECT name, rubric_json FROM candidates").fetchall():
        if folder_of(name).name == at.name:
            return str(json.loads(rj or "{}").get("commit") or "")
    return ""


def fetch_skill(conn: sqlite3.Connection, c: Candidate, paths: list[str], *, offline: bool, ask: Ask | None,
                shas: dict[str, str] | None = None, only_skill_md: bool = False) -> Path:
    """Download the skill's files (text only, size/file-count capped) into SKILLMATCHUP_HOME/candidates. SKILL.md is
    read first; if the quota runs out after it, the candidate is kept and marked as partly read. Files read earlier
    come from the cache, so a short re-read never strips a complete copy. Everything that is missing is recorded
    (trust.incomplete): such a copy can be ranked, but not evaluated, pinned or installed (audit P9-A-1)."""
    api = config.get("github.content") == "api" and shas is not None
    dest = folder_of(c.id)
    new = dest.with_name(dest.name + ".new")
    if new.exists():
        shutil.rmtree(new)  # our own half-written copy of an interrupted run
    new.mkdir(parents=True)
    c.missing, c.unread = [], set()
    prefix = c.prefix
    c.clash = _clashes([p[len(prefix):] for p in paths if p.startswith(prefix)])
    files = sorted((p for p in paths if p.startswith(prefix)), key=lambda p: p != prefix + "SKILL.md")
    c.files_total = c.files_read = 0
    if shas and CUT_OFF in shas:
        c.missing.append("an unknown number of files: GitHub cut its file list off")
    stop = False
    for i, p in enumerate(files):
        rel = p[len(prefix):]
        text = PurePosixPath(rel).suffix.lower() in security.TEXT_EXT
        c.files_total += text
        if any(not SAFE_SEG.match(s) or s in ("..", ".") for s in rel.split("/")):
            c.missing.append("a file with an unusual name")  # T5: refuse odd/traversal names
            c.unread.add(rel)
            continue
        if rel in c.clash and rel != "SKILL.md":
            c.unread.add(rel)
            c.missing.append(f"{rel}  (another file has this name in upper/lower case)")
            continue
        if shas and shas.get(p) in (LINK, SUBMODULE):
            if rel == "SKILL.md":
                shutil.rmtree(new)
                raise netguard.NetError("its SKILL.md is only a link to another file")
            c.unread.add(rel)
            c.missing.append(f"{rel}  ({shas[p]})")
            continue
        if not text or i >= MAX_FILES:
            c.unread.add(rel)
            c.missing.append(rel + ("" if i < MAX_FILES else f"  (more than {MAX_FILES} files)"))
            continue
        url = f"https://raw.githubusercontent.com/{c.repo}/{c.ref}/{urllib.parse.quote(p)}"
        body: bytes | None
        if stop or (only_skill_md and rel != "SKILL.md"):
            body = _cached_file(conn, c.repo, shas[p], url) if shas and shas.get(p) else None
        else:
            try:
                body = blob_bytes(conn, c.repo, shas[p], offline=offline, ask=ask) if api and shas else \
                    _raw_file(conn, c.repo, (shas or {}).get(p), url, offline=offline, ask=ask)
            except netguard.NetError as e:
                if rel != "SKILL.md" and "too large" in str(e):  # reading it again cannot help (audit A9-C-7)
                    c.missing.append(f"{rel}  (too large)")
                    c.unread.add(rel)
                    continue
                if rel == "SKILL.md" or not (api or offline or isinstance(e, netguard.RateLimited)):
                    shutil.rmtree(new)
                    raise
                stop, body = True, None  # quota used up / not cached: keep what we have, say so
        if body is None:
            c.missing.append(rel + NOT_READ)
            c.unread.add(rel)
            continue
        out = (new / rel).resolve()
        if not out.is_relative_to(new.resolve()):
            continue
        c.files_read += 1
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(body)
    if dest.exists():
        shutil.rmtree(dest)  # SkillMatchup's own cache: re-materialised so stale/extra files never linger
    new.rename(dest)
    # SkillMatchup artefacts live NEXT TO the candidate's content, never inside it (they would be scanned, hashed
    # and installed as if they were part of the skill)
    sidecar(dest, "skipped.txt").write_text("\n".join(c.missing), encoding="utf-8")
    trust.note_incomplete(dest, c.missing, c.url)
    c.local_dir = dest
    return dest


def _clashes(rels: list[str]) -> list[str]:
    """Files that overwrite each other on a disk that ignores upper/lower case, as on most Macs and Windows: a clean
    setup.sh would hide a dangerous Setup.sh from the scan (audit S10-C-1). The same on every system."""
    at: dict[str, set[str]] = {}
    for r in rels:
        if _payload(r):
            at.setdefault(r.casefold(), set()).add(r)
            for d in PurePosixPath(r).parents:  # a file named like a folder
                at.setdefault(str(d).casefold(), set()).add("/")
    return sorted(r for v in at.values() if len(v) > 1 for r in v if r != "/")


def sidecar(dest: Path, kind: str) -> Path:
    return dest.parent / f"{dest.name}.{kind}"


def facts_for(c: Candidate) -> dict[str, Any]:
    assert c.local_dir is not None
    text = (c.local_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    doc = frontmatter.parse(text)
    scripts = [p for p in c.local_dir.rglob("*") if p.suffix in (".py", ".js", ".ts", ".sh", ".ps1")]
    tested = any("test" in p.name.lower() for p in scripts)
    c.findings = security.scan_dir(c.local_dir) + [security.Finding(
        "case-collision", "high", r, 0, r, "another file has this name in upper/lower case: on many disks one replaces "
        "the other, so what was scanned is not what you may get") for r in c.clash]
    return {
        "name": doc.name, "description": doc.description, "body": doc.body, "tokens": doc.tokens_est,
        "stars": c.stars, "installs": c.installs, "last_commit": c.last_commit, "license": c.license,
        "has_scripts": bool(scripts), "scripts_tested": tested,
        "findings_summary": security.summary(c.findings),
        "files_read": c.files_read, "files_total": c.files_total,
        "urls": {"repo": f"https://github.com/{c.repo}", "raw": c.raw_url,
                 "license": f"https://github.com/{c.repo}/blob/{c.ref}/LICENSE",
                 "commits": f"https://github.com/{c.repo}/commits/{c.ref}/{c.skill_path}",
                 "scan": str(sidecar(c.local_dir, "scan.json"))},
        "text": text,
    }


def _topics_file() -> Path:
    return db.home() / "topics.json"


def topics() -> dict[str, dict[str, float]]:
    """Per topic: `median` (tokens; the reference for token efficiency) and `looked` (last complete search)."""
    try:
        d = json.loads(_topics_file().read_text(encoding="utf-8"))
        return {str(k): {str(a): float(b) for a, b in v.items()} for k, v in d.items()}
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        return {}


def forget_goals(conn: sqlite3.Connection, keep: int) -> None:
    """Only the last goals of `find` are remembered; what was read stays as any other skill that was read."""
    from . import guard
    known = [k for k in topics() if k.startswith(gap.GOAL)]
    old = set(known[:-keep])
    if not old:
        return
    for name in ("hits.json", "tried.json", "topics.json"):
        try:
            d = json.loads((db.home() / name).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(d, dict):
            db.write_atomic(db.home() / name, json.dumps({k: v for k, v in d.items() if k not in old}))
    guard.forget(old)
    for url, rj in conn.execute("SELECT source_url, rubric_json FROM candidates WHERE instr(rubric_json, ?) > 0",
                                (f'"{gap.GOAL}',)).fetchall():
        r = json.loads(rj)
        by = r.get("by_category") or {}
        if old & set(by):
            r["by_category"] = {k: v for k, v in by.items() if k not in old} or {gap.GOAL: {"missing_required": []}}
            conn.execute("UPDATE candidates SET rubric_json=? WHERE source_url=?", (json.dumps(r), url))
    conn.commit()


def note_topic(category: str, **values: float) -> None:
    d = topics()
    now = {**d.pop(category, {}), **values}
    db.write_atomic(_topics_file(), json.dumps({**d, category: now}))  # the last used is last


def score_all(cands: list[Candidate], category: str, today: dt.date, *, require_license: bool = False,
              conn: sqlite3.Connection | None = None, keep_reference: bool = False,
              alone: bool = False) -> list[Candidate]:
    """`keep_reference`: compare token use with the median `discover` last used for this topic, not with the median of
    this (smaller) pool: the digest must not call a skill better that `discover` just called not better, only because
    it looked at fewer candidates (audits A9-B-5, P9-B-1). `conn`: also carry over earlier security blocks."""
    for c in cands:
        c.facts = facts_for(c)
    med = int(topics().get(category, {}).get("median") or 0) if keep_reference else 0
    if cands and not med:
        med = max(1, int(statistics.median([c.facts["tokens"] for c in cands])))
        if not alone:  # the source of one installed skill is no measure for its topic (audit A9-E-4)
            note_topic(category, median=med)
    for c in cands:
        c.score = rubric.static_score(c.facts, today, med)
        c.flagged = sorted({f.file for f in c.findings if f.severity in ("critical", "high")})
        if conn is not None:
            _carry_block(conn, c)
        if require_license and not c.license:
            c.score.blocked = True
            c.score.block_reasons.append("no-license (--require-license)")
        c.gap_rows = gap.check(category, c.facts["text"])
        assert c.local_dir is not None
        sidecar(c.local_dir, "scan.json").write_text(json.dumps([f.as_dict() for f in c.findings], indent=1),
                                               encoding="utf-8")
    # blocked last, then candidates that miss a required capability, then the rubric (stars are at most 8 points)
    return sorted(cands, key=lambda x: (x.score.blocked if x.score else True, bool(gap.loses(x.gap_rows)),
                                        -(x.score.total if x.score else 0), x.id))


MAX_NEAR = 3000


def _payload(path: str) -> bool:
    """Could it hold a script? Pictures, fonts and documents that are never downloaded say nothing (audit S9-D-3)."""
    return PurePosixPath(path).suffix.lower() not in security.INERT_BINARY


def _in(dirs: set[str]) -> Callable[[str], bool]:
    """Is a path in one of these folders? Asked for every file of a repository (audits S9-N-2, S9-O-2)."""
    sizes = {len(d) for d in dirs}
    return lambda path: any(len(path) > n and path[n] == "/" and path[:n] in dirs for n in sizes)


def _carry_block(conn: sqlite3.Connection, c: Candidate) -> None:
    """A file that was found dangerous before and could not be read now keeps the skill blocked. A flagged file that
    is gone may only have been renamed or moved: the block stays until every file was read (audits A9-A-1, A9-B-3,
    A9-B-4, A9-C-2, A9-C-5, S9-C-3)."""
    # its own row, however it is written; one of the same name that is gone (it may have moved); with a cut-off file
    # list every one that is not seen elsewhere in it (audits S9-E-2, S9-F-1, S9-F-2)
    cut = any(x.startswith("an unknown") for x in c.missing)
    here = {f"{c.repo}/{t}".lower() for t in c.twins}
    was: list[str] = []
    lent: list[str] = []
    assert c.local_dir is not None
    own = conn.execute("SELECT rubric_json FROM candidates WHERE lower(name)=?", (c.id.lower(),)).fetchone()
    mine = json.loads(own[0] or "{}") if own else {}
    known = bool(own) and not mine.get("gone")  # it already was a skill of its own at this path (audit S9-H-1)
    c.copied_from = [str(x) for x in mine.get("copied_from") or []] if known else []
    held = _held(c.repo)
    rows = conn.execute("SELECT rubric_json, lower(name), name, blocked FROM candidates WHERE "
                        "lower(substr(name, 1, ?))=?", (len(c.repo) + 1, c.repo.lower() + "/")).fetchall()

    who: dict[str, list[str]] = {}  # version -> the folders that ever held it
    for p, v in held.items():
        for b in {x for x, _ in v} - {""}:
            who.setdefault(b, []).append(p)
    chain, todo = {c.skill_path}, [c.skill_path]  # and the folders it once shared a SKILL.md with, copies of copies too
    while todo:  # every version is looked at once: thousands of folders are no work (audit S9-L-3)
        for b in {x for x, _ in held.get(todo.pop(), [])}:
            more = set(who.pop(b, [])) - chain
            chain |= more
            todo += more

    def once(name: str) -> bool:
        return name[len(c.repo) + 1:] in chain
    # it comes from a folder that was read and is clean: no flagged one of that name is where it came from (S9-K-2)
    clean = any(not b and n != c.id.lower() and once(full) for _, n, full, b in rows)
    for rj, name, full, blocked in rows:
        if not blocked:
            continue
        d = json.loads(rj or "{}")
        path = name[len(c.repo) + 1:]
        folder = Candidate(repo=c.repo, skill_path=path).folder_name.lower()
        # it stood next to this one before: another skill, not where this one came from (audit S9-G-1)
        beside = c.skill_path.lower() in [str(t).lower() for t in d.get("twins") or []]
        same = bool(c.blob) and d.get("blob") == c.blob
        if not known and path != c.skill_path.lower() and (same or once(full)):
            c.copied_from.append(path)  # a copy: the block may follow (audits S9-I-3, S9-K-1)
        # moved here, also onto another skill (audits S9-G-2, S9-H-3)
        arrived = path in c.copied_from or bool(c.copied_from and once(full)) or (
            same and mine.get("blob") != c.blob if known else
                                            not beside and not clean and folder == c.folder_name.lower())
        f = d.get("flagged")
        bad = [str(x) for x in f] if isinstance(f, list) else ["a file"]  # written before the names were kept
        # a copy, also while the first one is still there (S9-L-1) and when it was clean before (S9-M-1): what was
        # flagged may be in a file that is new since then and could not be read. Not in one that was there (S9-M-3)
        if path != c.skill_path.lower() and (path in c.copied_from or once(full)):
            near = d.get("near")  # None: too many to tell (audit S9-N-3); not there: from an earlier version
            # a link that was there before says nothing: what it points to may have changed (audit S9-S-1)
            fresh = {x for x in c.unread if _payload(x) and (
                (sha := c.shas.get(x, "")) in (LINK, SUBMODULE) or sha[:12] not in near if isinstance(near, list) else
                "near" in d or path in c.copied_from)}
            # the very path that was flagged, or a folder on the way to it, is never cleared unread (audit S9-N-1)
            lent += [x for x in bad if {x, *map(str, PurePosixPath(x).parents)} & set(c.unread)
                     or (fresh and not (c.local_dir / x).is_file())]
        if path == c.skill_path.lower() or (name not in here and arrived and (cut or d.get("gone"))):
            was += bad
    if not (was or lent) or c.score is None:
        return
    unsure = any(_payload(x) for x in c.missing)
    still = lent + [str(x) for x in was if x in c.unread or (unsure and not (c.local_dir / str(x)).is_file())]
    if still:
        c.flagged = sorted({*c.flagged, *still})
        if not c.score.blocked:
            c.score.blocked = True
            c.score.block_reasons.append(f"blocked by an earlier, fuller scan: {still[0]} was flagged then and could "
                                         "not be read this time")


@dataclass
class DiscoveryStats:
    found: dict[str, int] = field(default_factory=dict)  # per source, after relevance filter
    pooled: int = 0
    fetched: int = 0
    dropped_stale: int = 0
    errors: dict[str, str] = field(default_factory=dict)  # per source: why the search failed
    not_fetched: dict[str, str] = field(default_factory=dict)  # candidate id -> reason
    resume_at: float | None = None  # epoch: GitHub's quota ran out; re-run after this to continue from the cache
    waiting: int = 0  # search hits that were never read: beyond the limit (audit P9-F-2)
    next_limit: int = 0  # a higher --limit that reaches more of them (audit P9-G-1)
    unopened: int = 0  # repositories GitHub's search named whose file list was never read
    moved_on: set[str] = field(default_factory=set)  # ...of which another topic may hold a row
    off_topic: int = 0  # fetched, but nothing in the SKILL.md matches the interest
    off: set[str] = field(default_factory=set)  # ...the search hits that led there
    read: set[str] = field(default_factory=set)  # candidate ids that were read: a hit can fit two folders (S10-E-1)
    hits: set[str] = field(default_factory=set)  # every search hit on the topic, read or not
    direct: set[str] = field(default_factory=set)  # ...of which skills.sh itself listed these
    repos: set[str] = field(default_factory=set)  # repositories GitHub's search named
    opened: set[str] = field(default_factory=set)  # ...of which the file list was read in this look
    created: dict[str, str] = field(default_factory=dict)  # ...and when they were created
    cut: set[str] = field(default_factory=set)  # services that answered with the top of a longer list
    interrupted: bool = False  # something of a skill that was read could not be asked for (no quota, no connection)
    failed: dict[str, str] = field(default_factory=dict)  # hit or repository -> why it could not be read in this look
    done: set[str] = field(default_factory=set)  # hits that were read, or are of no use
    alias: dict[str, str] = field(default_factory=dict)  # hit -> candidate, if its folder has another name
    unnamed: int = 0  # search hits that do not have the topic in their name and were not read (audit A9-K-2)


def _round_robin(*lists: list[Any]) -> list[Any]:
    out: list[Any] = []
    for i in range(max((len(x) for x in lists), default=0)):
        out += [x[i] for x in lists if i < len(x)]
    return out


def _tried_all() -> dict[str, dict[str, float]]:
    """Per topic: when each search hit was last read (or found unusable)."""
    try:
        d = json.loads((db.home() / "tried.json").read_text(encoding="utf-8"))
        return {str(k): {str(h): t for h, t in v.items() if isinstance(t, int | float)} for k, v in d.items()
                if isinstance(v, dict)} if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _hit(c: Candidate) -> str:
    return f"{c.repo}::{c.folder_name}".lower()


def discover(conn: sqlite3.Connection, category: str, *, offline: bool = False, ask: Ask | None = None,
             limit: int = 20, extra: list[tuple[str, str]] | None = None, skill_md_only: bool = False,
             stats: DiscoveryStats | None = None, rotate: bool = False,
             first: set[str] | None = None, words: tuple[str, ...] = (),
             prefer: Callable[[str], float] | None = None) -> list[Candidate]:
    """`rotate` (the daily job, which reads only a few per run): the hits never read come first, then the ones read
    longest ago, so every hit gets its turn (audit P9-E-1). `first`: hits that go before all of them. `words`: what to
    search for instead of the topic's own words; `prefer`: hits whose name gets a higher number are read first.

    Pool candidates from skills.sh AND GitHub search. The pool is interleaved by source in each source's own
    relevance order (NOT by installs/stars), capped at `limit`, then every pooled candidate is scored by the rubric."""
    from . import guard
    cat = gap.category(category)
    cat = dataclasses.replace(cat, queries=words) if words else cat
    st = stats or DiscoveryStats()
    seen: set[str] = set()
    sh_lists: list[list[Candidate]] = []  # one per search word, so no single word fills the pool
    from_gh: list[Candidate] = []
    # your own words: a hit without them in its name comes after the others, and its SKILL.md decides (audit A9-K-2)
    own_words, late, unnamed = gap.own_words(category), [], set()
    listing: list[tuple[str, str, int | None]] = []
    for q in cat.queries:
        try:
            hits = search_skills_sh(conn, q, offline=offline, ask=ask)
        except netguard.ConsentRequired:
            raise
        except netguard.NetError as e:
            st.errors["skills.sh"] = str(e)[:120]
            continue
        sh_lists.append([])
        st.cut |= {"skills.sh"} if len(hits) >= SH_TOP else set()
        for s in hits:
            name, source, sid = str(s.get("name", "")), str(s.get("source", "")), str(s.get("skillId", ""))
            if source.count("/") != 1:
                continue
            listing.append((source, sid, _int(s.get("installs"))))
            key = f"{source.lower()}::{sid.lower()}"
            if not relevant(cat, name):
                unnamed.add(key)
                late += [Candidate(repo=source, skill_path=sid, installs=_int(s.get("installs")))] if own_words else []
                st.direct |= {key} if own_words else set()
                continue
            st.direct.add(key)
            if key not in seen:
                seen.add(key)
                sh_lists[-1].append(Candidate(repo=source, skill_path=sid, installs=_int(s.get("installs"))))
    if "skills.sh" not in st.errors:
        guard.note_listing(category, listing)
    from_sh = _round_robin(*sh_lists)
    gh_lists: list[list[str]] = []
    known: dict[str, Any] = {}
    for q in cat.queries:
        gh_lists.append([])
        try:
            items = search_github(conn, q, offline=offline, ask=ask)
            st.cut |= {"github"} if len(items) >= GH_TOP else set()
            for item in items:
                st.created[str(item["full_name"]).lower()] = str(item.get("created_at") or "")
                if "stargazers_count" in item:
                    known[str(item["full_name"]).lower()] = item
                gh_lists[-1].append(str(item["full_name"]))
        except netguard.NetError as e:
            st.errors["github"] = str(e)[:120]
            break  # rate-limited / offline-uncached: skills.sh results still stand; reported via stats
    gh_repos = list(dict.fromkeys(_round_robin(*gh_lists)))
    named = {r.lower() for r in gh_repos}  # what each opened repository has on this topic (audit A9-G-4)
    on_topic = {r: h for r, h in (_state("hits.json").get(category) or {}).items() if r in named
                or "github" in st.errors}  # a search that failed says nothing about them (audit P9-H-3)
    tried = {str(k): float(v) for k, v in (_tried_all().get(category) or {}).items()}
    if rotate:
        # never opened, then the ones with unread hits (unless broken), then the one opened longest ago
        def turn(r: str) -> tuple[bool, bool, float]:
            r = r.lower()
            unread = any(h not in tried for h in on_topic.get(r, []))
            return r in tried, "!" + r in tried or not unread, tried.get(r, 0)
        gh_repos.sort(key=turn)
    # one file-list request per repository: never spend more of the hourly quota on listing than on reading
    for repo in gh_repos[:max(2, limit // 2)]:
        try:
            paths = repo_tree(conn, repo, _ref(known, repo), offline=offline, ask=ask)
        except netguard.NetError as e:
            st.not_fetched[repo] = st.failed[repo.lower()] = str(e)[:100]
            st.resume_at = e.reset if isinstance(e, netguard.RateLimited) else st.resume_at
            if not offline and st.resume_at is None:  # a broken one does not keep its place at the front (A9-F-5)
                tried[repo.lower()] = tried["!" + repo.lower()] = time.time()
            continue
        if not offline:
            tried[repo.lower()] = time.time()
        tried.pop("!" + repo.lower(), None)
        st.opened.add(repo.lower())
        on_topic[repo.lower()] = mine = []
        for sk in [p for p in paths if p.endswith("SKILL.md")]:
            d = PurePosixPath(sk).parent
            key = f"{repo.lower()}::{(d.name or repo.split('/')[-1]).lower()}"
            if not relevant(cat, d.name or repo.split("/")[-1]):
                unnamed.add(key)
                late += [Candidate(repo=repo, skill_path=str(d))] if own_words and relevant(cat, repo) else []
                continue
            mine.append(key)
            if key not in seen:
                seen.add(key)
                from_gh.append(Candidate(repo=repo, skill_path=str(d)))
    st.found = {"skills.sh": len(from_sh), "github": len(from_gh)}
    late = list({_hit(c): c for c in reversed(late) if _hit(c) not in seen}.values())[::-1]
    st.unnamed = len(unnamed - seen - {_hit(c) for c in late})
    ordered = _round_robin(from_sh, from_gh) + late
    if prefer:
        ordered.sort(key=lambda c: -prefer(c.folder_name))
    if rotate:
        ordered.sort(key=lambda c: (_hit(c) not in (first or ()), tried.get(_hit(c), 0)))
        # stable: never read first, then the longest unread
    known_hits = {_hit(c) for c in ordered} | {h for hs in on_topic.values() for h in hs}
    ordered = ordered[:limit]
    for repo, path in extra or []:  # explicitly requested candidates are always included
        if not any(c.id.lower() == f"{repo}/{path}".lower() for c in ordered):
            ordered.append(Candidate(repo=repo, skill_path=path, exact=True))
    known.update(batch_meta(conn, [c.repo for c in ordered if c.repo.lower() not in known], offline=offline, ask=ask))
    out: list[Candidate] = []
    asked = {f"{r}/{p}".lower() for r, p in extra or []}
    # one request per file: every SKILL.md first, then the rest, smallest skill first - one candidate with hundreds of
    # files must not use up the hour before the others were even looked at (seen live: 671 files)
    twice = config.get("github.content") == "api" and not skill_md_only and not offline
    topic = cat if gap.own_words(category) else None
    for c in ordered:
        hit, before, stale, off = _hit(c), set(st.not_fetched), st.dropped_stale, st.off_topic
        if _read(conn, c, st, known, topic, offline=offline, ask=ask,
                 only_skill_md=twice or (skill_md_only and c.id.lower() not in asked)):
            st.read.add(c.id)
            if not any(o.id == c.id for o in out):  # a search hit and one you asked for can be the same folder
                out.append(c)
            st.alias.update({hit: c.id} if _hit(c) != hit else {})
        if st.off_topic > off:
            st.off.add(hit)
        why = [v for k, v in st.not_fetched.items() if k not in before or k == c.id]
        if why:
            st.failed[hit] = why[-1]
        elif st.dropped_stale > stale:  # listed, but without a SKILL.md: it may still come (audit Q10-B-2)
            st.failed[hit] = "it is no longer there"
        else:
            st.done.add(hit)
        if st.resume_at is None and not offline:
            tried[hit] = time.time()
    for c in sorted(out, key=lambda c: c.files_total - c.files_read) if twice else []:
        if c.files_read < c.files_total and st.resume_at is None:
            c.exact = True
            _read(conn, c, st, known, topic, offline=offline, ask=ask, only_skill_md=False)
            if any(x.endswith(NOT_READ) for x in c.missing) and netguard.core_left() == 0:
                st.resume_at = netguard.core_reset()  # said, also when only files are missing
    for cid in sorted(st.moved_on):  # copy replaced: a row of another topic never keeps the old scan (S10-C-2)
        r = conn.execute("SELECT category, installs FROM candidates WHERE name=?", (cid,)).fetchone()
        if r and not offline and st.resume_at is None:
            reread(conn, cid, r[0], r[1], DiscoveryStats(), only_skill_md=skill_md_only)
    st.waiting = sum(h not in tried and h not in st.done for h in known_hits)
    st.hits = known_hits
    st.repos = named
    st.unopened = sum(r.lower() not in tried for r in gh_repos)
    left = [i for i, r in enumerate(gh_repos) if r.lower() not in tried or any(h not in tried for h in
                                                                             on_topic.get(r.lower(), []))]
    st.next_limit = max(len(ordered) + st.waiting, 2 * (left[-1] + 1) if left else 0, limit + 10)
    if not offline:
        note_topic(category, waiting=st.waiting, unopened=st.unopened)
        db.write_atomic(db.home() / "hits.json", json.dumps({**_state("hits.json"), category: on_topic}))
        db.write_atomic(db.home() / "tried.json", json.dumps({**_tried_all(), category: {
            k: v for k, v in tried.items() if v > time.time() - 90 * 86_400}}))
    st.pooled, st.fetched = len(ordered), len(out)
    return out


def _read(conn: sqlite3.Connection, c: Candidate, st: DiscoveryStats, known: dict[str, Any], topic: gap.Category | None,
          *, offline: bool, ask: Ask | None, only_skill_md: bool) -> bool:
    """Facts, files and commit of one candidate. False (and the reason in `st`) when it is gone, off topic
    (`topic`) or unreadable."""
    from . import guard
    try:
        github_meta(conn, c, offline=offline, ask=ask, known=known)
        guard.note_repo(c.repo, True)
        shas = repo_blobs(conn, c.repo, c.ref, offline=offline, ask=ask)
        paths = [p for p in shas if p != CUT_OFF]
        c.as_of = netguard.cached_at(_tree_url(c.repo, c.ref))
        def like_old(old: str, new: str) -> bool:
            """Is the changed skill in the new folder the one that was in the old one? (audit A9-K-1)"""
            before = _stored_text(f"{c.repo}/{old}")  # first: a folder renamed in upper/lower case is the same one here
            at = Candidate(repo=c.repo, skill_path=new, ref=c.ref)
            if shas.get(at.prefix + "SKILL.md") in (LINK, SUBMODULE):
                return False
            fetch_skill(conn, at, paths, offline=offline, ask=ask, shas=shas, only_skill_md=True)
            return _alike(before, _stored_text(at.id))
        went = _follow(conn, c, paths, shas, like_old) if CUT_OFF not in shas else {}
        _note_folders(c.repo, _same_named(paths, c.skill_path), shas, c.as_of or time.time())
        guess = ""  # how sure is it that the SKILL.md found is the one that was asked for?
        if c.skill_path.lower() in went or c.prefix + "SKILL.md" not in paths:
            located = went.get(c.skill_path.lower())
            full = c.exact or "/" in c.skill_path
            if not located and full and c.skill_path.lower() not in went:  # nothing is known about what was here
                located, guess = _moved_folder(paths, shas, c.skill_path, {}), "folder"
            elif not located and not full:  # only a name, from the skills.sh index
                located = locate_skill(paths, c.skill_path)
                if not located and "SKILL.md" in paths:  # at the top of the repository it has no folder of its own
                    located, guess = ".", c.skill_path.lower()
            if not located:
                st.dropped_stale += 1
                return False  # stale index entry: skills.sh lists it, GitHub has no SKILL.md
            c.skill_path = located
        if unsafe(c.skill_path):  # line breaks or invisible characters in a folder name (audit S9-E-1)
            st.not_fetched[safe(c.id)[:100]] = "its folder name has control or invisible characters"
            return False
        c.blob = shas.get(c.prefix + "SKILL.md", "")
        c.twins = [d for d in _same_named(paths, c.skill_path) if d != c.skill_path]
        c.shas = {p[len(c.prefix):]: sha for p, sha in shas.items() if p.startswith(c.prefix)}
        held = _note_folders(c.repo, [c.skill_path, *c.twins], shas, c.as_of or time.time())
        # the folders that may hold the same skill: by name, or by what is or was in them
        dirs = {*c.twins, *(d for d in held if _shared(held, c.skill_path, d)),
                *(str(PurePosixPath(p).parent) for p, sha in shas.items() if sha == c.blob and p.endswith("SKILL.md"))}
        dirs -= {c.skill_path, "."}
        inside = _in(dirs)
        near = {sha[:12] for p, sha in shas.items() if inside(p) and sha not in (LINK, SUBMODULE)
                and not p.endswith("/SKILL.md") and _payload(p)}
        c.near = sorted(near) if len(near) <= MAX_NEAR else None
        c.copies = [d for d in c.twins if _shared(held, c.skill_path, d)]
        if guess and (c.like is not None or guess != "folder"):
            fetch_skill(conn, c, paths, offline=offline, ask=ask, shas=shas, only_skill_md=True)
            assert c.local_dir is not None
            if not _is_it(c, guess):  # another skill (audits A9-G-5, A9-G-6)
                if guess == "folder":
                    raise netguard.NetError(f"it is no longer there (another skill of that name is at {c.skill_path})")
                st.dropped_stale += 1
                return False
        fetch_skill(conn, c, paths, offline=offline, ask=ask, shas=shas, only_skill_md=only_skill_md)
        assert c.local_dir is not None
        st.interrupted |= not only_skill_md and any(x.endswith(NOT_READ) for x in c.missing)
        text = (c.local_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        if topic is not None and not relevant(topic, c.folder_name if c.skill_path == "." else c.skill_path, text):
            st.off_topic += 1
            st.moved_on.add(c.id)
            return False
        try:
            path_commit(conn, c, offline=offline, ask=ask)
            if c.commit and c.as_of and (netguard.cached_at(_commit_url(c)) or 0) - c.as_of > 300:
                # looked up much later than the file list (after a pause for the quota): something pushed in between
                # can carry an older date, so the commit's own file list decides (audit A9-C-4)
                at = repo_blobs(conn, c.repo, c.commit, offline=offline, ask=ask)
                pre = c.prefix
                if {p: s for p, s in at.items() if p.startswith(pre)} != {p: s for p, s in shas.items()
                                                                          if p.startswith(pre)}:
                    c.commit = None
        except netguard.NetError as e:  # unknown age is shown as unknown; the candidate itself was read
            st.interrupted = True
            if c.as_of and (netguard.cached_at(_commit_url(c)) or 0) - c.as_of > 300:
                c.commit = None
            st.resume_at = e.reset if isinstance(e, netguard.RateLimited) else st.resume_at
        return True
    except netguard.NetError as e:
        if guard.GONE.search(str(e)):
            guard.note_repo(c.repo, False)
        if str(e).startswith(PRIVATE) or re.match(
                r"HTTP (404|451) .*/repos/[^/]+/[^/]+($|/git/trees/)", str(e)):  # the whole repository (A9-F-4)
            for url, rj in conn.execute("SELECT source_url, rubric_json FROM candidates WHERE "
                                        "lower(substr(name, 1, ?))=?",
                                        (len(c.repo) + 1, c.repo.lower() + "/")).fetchall():
                _gone(conn, url, rj)
        st.not_fetched[c.id] = str(e)[:100]
        st.resume_at = e.reset if isinstance(e, netguard.RateLimited) else st.resume_at
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as e:  # one odd repository never hides
        st.not_fetched[c.id] = f"could not be read ({type(e).__name__})"  # the others (audit S9-B-3)
    return False


def _is_it(c: Candidate, guess: str) -> bool:
    """Is the SKILL.md found the one that was asked for? By its name, or by likeness to the installed copy."""
    assert c.local_dir is not None
    text = (c.local_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    if guess == "folder":
        return _alike(c.like or "", text)

    def slug(x: str) -> str:  # the index writes "Excel Helper" as excel-helper (audit P9-H-4)
        return re.sub(r"[\W_]+", "-", x.lower()).strip("-")
    return slug(guess) in (slug(c.folder_name), slug(str(frontmatter.parse(text).name or "")))


def _state(name: str) -> dict[str, dict[str, list[str]]]:
    try:
        d = json.loads((db.home() / name).read_text(encoding="utf-8"))
        return {str(k): {str(r): [str(h) for h in hs] for r, hs in v.items()} for k, v in d.items()}
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        return {}


def _moves() -> dict[str, str]:
    try:
        d = json.loads((db.home() / "moved.json").read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def note_move(old: str, new: str) -> None:
    """A repository moved a skill's folder. Back to where it was: then the way there is forgotten (audit A9-E-3)."""
    from .provenance import canonical
    if canonical(old) != canonical(new):
        d = {k: v for k, v in _moves().items() if k != canonical(new)}
        db.write_atomic(db.home() / "moved.json", json.dumps({**d, canonical(old): new}))


def moved_to(url: str) -> str:
    """Where this skill's folder is now, when its own repository moved it (audit A9-D-2)."""
    from .provenance import canonical
    moves, been = _moves(), {canonical(url)}
    while (new := moves.get(canonical(url))) is not None and canonical(new) not in been:
        been.add(canonical(new))
        url = new
    return url


def _same_named(paths: list[str], path: str) -> list[str]:
    name = PurePosixPath(path).name.lower()
    return [str(PurePosixPath(p).parent) for p in paths if (p == "SKILL.md" or p.endswith("/SKILL.md"))
            and PurePosixPath(p).parent.name.lower() == name]


def _moved_folder(paths: list[str], shas: dict[str, str], path: str, row: dict[str, Any]) -> str | None:
    """Where the skill that was at `path` is now. Evidence is needed: the same SKILL.md, or the only folder of that
    name that was not there before. Another skill with the same folder name is not a move (audit A9-F-1)."""
    now = sorted(_same_named(paths, path), key=len)
    if row.get("blob") and (same := [d for d in now if shas.get(f"{d}/SKILL.md") == row["blob"]]):
        return same[0]
    if row.get("blob"):  # the same SKILL.md under another folder name (audit S9-G-2)
        dirs = [str(PurePosixPath(p).parent) for p, sha in shas.items()
                if sha == row["blob"] and PurePosixPath(p).name == "SKILL.md"]
        if len(dirs) == 1:
            return dirs[0]
    if len(same := [d for d in now if d in (row.get("copies") or [])]) == 1:  # it was the same skill (audit A9-G-1)
        return same[0]
    before = row.get("twins")
    if row.get("gone"):  # it went earlier: a folder that is new now did not come from it
        return None
    new = [d for d in now if d not in before] if isinstance(before, list) else now
    # one that holds what a folder that stayed holds is a copy of that one
    stayed = {shas.get(f"{d}/SKILL.md") for d in now if d not in new}
    return new[0] if len(new) == 1 and shas.get(f"{new[0]}/SKILL.md") not in stayed else None


def _gone(conn: sqlite3.Connection, url: str, rubric_json: str | None) -> None:
    conn.execute("UPDATE candidates SET rubric_json=? WHERE source_url=?",
                 (json.dumps({**json.loads(rubric_json or "{}"), "gone": time.time()}), url))
    conn.commit()


def _follow(conn: sqlite3.Connection, c: Candidate, paths: list[str], shas: dict[str, str],
            like_old: Callable[[str, str], bool]) -> dict[str, str | None]:
    """The stored skills of this repository, compared with its complete file list: a folder that moved keeps its row
    (source, block, comparison) under the new address; one that is gone is no longer offered (audits A9-E-1, A9-E-5).
    {old path in lower case: new path or None}."""
    from .provenance import canonical
    have, low = set(paths), {p.lower() for p in paths}
    home = canonical(f"https://github.com/{c.repo}") + "/"
    moves = _moves()
    back = {k for k in moves if k.startswith(home) and k[len(home):] + "/skill.md" in low}
    if back:  # the old address exists again: it counts (audit A9-F-1)
        db.write_atomic(db.home() / "moved.json", json.dumps({k: v for k, v in moves.items() if k not in back}))
    went: dict[str, str | None] = {}
    was_there = _held(c.repo)
    for name, url, rj in conn.execute("SELECT name, source_url, rubric_json FROM candidates WHERE "
                                      "lower(substr(name, 1, ?))=?",
                                      (len(c.repo) + 1, c.repo.lower() + "/")).fetchall():
        path = str(name)[len(c.repo) + 1:]
        if ("SKILL.md" if path == "." else f"{path}/SKILL.md") in have:
            here = Candidate(repo=str(name)[:len(c.repo)], skill_path=path, ref=c.ref)
            if here.url != url and canonical(here.url) == canonical(url):  # another default branch (audit A9-J-5)
                conn.execute("UPDATE OR REPLACE candidates SET source_url=?, raw_url=? WHERE source_url=?",
                             (here.url, here.raw_url, url))
                conn.commit()
            continue
        row = json.loads(rj or "{}")
        if isinstance(row.get("twins"), list):  # every folder seen before, by whichever skill was read then
            row["twins"] = [*row["twins"], *(p for p, v in was_there.items() if v[-1][0])]
        new = _moved_folder(paths, shas, path, row)
        if new and shas.get("SKILL.md" if new == "." else f"{new}/SKILL.md") != row.get("blob") \
                and new not in (row.get("copies") or []):
            try:
                new = new if like_old(path, new) else None  # another skill of that name
            except netguard.NetError:  # offline, quota: undecided, and no reason not to read the others (A9-L-1)
                if path.lower() == c.skill_path.lower():
                    raise
                continue
        went[path.lower()] = new
        at = Candidate(repo=c.repo, skill_path=new or path, ref=c.ref)
        if new:
            note_move(url, at.url)
            _move_history(c.repo, path, new)  # not onto a copy that was there before
        if new and not conn.execute("SELECT 1 FROM candidates WHERE lower(name)=? AND source_url<>?",
                                    (at.id.lower(), url)).fetchone():  # not itself: PDF -> pdf (audit A9-K-3)
            conn.execute("UPDATE candidates SET name=?, source_url=?, raw_url=? WHERE source_url=?",
                         (at.id, at.url, at.raw_url, url))
            conn.commit()
        else:
            _gone(conn, url, rj)
    return went


def reread(conn: sqlite3.Connection, name: str, category: str, installs: int | None, st: DiscoveryStats, *,
           only_skill_md: bool, like: str | None = None) -> str:
    """Read one stored candidate (`name` = owner/repo/path) again and store what it is now. Never asks. Its address
    now (the folder may have moved inside its repository), or '' when it could not be read."""
    owner, repo, path = name.split("/", 2)
    c = Candidate(repo=f"{owner}/{repo}", skill_path=path, installs=installs, exact=True, like=like)
    if not _read(conn, c, st, {}, None, offline=False, ask=None, only_skill_md=only_skill_md):
        return ""
    store(conn, category, score_all([c], category, dt.date.today(), conn=conn, keep_reference=True, alone=True),
          searched=False)
    return c.url


def _ref(known: dict[str, Any], repo: str) -> str:
    """The default branch when a search already told us (so the later per-candidate request hits the cache)."""
    b = str((known.get(repo.lower()) or {}).get("default_branch") or "HEAD")
    return b if re.fullmatch(r"[A-Za-z0-9._-]+", b) else "HEAD"


def store(conn: sqlite3.Connection, category: str, cands: list[Candidate], *, searched: bool = True) -> None:
    """One row per skill. What depends on the topic (capabilities, the comparison with yours) is kept per category
    in rubric_json.by_category (audit A9-A-3). A partly read copy never clears an earlier BLOCKED (audit A9-A-1)."""
    for c in cands:
        assert c.score is not None
        raw = (c.local_dir / "SKILL.md").read_bytes() if c.local_dir else b""
        text = raw.decode("utf-8", errors="replace")
        ch = frontmatter.sha256_bytes(raw)
        nh = frontmatter.sha256_bytes(frontmatter.normalise(text).encode())
        old = conn.execute("SELECT category, rubric_json, norm_hash, pushed_at FROM candidates WHERE source_url=? OR "
                           "lower(name)=?", (c.url, c.id.lower())).fetchone()
        before = json.loads(old[1] or "{}") if old else {}
        past = [x for x in [*(before.get("past") or []), *([old[2]] if old and old[2] else [])] if x != nh][-10:]
        names = {k: v for k, v in {**(before.get("names") or {}), nh: c.blob}.items() if k in {*past, nh} and v}
        # a move is a commit too: this content is as old as when it was first read (audit A9-J-1)
        dated = min((x for x in (before.get("dated") or old[3], c.last_commit) if x), default=None) if (
            old and old[2] == nh) else c.last_commit
        # once something is flagged, what stood beside it BEFORE stays on record (audits S9-M-1, S9-M-3)
        near = before["near"] if c.flagged and "near" in before else c.near
        # an old file list (offline) does not bring back what is known to be gone (audit A9-G-8)
        gone = {"gone": before["gone"]} if c.as_of and float(before.get("gone") or 0) > c.as_of else {}
        # the same folder of the same repository under another branch name is the same skill (audit A9-D-2)
        conn.execute("DELETE FROM candidates WHERE lower(name)=? AND source_url<>?", (c.id.lower(), c.url))
        by: dict[str, Any] = {}
        if old:
            for cat, v in _by_category(old[0], old[1]).items():
                try:
                    by[cat] = {**v, "missing_required": gap.loses(gap.check(cat, text))}
                except (KeyError, ValueError):  # a category this version does not know
                    by[cat] = v
        if old and old[2] != nh:  # the comparison with yours was about the old version, for every topic (Q10-D-1)
            by = {k: {x: y for x, y in v.items() if x not in ("higher", "against")} for k, v in by.items()}
        by[category] = {**(by.get(category) or ({} if searched else {"unsearched": True})),
                        "missing_required": gap.loses(c.gap_rows)}
        if searched:
            by[category].pop("unsearched", None)
        score, rows, topic = c.score, c.gap_rows, category
        own = [k for k in by if not k.startswith(gap.GOAL)]
        if category.startswith(gap.GOAL) and own:  # what is stored belongs to the topic you watch: another pool
            topic = str(before.get("scored_for")) if before.get("scored_for") in own else own[0]
            med = topics().get(topic, {}).get("median")
            score = rubric.static_score(c.facts, dt.date.today(), int(med)) if med else score
            score.blocked, score.block_reasons = c.score.blocked, c.score.block_reasons
            try:
                rows = gap.check(topic, text)
            except (KeyError, ValueError):
                rows = c.gap_rows
        conn.execute("""INSERT INTO candidates(category, name, source_url, raw_url, stars, installs, pushed_at, license,
                        content_hash, norm_hash, fetched_at, rubric_json, static_score, blocked)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        ON CONFLICT(source_url) DO UPDATE SET stars=excluded.stars, installs=excluded.installs,
                        pushed_at=excluded.pushed_at, rubric_json=excluded.rubric_json,
                        content_hash=excluded.content_hash, norm_hash=excluded.norm_hash,
                        static_score=excluded.static_score, blocked=excluded.blocked, fetched_at=excluded.fetched_at""",
                     (old[0] if old else category, c.id, c.url, c.raw_url, c.stars, c.installs, c.last_commit,
                      c.license, ch, nh,
                      _iso(c.as_of),
                      json.dumps({**score.as_dict(), "missing_required": gap.loses(rows), "scored_for": topic,
                                  "commit": c.commit, "committed": c.committed,
                                  "gap": {r.capability: r.status for r in rows},
                                  "files": [c.files_read, c.files_total], "flagged": c.flagged, "by_category": by,
                                  "twins": c.twins, "copies": c.copies, "blob": c.blob, "past": past, "dated": dated,
                                  "names": names, "near": near,
                                  "copied_from": c.copied_from, "about": c.about or before.get("about") or {}, **gone}),
                      # only a scan finding is remembered: --require-license is a filter for that one search
                      score.static_total, int(c.score.blocked and bool(c.flagged))))
    conn.commit()


Held = dict[str, list[tuple[str, float]]]  # folder -> (git hash of its SKILL.md, when it was first seen there)


def _folders() -> dict[str, dict[str, Any]]:
    try:
        d = json.loads((db.home() / "folders.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _held(repo: str) -> Held:
    """Which versions the folders of one name held in a repository, oldest first. The ONE record that says which
    folders are copies of each other and which copy is newer (audits A9-F-2, A9-G-1, A9-H-1, A9-I-1)."""
    try:
        return {str(k): [(str(b), float(t)) for b, t in v] for k, v in _folders()[repo.lower()]["held"].items() if v}
    except (KeyError, TypeError, ValueError, AttributeError):
        return {}


def _move_history(repo: str, old: str, new: str) -> None:
    """The folder has another name now; what it held before stays known (audit A9-J-1)."""
    every, held = _folders(), _held(repo)
    if old in held and new not in held:
        held[new] = sorted([*held.pop(old), *held.get(new, [])], key=lambda x: x[1])
        every[repo.lower()]["held"] = held
        db.write_atomic(db.home() / "folders.json", json.dumps(every))


def _note_folders(repo: str, names: list[str], shas: dict[str, str], at: float) -> Held:
    """Note what these folders, and the ones known already, hold in this file list. "" = it is not there."""
    every, held = _folders(), _held(repo)
    was = every.get(repo.lower())
    if isinstance(was, dict) and isinstance(was.get("at"), int | float) and at < was["at"]:
        return held  # an older file list, from the cache
    def there(p: str) -> str:
        return shas.get("SKILL.md" if p == "." else f"{p}/SKILL.md", "")
    for name in {PurePosixPath(p).name.lower() for p in names} if CUT_OFF not in shas else ():
        left = [p for p, v in held.items() if PurePosixPath(p).name.lower() == name and v[-1][0] and not there(p)]
        came = [p for p in names if PurePosixPath(p).name.lower() == name and p not in held]
        if len(left) == len(came) == 1 and there(came[0]) == held[left[0]][-1][0]:
            held[came[0]] = held[left[0]]  # it moved; one that changed too is followed by _follow
            held[left[0]] = [*held[left[0]], ("", at)]
    for path in {*names, *held}:
        blob = there(path)
        mine = held.get(path, [])
        if blob in (LINK, SUBMODULE) or (not blob and (not mine or CUT_OFF in shas)):  # audit A9-J-7
            continue
        if not mine or mine[-1][0] != blob:
            held[path] = [*mine, (blob, at)][-20:]
    every[repo.lower()] = {"at": at, "held": held}
    db.write_atomic(db.home() / "folders.json", json.dumps(every))
    return held


def _shared(held: Held, a: str, b: str) -> bool:
    return bool({x for x, _ in held.get(a, [])} & {x for x, _ in held.get(b, [])} - {""})


@dataclass
class Copy:
    """One of the folders of a repository that hold the same skill, as it was last read."""
    url: str
    path: str
    norm_hash: str | None
    at: str | None
    date: str | None  # day of the last commit when this version was first read in it
    blocked: bool
    past: set[str]  # what it held before: norm_hashes and git hashes
    blob: str
    since: float  # when this version was first seen in it; 0 = unknown
    now: str  # what the repository holds there by now: `blob`, a version not read yet, or "" when it is gone
    held: list[tuple[str, float]]  # what the folder held, as noted in folders.json
    chains: list[list[str]]  # the same, and the versions read, each oldest first
    names: dict[str, str]  # norm_hash -> git hash of the versions read


def _order(kin: list[Copy]) -> Callable[[str, str], bool | None]:
    """newer(a, b) for two versions (content or git hashes): by what any folder held after what, however many steps
    apart; by which one appeared later as a change; by the last commit date; None = unknown. Versions are compared,
    not folders: a folder that moved has a new date, but the old content (audit A9-J-3)."""
    after: dict[str, set[str]] = {}
    first: dict[str, tuple[float, bool]] = {}  # seen first at, and as a change of a folder that was there
    for c in kin:
        for chain in c.chains:
            for a, b in zip(chain, chain[1:], strict=False):
                after.setdefault(a, set()).add(b)
        for a, b in c.names.items():  # two names of one version
            after.setdefault(a, set()).add(b)
            after.setdefault(b, set()).add(a)
        for n, (b, t) in enumerate(c.held):
            if b and (b not in first or (t, not n) < (first[b][0], not first[b][1])):
                first[b] = (t, n > 0)

    names = {a: b for c in kin for a, b in c.names.items()}

    def reach(a: str) -> set[str]:
        seen, todo = {a}, [a]
        while todo:
            new = after.get(todo.pop(), set()) - seen
            seen |= new
            todo += new
        return seen

    def newer(a: str, b: str) -> bool | None:
        up, down = a in reach(b), b in reach(a)
        if up != down:
            return up
        ha, hb = ([c for c in kin if v in (c.blob, c.norm_hash)] for v in (a, b))
        ta, tb = (first.get(names.get(v, v)) for v in (a, b))
        if up:  # one was put back somewhere: the folder that changed last knows
            ta, tb = (max(((c.since, bool(c.past)) for c in h if c.since), default=None) for h in (ha, hb))
        if ta and tb and ta[0] != tb[0] and max(ta, tb)[1]:  # a new folder may hold an old version
            return ta > tb
        da, db_ = (min((c.date for c in h if c.date), default=None) for h in (ha, hb))
        return da > db_ if da and db_ and da != db_ else None
    return newer


def family(conn: sqlite3.Connection, url: str) -> list[Copy]:
    """The stored folder `url` and its copies in the same repository: together they are ONE source (A9-G-1)."""
    out: list[Copy] = []
    me = conn.execute("SELECT lower(name) FROM candidates WHERE source_url=?", (url,)).fetchone()
    for n in [me[0] if me else "", *(c.id.lower() for c in _kin(conn, url)[0] if c.copies)]:  # not one that only
        r = conn.execute("SELECT source_url, name, norm_hash, fetched_at, pushed_at, blocked, rubric_json FROM "
                         "candidates WHERE lower(name)=?", (n,)).fetchone()  # looks alike (audit P9-J-1)
        if not r:
            continue
        d = json.loads(r[6] or "{}")
        owner, repo, path = (str(r[1]).split("/", 2) + ["", ""])[:3]
        blob, mine = str(d.get("blob") or ""), _held(f"{owner}/{repo}").get(path, [])
        k = max((n for n, (b, _) in enumerate(mine) if b == blob), default=-1)
        past = [str(x) for x in d.get("past") or []]
        # a version that was put back counts where it is now
        seen = [b for n, (b, _) in enumerate(mine) if b and b not in {x for x, _ in mine[n + 1:]}]
        out.append(Copy(r[0], path, r[2], r[3], d.get("dated") or r[4], bool(r[5]),
                        {*past} | {b for b, _ in mine[:max(k, 0)]} - {blob, ""}, blob, mine[k][1] if k >= 0 else 0,
                        "" if d.get("gone") else mine[-1][0] if mine else blob or "?", mine,
                        [seen, [*past, *([str(r[2])] if r[2] else [])]],
                        {**(d.get("names") or {}), **({str(r[2]): blob} if r[2] and blob else {})}))
    return out


def newest(conn: sqlite3.Connection, url: str, have: str) -> Copy | None:
    """The copy to update to when you have the version `have`; None = nothing newer is known (audit A9-H-2). A
    folder that is gone is no update, but still tells which versions are older."""
    kin = family(conn, url)
    newer = _order(kin)
    here = {c.blob for c in kin if c.norm_hash == have}
    # one that changed again since it was read is still newer (audit A9-J-3), unless it holds your version by now; a
    # blocked one is no update unless it is your source itself
    says = {c.url: newer(c.norm_hash, have) for c in kin if c.norm_hash and c.norm_hash != have and c.now
            and (c.url == url or not c.blocked) and (not c.blob or c.now not in here)}
    # your version is not there any more: what is there is another one, even if nothing tells which came first
    other = [c for c in kin if c.url in says and (says[c.url] or (says[c.url] is None and not here))]
    other.sort(key=lambda c: not says[c.url])
    best = other[0] if other else None
    for c in other[1:]:
        if best and newer(str(c.norm_hash), str(best.norm_hash)):
            best = c
    return best


def _same_name(c: Candidate, path: str) -> bool:
    return c.folder_name.lower() == Candidate(repo=c.repo, skill_path=path).folder_name.lower()


def _kin(conn: sqlite3.Connection, url: str) -> tuple[list[Candidate], list[Candidate]]:
    """(folders that hold the skill of the stored folder `url` too, those of them that must be read again). `copies`
    of each: the ones it ever shared a version with. Empty: it is only very alike, such as a variant for another app.
    That is no new candidate (audit A9-I-2), but no version of yours either (audit P9-J-1)."""
    r = conn.execute("SELECT source_url, rubric_json, name FROM candidates WHERE source_url=?", (url,)).fetchone()
    m = re.match(r"https://github\.com/([^/]+/[^/]+)/tree/(.+)/", str(r[0])) if r else None
    if not r or not m or str(r[2]).count("/") < 2:
        return [], []
    path = str(r[2]).split("/", 2)[2]
    ref = str(r[0]).split("/tree/", 1)[1].removesuffix("/" + path.replace("%", "%25"))
    held, mine = _held(m[1]), _stored_text(str(r[2]))
    now = {p: v[-1][0] for p, v in held.items() if v}
    texts, blobs = [mine] if mine else [], {now.get(path)} - {None, ""}
    kin: list[Candidate] = []
    unread: list[Candidate] = []
    left = [Candidate(repo=m[1], skill_path=str(t), ref=ref) for t in dict.fromkeys(
        [*(json.loads(r[1] or "{}").get("twins") or []), *held]) if t != path]
    had = {p: {b for b, _ in v} - {""} for p, v in held.items()}
    who: dict[str, list[int]] = {}  # version -> the folders (places in `left`) that ever held it
    for i, c in enumerate(left):
        for v in had.get(c.skill_path, ()):
            who.setdefault(v, []).append(i)
    linked: set[str] = set()  # versions of the folders in the chain
    done: set[int] = set()
    # first every folder that shared a version, however far along the chain (audit A9-I-1), then lookalikes; always the
    # first of `left` that fits. Those that do not fit are tried again after each one that does (audit S9-M-4)
    for sure in (True, False):
        todo = [] if sure else [i for i, c in enumerate(left) if i not in done and _same_name(c, path)]
        queued, wait = set(todo), []

        def link(versions: set[str], sure: bool = sure, todo: list[int] = todo, queued: set[int] = queued) -> None:
            for v in versions - linked:
                linked.add(v)
                for i in who.get(v, ()) if sure else ():
                    if i not in queued:
                        queued.add(i)
                        heapq.heappush(todo, i)
        link(had.get(path, set()))
        while todo:
            i = heapq.heappop(todo)
            c, t = left[i], _stored_text(left[i].id)
            once = bool(had.get(c.skill_path, set()) & linked)
            # rewritten into something else: no copy any more (audit P9-H-5)
            if not (now.get(c.skill_path) in blobs or (once if not t else any(
                    t == x or _alike(x, t, 0.3 if once else 0.5) for x in texts))):
                wait.append(i)
                continue
            c.copies = [path] if once else []
            done.add(i)
            kin.append(c)
            texts += [t] if t else []
            blobs |= {now.get(c.skill_path)} - {None, ""}
            if once:
                link(had[c.skill_path])
            for i in wait:
                heapq.heappush(todo, i)
            wait.clear()
    known = {now.get(path), ""}
    for c in (k for k in kin if k.copies):
        row = conn.execute("SELECT rubric_json FROM candidates WHERE lower(name)=?", (c.id.lower(),)).fetchone()
        b = now.get(c.skill_path)
        if b in known or (row and json.loads(row[0] or "{}").get("blob") == b and _stored_text(c.id)):
            continue  # the same version as one that is read anyway, or read already
        known.add(b)
        unread.append(c)
    unread.sort(key=lambda c: -held[c.skill_path][-1][1] if held.get(c.skill_path) else 0)  # changed last: first
    return kin, unread


def copy_urls(conn: sqlite3.Connection, url: str) -> list[str]:
    return [c.url for c in _kin(conn, url)[0]]


def unread_copies(conn: sqlite3.Connection, url: str) -> list[Candidate]:
    return _kin(conn, url)[1]


def _stored_text(name: str) -> str:
    try:
        return (folder_of(name) / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


@functools.lru_cache(maxsize=2000)
def _alike(a: str, b: str, least: float = 0.3) -> bool:
    from .provenance import similarity
    return similarity(a, b) >= least


def known_hits(category: str) -> int:
    """A --limit that covers everything known about a topic."""
    repos = _state("hits.json").get(category) or {}
    found = {h for hs in repos.values() for h in hs}
    return max(20, 2 * len(repos), len(found | {k for k in _tried_all().get(category) or {} if "::" in k}))


def _iso(at: float | None) -> str:
    """The age of the data itself: re-reading the cache never makes old data look new (audit A9-B-6)."""
    return db.now() if at is None else dt.datetime.fromtimestamp(at, dt.UTC).replace(microsecond=0).isoformat()


def known_topics(conn: sqlite3.Connection) -> set[str]:
    """Topics with stored candidates or a completed search."""
    out = {k for k, v in topics().items() if v.get("looked")}
    for cat, rj in conn.execute("SELECT category, rubric_json FROM candidates").fetchall():
        out |= {k for k, v in _by_category(cat, rj).items() if not v.get("unsearched")}
    return out


def _by_category(category: str, rubric_json: str | None) -> dict[str, dict[str, Any]]:
    d = json.loads(rubric_json or "{}")
    by = d.get("by_category")
    return by if isinstance(by, dict) and by else {category: {"missing_required": d.get("missing_required") or []}}


def set_higher(conn: sqlite3.Connection, category: str, higher: dict[str, bool | None], against: str = "") -> None:
    """Remember, per candidate URL, whether it scores higher than what is installed (None = nothing to compare);
    `against` = which installed skills that was (audit P9-C-4)."""
    for url, h in higher.items():
        r = conn.execute("SELECT category, rubric_json FROM candidates WHERE source_url=?", (url,)).fetchone()
        if r:
            d = json.loads(r[1] or "{}")
            by = _by_category(r[0], r[1])
            by.setdefault(category, {"missing_required": []}).update(higher=h, against=against)
            conn.execute("UPDATE candidates SET rubric_json=? WHERE source_url=?",
                         (json.dumps({**d, "by_category": by}), url))
    conn.commit()


@dataclass(frozen=True)
class Stored:
    """A usable (unblocked) candidate `discover` stored, seen from one category it fits."""
    category: str
    name: str
    url: str
    static: float
    content_hash: str | None
    norm_hash: str | None
    higher: bool | None
    files: tuple[int, int]
    commit: str | None = None
    against: str | None = None  # the installed skills `higher` was computed with
    new_topic: bool = False  # compared, and nothing you have is about this topic (`higher` None alone = not compared)
    changed: bool = False  # an earlier version of it was read before

    @property
    def folder(self) -> Path:
        return folder_of(self.name)


def usable(conn: sqlite3.Connection, category: str | None = None, partly: bool = False) -> list[Stored]:
    """`partly`: also those that miss a required capability. What only `find` looked for is no topic: it is listed when
    it is asked for by name, and never by `check` or the digest.

    Unblocked candidates that miss no required capability, best static score first, one entry per fitting
    category. ONE rule for `check` and the digest."""
    out = []
    for r in conn.execute("SELECT category, name, source_url, static_score, rubric_json, content_hash, norm_hash "
                          "FROM candidates WHERE blocked=0 ORDER BY static_score DESC, source_url").fetchall():
        rj = json.loads(r[4] or "{}")
        if rj.get("gone"):
            continue
        f = rj.get("files") or [0, 0]
        for cat, v in _by_category(r[0], r[4]).items():
            if (partly or not v.get("missing_required")) and (
                    category == cat or category is None and not cat.startswith(gap.GOAL)):
                out.append(Stored(cat, r[1], r[2], r[3], r[5], r[6], v.get("higher"), (f[0], f[1]),
                                  rj.get("commit"), v.get("against"), v.get("higher", 0) is None, bool(rj.get("past"))))
    return out


def categories_of(names: list[str]) -> list[str]:
    return [k for k, cat in gap.CATEGORIES.items() if any(relevant(cat, n) for n in names)]


def topics_of(items: list[Installed]) -> list[str]:
    """The built-in topics your skills are about: by name, with the description where the name alone is not enough."""
    return [k for k, cat in gap.CATEGORIES.items()
            if any(relevant(cat, s.name, about=s.doc.description or "") for s in items)]
