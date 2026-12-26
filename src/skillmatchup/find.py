"""`find`: from a goal in plain words to skills you can judge and pick yourself. It searches skills.sh and GitHub, reads
what it found, and ranks by the rubric and by how much of the goal a skill's own text covers. It installs nothing."""

from __future__ import annotations

import datetime as dt
import json
import re
import shlex
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import check, compare, config, db, digest, discovery, frontmatter, gap, guard, rubric, security, wordforms
from . import watchlist as wl
from .inventory import Installed
from .invoke import prog, safe

FIT = 40  # points for the goal, next to the 60 of the rubric
WEAK = FIT / 2  # below this it is no good match for the goal
KEEP_GOALS = 20  # searches whose hits stay on this computer

# never sent: what a goal can hold about you or your computer. Where a path with blanks in it ends cannot be seen: it
# takes everything up to its last slash and then up to the ending of a file; without one, all the rest of the goal
_FILES = ("xlsx", "xlsm", "xls", "csv", "pdf", "docx", "doc", "pptx", "json", "md", "txt", "sql", "ipynb", "png", "jpg",
          "svg", "html")
_END = r"(?=[\s,;:!?)\"']|$)"
_NEXT = r"(?=\s*(?:[,;:!?)\"']|$)|\s+(?:to|into|as|in|for|and|with|from|by|now)\b)"  # a file of another kind ends here
_REST = rf"(?:.*[/\\])?(?:\S*\.\w{{1,8}}{_NEXT}|.*?\.(?:{'|'.join(_FILES)}){_END}|.*)"
_MARKS = str.maketrans(dict.fromkeys("\u201c\u201d\u201e\u201f\u00ab\u00bb`", '"')
                       | dict.fromkeys("\u2018\u2019\u201a\u201b", "'"))
_NAMES = re.compile(r"\S+\.js|asp\.net|vb\.net|\.net|socket\.io|draw\.io", re.I)  # products, not addresses
_KINDS = ("html|css|js|javascript|ts|typescript|react|vue|angular|node|python|java|go|rust|php|ruby|sql|json|xml|yaml|"
          "csv|tsv|pdf|excel|word|powerpoint|docx|xlsx|pptx|png|jpe?g|svg|gif|webp|ios|android|web|windows|mac|macos|linux")
_PRIVATE = (
    ("quoted path or file name", re.compile(r"(?<!\w)(?:\"[^\"\n]*(?:[/\\][^\"\n]*|\.\w{1,8}\s*)\"|"
                                            r"'(?:[^'\n]|'(?=\w))*(?:[/\\](?:[^'\n]|'(?=\w))*|\.\w{1,8}\s*)'(?!\w))")),
    ("web address", re.compile(r"\b(?!file:)[a-z][a-z0-9+.-]*://\S+(?:.*[/\\]\S*)?|\bwww\.\S+", re.I)),
    ("e-mail address", re.compile(r"\S+@\S+")),
    ("network address", re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b\S*|"
                                   r"(?<![\w:])\[?[0-9a-f]*:[0-9a-f]*:[0-9a-f:%.\]/]*\S*|"
                                   r"(?<![\w.-])(?=[\d._-]*[a-z])[\w.-]+:\d{2,5}(?![^\W_])\S*", re.I)),
    ("web address", re.compile(r"(?<!\S)[(\"']?(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?/\S*", re.I)),
    ("path and what follows it", re.compile(
        rf"(?<![^\s\"'(=:,<\[{{@*])(?:file:|~\w*|\.{{1,2}}|[a-z]:|[$%]{{?\w+[%}}]?)?[/\\]{_REST}", re.I)),
    ("path", re.compile(rf"(?<!\S)(?!(?:{_KINDS})(?:/(?:{_KINDS}))+[,;:.!?)]*(?:\s|$))\S+[/\\]\S+[/\\]\S*", re.I)),
    ("long number", re.compile(r"(?<!\w)(?:[a-z]{2}(?=\d\d ?\d{4}))?[+(]{0,2}\d(?:[ ().,/-]{0,3}\d){4,}(?!\w)", re.I)),
)
_KIND = (r"(?:(?:an?|the|some|any|new|good|better|best|great|free|agent|claude(?: code)?|ai) )*"
         r"(?:skills?|tools?|agents?|something)")
