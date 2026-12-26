"""`skillmatchup check`: one read-only, plain-language report (ACCEPTANCE P7.3).

For every installed skill: what it is, where, where it came from, whether a newer upstream version / an evaluated
better replacement / an unevaluated candidate / a duplicate copy exists (with links), and ONE numbered action plan
using only UPDATE, REPLACE, REMOVE-OLD, KEEP and REVIEW, each with the exact next commands.

Hard rails:
- reads only local state (the SkillMatchup database, eval reports, the installed files): no network, no writes to
  any file (the caller may refresh the inventory table in the SkillMatchup database, nothing else);
- REPLACE comes ONLY from an eval report whose decision is REPLACE and whose evaluated current skill has the same
  tree hash as the installed copy; KEEP / INCONCLUSIVE are never shown as REPLACE;
- REMOVE-OLD means quarantine (`skillmatchup retire` -> `apply` -> `rollback`), never delete.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sqlite3
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import compare, config, digest, discovery, frontmatter, gap, guard, hygiene, inventory, provenance, security
from .inventory import USER_ROOTS, Installed, app_managed_root, known_roots
from .invoke import prog as _P
from .invoke import safe, unsafe

ACTIONS = ("UPDATE", "REPLACE", "REMOVE-OLD", "REVIEW", "KEEP")
APP_NAMES = {"claude-plugins": "a Claude Code plugin (/plugin)", "desktop-plugins": "a Claude desktop app plugin",
             "desktop-skills": "the Claude desktop app (Settings > Skills)",
             "claude-synced": "Claude sync (claude.ai / desktop app skills)", "desktop-app": "the Claude desktop app"}


@dataclass
class Action:
    kind: str  # one of ACTIONS
    skill: str
    path: str
    why: str
    links: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)  # each runs exactly as printed (shell-quoted, no prose)
    hint: str = ""  # what the commands do, in words


@dataclass
class SkillStatus:
    name: str
    path: str
    root: str
    source: str | None
    copies: list[str]
    notes: list[str] = field(default_factory=list)
    evals: list[str] = field(default_factory=list)
    description: str = ""
    managed_by: str = ""  # "" = you manage it


@dataclass
class Report:
    skills: list[SkillStatus]
    actions: list[Action]
    not_checked: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {"skills": [s.__dict__ for s in self.skills], "actions": [a.__dict__ for a in self.actions],
                "not_checked": self.not_checked}


def user_managed(s: Installed) -> bool:
    """True for copies the USER manages. Plugin caches, desktop-app folders and the app-synced
    `~/.claude/skills/synced/...` copies are managed by their app: SkillMatchup never suggests moving them."""
    return s.root in USER_ROOTS and app_managed_root(s.path) is None


def owner(s: Installed) -> str:
    """Plain-language name of the app that manages a copy."""
    r = app_managed_root(s.path) or s.root
    return APP_NAMES.get(r, f"an app ({r})")


def invocation() -> str:
    """The prefix that works in the user's shell (`uv run skillmatchup` from a checkout, ...): see invoke.prog."""
    return _P()


# categories that have a deterministic eval suite, and its name for `eval run --suite`
EVAL_SUITES = {"excel": "hard", "docs": "docs", "coding": "coding", "security": "security", "design": "design",
               "automation": "automation", "data": "automation"}


def can_decide(category: str) -> bool:
    """Can an eval of this category reach a decision on this computer? (audit P11-D-1)"""
    from . import sandbox
    from .evals.suites import NEED_SANDBOX
    suite = EVAL_SUITES.get(category)
    return suite is not None and (suite not in NEED_SANDBOX or sandbox.available())


def no_eval(category: str, label: str) -> str:
    """Why `can_decide` says no."""
    return (f"{label} evals need the macOS sandbox to reach a decision" if category in EVAL_SUITES else
            f"there is no eval suite for {label} yet")


def _eval_note() -> str:
    from . import sandbox
    return ("eval run is sandboxed and asks before sending anything" if sandbox.available() else
            "eval run is NOT sandboxed on this system: it runs only skills you pinned, with your own rights, and asks "
            "before sending anything")