# "find me a skill for ..." asks; in "create a skill" the word is what the goal is about
_ASKS = (r"(?:please|hi|hey|hello|can you|could you|i|i'm|im|i am|we|need|want|would like|i'd like|is there|are there|"
         r"do you have|do i have|do you know of|do you know|got|find|search for|look for|looking for|get|show|give|"
         r"recommend|suggest|me|us|for|to have|help|what is|what's|what are|which|where is)")
_TO = r"(?:my (?:ai )?agent|me|us|claude(?: code)?|cursor|codex)"  # who it is for
_FRAME = re.compile(rf"^(?:{_ASKS} )*{_KIND}(?: (?:for|with) {_TO})?"
                    r"(?: (?:do|should|can) (?:i|we) (?:need|use|get|have|install)| (?:are )?related| are there)?"
                    r"(?:,? (?:for|to|that|which|who|can|could|will|helps?|me|us|lets?|i can|with)\b)+", re.I)
_OPENING = re.compile(rf"^(?:(?:{_ASKS}|an?|the|some|any|other|top|best|better|good|great|popular|recommended) )+",
                      re.I)
_CLOSING = re.compile(rf"\b(skills?|tools?),? (?:for|with|in) {_TO}[\s,;:.!?]*$", re.I)
# "excel skill" is about excel; the word counts only where a skill is what you want to work on
_ASKED = re.compile(
    r"(?<!\S)(?:(?:agent|claude(?: code)?|ai) )?(?:skills?|tools?)(?=[\s,;:.!?]*$|[,;:.!?]*\s+"
    r"(?:for|about|to|that|which|who|with|in|on|using|can|and|or|is|are|please|you)\b)", re.I)
_OF = r"(?:(?:an?|the|my|our|your|new|own|custom|better|good|agent|claude(?: code)?|ai|existing|installed) )"
_SUBJECT = re.compile(
    r"(?:^|\b(?:to|and|me|please|i) )(?:"
    r"(?:creat|build|writ|mak|develop|author|evaluat|improv|compar|manag|updat|install|publish|packag|scan|check|"
    r"optimi[sz]|organi[sz]|debug|sync|shar|copy|mov|remov|delet|backup|back up)(?:e|ing|e?s)? "
    rf"{_OF}*(?:skills?|tools?)|"
    rf"(?:design|test|audit|review)(?:ing|s)? (?:{_OF}+(?:skills?|tools?)|skills|tools))\b|"  # not "code review skill"
    r"\b(?:skills?|tools?) (?:creat|build|writ|mak|develop|evaluat|test|manage|audit|review)\w*|"
    r"\b(?:duplicated?|unused|outdated|stale|installed) (?:agent )?skills\b|\bcall(?:s|ing)? tools\b", re.I)
_CODE = re.compile(r"(?=.*\d)[\w+/=.-]{20,}|(?=\w*[a-z])\w*\d{5,}\w*|.{41,}", re.I)


def _ending(m: re.Match[str]) -> str:
    """Of a quoted file name its kind stays: "Jo's budget.xlsx" is about xlsx."""
    end = re.search(r"\.(\w+)\s*[\"']$", m.group(0))
    return f" {end[1]} " if end and end[1].lower() in _FILES and not re.search(r"[/\\]", m.group(0)) else " "


def _word(token: str) -> tuple[str, str]:
    """(what is left of a word with a dot or a code in it, what was left out)"""
    kind = re.fullmatch(r"\W*\.(\w{1,8})\W*", token)
    if kind:  # ".mp4" is a kind of file, not a name
        return kind[1], ""
    # each part is looked at: neither brackets nor "'s" nor "#top" around an address may hide it
    for part in re.split(r"[^\w.-]+", token):
        w = part.rstrip("._-").lstrip("_-")
        if not _NAMES.fullmatch(w) and re.search(r"\w.*\.(?:[a-z]\w+|7z|3gp)$|^[\w-]{2,}\.[a-z]$", w, re.I):
            end = w.rsplit(".", 1)[1].lower()
            if end in _FILES:  # "budget-2026.xlsx" is about xlsx; its name is yours
                return end, "file name"
            return "", "file name or web address"
    if any(_CODE.fullmatch(x.strip(".")) for x in re.split(r"[^\w+/=.-]+", token)):
        return "", "key or code"
    return token, ""


@dataclass(frozen=True)
class Goal:
    text: str  # as you typed it; stays here
    terms: tuple[str, ...]
    core: tuple[str, ...]  # what it is about
    left_out: tuple[str, ...]  # kinds of private things that were found in it
    ignored: tuple[str, ...]  # words over the limit, and "IT"
    near: tuple[str, ...]  # built-in topics it belongs to

    @property
    def id(self) -> str:
        return gap.GOAL + " ".join(self.terms)

    @property
    def topic(self) -> str:
        """What to watch: few words, because a watched skill has to mention all of them. "" when none is left."""
        words = [gap.plain(w) if not i and len(self.core) > 1 else w for i, w in enumerate(self.core[:3])]
        words = [w[:-1] if re.fullmatch(r"[a-z]{2}[a-rt-z]s", w) and w != "news" else w for w in words]
        words = [w for w in words if gap._terms(w)]  # "skill" and "R" are too common to watch
        return " ".join(words if len(" ".join(words)) <= 80 else words[:1])

    @property
    def words(self) -> tuple[str, ...]:
        """The searches, each sent as it is to skills.sh and to GitHub's search."""
        near = [gap.CATEGORIES[k].queries[0] for k in self.near[:1]]
        return tuple(dict.fromkeys([" ".join(self.terms), *self.core[:3], *near]))


def read_goal(text: str) -> Goal:
    """Raises ValueError when no word is left to search for."""
    text = " ".join(text.split())
    if len(text) > 300:
        raise ValueError("say the goal in one sentence (at most 300 characters)")
    rest, left = text.translate(_MARKS), []
    for kind, pattern in _PRIVATE:
        rest, n = pattern.subn(_ending, rest)
        left += [kind] if n else []
    kept = [_word(x) for x in rest.split()]
    left += [x for _, x in kept if x]
    # everything private is out: only now is the wording read, so that no change of a word can hide an address
    rest = _FRAME.sub("", " ".join(w for w, _ in kept if w)).strip()
    rest = re.sub(r"\bto do(?= (?:list|app|item|task)s?\b)", "to-do", rest, flags=re.I)
    if not _SUBJECT.search(rest) and _ASKED.search(rest):
        rest = _ASKED.sub(" ", _OPENING.sub("", _CLOSING.sub(r"\1", rest)))
    unsaid = ("IT",) if re.search(r"\bIT\b", rest) and rest != rest.upper() else ()  # no text tells it from "it"
    said_words = tuple(gap.goal_terms(re.sub(r"(?!(?<=\ba)/b\b)[/\\]", " ", rest.lower())))
    terms = said_words[:gap.MOST_WORDS]
    if not terms or not any(any(ch.isalpha() for ch in w) for w in terms):
        raise ValueError("no word to search for; say what the skill should do, e.g. \"extract tables from pdf\"")
    said = " ".join(terms)
    near = [k for k, cat in gap.CATEGORIES.items() if discovery.relevant(cat, said, about=said)]
    return Goal(text, terms, tuple(gap.core(list(terms))), tuple(dict.fromkeys(left)),
                (*unsaid, *said_words[gap.MOST_WORDS:]),
                tuple(near))


# ---- how well a text fits the goal