def clone_hint(url: str) -> str:
    """A GitHub /tree/<ref>/<path> URL is a web page: give the clone URL and the sub-folder instead."""
    m = re.match(r"https://github\.com/([^/]+)/([^/]+)/tree/([^/]+)/?(.*)$", url)
    if m:
        sub = f" and use its {m.group(4)} folder" if m.group(4) not in ("", ".") else ""
        ref = "" if m.group(3) == "HEAD" else f"--branch {shlex.quote(m.group(3))} "  # git refuses --branch HEAD
        return f"git clone {ref}https://github.com/{m.group(1)}/{m.group(2)}.git{sub}"
    return f"git clone {shlex.quote(url)}" if url.endswith(".git") else f"download it from {url}"


def _q(x: str) -> str:
    """Shell-quote a value the skill author or the file system controls (folder names, frontmatter names)."""
    return shlex.quote(x)


def _remove_hint(s: Installed) -> tuple[list[str], str]:
    if user_managed(s):
        return [f"{invocation()} retire {_q(str(s.path))}"], ("retire only writes a dry-run plan; `apply <plan-id>` "
                                                              "moves it to quarantine, `rollback <plan-id>` undoes it")
    return [], (f"it is managed by {owner(s)}: disable or uninstall it there - SkillMatchup does not move "
                "app-managed copies")


def _short(text: str, n: int = 160) -> str:
    """Cut at a word boundary with an ellipsis (never mid-word)."""
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(" ,;:-(") + " ..."


def _review_scan(s: Installed) -> tuple[list[str], str]:
    cmds, how = _remove_hint(s)
    return cmds, "read the flagged lines; if you no longer trust it: " + how


def has_source(conn: sqlite3.Connection, s: Installed) -> bool:
    """This copy itself carries a source (confirmed provenance, metadata.source, pin or exact match): REMOVE-OLD keeps
    it, so retiring a duplicate never loses where the skill comes from."""
    return digest.known_source(conn, s) is not None  # of its own: not learned from an identical copy


def _has_skill(d: Path) -> bool:
    """A SKILL.md is in there, or it may not be looked at (Path.is_file() raises then: audit S9-X-4)."""
    try:
        return stat.S_ISREG(os.stat(d / "SKILL.md").st_mode)
    except PermissionError:
        return True
    except OSError:
        return False


def _candidate_dir(d: dict[str, Any], now: bool = False) -> str | None:
    """The evaluated candidate's folder, from the run's meta.json next to the report (if it still exists).
    `now`: whatever version is in it."""
    try:
        meta = json.loads((Path(d["report"]).parent / "meta.json").read_text(encoding="utf-8"))
        sd = next(c["skill_dir"] for c in meta["contestants"] if c["label"] == d["candidate"])
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None
    p = Path(os.path.expandvars(str(sd))).expanduser()
    if now:
        return str(p) if os.path.isfile(p / "SKILL.md") else None
    try:  # exactly the version that was evaluated, not what the folder holds now (audit Q9-E-1)
        same = not d.get("candidate_hash") or frontmatter.tree_hash(p) == d["candidate_hash"]
    except OSError:
        return None
    return str(p) if same and os.path.isfile(p / "SKILL.md") else None


def _updated_candidate(d: dict[str, Any]) -> str | None:
    """The candidate's folder, if it holds another version of that skill now."""
    there = None if _candidate_dir(d) else _candidate_dir(d, now=True)
    try:
        text = (Path(there) / "SKILL.md").read_text(encoding="utf-8", errors="replace") if there else ""
    except OSError:
        return None
    was = str(d.get("candidate_text") or "")
    return there if not was or provenance.alike(was, text) else None