def parts(goal: Goal, name: str, description: str, body: str) -> dict[str, tuple[str, bool]]:
    """For each word of the goal: is it covered, and does the skill itself say so in its name or description? The same
    rule for a skill found and for yours."""
    head = f"{name}\n{re.sub(r'[-_/.]+', ' ', gap.words(name))}\n{description}"
    out = {}
    for w in goal.terms:
        form = wordforms.pattern(w)
        said, n = bool(re.search(form, head, re.I)), len(re.findall(form, body, re.I))
        out[w] = (gap.COVERED if said or n >= 2 else gap.PARTIAL if n else gap.MISSING, said)
    return out


def fit(goal: Goal, got: dict[str, tuple[str, bool]]) -> float:
    """0-40: half for what its text covers, half for what its name and description say it is for. A word that only says
    what to do ("create") counts a third of one that says what it is about."""
    weight = {w: 1.0 if w in goal.core else 1 / 3 for w in goal.terms}
    value = {gap.COVERED: 1.0, gap.PARTIAL: 0.5, gap.MISSING: 0.0}
    points = sum(weight[w] * (value[s] + said) / 2 for w, (s, said) in got.items())
    return round(FIT * points / sum(weight.values()), 1)


def closest(goal: Goal, items: list[Installed]) -> tuple[Installed | None, dict[str, tuple[str, bool]]]:
    """The skill you have that covers the goal best. One that has the words only somewhere in its text is about
    something else and does not count."""
    best: tuple[float, Installed | None, dict[str, tuple[str, bool]]] = (0.0, None, dict.fromkeys(
        goal.terms, (gap.MISSING, False)))
    for s in items:
        got = parts(goal, s.name, s.doc.description or "", s.doc.body)
        if any(got[w][1] for w in goal.core) and (f := fit(goal, got)) > best[0]:
            best = f, s, got
    return best[1], best[2]


def overall(got: dict[str, tuple[str, bool]]) -> str:
    states = {s for s, _ in got.values()}
    return states.pop() if len(states) == 1 else gap.PARTIAL


# ---- one result

def _age(day: str | None, today: dt.date) -> str:
    try:
        n = (today - dt.date.fromisoformat(str(day)[:10])).days
    except ValueError:
        return "unknown"
    ago = "today" if n <= 0 else f"{n} day{'s' * (n != 1)} ago" if n < 60 else f"{n // 30} months ago" if n < 730 else (
        f"{n // 365} years ago")
    return f"{str(day)[:10]} ({ago})"


def _tested(conn: sqlite3.Connection, goal: Goal, c: discovery.Stored, items: list[Installed],
            decisions: list[dict[str, Any]], nearest: Installed | None) -> tuple[str, str]:
    """(what is known from evals, the command for one)"""
    for cid in [*goal.near, goal.id]:
        if verdict := digest.evaluated(conn, decisions, cid, c.url, c.content_hash, items):
            tie = ": a tie or too little evidence, so nothing shows that it is better" * (verdict == "INCONCLUSIVE")
            return f"an eval of exactly this version against yours says {verdict}{tie}", ""
    for cid in [k for k in goal.near if k in check.EVAL_SUITES]:
        mine = next((s for s in items if compare.same_job(cid, gap.CATEGORIES[cid], s)), nearest)
        if mine is None:
            return f"untested: you have no {cid} skill to compare it with", ""
        if not check.can_decide(cid):
            return f"untested: {check.no_eval(cid, cid)}", ""
        folder = c.folder if not wl.missed(c) else "<folder with the whole skill>"
        return f"untested: no eval has compared it with your {safe(mine.name)}", (
            f"{prog()} eval run --suite {check.EVAL_SUITES[cid]} --trials 3 --run-dir <dir> --skill "
            f"{shlex.quote(f'current={mine.path}')} --skill {shlex.quote(f'new={folder}')}")
    return "untested: there is no eval suite for this goal", ""


def _scan(folder: Path | None) -> list[str]:
    found = sorted(security.scan_dir(folder), key=lambda f: security.RANK[f.severity]) if (
        folder and folder.is_dir()) else []
    return [f"{f.severity}: {f.rule} in {f.file}:{f.line}" for f in found]


def result(conn: sqlite3.Connection, goal: Goal, c: discovery.Stored, items: list[Installed],
           decisions: list[dict[str, Any]], today: dt.date, judged: rubric.Score) -> dict[str, Any]:
    """`judged`: its score among what this search read; the stored one belongs to a topic you watch."""
    doc = frontmatter.parse(discovery._stored_text(c.name))
    got = parts(goal, f"{guard._folder(c.name)} {doc.name}", doc.description, doc.body)
    mine, have = closest(goal, items)
    row = conn.execute("SELECT pushed_at, license, norm_hash FROM candidates WHERE source_url=?", (c.url,)).fetchone()
    about, points = guard._about(conn, c.url), fit(goal, got)
    comps, pros, cons, risks = wl.judged(conn, c, items, judged)  # that is said by the rule of the overlap
    full = [w for w, (state, _) in got.items() if state == gap.COVERED]
    pros = ([f"covers {', '.join(full)}"] if full else []) + pros
    cons = [f"{w} {state}" for w, (state, _) in got.items() if state != gap.COVERED] + cons
    tested, command = _tested(conn, goal, c, items, decisions, mine)
    signs = guard.signs(conn, c, items)
    same = next((s.name for s in items if s.norm_hash == row[2]), "")
    repo = "/".join(c.name.split("/")[:2])
    return {
        "name": c.name, "url": c.url, "link": wl.link(c.url), "owner": repo.split("/")[0],
        "repository": f"https://github.com/{repo}", "provenance": guard.origin(conn, c.url),
        "commit": c.commit, "files_hash": _files(c), "license": row[1], "last_update": _age(row[0], today),
        "repository_since": _age(about.get("created"), today),
        "score": round(judged.static_total + points, 1), "rubric": judged.static_total, "goal_fit": points,
        "components": {k: {"points": v["points"], "max": v["max"]} for k, v in comps.items()},
        "pros": pros, "cons": cons,
        "risks": [x for x in risks if not x.startswith(
            ("NOT read", "the scan found", compare.unmatched(goal.id),
             *(["never evaluated"] if tested.startswith("an eval") else [])))],  # they are fields of their own
        "signs": guard.lines(signs),
        "warning": any(s.warning for s in signs), "scan": _scan(c.folder), "not_read": wl.missed(c),
        "tested": tested, "eval_command": command, "installed_as": same,
        "overlap": {w: {"this": got[w][0], "yours": have[w][0]} for w in goal.terms},
        "misses": [w for w, (state, _) in got.items() if state == gap.MISSING],
        "closest_installed": mine.name if mine else None, "yours": overall(have)}


# ---- the search