def _eval_evidence(s: Installed, decisions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Recorded eval decisions whose CURRENT skill is exactly this installed copy (same tree hash)."""
    out, cats = [], discovery.topics_of([s])
    for d in decisions:
        if not d.get("lost") and d.get("current_hash") == s.tree_hash and (
                not cats or any(digest.same_tasks(d.get("category"), c) for c in cats)):
            out.append(d)
    return out


def free_place(c: discovery.Stored) -> tuple[Path, str, str]:
    """(skills folder, free folder name, what to know if the skill's own name is taken)"""
    name = c.name.removesuffix("/.").rsplit("/", 1)[-1].replace("\\", "-")  # `plan` takes no path (audit S10-F-2)
    root = inventory._user_home() / ".claude" / "skills"
    if not os.path.lexists(root / name):
        return root, name, ""
    new = next(n for i in range(2, 10_000) if not os.path.lexists(root / (n := f"{name}-{i}")))
    return root, new, (f"you already have a skill in the folder {safe(name)}: this puts the new one NEXT TO it, as "
                       f"{safe(new)}; compare the two and keep one; ")  # INSTALL replaces none (audit P10-D-1)


def install_steps(c: discovery.Stored, reason: str = "first skill for this topic") -> tuple[list[str], str]:
    """How to get a skill you do not have: look at it, pin it, dry-run, install (undoable). Runs exactly as printed."""
    from . import trust
    sr, why = _P(), trust.incomplete(c.folder) if os.path.isdir(c.folder) else "not downloaded"
    d = _q(str(c.folder)) if not why else "<new folder>"
    root, name, taken = free_place(c)
    cmds = [f"{sr} scan {d}", f"{sr} trust add {d} --source {_q(c.url)} "
            f"--commit {c.commit if c.commit and not why else '<40-hex sha>'}",
            f"{sr} plan --manual-decision INSTALL --reason {_q(reason)} --url {_q(c.url)} "
            f"--category {_q(gap.label(c.category))} --candidate {d} "
            f"--target-root {_q(str(root))} --name={_q(name)}",
            f"{sr} apply <plan-id> --accept-manual-override", f"{sr} rollback <plan-id>"]
    first = f"first get the whole skill into a NEW folder ({clone_hint(c.url)}); " if why else ""
    if why and c.commit:  # what the default branch holds when you clone it can be newer
        first += f"for the version that was read here, `git checkout {c.commit}` in it and pin with that commit; "
    return cmds, (taken + first + "scan is advisory; trust add shows every file and pins it; plan is a dry-run; apply "
                  "copies it into your skills folder; rollback removes it again. No eval has shown that it is good")


def _new_topics(conn: sqlite3.Connection, items: list[Installed], own: set[str]) -> list[Action]:
    """Saved topics none of your skills covers (audit P9-B-2)."""
    from . import watchlist
    out = []
    for t in config.active_interests():
        if any(compare.same_job(t, gap.category(t), s) for s in items):
            continue
        pool = watchlist.ready_first(conn, t, watchlist.pool(  # the order of the digest (P10-A-3)
            conn, t, own, items, digest.load_decisions()))
        if pool:
            bad = {c.url for c in pool[:10] if guard.doubtful(conn, c, items)}
            pool.sort(key=lambda c: c.url in bad and c.static >= watchlist.MIN_STATIC)  # as in the digest
            aged = watchlist.old_news(watchlist.read_on(conn, pool[0]))
            cmds, hint = install_steps(pool[0])
            miss = watchlist.missed(pool[0])
            out.append(Action("REVIEW", t.removeprefix(gap.CUSTOM), "",
                              f"a topic you saved, and {compare.unmatched(t)}: {len(pool)} usable candidate(s), "
                              f"best {pool[0].name} (static {pool[0].static:g}/60, "
                              f"topic fit {watchlist.fit(pool[0]):g}/10; "
                              "not evaluated)" + ("" if pool[0].static >= watchlist.MIN_STATIC else
                              f"; below the {watchlist.MIN_STATIC:g}/60 the watchlist asks for") + (
                                  f"; {len(miss)} of its files NOT read, e.g. {safe(miss[0])}" if miss else "") + (
                                  f"; {aged}" if aged else "") + "".join(
                                  f"; {x}" for x in guard.lines(guard.signs(conn, pool[0], items))),
                              [watchlist.link(c.url) for c in pool[:3]], cmds, hint))
    return out


def analyse(conn: sqlite3.Connection, items: list[Installed], *, unused: list[dict[str, Any]] | None = None,
            unused_determinable: bool = False) -> Report:
    by_hash: dict[str, list[Installed]] = {}
    for s in items:
        by_hash.setdefault(s.tree_hash, []).append(s)
    from . import watchlist
    actions: list[Action] = []
    doubts: dict[str, bool] = {}
    known = guard.known(discovery.usable(conn))
    statuses: list[SkillStatus] = []
    not_checked: list[str] = []
    cats_without_data = {c for c in discovery.topics_of(items)
                         } | set(config.interests())
    cats_without_data -= set(config.interests()) - set(config.active_interests())  # muted: not asked for (P10-B-5)
    cats_without_data -= discovery.known_topics(conn)
    for c in sorted(cats_without_data):
        lab = c.removeprefix(gap.CUSTOM)
        not_checked.append(f"{safe(lab)}: no candidate data yet - run `{_P()} discover {_q(lab)}` (asks before using "
                           "the network) to look for better or newer skills")
    no_source, unread = 0, []
    for t in {c.category for c in discovery.usable(conn)} & set(digest.compared(items)):
        compare.refresh(conn, t, items)
    own_words = sorted({c.category for c in discovery.usable(conn) if c.category.startswith(gap.CUSTOM)})
    # identical to an installed copy or to its source: not a candidate
    installed_nh = {u[3:] for u in digest.installed_upstreams(conn, items) if u.startswith("nh:")}
    # any installed skill's own upstream is not a candidate for another one (same set as the digest: audit A8-5)
    own = {u for u in digest.installed_upstreams(conn, items) if not u.startswith("nh:")}
    decisions = digest.load_decisions()
    not_checked += digest.lost_reports(items) + digest.outdated_wins(conn, items)
    # exact copies inside the SAME root are redundant; copies in different apps' roots are separate installs
    same_root_dups: dict[str, list[Installed]] = {}
    for s in items:
        if user_managed(s):
            same_root_dups.setdefault(f"{s.root}|{s.tree_hash}", []).append(s)
    for _th, copies in sorted(by_hash.items(), key=lambda kv: (kv[1][0].name.lower(), kv[0])):
        # the representative is the copy REMOVE-OLD keeps (user-managed, carrying a source, shortest path), so the
        # report never says "keep X" and "retire X" about the same folder; the source is the GROUP's (digest
        # uses the same rule), so identical copies never disagree (audit A7-V-1)
        copies = sorted(copies, key=lambda x: (not user_managed(x), not has_source(conn, x), len(str(x.path)),
                                               str(x.path)))
        s = copies[0]
        src = digest.group_source(conn, copies)
        sr = invocation()
        mine = user_managed(s)
        st = SkillStatus(s.name, str(s.path), s.root, src, [str(c.path) for c in copies[1:]],
                         description=" ".join(s.doc.description.split())[:90],
                         managed_by="" if mine else owner(s))
        statuses.append(st)
        acted = False
        # 1. evaluated better replacement (only an eval REPLACE about THIS exact copy)
        for d in _eval_evidence(s, decisions):
            if d.get("superseded"):
                st.notes.append(f"an earlier version of {d['candidate']} won an eval [{d['report']}]; a newer one was "
                                "evaluated since, and that result counts")
            elif d["decision"] == "REPLACE" and (there := _updated_candidate(d)):  # audit P9-W-1
                suite = EVAL_SUITES.get(d["category"], d["category"])
                lab = d["candidate"] if d["candidate"].casefold() != "current" else "candidate"
                src_arg = f" --source {_q(lab + '=' + d['url'])}" if str(d["url"]).startswith("https://") else ""
                actions.append(Action(
                    "REVIEW", s.name, str(s.path), f"an eval showed {digest.called(d)} is better ({d['reason']}), but "
                    f"{there} holds another version now: evaluate that one before you replace anything", [d["report"]],
                    [f"{sr} eval run --suite {suite} --trials 3 --run-dir <new dir> --skill "
                     f"{_q('current=' + str(s.path))} --skill {_q(lab + '=' + there)}{src_arg}",
                     f"{sr} eval report --run-dir <new dir> --current current"],
                    _eval_note() + "; the version that won can only be "
                    "installed from a folder that still holds exactly its files"))
                acted = True
            elif d["decision"] == "REPLACE":
                why = f"an eval showed {digest.called(d)} is better: {d['reason']}"
                cdir = _candidate_dir(d)
                url = d["url"] if str(d["url"]).startswith("https://") else \
                    (provenance.https_source(conn, Path(cdir)) if cdir else None)
                if mine:  # --source is always an https upstream (trust add refuses local paths) or a placeholder
                    cmds = [f"{sr} trust add {_q(cdir) if cdir else '<folder of ' + d['candidate'] + '>'} "
                            f"--source {_q(url) if url else '<https URL of ' + d['candidate'] + '>'} "
                            "--commit <40-hex sha>",
                            f"{sr} plan --report {_q(d['report'])} --candidate-label {_q(d['candidate'])} "
                            f"--candidate {_q(cdir) if cdir else '<folder of ' + d['candidate'] + '>'} "
                            f"--current {_q(str(s.path))} "
                            f"--target-root {_q(str(s.path.parent))} --name={_q(s.name)}",
                            f"{sr} apply <plan-id>", f"{sr} rollback <plan-id>"]
                    hint = ("trust add pins the candidate after you reviewed every file (apply refuses anything "
                            "unpinned); plan is a dry-run (lists every file, changes nothing); apply moves the old "
                            "copy to quarantine and copies the new one; rollback restores the old copy byte-identical")
                else:
                    cmds, hint = [], (f"this copy is managed by {owner(s)}, so SkillMatchup will not change it: put "
                                      f"{d['candidate']} into your own skills folder (e.g. ~/.claude/skills) and "
                                      "disable this one in that app")
                if not cdir:
                    hint = f"first get exactly the version of {d['candidate']} that was evaluated again; " + hint
                actions.append(Action("REPLACE", s.name, str(s.path), why, ([url] if url else []) + [d["report"]],
                                      cmds, hint))  # never a local folder as a link (audit P7-R-2)
                acted = True
            elif digest.failed(d):  # audit P9-Z-1
                st.notes.append(f"the last eval against {d['candidate']} gave no result ({_short(d['reason'])}): run "
                                f"it again [{d['report']}]")
            else:
                st.notes.append(f"evaluated against {d['candidate']}: {d['decision']} - no better skill proven "
                                f"({_short(d['reason'])}) [{d['report']}]")
        st.notes += digest.other_evals(conn, s, decisions)
        st.evals = list(st.notes)
        # 2. newer upstream version
        if src and src.startswith("https://"):
            row = digest.upstream_row(conn, src)
            hit = digest.upstream_differs(conn, s, src)
            if row is None:
                st.notes.append(f"source {src}: latest version unknown")
                if digest.only_repo(src):
                    not_checked.append(f"{safe(s.name)}: its source {safe(src)} names a repository, not the skill's "
                                       f"folder in it, so new versions are not seen - {digest.confirm_folder(s)}")
                else:
                    unread.append(s.name)
            elif not hit and digest.upstream_gone(conn, row[0]):  # a copy can still be newer (audit A9-J-6)
                st.notes.append(f"its source {row[0]} is no longer there")
                not_checked.append(f"{safe(s.name)}: its source folder {safe(row[0])} is no longer there (last seen "
                                   f"{str(row[2])[:10]}), so new versions are not seen")
            elif hit and (bad := digest.upstream_flagged(conn, hit[0])):
                actions.append(Action("REVIEW", s.name, str(s.path),
                                      f"the upstream has a different version (fetched {hit[2]}) with serious scan "
                                      f"findings ({', '.join(bad[:3])}): do not update before you have read them; "
                                      "`apply` would refuse it", [hit[0]], [],
                                      "advisory scan: it can be a false alarm; your copy stays as it is"))
                acted = True
            elif hit:
                why = (f"the upstream SKILL.md differs from your copy (upstream fetched {hit[2]}) - usually a newer "
                       "version; check it is not older than your own edits")
                if others := [c for c in copies[1:] if user_managed(c)]:
                    why += ("; the same version is also in " + ", ".join(safe(_tilde(str(c.path))) for c in others)
                            + f": update it there too (`{sr} check` again after this one)")
                cats = discovery.topics_of([s]) or [r for (r,) in conn.execute(
                    "SELECT category FROM candidates WHERE source_url=? ORDER BY category", (hit[0],))][:1]
                if mine:  # the category of the fetched upstream when the name matches none (audit P7-R-1)
                    cat = f" --category {_q(gap.label(cats[0]))}" if cats else " --category <category>"
                    cmds = [f"{sr} trust add <new folder> --source {_q(hit[0])} --commit <40-hex sha>",
                            f"{sr} plan --manual-decision REPLACE --reason 'upstream update' --url {_q(hit[0])}{cat} "
                            f"--candidate <new folder> --current {_q(str(s.path))} "
                            f"--target-root {_q(str(s.path.parent))} --name={_q(s.name)}",
                            f"{sr} apply <plan-id> --accept-manual-override", f"{sr} rollback <plan-id>"]
                    hint = (f"first get the new version into a NEW folder ({clone_hint(hit[0])}) and review every "
                            "file; trust add pins what you reviewed; plan is a dry-run; apply moves your copy to "
                            "quarantine; rollback undoes it")
                else:
                    cmds, hint = [], (f"this copy is managed by {owner(s)}: update it there (SkillMatchup does not "
                                      "change app-managed copies)")
                actions.append(Action("UPDATE", s.name, str(s.path), why, [hit[0]], cmds, hint))
                acted = True
            else:
                st.notes.append(f"up to date with {row[0]} (as of {row[2]}; SKILL.md compared, other files not)")
        elif not src:
            no_source += 1
        # 3. unevaluated candidates in its category (an 'evaluate me' signal, never a replace)
        cats = discovery.topics_of([s])
        for cat in cats + [t for t in own_words if t not in cats and compare.same_job(t, gap.category(t), s)]:
            lab = cat.removeprefix(gap.CUSTOM)
            req = [c.id for c in gap.category(cat).capabilities if c.required]
            pool = [c for c in discovery.usable(conn, cat)
                    if not digest.evaluated(conn, decisions, cat, c.url, c.content_hash, [s])
                    and c.norm_hash not in installed_nh
                    and provenance.canonical(c.url) != provenance.canonical(src or "")
                    and provenance.canonical(c.url) not in own]  # A7-V-4: same rule as digest
            up = [c for c in pool if c.higher is not False]
            for x in up[:20]:  # each once for all your skills (audit A14-13)
                if x.url not in doubts:
                    doubts[x.url] = guard.doubtful(conn, x, items)
            odd_ones = {c.url for c in up[:20] if doubts[c.url]}  # last (audit P14-1)
            up.sort(key=lambda c: c.url in odd_ones)
            fresh = [(c.name, c.url, c.static) for c in up]
            odd = "; the last of them may be a copy of a better known one: look first" if {
                u for _, u, _ in fresh[:3]} & odd_ones else ""
            best = odd + ("; the 3 with the best static score are listed" if len(fresh) > 3 else "")  # audit P9-E-4
            if pool and not fresh:
                st.notes.append(f"{len(pool)} {lab} candidate(s) found, none scores higher on the static rubric")
            if fresh and not can_decide(cat):
                actions.append(Action(
                    "REVIEW", s.name, str(s.path),
                    f"{len(fresh)} {lab} candidate(s) found{best} (static score only - NOT a reason to replace); "
                    f"{no_eval(cat, lab)}, so SkillMatchup cannot prove one is better here",
                    [u for _, u, _ in fresh[:3]], [], "compare them yourself; keep yours unless you have a reason"))
                acted = True
            elif fresh:
                actions.append(Action(
                    "REVIEW", s.name, str(s.path),
                    f"{len(fresh)} {cat} candidate(s) not yet evaluated against it{best} (static score only - NOT a "
                    f"reason to replace; required capabilities: {', '.join(req) or '-'})",
                    [u for _, u, _ in fresh[:3]],
                    [f"{sr} eval run --suite {EVAL_SUITES[cat]} --trials 3 --run-dir <dir> "
                     f"--skill {_q('current=' + str(s.path))} "
                     "--skill <label>=<downloaded candidate folder>",
                     f"{sr} eval report --run-dir <dir> --current current --category {cat}"],
                    _eval_note() + "; a REPLACE needs evidence, ties stay INCONCLUSIVE"))
                acted = True
        if says := digest.says_deprecated(s):  # the digest announces it too (audit P9-F-4)
            actions.append(Action("REVIEW", s.name, str(s.path), f"it says about itself: '{says}'",
                                  [str(s.path / "SKILL.md")], [], "read what it recommends instead"))
            acted = True
        # 4. local advisory scan finding
        f = security.scan_dir(s.path)
        if security.blocked(f):
            hits = [x for x in f if x.severity in ("critical", "high")][:2]
            actions.append(Action("REVIEW", s.name, str(s.path),
                                  "advisory scan finding (heuristic, not a published advisory): "
                                  + "; ".join(f"{x.rule} at {x.file}:{x.line}" for x in hits),
                                  [str(s.path / "SKILL.md")], *_review_scan(s)))
            acted = True
        if (repo := guard.vanished(src)):  # (audit P14-8)
            actions.append(Action("REVIEW", s.name, str(s.path), "the repository it comes from could not be found on "
                                  f"GitHub when it was last asked for: {repo}", [f"https://github.com/{repo}"], [],
                                  "there will be no updates; read its files if you do not know the author"))
            acted = True
        if found := guard.copy_of(conn, s, items, known):  # (audits P14-17, A14-11)
            actions.append(Action("REVIEW", s.name, str(s.path), found[0],
                                  [watchlist.link(u) for u in found[1]], [],
                                  "a hint, no proof: look at the original before you keep it"))
            acted = True
        if not acted:
            actions.append(Action("KEEP", s.name, str(s.path), "; ".join(st.notes) or "nothing better or newer known"))
    actions += _new_topics(conn, items, own)
    # REMOVE-OLD: an exact duplicate inside the same root (one copy is enough)
    for grp in same_root_dups.values():
        if len(grp) > 1:
            keep, *old = sorted(grp, key=lambda x: (not has_source(conn, x), len(str(x.path)), str(x.path)))
            for o in old:
                sr = invocation()
                actions.append(Action(
                    "REMOVE-OLD", o.name, str(o.path), f"identical copy of {keep.path} in the same place ({o.root})",
                    [str(keep.path)],
                    [f"{sr} retire {_q(str(o.path))}", f"{sr} apply <plan-id>", f"{sr} rollback <plan-id>"],
                    "retire only writes a dry-run plan; apply moves the copy to quarantine (nothing is deleted); "
                    "rollback puts it back byte-identical"))
    owned = {str(s.path) for s in items if user_managed(s)}
    sure = [u for u in unused or [] if unused_determinable and u.get("confidence") == "high"
            and (u.get("path") or "") in owned]
    for u in sure:
        actions.append(Action("REVIEW", u["name"], u.get("path") or "",
                              f"not used in the last 90 days (last seen {u.get('last_used') or 'never'})", [],
                              [f"{invocation()} retire {_q(u.get('path') or u['name'])}"],
                              "only if you no longer need it: retire writes a dry-run plan (quarantine, undoable)"))
    if unused is not None and not sure:
        not_checked.append("unused > 90 days: not determinable with confidence from local transcripts "
                           f"(see `{_P()} hygiene`)")
    links = _symlinked_skills()
    if links:
        not_checked.append(f"{len(links)} symlinked skill folder(s) not checked (SkillMatchup never follows or moves "
                           "links): " + ", ".join(safe(_tilde(x)) for x in links[:5])
                           + (" ..." if len(links) > 5 else ""))
    if unread:  # whatever else is said about the skill (audit P9-D-1)
        not_checked.append(f"{len(unread)} skill(s) have a source that was never read, so a newer version would not be "
                           f"seen ({', '.join(safe(x) for x in unread[:5])}{', ...' if len(unread) > 5 else ''}) - run "
                           f"`{_P()} digest --allow-upstream-check` (GitHub folders only)")
    if no_source:
        not_checked.append(f"{no_source} skill(s) have no known source, so newer versions cannot be checked - run "
                           f"`{_P()} provenance`")
    order = {k: i for i, k in enumerate(ACTIONS)}
    actions.sort(key=lambda a: (order[a.kind], a.skill.lower(), a.path))
    return Report(statuses, actions, not_checked)


def _symlinked_skills() -> list[str]:
    """Symlinked skill folders directly inside a known skills root (the inventory walk does not follow links)."""
    out = []
    for _n, root in known_roots():
        try:
            entries = list(os.scandir(root)) if os.path.isdir(root) else []
        except OSError:
            continue
        out += [e.path for e in entries if e.is_symlink() and _has_skill(Path(e.path))]
    return sorted(out)


def _tilde(p: str) -> str:
    """Display only: the home folder as ~ (commands keep full paths so they run as printed)."""
    home = str(inventory._user_home())
    return "~" + p[len(home):] if p == home or p.startswith(home + "/") else p


def render(rep: Report) -> str:
    todo = [a for a in rep.actions if a.kind != "KEEP"]
    keep = [a for a in rep.actions if a.kind == "KEEP"]
    n_copies = sum(1 + len(s.copies) for s in rep.skills)
    names = len({s.name for s in rep.skills})
    L = [f"SkillMatchup check - {n_copies} installed skill copies: {names} names, {len(rep.skills)} distinct versions. "
         "Nothing was changed; no network was used.", ""]
    if todo:
        L.append(f"SUGGESTED ACTIONS ({len(todo)}) - each starts with a dry-run; nothing is ever deleted:")
        evals = {st.path: st.evals for st in rep.skills}
        for i, a in enumerate(todo, 1):
            L.append(f"{i:>2}. {a.kind:10s} {safe(a.skill)}")
            if a.path:
                L.append(f"      where: {safe(_tilde(a.path))}")
            L.append(f"      why:   {safe(a.why)}")
            for n in evals.pop(a.path, []):  # audit Q9-T-3
                L.append(f"      note:  {safe(n)}")
            for u in a.links:
                L.append(f"      link:  {safe(_tilde(u))}")
            if a.hint:
                L.append(f"      how:   {safe(a.hint)}")
            if any(unsafe(c) for c in a.commands):  # a name with control characters: never print it as a command
                L.append("        (no command shown: this folder or skill name contains control characters - rename "
                         "the folder first)")
            else:
                L += [f"        {c}" for c in a.commands]
    else:
        L.append("No action needed: nothing better, newer or redundant was found in the local data.")
    if keep:
        by_path = {st.path: st for st in rep.skills}
        L += ["", f"KEEP ({len(keep)}) - no change needed (name - what it is - where - who manages it - source):"]
        for a in sorted(keep, key=lambda x: (x.skill.lower(), x.path)):
            st = by_path.get(a.path)
            more = f" (+{len(st.copies)} identical {'copy' if len(st.copies) == 1 else 'copies'})" \
                if st and st.copies else ""
            who = st.managed_by if st and st.managed_by else "you"
            src = st.source if st and st.source else "source unknown"
            L.append(f"  - {safe(a.skill)} - {safe(st.description if st else '')} - {safe(_tilde(a.path))}{more} - "
                     f"{who} - {safe(src)}")
            if a.why != "nothing better or newer known":
                L.append(f"      note: {safe(a.why)}")
    if rep.not_checked:
        L += ["", "NOT CHECKED (so silence here is not an all-clear):"] + [f"  - {safe(x)}" for x in rep.not_checked]
    L += ["", "Legend: UPDATE = upstream differs from your copy (usually newer); REPLACE = an eval proved a better "
          "skill; REMOVE-OLD = redundant copy (quarantine, undoable); REVIEW = look at it yourself; KEEP = no change."]
    return "\n".join(L)


def unused_rows(items: list[Installed], usage: dict[str, dict[str, Any]], now: Any) -> list[dict[str, Any]]:
    rows = hygiene.unused(items, usage, now)
    paths = {s.name: str(s.path) for s in items}
    return [{**u, "path": u.get("path") or paths.get(u["name"], "")} for u in rows]