def search(conn: sqlite3.Connection, goal: Goal, items: list[Installed], *, offline: bool, limit: int,
           ask: Callable[[str, str], bool] | None = None) -> dict[str, Any]:
    """Everything about one goal; `results` best first: one with a warning comes after all without, one that misses a
    part of the goal after those that cover every part. Blocked ones are kept apart."""
    st, today = discovery.DiscoveryStats(), dt.date.today()

    def prefer(name: str) -> float:
        return fit(goal, parts(goal, name, "", ""))
    found = discovery.discover(conn, goal.id, offline=offline, ask=ask, limit=limit, stats=st, words=goal.words,
                               prefer=prefer)
    found = discovery.score_all(found, goal.id, today, conn=conn)
    discovery.store(conn, goal.id, found)
    if not offline:
        guard.look_up(conn, [goal.id])
    stored = {c.url: c for c in discovery.usable(conn, goal.id, partly=True)}
    decisions, rows, texts = digest.load_decisions(), [], set()
    listed = guard._listed([goal.id])
    gone = {r: guard.why_gone(listed, r) for r in sorted(set(listed) & set(guard._load()["gone"]))}
    for c in found:
        if (s := stored.get(c.url)) is None or c.score is None or guard.vanished(c.url):
            continue
        here = (c.repo.lower(), s.norm_hash)  # the same text twice in one repository is one skill
        if here not in texts:
            texts.add(here)
            rows.append(result(conn, goal, s, items, decisions, today, c.score))
    rows.sort(key=lambda r: (r["warning"], bool(r["misses"]), -r["score"], r["url"]))
    mine, have = closest(goal, items)
    out = {
        "goal": goal.text, "left_out": list(goal.left_out), "ignored": list(goal.ignored),
        "parts": list(goal.terms), "words": list(goal.words), "results": rows,
        "blocked": [{"name": c.id, "link": wl.link(c.url), "why": [*c.score.block_reasons, *_scan(c.local_dir)[:2]]}
                    for c in found if c.score and c.score.blocked],
        "gone": [{"publisher": r, "possible_fake": fake, "why": why} for r, (fake, why) in gone.items()],
        "installed": {"closest": mine.name if mine else None, "verdict": overall(have),
                      "parts": {w: s for w, (s, _) in have.items()}},
        "unread": st.waiting, "errors": dict(st.errors), "not_fetched": {
            k: v for k, v in st.not_fetched.items() if "/".join(k.lower().split("/")[:2]) not in gone},
        "resume_at": st.resume_at, "topic": goal.topic,
        "watched": bool(goal.topic) and gap.category_id(goal.topic) in config.interests()}
    db.write_atomic(_file(), json.dumps(to_pick(goal, rows)))
    discovery.forget_goals(conn, KEEP_GOALS)
    return out


def _file() -> Path:
    return db.home() / "find.json"


def to_pick(goal: Goal, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """What a number stands for: the link, the exact files and the commit that were judged."""
    return {"goal": goal.text, "id": goal.id, "at": time.time(),
            "results": [[r["url"], r["files_hash"], r["commit"] or ""] for r in rows]}


def _files(c: discovery.Stored) -> str:
    """The exact files that were judged."""
    try:
        return frontmatter.tree_hash(c.folder)
    except OSError:
        return ""


def picked(conn: sqlite3.Connection, n: int, shown: dict[str, Any] | None = None) -> tuple[str, discovery.Stored]:
    """Result number `n` of the search on the screen (`shown`), else of the last one. Raises ValueError."""
    try:
        d = shown or json.loads(_file().read_text(encoding="utf-8"))
        goal, cid, urls = str(d["goal"]), str(d["id"]), [(str(u), str(h), str(at)) for u, h, at in d["results"]]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise ValueError(f"nothing to pick from: search first, `{prog()} find \"<your goal>\"`") from None
    if not 1 <= n <= len(urls):
        raise ValueError(f"the last search (\"{goal}\") has the results 1 to {len(urls)}" if urls else
                         f"the last search (\"{goal}\") found nothing to pick")
    url, files, commit = urls[n - 1]
    c = next((c for c in discovery.usable(conn, cid, partly=True) if c.url == url), None)
    if c is None or (_files(c), c.commit or "") != (files, commit) or guard.vanished(url):
        raise ValueError(f"result {n} is no longer offered (blocked, gone or changed since): search again")
    return goal, c


# ---- as text

def _wrap(rows: list[str], most: int) -> str:
    return "; ".join(rows[:most]) + (f"; and {len(rows) - most} more" if len(rows) > most else "")


def result_text(i: int, r: dict[str, Any]) -> list[str]:
    comps = ", ".join(f"{wl.NAMES[k]} {float(v['points']):g}/{v['max']}" for k, v in r["components"].items())
    over = "; ".join(f"{w}: {v['this']} (yours {v['yours']})" for w, v in r["overlap"].items())
    out = [f"{i}. {r['score']:g}/100  {'[WARNING]  ' if r['warning'] else ''}{r['name']}", f"   {r['link']}"]
    if r["installed_as"]:
        out.append(f"   you have it already: the same text as your installed {r['installed_as']}")
    out += [f"   {x}" for x in r["signs"]]
    out += [f"   from: {r['provenance']}",
            f"   last update: {r['last_update']}; repository since {r['repository_since']}",
            f"   score: goal fit {r['goal_fit']:g}/{FIT} + rubric {r['rubric']:g}/60 ({comps})",
            f"   overlap: {over}",
            f"   pros: {'; '.join(r['pros']) or 'none stands out'}", f"   cons: {'; '.join(r['cons']) or 'none found'}",
            f"   risks: {'; '.join(r['risks'])}",
            f"   scan: {_wrap(r['scan'], 3) or 'no finding, which does not mean it is safe'}"
            + (f"; NOT read: {_wrap(r['not_read'], 3)}" if r["not_read"] else ""),
            f"   tested: {r['tested']}"]
    return out + ([f"     to test: {r['eval_command']}"] if r["eval_command"] else [])


def headline(d: dict[str, Any]) -> str:
    rows = d["results"]
    if not rows:
        part = d["errors"] or d["resume_at"]
        return "Nothing found that can be offered" + (" (the search was not complete)" if part else
                                                      "; try other or fewer words")
    top = rows[0]
    if top["warning"]:
        return f"Every result has a warning about its origin; look at it before anything else ({len(rows)} read)"
    if top["goal_fit"] < WEAK:
        return f"No good match: the first of {len(rows)} covers only part of the goal"
    if top["misses"]:
        sure = " without a warning" if any(r["warning"] for r in rows) else ""
        return (f"No result{sure} covers all of the goal. The closest of {len(rows)} read misses "
                f"{', '.join(top['misses'])} ({top['score']:g}/100): {top['name']}")
    return f"Best match of {len(rows)} read ({top['score']:g}/100): {top['name']}"


def text(d: dict[str, Any], top: int) -> str:
    mine = d["installed"]
    out = [f"SkillMatchup find: {d['goal']}", headline(d),
           "what you have: " + (f"{mine['closest']} is the closest, {mine['verdict']} ("
                                + ", ".join(f"{w} {s}" for w, s in mine["parts"].items()) + ")" if mine["closest"] else
                                "MISSING: no skill of yours names what this goal is about")]
    if d["left_out"]:
        out.append(f"left out of the search, never sent: {', '.join(d['left_out'])}")
    if d["ignored"]:
        out.append(f"not searched and not compared: {', '.join(d['ignored'])}")
    for i, r in enumerate(d["results"][:top], 1):
        out += ["", *result_text(i, r)]
    out.append("")
    if more := d["results"][top:]:
        out.append("also read (`--top` shows more of them):")
        out += [f"{i}. {r['score']:g}/100  {'[WARNING]  ' if r['warning'] else ''}{r['name']}"
                for i, r in enumerate(more, top + 1)]
    out += [f"blocked, not offered: {b['name']}: {'; '.join(b['why'])} {b['link']}" for b in d["blocked"]]
    out += [f"WARNING: {'possible fake' if g['possible_fake'] else 'vanished'} publisher {g['publisher']}, not "
            f"offered: {'; '.join(g['why'])}. Do not install from it" for g in d["gone"]]
    out += [f"incomplete: {'GitHub' if k == 'github' else k} could not be asked ({v})" for k, v in d["errors"].items()]
    if d["not_fetched"]:
        out.append(f"incomplete: {len(d['not_fetched'])} hit(s) could not be read: " + _wrap(
            [f"{k} ({v})" for k, v in d["not_fetched"].items()], 3))
    if d["resume_at"]:
        at = dt.datetime.fromtimestamp(d["resume_at"]).strftime("%H:%M")
        out.append(f"incomplete: GitHub's hourly quota is used up until {at}; the same command goes on after that")
    elif d["unread"]:
        out.append(f"{d['unread']} more search hit(s) were not read: `--limit` reads more")
    out.append("Order: skills that cover every part of the goal first, then by score; one with a WARNING comes last.")
    out.append(f"The score is {FIT} points for the goal and 60 for the rubric; stars and installs are at most "
               f"{rubric.STATIC_WEIGHTS['popularity']} of them. It rates files; it is no proof that a skill works.")
    return "\n".join(map(safe, out))
