"""skillmatchup CLI. Every command is read-only / dry-run unless it says otherwise."""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import re
import shlex
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from . import (
    __version__,
    compare,
    config,
    db,
    digest,
    discovery,
    frontmatter,
    gap,
    gate,
    guard,
    hygiene,
    inventory,
    invoke,
    login,
    netguard,
    provenance,
    security,
    suggest,
    trust,
    watch,
    watchlist,
)
from . import apply as applymod
from . import report as reportmod
from .evals import harness, runners, suites, tasks
from .invoke import prog as _P
from .invoke import safe, unsafe

_T = TypeVar("_T")
def _no_topics() -> str:
    if config.damaged():
        return (f"{safe(str(config.path()))} cannot be read as JSON, so no topic is searched; correct or rename it")
    return ("nothing to look for: only topics on your watchlist are searched, and it is empty: "
            f"`{_P()} watch add \"your topic\"`, or `{_P()} config set watch.from_skills on` for the topics of your "
            "skills")


def _why_aborted() -> str:
    """Say WHY nothing happened (audit P8-B-2): a declined prompt, or no terminal to ask."""
    if sys.stdin.isatty():
        return "aborted; nothing changed"
    return "aborted; nothing changed: no terminal to ask you - after reviewing the plan, re-run with --yes"


def _esc(text: object) -> str:
    """Escape every line of a message that may carry a path/URL from disk (battery B2-6): newlines kept."""
    return "\n".join(safe(line) for line in str(text).split("\n"))


def _consent_prompt(yes: bool) -> Any:
    def ask(service: str, url: str) -> bool:
        print(f"NOTICE: this sends a request to {service} ({url.split('?')[0]}...), revealing the search term or "
              f"public repo name. Nothing about your installed skills is sent.", file=sys.stderr)
        if yes:
            return True
        if not sys.stdin.isatty():
            return False
        return _ask(f"Allow {service} (remembered)? [y/N] ")
    return ask


def _print(obj: Any, as_json: bool, text: str) -> None:
    print(json.dumps(obj, indent=1, default=str) if as_json else text)


def cmd_inventory(a: argparse.Namespace) -> int:
    conn = db.connect()
    items = inventory.scan()
    inventory.store(conn, items)
    from . import digest  # the source column uses the one rule `check` uses (audit A8-C-4)
    rows = [{"name": s.name, "root": s.root, "path": str(s.path), "tokens_est": s.doc.tokens_est,
             "source": digest.installed_source(conn, s)} for s in items]
    roots = inventory.roots_report()
    _print({"roots": roots, "skills": rows}, a.json,
           "\n".join(f"{safe(str(r['name'])):40s} {r['root']:15s} ~{r['tokens_est']:6d} tok  "
                     f"{safe(str(r['source'] or '-'))}" for r in rows)
           + f"\n{len(rows)} skills\nRoots: " + "; ".join(
               f"{r['root']}={'scanned' if r['scanned'] else 'not found'} ({r['path']})" for r in roots))
    return 0


def cmd_provenance(a: argparse.Namespace) -> int:
    conn = db.connect()
    items = inventory.scan()
    inventory.store(conn, items)
    digest.note_sources(conn, items)
    known = []
    cdir = db.home() / "candidates"
    address = {discovery.folder_of(n).name: u for n, u in conn.execute("SELECT name, source_url FROM candidates")}
    if os.path.isdir(cdir):
        for d in cdir.iterdir():
            if os.path.isfile(d / "SKILL.md"):
                known.append(provenance.Known(address.get(d.name) or _url_from_dirname(d.name),
                                              (d / "SKILL.md").read_text(encoding="utf-8", errors="replace")))

    def confirm(m: provenance.Match) -> bool | None:
        if a.no_prompt or not sys.stdin.isatty():
            return None  # nobody asked: not a decline
        return _ask_tri(f"  Is it a copy of {m.source_url} (similarity {m.similarity:.2f})? [y/N] ")

    targets: set[str] = set()
    if a.confirm:  # by PATH, or by name only when that name is unambiguous (identical copies count as one)
        if not a.confirm[1].startswith("https://") or unsafe(a.confirm[1]) or any(c.isspace() for c in a.confirm[1]):
            print("refused: the source must be an https:// URL with no spaces or control characters, e.g. "
                  "https://github.com/<owner>/<repo>/tree/<branch>/<folder>", file=sys.stderr)  # battery B5-6
            return 2
        key = a.confirm[0]
        at = str(Path(os.path.expanduser(key)).resolve())
        by_path = [s for s in items if str(s.path) in (at, key)]
        by_name = [s for s in items if s.name == key]
        chosen = by_path or by_name
        if not chosen:
            print(f"no installed skill with path or name {key!r}", file=sys.stderr)
            return 2
        if len({s.tree_hash for s in chosen}) > 1:
            print(f"{key!r} matches {len(chosen)} DIFFERENT skills; confirm one by path:\n"
                  + "\n".join(f"  {safe(str(s.path))} - rename the folder first (control characters in its name)"
                              if unsafe(str(s.path)) or unsafe(a.confirm[1]) else
                              f"  {_P()} provenance --confirm {shlex.quote(str(s.path))} "
                              f"{shlex.quote(a.confirm[1])}" for s in chosen),
                  file=sys.stderr)
            return 2
        targets = {str(s.path) for s in chosen}
    out: list[dict[str, Any]] = []
    for s in items:
        sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(s.path),)).fetchone()[0]
        entry = digest.lock_entry(conn, s)
        locks = {s.name: entry} if entry else {}
        matches = provenance.identify(s.doc.raw, s.name, s.doc.meta, known, locks, inventory.lock_source_url)
        res: provenance.Match | None
        if str(s.path) in targets:
            strong = [m for m in matches if m.method in ("lock", "metadata")]
            provenance.clear_stale_strong(conn, sid, strong[0].source_url if strong else None)
            provenance.exact_ambiguous(conn, sid, s.content_hash, s.norm_hash,
                                       [m.source_url for m in matches if m.method == "exact"])
            m = provenance.Match(a.confirm[1], "user", 1.0, True)  # what you say outlives a fork (audit A9-M-3)
            provenance.save(conn, sid, m, s.content_hash)
            res = m
        else:
            if matches and not matches[0].confirmed and not a.no_prompt:
                print(f"{safe(s.name)}: possible upstream found", file=sys.stderr)
            res = provenance.resolve(conn, sid, s.content_hash, matches, confirm, norm_hash=s.norm_hash)
            pin = digest.chosen_source(conn, s)
            if pin and pin[1] == "pin":  # what `check` and the digest use
                res = provenance.Match(pin[0], "pin", 1.0, True)
            elif not pin and (yours := digest.edited_choice(conn, s) or (None if res else digest.last_source(conn, s))):
                res = provenance.Match(yours, "edited", 1.0, True)
        # content identical to several upstreams: list EVERY one with its confirm command (audits P8-F-1/2, A8-F-3)
        amb = provenance.was_ambiguous(conn, s.norm_hash)
        exact = list({provenance.canonical(m.source_url): m for m in matches if m.method == "exact"}.values())
        props = exact if amb and exact else [m for m in matches if not m.confirmed][:3]
        out.append({"name": s.name, "path": str(s.path),
                    "source": res.source_url if res else None, "method": res.method if res else None,
                    "ambiguous": bool(amb and exact and not res),
                    "proposals": [m.__dict__ for m in props] if not res else []})
    lines = []
    dup = {n for n in (o["name"] for o in out) if sum(1 for x in out if x["name"] == n) > 1}
    for o in out:
        lines.append(f"{safe(o['name']):40s} {o['method'] or 'UNKNOWN':9s} {safe(o['source'] or '')}"
                     + (f"\n    at {safe(o['path'])}" if o["name"] in dup else ""))  # same name, different copies
        if o.get("ambiguous"):
            lines.append(f"    identical to {len(o['proposals'])} upstreams - the content cannot tell which is the "
                         "real one (a fork or a copy has the same files); confirm the one you installed from:")
        for pr in o["proposals"]:
            if unsafe(o["path"]):
                lines.append(f"    possible upstream: {safe(pr['source_url'])} - rename the folder (control "
                             "characters in its name) before confirming")
                continue
            lines.append(f"    possible upstream: {safe(pr['source_url'])}  (similarity {pr['similarity']:.2f})\n"
                         f"      confirm with: {_P()} provenance --confirm {shlex.quote(str(o['path']))} "
                         f"{shlex.quote(pr['source_url'].replace(' ', '%20'))}")
    if not known:
        lines.append("Note: no candidate corpus yet, so fuzzy matching had nothing to compare against. "
                     f"Run `{_P()} discover <category>` first.")
    _print(out, a.json, "\n".join(lines))
    digest.note_sources(conn, items)  # what you confirmed just now holds after your next edit too (audit A9-N-5)
    return 0


def _url_from_dirname(n: str) -> str:
    parts = n.split("__")
    return f"https://github.com/{parts[0]}/{parts[1]}/tree/HEAD/{'/'.join(parts[2:])}" if len(parts) >= 3 else n


def cmd_discover(a: argparse.Namespace) -> int:
    conn = db.connect()
    import re
    if a.limit < 1:
        print("error: --limit must be at least 1", file=sys.stderr)
        return 2
    if bad := [x for x in a.extra or [] if not re.fullmatch(r"[\w.-]+/[\w.-]+:[^:\\]+", x, re.ASCII)]:
        print(f"error: --extra {safe(bad[0])}: use OWNER/REPO:PATH, e.g. anthropics/skills:skills/pdf", file=sys.stderr)
        return 2
    extra: list[tuple[str, str]] = [(x.split(":", 1)[0], x.split(":", 1)[1]) for x in a.extra or []]
    text = " ".join(a.interest)
    items = inventory.scan()
    if a.mine:
        if text:
            print("error: give an interest OR --mine, not both", file=sys.stderr)
            return 2
        cats = digest.watched(items)
        if not cats and config.interests():
            print(f"all your topics are muted or snoozed: `{_P()} watch list`", file=sys.stderr)
            return 2
        if not cats and not config.from_skills():
            print(_no_topics(), file=sys.stderr)
            return 2
        if not cats:
            print("nothing to look for: no installed skill matches a built-in category and no interest is saved "
                  f"(`{_P()} watch add \"your topic\"`)", file=sys.stderr)
            return 2
    else:
        if not text:
            print(f"error: what should I look for? A category ({', '.join(sorted(gap.CATEGORIES))}) or your own "
                  f"words, e.g. `{_P()} discover \"kubernetes helm\"`; or --mine", file=sys.stderr)
            return 2
        try:
            cats = [gap.category_id(text)]
        except ValueError as e:
            print(f"error: {_esc(e)}", file=sys.stderr)
            return 2
    results = []
    for cid in cats:
        try:
            r = _discover_one(conn, a, cid, extra, items)
        except netguard.ConsentRequired as e:
            print(str(e), file=sys.stderr)
            return 3
        results.append(r)
        if not a.json:
            print(r.pop("text") + "\n", flush=True)
        else:
            r.pop("text")
    if a.json:
        print(json.dumps(results if a.mine else results[0], indent=1, default=str))
    elif a.mine:
        print("Summary\n" + "\n".join(f"  {r['label']:24s} {r['conclusion']}" for r in results))
    digest.note_sources(conn, items)
    return 0


def _provenance_note(conn: sqlite3.Connection, c: discovery.Candidate, items: list[inventory.Installed]) -> str:
    """'' or how this candidate relates to a skill you already have (same upstream / identical content)."""
    if c.local_dir is None:
        return ""
    raw = (c.local_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    nh = frontmatter.sha256_bytes(frontmatter.normalise(raw).encode())
    for s in items:
        if s.norm_hash == nh:
            return f"identical to your installed {s.name}"
    for s in items:
        src = digest.installed_source(conn, s)
        hit = digest.upstream_differs(conn, s, src) if src else None
        if hit and provenance.canonical(hit[0]) == provenance.canonical(c.url):  # audit A9-G-1
            return f"the upstream of your installed {s.name} (it differs: see `{_P()} check`)"
        row = digest.upstream_row(conn, src) if src else None
        if row and (row[1] == nh or provenance.canonical(c.url) in {
                provenance.canonical(u) for u in (row[0], *discovery.copy_urls(conn, row[0]))}):  # audit A9-F-2
            return f"another copy of the upstream of your installed {s.name}"
    return ""


def _updates(conn: sqlite3.Connection, items: list[inventory.Installed], read: set[str]) -> list[bool]:
    """Skills you have whose source, in one of the folders read now (canonical addresses: the default branch can have
    another name now, audit A9-J-5), differs from your copy: is it blocked? The same
    rule as `check`, whichever copy of it this run read (audits P9-B-7, A9-I-3)."""
    out = []
    for s in items:
        row = digest.upstream_row(conn, src) if (src := digest.installed_source(conn, s)) else None
        hit = digest.upstream_differs(conn, s, src) if row else None
        if row and hit and {provenance.canonical(u) for u in (row[0], hit[0],
                                                          *discovery.copy_urls(conn, row[0]))} & read:
            out.append(bool(digest.upstream_flagged(conn, hit[0])))
    return out


def _discover_one(conn: sqlite3.Connection, a: argparse.Namespace, cid: str, extra: list[tuple[str, str]],
                  items: list[inventory.Installed]) -> dict[str, Any]:
    st = discovery.DiscoveryStats()
    cs = discovery.discover(conn, cid, offline=a.offline, ask=_consent_prompt(a.yes), limit=a.limit,
                            extra=extra, stats=st, skill_md_only=a.skill_md_only)
    cs = discovery.score_all(cs, cid, dt.date.today(), require_license=a.require_license, conn=conn)
    label = cid.removeprefix(gap.CUSTOM)
    rows: list[dict[str, Any]] = []
    for c in cs:
        assert c.score is not None
        rows.append({"id": c.id, "url": c.url, "pinned_url": c.pinned_url, "commit": c.commit,
                     "score": c.score.as_dict(), "installs": c.installs, "stars": c.stars,
                     "files": f"{c.files_read}/{c.files_total}", "missing_files": c.missing,
                     "gap": {r.capability: r.status for r in c.gap_rows},
                     "required": [r.capability for r in c.gap_rows if r.required],
                     "own_words": cid.startswith(gap.CUSTOM),
                     "loses_required": gap.loses(c.gap_rows)})
    done = digest.load_decisions()
    for r, c in zip(rows, cs, strict=True):
        assert c.local_dir is not None
        r["evaluated"] = digest.evaluated(conn, done, cid, c.url, frontmatter.sha256_bytes(
            (c.local_dir / "SKILL.md").read_bytes()), items)
    discovery.store(conn, cid, cs)
    for r, c in zip(rows, cs, strict=True):  # from what is stored now
        r["relation"] = _provenance_note(conn, c, items)
    baseline = compare.baseline(conn, cid, items, cs)
    compare.like_for_like(baseline, rows)
    discovery.set_higher(conn, cid, {r["url"]: r["higher_than_installed"] if baseline else None for r in rows},
                         compare.against(cid, items))
    if not a.offline and st.resume_at is None and not st.errors and not st.not_fetched:
        discovery.note_topic(cid, looked=time.time())
    compare.refresh(conn, cid, items)
    own, now = digest.installed_upstreams(conn, items), {provenance.canonical(r["url"]) for r in rows}
    earlier = [c.name for c in discovery.usable(conn, cid) if c.higher and provenance.canonical(c.url) not in now
               and not {provenance.canonical(c.url), f"nh:{c.norm_hash}"} & own
               and not digest.evaluated(conn, done, cid, c.url, c.content_hash, items)]
    by_url = {c.url: c for c in discovery.usable(conn)}
    for r in rows:  # what to know about its origin (audit P14-15)
        r["signs"] = guard.lines(guard.signs(conn, by_url[r["url"]], items)) if r["url"] in by_url else []
    concl = _conclusion(rows, baseline, label, st, compare.unmatched(cid), earlier, _updates(conn, items, now))
    return {"interest": cid, "label": label, "stats": st.__dict__, "installed_baseline": baseline, "candidates": rows,
            "conclusion": concl, "text": _discover_text(a, label, st, baseline, rows, concl)}


WARNED = "; it has a WARNING: look at its origin first"


def _warned(r: dict[str, Any]) -> bool:
    return any(x.startswith("WARNING") for x in r.get("signs") or [])


def _conclusion(rows: list[dict[str, Any]], baseline: list[dict[str, Any]], label: str,
                st: discovery.DiscoveryStats, unmatched: str, earlier: list[str], updates: list[bool]) -> str:
    ok = [r for r in rows if not r["score"]["blocked"] and not r["loses_required"] and not r["relation"]]
    ok.sort(key=_warned)  # none with a warning is named as the best while there is another (audit P14-19)
    gaps = [f"{'GitHub' if k == 'github' else k} search was unavailable" for k in st.errors]
    if st.not_fetched:
        gaps.append(f"{len(st.not_fetched)} candidate(s) or repositories could not be read")
    if st.resume_at is not None:
        gaps.append("GitHub's quota ran out")
    elif st.waiting or st.unopened:  # audit P9-F-2
        gaps.append(f"{st.waiting} more search hits and {st.unopened} more repositories were not read; --limit "
                    f"{st.next_limit} reads more")
    part = f" (so far - {'; '.join(gaps)})" if gaps else ""
    if any(updates):  # the answer line must not hide it (audits P9-B-7, P9-E-3)
        part += (". REVIEW: the upstream of a skill you have now has serious scan findings; do not update to it - see "
                 f"`{_P()} check`")
    elif updates:
        part += f". UPDATE: the upstream of a skill you have differs from your copy - see `{_P()} check`"
    if earlier and not any(r["higher_than_installed"] and not r["evaluated"] for r in ok):  # audit A9-H-3
        return (f"WORTH TESTING: {len(earlier)} candidate(s) read earlier score higher than what you have on the "
                f"static rubric (best {earlier[0]}; not among the ones of this run): see `{_P()} check` - not "
                f"proven better until an eval says so{part}")
    if not rows:
        return (f"NONE: nothing could be read{part}" if st.errors or st.not_fetched or st.resume_at else
                f"NONE: no skill about {label} was found{part}" + (
                    f". {st.unnamed} search hit(s) do not have it in their name and were not read" if st.unnamed
                    else ""))
    lost = [w for r in rows if not r["score"]["blocked"] for w in r["loses_required"]]
    if not ok and all(r["loses_required"] for r in rows) and lost and rows[0].get("own_words"):
        # your own words were too many for any one skill (P9-B-6)
        words = ", ".join(sorted(set(lost), key=lambda w: (-lost.count(w), w))[:4])
        return (f"NONE: {len(rows)} read, but none mentions all of your words (missing most often: {words}); try fewer "
                f"words{part}")
    if not ok:
        have = sum(1 for r in rows if r["relation"])
        bad = sum(1 for r in rows if not r["relation"] and r["score"]["blocked"])
        why = [(have, "what you already have or its source"), (bad, "BLOCKED by the scan"),
               (len(rows) - have - bad, "without something required" if not rows[0].get("own_words") else
                "without one of your words")]
        return f"NONE: {len(rows)} read, none usable: " + ", ".join(f"{n} {t}" for n, t in why if n) + part
    if not baseline:
        return (f"NEW: {unmatched}; {len(ok)} usable candidate(s) for {label}, best static score {ok[0]['id']}"
                f"{WARNED if _warned(ok[0]) else ''}{part}")
    higher = [r for r in ok if r["higher_than_installed"]]
    hi = [r for r in higher if not r["evaluated"]]
    if higher and not hi:
        return (f"ALREADY EVALUATED: {len(higher)} candidate(s) score higher on the static rubric, and an eval was run "
                f"for each ({', '.join(sorted({r['evaluated'] for r in higher}))}): see `{_P()} check`{part}")
    if hi:
        return (f"WORTH TESTING: {len(hi)} candidate(s) score higher than what you have on the static rubric "
                f"(best {hi[0]['id']}{WARNED if _warned(hi[0]) else ''}) - not proven better until an eval says "
                f"so{part}")
    return f"NONE BETTER: {len(ok)} usable candidate(s), none scores higher than what you have{part}"


def _discover_text(a: argparse.Namespace, label: str, st: discovery.DiscoveryStats, baseline: list[dict[str, Any]],
                   rows: list[dict[str, Any]], concl: str) -> str:
    gh = (f"GitHub search UNAVAILABLE ({st.errors['github']})" if st.errors.get("github")
          else f"GitHub search {st.found.get('github', 0)} relevant")
    sh = (f"skills.sh UNAVAILABLE ({st.errors['skills.sh']})" if st.errors.get("skills.sh")
          else f"skills.sh {st.found.get('skills.sh', 0)} relevant")
    text = [f"== {safe(label)} ==",
            f"Sources: {sh}, {gh}; pooled {st.pooled} (interleaved by source, not by popularity), fetched+scored "
            f"{len(rows)}, stale index entries dropped {st.dropped_stale}, off-topic {st.off_topic}, not fetched "
            f"{len(st.not_fetched)}" + (f", without the topic in their name (not read) {st.unnamed}." if st.unnamed
                                        else ".")]
    if st.not_fetched:
        text.append("  not fetched: " + "; ".join(f"{safe(k)} ({safe(v)})" for k, v in list(st.not_fetched.items())[:5])
                    + (f" (+{len(st.not_fetched) - 5} more)" if len(st.not_fetched) > 5 else ""))
        text.append("  hint: offline = cache only; online, GitHub allows 60 requests an hour without a login and 5,000 "
                    f"with one (`{_P()} auth` shows how).")
    if st.resume_at:
        at = dt.datetime.fromtimestamp(st.resume_at).strftime("%H:%M")
        text.append(f"  GitHub's hourly quota is used up until {at}: these are partial results. Run the same command "
                    f"again after {at}; everything already read comes from the cache.")
    na = any(c["points"] == "n/a" for b in baseline for c in b["score"]["components"].values())
    text += ["", f"{'#':>3} {'candidate':58s} {'static/60':>9s} blocked  missing-required"]
    listing: list[tuple[Any, dict[str, Any]]] = [("cur", b) for b in baseline] + list(enumerate(rows, 1))
    for i, r in listing:
        tot = f"{r['score']['static_total']}" + (f" ({r['score']['static_note']})" if r["score"].get("static_note")
                                                 else (f" (like-for-like {r['score']['like_for_like']})" if na else ""))
        text.append(f"{i:>3} {safe(r['id'])[:58]:58s} {tot:>9} {str(r['score']['blocked']):7s}  "
                    f"{safe(','.join(r['loses_required'])) or '-'}\n      {safe(r['url'])}")
        text += [f"      {safe(x)}" for x in r.get("signs") or []]
        if r.get("relation"):
            text.append(f"      this is {safe(r['relation'])}")
        if r.get("evaluated"):
            text.append(f"      already evaluated: {safe(r['evaluated'])}")
        text.append("      gap: " + ", ".join(f"{safe(k)}{'*' if k in r['required'] else ''}={v}"
                                              for k, v in r["gap"].items()) + "   (* = required)")
        if "commit" in r:
            text.append("      provenance: " + (f"commit {r['commit'][:12]}, {safe(r['pinned_url'])}" if r["commit"]
                                                else "commit not known (not looked up, or newer than these files)")
                        + f"; {r['files']} text files read")
            if r["missing_files"]:
                text.append(f"      incomplete copy: {len(r['missing_files'])} file(s) not downloaded ("
                            + ", ".join(safe(x) for x in r["missing_files"][:3])
                            + (", ..." if len(r["missing_files"]) > 3 else "") + "); get the whole folder from the "
                            "link before you evaluate or install it")
        for k, comp in r["score"]["components"].items():
            text.append(f"        {k:17s} {comp['points']:>5}/{comp['max']:<3} {safe(comp['note'] or '')}  "
                        f"[{safe(comp['evidence'] or 'no evidence')}]")
        if r["score"]["block_reasons"]:
            text.append(f"        BLOCKED: {safe('; '.join(r['score']['block_reasons']))}")
    text.append("Static scores only (60 pts; stars and installs are at most 8 of them). Run `eval` for the 40 eval "
                "points; replacement needs eval evidence.")
    text.append(f"Result: {safe(concl)}")
    from .check import can_decide, no_eval
    if concl.startswith("WORTH") and not can_decide(cid := gap.category_id(label)):
        text.append(f"Next: {no_eval(cid, safe(label))}, so nothing can prove it better here: compare it "
                    "with yours yourself, and keep yours unless you have a reason")
    elif concl.startswith(("NEW", "WORTH TESTING")):
        text.append(f"Next: `{_P()} check` " + ("prints the eval commands" if concl.startswith("WORTH") else
                    "counts the topic fit too, and prints how to review and install the best one"
                    if gap.category_id(label) in config.active_interests() else
                    f"leaves it out: it is muted or snoozed (`{_P()} watch unmute {shlex.quote(label)}`)"
                    if gap.category_id(label) in config.interests() else
                    "prints how to review and install it, once you save the topic: "
                    f"`{_P()} watch add {shlex.quote(label)}`"))
    return "\n".join(text)


def cmd_find(a: argparse.Namespace) -> int:
    """From a goal to a skill you pick. Installs nothing by itself; every step after the pick has its own question."""
    from . import find
    talk = sys.stdin.isatty() and sys.stdout.isatty() and not a.json
    conn, items = db.connect(), inventory.scan()
    said = " ".join(a.goal)
    try:
        if a.pick is not None:
            if said or a.allow_network or a.offline:
                raise ValueError("--pick takes a result of your last search; use it alone")
            goal, c = find.picked(conn, a.pick)
            return _take(conn, goal, c, items, talk, a.json)
        if a.limit < 1 or a.top < 1:
            raise ValueError("--limit and --top must be at least 1")
        if a.offline and a.allow_network:
            raise ValueError("--offline or --allow-network, not both")
        if not said and talk:
            said = _line("What should the skill do? ")
        if not said.strip():
            raise ValueError(f"what should the skill do? e.g. `{_P()} find \"extract tables from pdf\"`")
        g = find.read_goal(said)
    except ValueError as e:
        print(f"error: {_esc(e)}", file=sys.stderr)
        return 2
    words = ", ".join(f'"{safe(w)}"' for w in g.words)
    if g.left_out:
        print(f"left out of the search, never sent: {', '.join(g.left_out)}", file=sys.stderr)
    if g.ignored:
        print(f"too many words: not searched and not compared: {', '.join(map(safe, g.ignored))}", file=sys.stderr)
    if not a.offline:
        print(f"this search sends these words to skills.sh and GitHub's search: {words}\nthen it asks GitHub for the "
              "public repositories that were found. Nothing about your skills is sent, and this yes is for this search "
              "only", file=sys.stderr)
        if not a.allow_network and not (talk and _ask("Send them? [y/N] ")):
            print("nothing was sent" + ("" if talk else f"; to allow it: `{_P()} find {shlex.quote(said)} "
                                        "--allow-network`"), file=sys.stderr)
            return 3
    with netguard.once(*(() if a.offline else ("skills.sh", "github"))):
        d = find.search(conn, g, items, offline=a.offline, limit=a.limit)
    watch_it = f"{_P()} watch add {shlex.quote(d['topic'])}"
    if a.json:
        print(json.dumps({**d, "next": {"pick": f"{_P()} find --pick <number>",
                                        "watch": None if d["watched"] else watch_it}}, indent=1, default=str))
        return 0
    print(find.text(d, a.top))
    if not talk:
        if d["results"]:
            print(f"nothing was installed. To take one: `{_P()} find --pick <number>` prints its steps")
        if not d["watched"]:
            print(f"to hear about new ones: `{watch_it}`")
        return 0
    rc = 0
    if rows := d["results"]:
        def number(x: str) -> list[int]:
            if x and not (x.isascii() and x.isdigit() and 1 <= int(x) <= len(rows)):
                raise ValueError(f"a number from 1 to {len(rows)}, or Enter for none")
            return [int(x)] if x else []
        try:
            chosen = _again("Look closer at one to install it? Its number (Enter = none): ", number)
            if chosen:
                goal, c = find.picked(conn, chosen[0], find.to_pick(g, rows))
                rc = _take(conn, goal, c, items, True, False)
            else:
                print("nothing installed")
        except ValueError as e:
            print(f"error: {_esc(e)}; nothing installed", file=sys.stderr)
            rc = 2
    if not d["watched"] and _ask(f"Watch \"{safe(d['topic'])}\" as a topic, to hear about new ones? [y/N] "):
        cmd_watch(argparse.Namespace(action="add", text=[d["topic"]], days=None, allow_network=False, json=False))
    return rc


def _take(conn: sqlite3.Connection, goal: str, c: discovery.Stored, items: list[inventory.Installed], talk: bool,
          as_json: bool) -> int:
    """The steps for the one you picked. Without a terminal they are only printed."""
    from . import check, guard
    reason = f'I picked it with find for "{goal}"'
    cmds, hint = check.install_steps(c, reason)
    signs = guard.lines(guard.signs(conn, c, items))
    if not talk:
        _print({"goal": goal, "name": c.name, "url": c.url, "signs": signs, "commands": cmds,
                "about": hint}, as_json, "\n".join(
            [f"{safe(c.name)}  {safe(c.url)}", f"picked from your search \"{safe(goal)}\"",
             *(safe(x) for x in signs), "the steps, nothing was run "
             f"({safe(hint)}):", *(f"  {safe(x)}" for x in cmds)]))
        return 0
    print("\n".join([f"\n{safe(c.name)}  {safe(c.url)}", *(safe(x) for x in signs)]))
    if why := trust.incomplete(c.folder) if c.folder.is_dir() else "its copy on this computer is gone":
        print(f"it cannot be installed from here: {safe(why)}\nthe steps ({safe(hint)}):\n"
              + "\n".join(f"  {safe(x)}" for x in cmds))
        return 2
    for f in security.scan_dir(c.folder):
        print(f"scan: {f.severity}: {f.rule} in {safe(f.file)}:{f.line}")
    print(f"read its files first: {safe(str(c.folder))}")
    if rc := cmd_trust(argparse.Namespace(action="add", path=str(c.folder), source=c.url, commit=c.commit, yes=False,
                                          json=False)):
        return rc
    root, name, taken = check.free_place(c)
    if taken:
        print(safe(taken))
    print("the dry-run plan; nothing has changed yet:")
    p = applymod.make_plan(conn, category=gap.label(c.category), decision="INSTALL", reason=reason,
                           candidate_dir=c.folder, candidate_url=c.url, target_root=root, current_dir=None,
                           skill_name=name)
    rc = cmd_apply(argparse.Namespace(plan_id=p.plan_id, yes=False, accept_manual_override=True,
                                      accept_non_replace=False))
    print(f"to undo it: `{_P()} rollback {p.plan_id}`" if rc == 0 else
          f"not installed; the plan is kept: `{_P()} apply {p.plan_id} --accept-manual-override`")
    return rc


def cmd_watch(a: argparse.Namespace) -> int:
    """The interest watchlist. Never uses the network; the scheduled digest does the looking."""
    text = " ".join(a.text)
    if a.action == "list":
        rows = watchlist.rows()
        _print(rows, a.json, watchlist.text(rows) or (_no_topics() if config.damaged() else "") or
               f"your watchlist is empty (add a topic: `{_P()} watch add \"your topic\"`, or let `{_P()} suggest` "
               "propose some)")
        return 0
    if a.days is not None and a.action != "snooze":
        print("error: --days is for `watch snooze`", file=sys.stderr)
        return 2
    try:
        if a.days is not None and not 1 <= a.days <= 365:  # before anything is written (audit P10-D-3)
            raise ValueError("--days must be 1 to 365")
        if not text.strip():
            raise ValueError(f"which topic? `{_P()} watch list` shows yours")
        cid = gap.category_id(text)
        name, had = safe(cid.removeprefix(gap.CUSTOM)), cid in config.interests()
        quoted = shlex.quote(cid.removeprefix(gap.CUSTOM))
        if a.action == "add":
            config.add_interest(text)
            print(f"{name}: already on your watchlist; nothing changed" if had else f"{name}: added to your watchlist")
            if cid.startswith(gap.CUSTOM):
                print("a skill counts when it mentions all of: "
                      + safe(", ".join(c.id for c in gap.category(cid).capabilities)))
            if a.allow_network:
                conn = db.connect()
                for x in ("skills.sh", "github"):
                    netguard.grant(conn, x)
                print("allowed: the scheduled digest may send your topic words to skills.sh and GitHub's search")
                if other := [t for t in digest.watched(inventory.scan()) if t not in config.interests()]:
                    print(f"it also looks for the topics of skills you have: {', '.join(other)} "
                          f"(`{_P()} config set watch.from_skills off` stops that)")
            print("\n".join(_watch_next(cid)))
        elif a.action == "remove":
            print(f"{name}: removed from your watchlist (what you were told is remembered)"
                  if config.remove_interest(text) else f"{name}: not on your watchlist; nothing changed")
            if cid in digest.watched(inventory.scan()):  # audit P10-A-2
                print("you have a skill for it, so the digest still looks for it; "
                      f"`{_P()} watch mute {quoted}` stops that")
        elif not had and a.action in ("mute", "snooze") and cid in digest.watched(inventory.scan()):
            config.add_interest(text, muted=a.action == "mute")
            return cmd_watch(a)
        elif not had:
            raise ValueError(f"{name} is not on your watchlist; add it first: `{_P()} watch add {quoted}`")
        elif a.action == "mute":
            config.pause(cid, config.MUTED)
            print(f"{name}: muted; neither searched nor told until `{_P()} watch unmute {quoted}`")
        elif a.action == "unmute":
            was = cid in config.active_interests()
            config.pause(cid, None)
            print(f"{name}: was not muted; nothing changed" if was else f"{name}: active again")
            print("" if was else "\n".join(_watch_next(cid)), end="" if was else "\n")
        else:
            days = 7 if a.days is None else a.days
            until = (dt.datetime.now().astimezone() + dt.timedelta(days=days)).isoformat(timespec="minutes")
            config.pause(cid, until)
            print(f"{name}: snoozed until {until[:16].replace('T', ' ')}; then "
                  + ("only what is new since is told" if watchlist.started(cid) else "its best skill is told first"))
            need = [x for x in _watch_next(cid, snoozed=True) if x.startswith("still needed")]
            print("\n".join(need), end="\n" if need else "")
    except ValueError as e:
        print(f"error: {_esc(e)}", file=sys.stderr)
        return 2
    return 0


def _watch_next(cid: str, snoozed: bool = False) -> list[str]:
    """What happens next with a topic, and what is still missing for it."""
    topic = shlex.quote(cid.removeprefix(gap.CUSTOM))
    if cid not in config.active_interests() and not snoozed:
        return [f"it is muted or snoozed: `{_P()} watch unmute {shlex.quote(cid.removeprefix(gap.CUSTOM))}` starts it"]
    spec, conn, (on, cmd) = watch.installed_spec(), db.connect(), watch.looks_online()
    out = []
    if not all(netguard.has_consent(conn, x) for x in ("skills.sh", "github")):
        out.append("still needed: you have not allowed requests to skills.sh and GitHub: "
                   f"`{_P()} watch add {topic} --allow-network` allows them")
    if not on:
        out.append(f"still needed: a schedule that looks on the internet: `{cmd}`")
    return out or [f"the scheduled digest{f' ({spec.text()})' if spec else ''} looks for it from its next run on: "
                   + ("" if watchlist.started(cid) else
                      "first its best skill (unless you were already told of it), later ")
                   + "only what is new or changed"]


def _words_sent(more: list[str] | None = None) -> tuple[list[str], str]:
    """Every word the searches of a digest send once only watchlist topics, with `more`, are searched; and as text. A
    snoozed topic counts too: its snooze ends without another question (audit S13-8)."""
    now, off = [*config.active_interests(), *(more or [])], config.paused()
    later = [c for c in config.interests() if c not in now and off.get(c) != config.MUTED]
    words = list(dict.fromkeys(w for cid in [*now, *later] for w in suggest.searched_as(cid.removeprefix(gap.CUSTOM))))
    said = ", ".join(f'"{safe(w)}"' if "," in w else safe(w) for w in words) or "-"
    if later:
        said += f" (after its snooze: {safe(', '.join(c.removeprefix(gap.CUSTOM) for c in later))})"
    return words, said


def _allowed(conn: sqlite3.Connection) -> list[str]:
    """The services that may be asked. One is enough for a search to send words to it (audit S13-7)."""
    return [x for x in ("skills.sh", "github") if netguard.has_consent(conn, x)]


def _services(allowed: list[str]) -> str:
    return " and ".join("GitHub's search" if x == "github" else x for x in allowed)


def _approved(topics: list[str], network: bool, as_json: bool = False) -> None:
    """The user said yes to exactly these topics (and, with `network`, to searching for them)."""
    conn = db.connect()
    # no yes to requests: the new ones wait muted, or a yes to something else, before or after this, would send them too
    new = config.approve(topics, hold=not network, searched=bool(_allowed(conn)))  # (audit S13-2, S13-11)
    muted = [c.removeprefix(gap.CUSTOM) for c in dict.fromkeys(map(gap.category_id, topics))
             if c not in config.active_interests()]
    if network:
        for x in ("skills.sh", "github"):
            netguard.grant(conn, x)
    if as_json:
        print(json.dumps({"added": [t.removeprefix(gap.CUSTOM) for t in new], "muted": muted,
                          "requests_allowed": _allowed(conn), "words": _words_sent()[0]}, indent=1))
        return
    print("added to your watchlist: " + ", ".join(safe(t.removeprefix(gap.CUSTOM)) for t in new) if new else
          "all of them were on your watchlist already")
    print("from now on only the topics on your watchlist are searched, not those of the skills you have "
          f"(`{_P()} config set watch.from_skills on` changes that)")
    if muted:
        start = [f"watch unmute {shlex.quote(t)}" for t in muted] if _allowed(conn) else [
            f"suggest --add {shlex.quote(', '.join(muted))} --allow-network"]
        print("not searched: these are muted, because you did not say yes to requests for them. To start: "
              + ", ".join(f"`{_P()} {x}`" for x in start))
    words, said = _words_sent()
    if not (allowed := _allowed(conn)):
        print("nothing is searched yet: requests to skills.sh and GitHub are not allowed")
    elif words:
        print(f"allowed: a digest sends these words to {_services(allowed)}: {said}")
        print(f"look now: `{_P()} digest`")


def cmd_suggest(a: argparse.Namespace) -> int:
    """Propose topics. Adds only what `--add` names or what the user picks and confirms at the terminal."""
    try:
        if a.add is not None:
            if a.projects or a.words is not None:
                raise ValueError("--add takes the topics you approved; do not combine it with --projects or --words")
            topics = suggest.pick(a.add, []) if a.add.strip(" ,") else []
            if not topics:
                raise ValueError("--add needs at least one topic, e.g. --add \"docker, excel\"")
            _approved(topics, a.allow_network, a.json)
            return 0
        if a.words is not None:
            if a.projects or a.allow_network:
                raise ValueError("--words only tells; use it alone")
            topics = suggest.pick(a.words, []) if a.words.strip(" ,") else []
            (words, said), allowed = _words_sent([gap.category_id(x) for x in topics]), _allowed(db.connect())
            _print({"words": words, "requests_allowed": allowed}, a.json,
                   "with these topics on your watchlist a digest would send these words to skills.sh and GitHub's "
                   f"search: {said}\nnothing was added or sent; requests are "
                   + (f"already allowed to {_services(allowed)}" if allowed else "not allowed"))
            return 0
        if a.allow_network:
            raise ValueError("--allow-network belongs to --add: first see and approve the topics")
        talk = sys.stdin.isatty() and sys.stdout.isatty() and not a.json
        named = list(a.projects)
        if talk and not named:
            print("Topics are proposed from the skills you have. A look at your projects can add more: it reads file "
                  "names and lists of packages, stays on this computer and is not stored.")
            folders = _again("Folder with your projects (Enter = do not look): ",
                             lambda x: [suggest.project_folder(x)] if x else [])
        else:
            folders = [suggest.project_folder(x) for x in named]
        in_projects, notes = suggest.from_projects(folders) if folders else ({}, [])
        have = config.interests()
        every = suggest.merge(suggest.from_skills(inventory.scan()), in_projects)
        offered = [p for p in every if gap.category_id(p.topic) not in have]
        offered, weaker = offered[:suggest.MOST], offered[suggest.MOST:]
        ready = shlex.quote(", ".join(p.topic for p in offered))
        lines = [f"SkillMatchup suggest - {len(offered)} topic(s) proposed, nothing added"]
        for i, p in enumerate(offered, 1):
            lines += [f"{i:3d}. {p.topic}", *(f"       {e}" for e in p.evidence)]
        if weaker:
            lines.append("also seen, with less evidence: " + ", ".join(p.topic for p in weaker))
        if have:
            lines.append("already on your watchlist: " + ", ".join(safe(x.removeprefix(gap.CUSTOM)) for x in have))
        lines += [f"note: {x}" for x in notes]
        lines.append("your projects: looked at on this computer only; nothing about them was stored" if folders else
                     f"your projects: not looked at (`{_P()} suggest --projects <folder>` does, on this computer only)")
        if not talk:
            lines.append(f"to approve, name the topics you want, also your own words: `{_P()} suggest --add {ready}`"
                         if offered else f"add a topic of your own: `{_P()} watch add \"your topic\"`")
            _print({"proposed": [p.as_dict() for p in offered + weaker], "added": [],
                    "already": [x.removeprefix(gap.CUSTOM) for x in have], "projects_looked_at": bool(folders),
                    "notes": notes}, a.json, "\n".join(lines))
            return 0
        print("\n".join(lines))
        chosen = _again("Which ones? Numbers, `all`, or your own words, with commas between them (Enter = none): ",
                        lambda x: suggest.pick(x, offered))
        if not chosen:
            print("nothing added")
            return 0
        print("your list: " + ", ".join(safe(c.removeprefix(gap.CUSTOM)) for c in chosen))
        if not _ask("Add these to your watchlist? [y/N] "):
            print("nothing added")
            return 1
        print(f"a search for your whole watchlist sends these words: {_words_sent(chosen)[1]}")  # all of them (S13-1)
        network = _ask("Let a digest send these words to skills.sh and GitHub's search? [y/N] ")
        _approved([c.removeprefix(gap.CUSTOM) for c in chosen], network)
    except ValueError as e:
        print(f"error: {_esc(e)}", file=sys.stderr)
        return 2
    return 0


def _again(prompt: str, read: Callable[[str], list[_T]]) -> list[_T]:
    """Ask; after an answer that cannot be used say why and ask again, three times in all."""
    for left in (2, 1, 0):
        try:
            return read(_line(prompt))
        except ValueError as e:
            if not left:
                raise
            print(f"{_esc(e)}; try again")
    return []


def _line(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def cmd_config(a: argparse.Namespace) -> int:
    if a.action == "list":
        rows = {k: config.get(k) for k in config.KEYS}
        _print(rows, a.json, "\n".join(f"{k:22s} {safe(config._as_text(v)) or '-':24s} {config.KEYS[k][2]}"
                                       for k, v in rows.items()))
        return 0
    if not a.key or (a.action == "set" and a.value is None):
        print(f"usage: {_P()} config set <key> <value> | unset <key> | list", file=sys.stderr)
        return 2
    try:
        if a.action == "set":
            print(f"{a.key} = {safe(config._as_text(config.set_value(a.key, a.value)))}")
            ch = a.key.split(".")[0]
            if ch in ("webhook", "email") and config.get(f"{ch}.enabled") and (need := config.missing(ch)):
                print(f"note: nothing is sent yet; still missing: {', '.join(need)}")
            if ch == "notify" and (spec := watch.installed_spec()):
                print("\n".join(x for x in _watch_notes(spec) if "quiet hours" in x), end="")
        else:
            config.unset(a.key)
            print(f"{a.key} = {safe(config._as_text(config.get(a.key)))} (default)")
    except config.ConfigError as e:
        print(f"error: {_esc(e)}", file=sys.stderr)
        return 2
    return 0


def cmd_auth(a: argparse.Namespace) -> int:
    """Which GitHub login is in use, never the token itself."""
    tok, where = login.find()
    out: dict[str, Any] = {"mode": login.mode(), "signed_in": bool(tok), "source": where if tok else None,
                           "reason": None if tok else where}
    text = [f"GitHub login: {where}" if tok else f"GitHub login: none ({where}); everything works without one",
            f"setting: github.login = {login.mode()}"]
    if a.check:
        conn = db.connect()
        try:
            d = netguard.get_json(conn, "https://api.github.com/rate_limit", ttl=0,
                                  ask=lambda s, u: bool(a.yes))
        except netguard.ConsentRequired:
            print(f"error: this asks api.github.com for your limits; run `{_P()} auth --check --yes` "
                  "(remembered: it also allows searches on GitHub)", file=sys.stderr)
            return 3
        except netguard.NetError as e:
            print(f"error: {safe(str(e))}", file=sys.stderr)
            return 2
        core = ((d.get("resources") or {}) if isinstance(d, dict) else {}).get("core") or {}
        signed = bool(login.token())  # GitHub may just have refused it
        out.update(accepted=signed, limit=core.get("limit"), remaining=core.get("remaining"))
        if tok and not signed:
            text.append("GitHub refused this login; SkillMatchup goes on without it")
        text.append(f"GitHub allows {core.get('limit')} requests an hour, {core.get('remaining')} left")
    if not tok and login.mode() == "off":
        text.append(f"to use one: `{_P()} config set github.login env` (GITHUB_TOKEN) or `... gh`")
    elif not tok and (name := next((n for n in login.ENV if n in where), "")) and not where.startswith("no "):
        text.append(f"for 5,000 requests an hour instead of 60: replace {name}, or unset it")
    elif not tok and login.mode() == "gh":
        text.append("for 5,000 requests an hour instead of 60: `gh auth login`, or set GITHUB_TOKEN")
    elif not tok:
        text.append(f"for 5,000 requests an hour instead of 60: `{_P()} config set github.login gh` (after "
                    "`gh auth login`), or set GITHUB_TOKEN; a token without any permission is enough")
    text.append("the token is sent to api.github.com only and never stored, logged or shown")
    _print(out, a.json, "\n".join(text))
    return 0


def cmd_scan(a: argparse.Namespace) -> int:
    if a.self_:
        f = security.scan_dir(Path(gate.ROOT), security.SECRET_RULES, skip=security.SELF_SKIP)
    else:
        if not Path(a.path).exists():  # battery B5-9
            print(f"error: path not found: {safe(a.path)}", file=sys.stderr)
            return 2
        f = security.scan_dir(Path(a.path))
    _print([x.as_dict() for x in f], a.json,
           "\n".join(f"[{x.severity}] {x.rule} {safe(str(x.file))}:{x.line} {x.excerpt!r}" for x in f)
           + f"\nADVISORY static scan (heuristic - 0 findings does NOT mean safe): {security.summary(f)} "
             f"blocked={security.blocked(f)}")
    return 2 if security.blocked(f) else 0


def _exe(path: str | None) -> str | None:
    """--claude may be relative: runs start in a temp work dir, so resolve it now (battery B4-13)."""
    if path is None:
        return None
    import shutil as _sh
    found = _sh.which(path) if os.sep not in path else (str(Path(path).resolve()) if Path(path).is_file() else None)
    if found is None:
        raise netguard.NetError(f"--claude {path!r}: no such executable")
    return found


def _current_label(run_dir: Path, given: str | None) -> tuple[str, str]:
    """Which contestant is the installed skill: as given, else the only one that is installed (audit P9-C-5)."""
    cs = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))["contestants"]
    labels = [str(c["label"]) for c in cs]
    if given is None:
        here = {s.tree_hash for s in inventory.scan()}
        mine = [str(c["label"]) for c in cs if c.get("tree_hash") in here]
        given = "current_xlsx" if "current_xlsx" in labels else mine[0] if len(mine) == 1 else None
    if given in labels:
        return str(given), ""
    return "", (f"which one is your installed skill? Add --current <label>; this run has: "
                f"{', '.join(safe(x) for x in labels)}")


def cmd_eval(a: argparse.Namespace) -> int:
    run_dir = Path(a.run_dir)
    if a.action == "report":
        if not (run_dir / "meta.json").is_file():  # audit P8-L2-1: a clear stop, not a traceback
            print(f"no eval run in {invoke.safe(str(run_dir))}: run the `eval run` line first (it asks for consent; "
                  "pass --yes to give it)", file=sys.stderr)
            return 2
        if not (run_dir / "results.json").is_file():  # battery B4-8
            print(f"the eval run in {safe(str(run_dir))} did not finish (no results.json): nothing to report from "
                  "partial data - re-run the `eval run` line", file=sys.stderr)
            return 2
        kept0 = reportmod.static(run_dir)
        gone = [c["label"] for c in json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))["contestants"]
                if (kept0.get(c["label"]) or {}).get("tree_hash", "") != c.get("tree_hash")  # audit A9-V-5
                and not os.path.isfile(Path(os.path.expandvars(c["skill_dir"])).expanduser() / "SKILL.md")]
        if gone:  # the report re-reads the evaluated skills to confirm they are the versions scored (battery B5-3)
            print(f"cannot build a report: the evaluated skill folder(s) of {', '.join(safe(g) for g in gone)} are "
                  "not on this machine any more (a report re-checks the exact evaluated versions). The recorded "
                  f"scores are still available: `{_P()} eval replay --run-dir {shlex.quote(str(run_dir))}`",
                  file=sys.stderr)
            return 2
        a.current, why = _current_label(run_dir, a.current)
        if why:
            print(why, file=sys.stderr)
            return 2
        facts = json.loads(Path(a.facts).read_text(encoding="utf-8")) if a.facts else {}
        facts = _facts_from_candidates(db.connect(), run_dir, facts)  # unknown stays unknown (n/a), never 0
        ran = json.loads((run_dir / "meta.json").read_text(encoding="utf-8")).get("tasks") or []
        if a.category and not digest.same_tasks(a.category, suites.category_of(ran)):  # audit Q9-J-1
            print(f"refused: this run holds {suites.category_of(ran)} tasks, which say nothing about "
                  f"{safe(a.category)} skills; leave --category out", file=sys.stderr)
            return 2
        r = reportmod.build(run_dir, a.category or suites.category_of(ran), facts, a.current, dt.date.today())
        lost = [k for k, c in r["contestants"].items() if c["changed_since_eval"]]
        try:
            was = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))["contestants"].values()
            keep = lost and not any(c["changed_since_eval"] for c in was)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            keep = False
        if keep:  # a run of an earlier version, which kept no measurements (audits S9-V-3, A9-V-2, Q9-V-2)
            print(f"no new report: the files of {', '.join(safe(x) for x in lost)} changed since this run, and it was "
                  f"made by a version that did not keep what they were. The report made before that stays: "
                  f"{safe(str(run_dir / 'REPORT.md'))}. Run the eval again for the skills you have now",
                  file=sys.stderr)
            return 2
        said = [d for d in digest.load_decisions() if d["decision"] == "REPLACE" and not d.get("lost")]
        (run_dir / "report.json").write_text(json.dumps(r, indent=1, default=str), encoding="utf-8")
        (run_dir / "REPORT.md").write_text(reportmod.markdown(r), encoding="utf-8")
        kept = digest.record_decisions(r["decisions"], str(run_dir / "report.json"))
        conn = db.connect()
        conn.execute("DELETE FROM eval_runs WHERE run_id=?", (run_dir.name,))  # idempotent index of the JSON records
        conn.executemany(
            """INSERT INTO eval_runs(run_id, skill_ref, task_id, trial, passed, total, failures_json, tokens, seconds,
               status, output_sha256) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            [(run_dir.name, x["skill"], x["task"], x["trial"], x["passed"], x["total"],
              json.dumps([c["name"] for c in x["checks"] if not c["ok"]]), x["tokens"], x["seconds"], x["status"],
              x.get("output_sha256")) for x in json.loads((run_dir / "results.json").read_text(encoding="utf-8"))])
        conn.commit()
        print(reportmod.markdown(r, _P()))
        if r["changed_after_eval"]:
            print(f"note: the files of {', '.join(safe(x) for x in r['changed_after_eval'])} changed since this run; "
                  "this report is about the versions that ran. Run the eval again for the ones you have now")
        print(f"({len(r['decisions']) - len(kept)} decisions recorded in {db.home() / 'decisions.json'} for the "
              "change-only digest)")
        for newer in kept:  # audit Q9-F-1
            if newer.get("unanswered"):  # audits A9-Y-2, P9-Z-2
                print(f"note: this run says nothing about the skills, so the earlier eval of the same two versions "
                      f"still counts ({safe(str(newer.get('decision')))}, {safe(str(newer.get('report')))}): "
                      "run the eval again")
                continue
            print(f"note: a newer eval of the same two versions says {safe(str(newer.get('decision')))} for "
                  f"{safe(str(newer.get('candidate')))}; " + (
                      "its report is gone, but this older run is not the last word: run the eval again"
                      if newer.get("lost") or newer.get("settled") else "that one still counts, not this older run"))
        now, here = digest.load_decisions(), {s.tree_hash: s for s in inventory.scan()}
        digest.note_sources(conn, inventory.scan())  # the versions it is about (audit Q9-P-2)

        from .check import EVAL_SUITES

        def pair(d: dict[str, Any]) -> tuple[Any, ...]:
            return (*sorted((d.get("current_hash") or "", d.get("candidate_hash") or "")),
                    EVAL_SUITES.get(d["category"], d["category"]))

        def says_so(n: dict[str, Any], d: dict[str, Any]) -> bool:
            return n["decision"] == "REPLACE" and n.get("current_hash") == d.get("current_hash")
        for d in said:  # audit Q9-H-2
            over = [n for n in now if pair(n) == pair(d)]
            if any(says_so(n, d) for n in over):
                continue
            if d["report"] == os.path.abspath(run_dir / "report.json") and all(
                    n.get("current_hash") != d.get("current_hash") for n in over):  # none, or seen from the other side
                print(f"note: this report took the place of the one that said REPLACE {safe(str(d['current']))} with "
                      f"{safe(str(d['candidate']))}; `check` shows that again after `eval report --run-dir "
                      f"{shlex.quote(str(run_dir))} --current {shlex.quote(str(d['current']))}`")  # audit Q9-J-2
            elif over and all(pair(d)):
                new = over[0]
                swapped = new.get("current_hash") != d.get("current_hash")
                other = " the other way round" if swapped else ""
                if swapped and new["decision"] == "KEEP":  # it may even agree (audit Q9-M-3)
                    other = (f" for the two the other way round (nothing against {safe(str(d['candidate']))}; to get a "
                             "REPLACE again, run the eval with the skill you want to replace as `--current`)")
                print(f"note: an earlier eval of the same two versions said REPLACE ({safe(str(d['report']))}); this "
                      f"newer one says {safe(new['decision'])}{other}, and the newest counts. If it ran easier tasks "
                      "(Excel: --suite base), run the harder ones again (--suite hard)")
        for d in now:  # audit Q9-H-3
            mine = here.get(str(d.get("current_hash")))
            cats = discovery.topics_of([mine]) if mine else []
            if d["decision"] != "REPLACE" or d.get("report") != os.path.abspath(run_dir / "report.json"):
                continue
            if d.get("superseded"):  # audit Q9-X-4
                print(f"note: `check` will not use this REPLACE: a newer version of {safe(str(d['candidate']))} was "
                      "evaluated since, and that result counts")
            elif not mine:  # audit Q9-I-2
                print(f"note: `check` will not use this REPLACE: the version of {safe(str(d['current']))} that was "
                      "evaluated is not installed here")
            elif cats and not any(digest.same_tasks(d["category"], c) for c in cats):
                print(f"note: `check` will not use this REPLACE: by its name {safe(mine.name)} is a "
                      f"{' / '.join(cats)} skill, and these were {safe(d['category'])} tasks")
        return 0
    if a.action == "replay":
        if not (run_dir / "meta.json").is_file():
            print(f"no eval run in {safe(str(run_dir))} (no meta.json)", file=sys.stderr)
            return 2
        if not (run_dir / "results.json").is_file():  # battery B4-8
            print(f"the eval run in {safe(str(run_dir))} did not finish (no results.json): nothing to replay - "
                  "re-run the `eval run` line", file=sys.stderr)
            return 2
        meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
        cs = [harness.Contestant(c["label"], None, c["source_url"]) for c in meta["contestants"]]
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            suite = [tasks.by_id(t) for t in meta["tasks"]] if meta.get("tasks") else None  # hard suite too (A3)
            recs = harness.run_matrix(cs, runners.ReplayRunner(run_dir), Path(td), trials=meta["trials"],
                                      tasks=suite)
        print(json.dumps({k: v["correctness_mean"] for k, v in harness.summarise(recs, suite).items()}, indent=1))
        return 0
    # run
    if (run_dir / "results.json").exists():  # audit Q9-E-1
        print(f"refused: {safe(str(run_dir))} already holds an eval run; choose a new --run-dir (its report is the "
              "evidence for what `check` says)", file=sys.stderr)
        return 2
    import unicodedata
    labels = [unicodedata.normalize("NFC", x.partition("=")[0]).casefold() for x in a.skill]
    if odd := next((x for x in labels if not re.fullmatch(r"\w[\w. +@-]*", x)), None):  # they name folders (Q9-G-4)
        print(f"error: --skill {safe(odd)}: use letters, digits, '-', '_' and '.' for a label", file=sys.stderr)
        return 2
    if own := next((x for x in labels if x == "scans" or x.endswith((".json", ".md"))), None):  # audit Q9-H-5
        print(f"error: --skill {safe(own)}: the run writes files with such names; choose another label",
              file=sys.stderr)
        return 2
    if twice := sorted({x for x in labels if labels.count(x) > 1}):  # audit Q9-F-2
        print(f"error: --skill {safe(twice[0])}: every skill needs its own label (upper/lower case does not count)",
              file=sys.stderr)
        return 2
    cs = []
    have = {os.path.realpath(s.path) for s in inventory.scan()}
    for spec in a.skill:
        label, _, path = spec.partition("=")
        # zsh leaves the ~ of `label=~/x` alone (audit P9-U-1); absolute: found from another folder too (P9-W-2)
        p = Path(os.path.abspath(os.path.expanduser(path)))
        if not (p / "SKILL.md").is_file():  # P8-B-3: say so, not "BLOCKED by the scan"
            print(f"error: --skill {safe(label)}: not a skill folder (path not found, or no SKILL.md): "
                  f"{safe(path)}", file=sys.stderr)
            return 2
        if os.path.realpath(p) not in have and (why := trust.incomplete(p)):  # an installed copy is judged as it is
            print(f"REFUSED {safe(label)}: {why}", file=sys.stderr)
            return 2
        f = security.scan_dir(p)
        if security.blocked(f):
            print(f"BLOCKED {label}: advisory scan {security.summary(f)} - not evaluated", file=sys.stderr)
            return 2
        try:  # links / special files are refused before anything runs, not scored as failures (loop-6 P3-1)
            runners.check_skill_tree(p)
        except runners.UnsafeSkill as e:
            print(f"REFUSED {label}: {safe(str(e))} - remove it (or copy the skill without links); not evaluated",
                  file=sys.stderr)
            return 2
        if same := next((c.label for c in cs if c.skill_dir and frontmatter.tree_hash(c.skill_dir) ==
                         frontmatter.tree_hash(p)), None):  # audit Q9-K-2
            print(f"error: {safe(same)} and {safe(label)} are the same skill version: there is nothing to compare",
                  file=sys.stderr)
            return 2
        cs.append(harness.Contestant(label, p, str(p)))
    conn0 = db.connect()
    given = {k: v for k, _, v in (x.partition("=") for x in a.source or [])}
    for k, v in given.items():
        if not v.startswith("https://") or k not in {c.label for c in cs}:
            print(f"--source {k}=...: needs a --skill label and an https:// URL", file=sys.stderr)
            return 2
    # record each contestant's real https upstream (what `trust add --source` needs), never only its local path
    cs = [harness.Contestant(c.label, c.skill_dir, given.get(c.label) or (
        provenance.https_source(conn0, c.skill_dir) if c.skill_dir else None) or c.source_url) for c in cs]
    pinned = {c.label: trust.lookup(conn0, c.skill_dir) for c in cs if c.skill_dir is not None}
    try:
        mode = runners.choose_mode(bool(cs) and all(pinned.values()))
    except trust.TrustError as e:
        print(str(e), file=sys.stderr)
        for c in cs:
            if c.skill_dir is not None and not pinned.get(c.label):
                print(f"  {c.label}: " + trust.untrusted_message(c.skill_dir, "live eval", conn0),
                      file=sys.stderr)
        return 2
    print(f"mode: {mode}" + (" (every command the agent runs is inside the OS sandbox: no network, no home, empty "
                             "env, writes only in its temp work dir)" if mode == "sandbox" else
                             " (NOT sandboxed - allowed only because every skill is pinned by you)"), file=sys.stderr)
    suite = suites.SUITES[a.suite]
    n_tasks = len(suite)
    print(f"NOTICE: runs `claude -p` ({a.model}) {len(cs) * a.trials * n_tasks} times in temp dirs and uses your "
          f"Claude plan. The FULL contents of these skills ({', '.join(c.label for c in cs)}) and the task fixture "
          "files are sent to Anthropic as part of each prompt.", file=sys.stderr)
    from . import sandbox
    if a.suite in suites.NEED_SANDBOX and not sandbox.available():  # audit P11-D-1
        print(f"WARNING: no decision is possible here. The {a.suite} tasks are graded by running the code Claude "
              "writes, which SkillMatchup does only in the macOS sandbox: the result will be INCONCLUSIVE, and the "
              "runs still use your plan.", file=sys.stderr)
    # asked for every eval: other skills, and your plan is used again (audit P11-C-1)
    if not (a.yes or (sys.stdin.isatty() and _ask("Send these skills to Anthropic via claude -p? [y/N] "))):
        print("aborted: consent required (pass --yes to give it for this eval)", file=sys.stderr)
        return 3
    recs = harness.run_matrix(cs, runners.ClaudeCliRunner(model=a.model, mode=mode, exe=_exe(a.claude)), run_dir,
                              trials=a.trials, workers=a.workers, tasks=suite)
    summ = harness.summarise(recs, suite)
    print(json.dumps({k: v["correctness_mean"] for k, v in summ.items()}, indent=1))
    for k, v in summ.items():  # runs that were NOT scored are never silent (product loop-6 P4-2)
        if v["refused"] or v["env_blocked"] or v["no_answer"]:
            print(f"NOT SCORED {k}: {v['refused']} refused, {v['env_blocked']} sandbox-blocked, {v['no_answer']} "
                  f"without an answer from claude (failed or timed out) of {v['runs']} runs "
                  "(excluded from correctness; any decision is INCONCLUSIVE)", file=sys.stderr)
    return 0


def cmd_trust(a: argparse.Namespace) -> int:
    conn = db.connect()
    if a.action == "list":
        ps = trust.pins(conn)
        _print([p.__dict__ for p in ps], a.json, "\n".join(
            f"{safe(p.skill_name):30s} {p.tree_hash[:16]}  {safe(p.source_url)}"
            + (f" @ {p.commit_sha[:12]}" if p.commit_sha else "") + f"  (pinned {p.added_at})" for p in ps)
            or "no pinned skills (everything is untrusted)")
        return 0
    if not a.path or not a.source:
        print(f"usage: {_P()} trust add <skill dir> --source <https URL> [--commit <40-hex sha>] [--yes]",
              file=sys.stderr)
        return 2
    if not (Path(os.path.expanduser(a.path)) / "SKILL.md").is_file():  # before any listing, scan or prompt (P8-B-3)
        print(f"error: not a skill folder (path not found, or no SKILL.md): {safe(a.path)}", file=sys.stderr)
        return 2
    d = Path(a.path)
    if a.action == "add" and (bad := invoke.unsafe_names(d)):  # refuse before showing a spoofable file list
        print("refused: names with control/invisible, blank-padded or non-ASCII characters could hide files from "
              "your review - rename them "
              f"first: {', '.join(bad[:5])}", file=sys.stderr)
        return 2
    if why := trust.incomplete(d):  # before the listing: it would look complete (audit P9-A-1)
        print(f"refused: nothing pinned: {why}", file=sys.stderr)
        return 2
    listed = frontmatter.tree_hash(d) if (d / "SKILL.md").is_file() else None  # what you are about to review
    import re as _re
    if a.action == "add" and (not _re.match(r"(https://|installed:|local:)", a.source)
                              or (a.commit is not None and not _re.fullmatch(r"[0-9a-f]{40}", a.commit))):
        print("refused: --source must be an https:// URL (or installed:/local:) and --commit a full 40-hex SHA "
              "- checked before the review listing", file=sys.stderr)  # battery B5-9
        return 2
    if a.commit and (now := discovery.stored_commit(conn, d)) and now != a.commit:  # audit P10-F-4
        print(f"refused: nothing pinned: SkillMatchup read this skill again since; the folder now holds commit {now}, "
              f"not the one you name. `{_P()} check` or the newest digest has the commands for it", file=sys.stderr)
        return 2
    files = sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file())
    f = security.scan_dir(d)
    print(f"About to TRUST {safe(str(d))} ({len(files)} files, every one can carry code):", file=sys.stderr)
    for x in files:
        print(f"  - {safe(x)}", file=sys.stderr)
    print(f"advisory static scan (0 findings does NOT mean safe): {security.summary(f)}", file=sys.stderr)
    if not a.yes and not sys.stdin.isatty():  # battery B5-9: say why
        print("aborted; nothing pinned: no terminal to ask you - after reviewing every file, re-run with --yes",
              file=sys.stderr)
        return 1
    if not a.yes and not _ask("Have you reviewed every file? Pin this exact content? [y/N] "):
        print("aborted; nothing pinned", file=sys.stderr)
        return 1
    try:
        pin = trust.add(conn, d, a.source, a.commit, expected_tree=listed)
    except trust.TrustError as e:
        print(f"refused: {_esc(e)}", file=sys.stderr)
        return 2
    digest.note_sources(conn, inventory.scan())  # it may be an installed one (audit A9-N-5)
    print(f"pinned {safe(pin.skill_name)} tree {pin.tree_hash} from {safe(pin.source_url)}"
          + (f" @ {pin.commit_sha}" if pin.commit_sha else "") + " - any byte change voids this pin")
    return 0


def cmd_hygiene(a: argparse.Namespace) -> int:
    items = inventory.scan()
    usage = inventory.usage_from_transcripts()
    conn = db.connect()
    inventory.store_usage(conn, usage)
    now = dt.datetime.now(dt.UTC)
    rep: dict[str, Any] = {"generated": now.isoformat(), "skills": len(items),
           "duplicates": [g.__dict__ for g in hygiene.duplicates(items)],
           "unused_90d": hygiene.unused(items, usage, now),
           "token_budget": hygiene.token_budget(items)}
    tb = rep["token_budget"]
    by_root = ", ".join(f"{k} ~{v}" for k, v in sorted(tb["always_loaded_desc_tokens_by_root"].items()))
    text = [f"{rep['skills']} skills ({tb['unique_skills']} unique). Always-loaded description tokens per app/root "
            f"(estimate, identical copies counted once): {by_root}. "
            f"Bodies total (unique skills): ~{tb['total_body_tokens_est']} tokens.",
            f"Duplicates: {len(rep['duplicates'])}"]
    text += [f"  [{g['kind']}] " + " | ".join(safe(str(m)) for m in g["members"]) for g in rep["duplicates"]]
    cov = usage.get("__coverage__", {})
    rep["usage_coverage"] = cov
    covered = hygiene.window_covered(usage, now)
    rep["unused_determinable"] = covered
    src = (f"{cov.get('files', 0)} local transcript files in {len(cov.get('dirs', []))} locations, "
           f"{cov.get('skill_calls', 0)} skill invocations, earliest {cov.get('earliest') or 'n/a'}"
           + (f"; {cov['unreadable_dirs']} folders unreadable (e.g. path too long), not counted"
              if cov.get("unreadable_dirs") else ""))
    if not covered:
        days = 0
        if cov.get("earliest"):
            days = (now - dt.datetime.fromisoformat(str(cov["earliest"]).replace("Z", "+00:00"))).days
        text.append(f"Unused > 90 days: cannot determine - transcripts cover only {days} days ({src}).")
        text.append(f"Not seen in the last {days} days: {len(rep['unused_90d'])} (absence of evidence, not proof)")
        text += [f"  {safe(str(u['name'])):40s} {u['last_used'] or 'not seen'}" for u in rep["unused_90d"]]
    else:
        low = any(u["confidence"] == "low" for u in rep["unused_90d"])
        text.append(f"Unused > 90 days: {len(rep['unused_90d'])}  ({'LOW CONFIDENCE: ' if low else ''}{src})")
        text += [f"  {safe(str(u['name'])):40s} {u['last_used'] or 'never seen'}" for u in rep["unused_90d"]]
    text.append("Roots: " + "; ".join(f"{r['root']}={'scanned' if r['scanned'] else 'not found'}"
                                      for r in inventory.roots_report()))
    text.append("Nothing was changed. SkillMatchup never deletes skills.")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    _print(rep, a.json, "\n".join(text))
    return 0


def cmd_plan(a: argparse.Namespace) -> int:
    conn = db.connect()
    if a.report:
        ev = applymod.evidence_from_report(Path(a.report), a.candidate_label)
        decision, reason, url, category = ev["decision"], ev["reason"], ev["url"], ev["category"]
    else:
        if not (a.manual_decision and a.reason and a.url and a.category):
            print("plan needs --report <run>/report.json --candidate-label X (evidence-backed), or a MANUAL "
                  "OVERRIDE with --manual-decision --reason --url --category", file=sys.stderr)
            return 2
        ev, decision, reason, url, category = None, a.manual_decision, a.reason, a.url, a.category
    p = applymod.make_plan(conn, category=category, decision=decision, reason=reason,
                           candidate_dir=Path(a.candidate), candidate_url=url, target_root=Path(a.target_root),
                           current_dir=Path(a.current) if a.current else None, skill_name=a.name, evidence=ev)
    _print({"plan_id": p.plan_id, **p.data}, a.json, p.text())
    return 0


def cmd_apply(a: argparse.Namespace) -> int:
    conn = db.connect()
    plan, applied = applymod.load_plan(conn, a.plan_id)
    started = conn.execute("SELECT MAX(rolled_back_at) FROM journal WHERE plan_id=?", (a.plan_id,)).fetchone()
    if applied or (started and started[0]):  # refuse BEFORE showing or asking (audit P8-D-2)
        back = f", rolled back at {started[0]}" if started and started[0] else ""
        print(f"refused: plan {a.plan_id} was already applied{f' at {applied}' if applied else ''}{back}; a plan "
              "applies once - make a new one with `retire` / `plan`", file=sys.stderr)
        return 2
    if plan.data.get("kind") == "retire":  # quarantine only: nothing is installed, so no trust question
        print(plan.text(header="about to apply"))
        if not a.yes and not (sys.stdin.isatty() and _ask("Move this skill to quarantine? [y/N] ")):
            print(_why_aborted(), file=sys.stderr)
            return 1
        items = inventory.scan()
        digest.note_sources(conn, items)
        digest.keep_note(conn, items, Path(plan.data["current"]["path"]), Path(plan.data["quarantine_path"]))
        for m in applymod.apply(conn, a.plan_id):
            print(_esc(m))
        return 0
    cand = Path(plan.data["candidate"]["local_dir"])
    live_pin = trust.lookup(conn, cand)
    plan.data["candidate"]["trusted"] = live_pin.__dict__ if live_pin else None  # show trust as it is NOW
    if live_pin is None:  # deny before asking: nothing to confirm for an untrusted candidate
        print(_esc(trust.untrusted_message(cand, "apply", conn, str(plan.data["candidate"].get("url") or ""))),
              file=sys.stderr)
        return 2
    # refuse missing override flags BEFORE asking for confirmation (product loop-6 P2-3)
    if plan.data.get("evidence") is None and not a.accept_manual_override:
        print("refused: this plan is a MANUAL OVERRIDE (no eval/gap evidence); re-run as "
              f"`{_P()} apply {a.plan_id} --accept-manual-override` if you really mean it", file=sys.stderr)
        return 2
    if plan.data["decision"] not in ("REPLACE", "INSTALL") and not a.accept_non_replace:
        print(f"refused: the plan's decision is {plan.data['decision']}, not REPLACE; nothing to apply "
              "(override with --accept-non-replace)", file=sys.stderr)
        return 2
    print(plan.text(header="about to apply", override=a.accept_non_replace))
    if not a.yes and not (sys.stdin.isatty() and _ask("Apply this plan? [y/N] ")):
        print(_why_aborted(), file=sys.stderr)
        return 1
    items = inventory.scan()
    inventory.store(conn, items)
    digest.note_sources(conn, items)  # before and after: what you replaced, and with what
    if plan.data.get("current"):
        digest.keep_note(conn, items, Path(plan.data["current"]["path"]), Path(plan.data["quarantine_path"]))
    try:
        msgs = applymod.apply(conn, a.plan_id, accept_non_replace=a.accept_non_replace,
                              accept_manual=a.accept_manual_override)
    except applymod.ApplyError as e:
        print(f"refused: {_esc(e)}", file=sys.stderr)
        return 2
    for m in msgs:
        print(_esc(m))
    digest.note_sources(conn, inventory.scan())
    return 0


def _ask_tri(prompt: str) -> bool | None:
    """True/False for an explicit answer; None on EOF/interrupt (no answer given)."""
    try:
        return input(prompt).strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        return None


def _ask(prompt: str) -> bool:
    try:
        return input(prompt).strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        return False


def cmd_check(a: argparse.Namespace) -> int:
    from . import check
    conn = db.connect()
    unread: list[Path] = []
    items = inventory.scan(unread=unread)
    inventory.store(conn, items)  # refreshes SkillMatchup's own inventory table only
    digest.note_sources(conn, items)
    usage = inventory.usage_from_transcripts()
    now = dt.datetime.now(dt.UTC)
    rep = check.analyse(conn, items, unused=check.unused_rows(items, usage, now),
                        unused_determinable=hygiene.window_covered(usage, now))
    rep.not_checked[:0] = inventory.said_unread(unread)
    _print(rep.as_dict(), a.json, check.render(rep))
    return 0


def cmd_retire(a: argparse.Namespace) -> int:
    target = Path(os.path.expanduser(a.path))
    root = inventory.app_managed_root(target)  # by containment: any spelling of an app's folder is refused
    if root:
        print(f"refused: {safe(str(target))} is managed by an app ({safe(str(root))}); disable or uninstall it in "
              "that app. "
              "SkillMatchup only moves skills you manage yourself.", file=sys.stderr)
        return 2
    p = applymod.make_retire_plan(db.connect(), target, a.reason)
    _print({"plan_id": p.plan_id, **p.data}, a.json, p.text())
    return 0


def cmd_rollback(a: argparse.Namespace) -> int:
    conn, before = db.connect(), {str(s.path): s.tree_hash for s in inventory.scan()}
    for m in applymod.rollback(conn, a.plan_id):
        print(_esc(m))
    items = inventory.scan()
    digest.forget_folders(conn, {str(s.path) for s in items if before.get(str(s.path)) != s.tree_hash})
    digest.note_sources(conn, items)
    return 0


LOCK_WAIT = 120.0  # a scheduled digest waits this long for an apply/rollback/digest that is running


def cmd_digest(a: argparse.Namespace) -> int:
    reason = ""
    if a.peek:
        if a.out or a.notify or a.scheduled or a.allow_upstream_check:
            print("error: --peek only shows; use it alone", file=sys.stderr)
            return 2
        a.offline = True
    if a.scheduled:  # started by the schedule: make up one missed run, never run twice for the same time
        reason = watch.begin()
        if not reason:
            return 0
    lock = applymod._Lock("digest")  # two digests at once could emit the same change twice (battery B4-7)
    end = time.monotonic() + (LOCK_WAIT if a.scheduled else 0)
    while True:
        try:
            lock.__enter__()
            break
        except applymod.ApplyError as e:
            if time.monotonic() >= end:
                if a.scheduled:  # not served: last_run stays, so the next start makes it up (audit A9-A-6)
                    watch.finish(last_digest=time.time(), reason=reason, changes=0, notification="none", skipped=[],
                                 error=str(e)[:500])
                raise
            time.sleep(2)
    try:
        if a.scheduled and not a.offline and netguard.has_consent(db.connect(), "github"):
            netguard.wait_online()  # a laptop that just woke up may not have its network back yet
        return _digest(a, reason)
    except Exception as e:
        if a.scheduled:  # last_run also moves: a broken state is not retried at every login
            watch.finish(last_run=time.time(), last_digest=time.time(), reason=reason, changes=0, notification="none",
                         skipped=[], error=f"{type(e).__name__}: {e}"[:500])
        raise
    finally:
        lock.__exit__()


def _digest(a: argparse.Namespace, reason: str = "") -> int:
    conn = db.connect()
    unread: list[Path] = []
    partly: list[Path] = []
    items = inventory.scan(unread=unread, partly=partly)
    items, old, unknown = digest.last_seen(conn, items, unread, partly if a.scheduled else [])
    if a.allow_upstream_check:
        print("NOTICE: digest now " + digest.PROVENANCE_NOTICE + " (remembered)", file=sys.stderr)
        netguard.grant(conn, f"github:{digest.PROVENANCE_PURPOSE}")
    digest.note_sources(conn, items)
    digest.renew_keys(conn)  # before anything is read again: they are about what is stored now
    digest.renew_decisions()
    skipped = inventory.said_unread(unread)
    if config.damaged():
        skipped.append(_no_topics())
    archived = digest.refresh_upstream(conn, items, offline=a.offline, skipped=skipped)
    if not a.offline and (wrong := login.problem()):
        skipped.append(wrong)
    skipped += digest.lost_reports(items) + digest.outdated_wins(conn, items)
    for t in digest.compared(items):  # what you have may have changed since the last comparison (audit A9-D-3)
        if not unknown:
            compare.refresh(conn, t, items)
    whole, found = [s for s in items if s.path not in {x.path for x in old}], {}  # type: tuple[Any, dict[str, Any]]
    told_part: dict[str, list[str]] = {}
    events = digest.deprecation_events(items, archived) + digest.security_events(whole, found) \
        + digest.partial_findings(conn, old, told_part) \
        + digest.redundant_events(items)
    own = digest.installed_upstreams(conn, items)
    remember: Any = lambda: None  # noqa: E731
    events += digest.better_events(digest.load_decisions(), items)
    if unknown:  # you may have one already (audit S9-Y-2)
        skipped.append("new candidates for your topics are held back until your own skills folder can be read: run "
                       f"`{_P()} digest` in a terminal once")
    else:
        try:
            found_new, remember = watchlist.news(conn, items, own, digest.load_decisions())
        except Exception as e:  # noqa: BLE001 - never hides the local findings (S10-A-4)
            found_new = []
            skipped.append(f"your watchlist could not be compared ({type(e).__name__})")
        try:
            events += watchlist.late(conn, items)
        except Exception as e:  # noqa: BLE001 - as above
            skipped.append(f"earlier finds could not be checked for copies ({type(e).__name__})")
        try:
            events += guard.events(conn, items)
        except Exception as e:  # noqa: BLE001 - as above
            skipped.append(f"publishers could not be checked for copies and fakes ({type(e).__name__})")
        mine, keys = config.interests(), {e.key for e in found_new}
        events += found_new + [e for e in watchlist.forgotten(digest.new_candidate_events(
            conn, None, own, topics=[t for t in digest.watched(items) if t not in mine], items=items))
            if e.key not in keys]
    events += digest.update_events(conn, items)
    digest.note_sources(conn, items)  # also what was read just now
    known = digest.told_in_part(conn, whole, found)
    if a.peek:  # nothing below: it is what makes something count as told (P13.5)
        shown = digest.shown(guard.annotate(
            conn, [e for e in digest.new_events(conn, events, record=False) if e.key not in known], items))
        shown = guard.with_origin(conn, shown, items)
        print(digest.render(shown) if shown else "nothing new in what is stored on this computer")
        for x in skipped:
            if "offline and not cached" not in x:
                print(f"not checked: {safe(x)}", file=sys.stderr)
        if any("offline and not cached" in x and " discovery" not in x for x in skipped):
            print("not every source of your skills was asked for newer versions yet: `check` names them",
                  file=sys.stderr)
        topics, known = digest.watched(items), discovery.known_topics(conn)
        if not topics:
            print(f"no topic is looked for: `{_P()} suggest` proposes some, `{_P()} watch list` shows yours",
                  file=sys.stderr)
        if never := [t.removeprefix(gap.CUSTOM) for t in topics if t not in known]:
            print(f"never searched: {safe(', '.join(never))}", file=sys.stderr)
        return 0
    digest.note_findings(conn, whole, found)
    digest.forget_baselines(conn, items)
    fresh = digest.new_events(conn, events, record=False)
    shown = guard.with_origin(conn, digest.shown(guard.annotate(
        conn, [e for e in fresh if e.key not in known], items)), items)
    out = Path(a.out).absolute() if a.out else None
    digest.write_digest(digest.render(shown), Path(a.out) if a.out else None)
    owed = watch.state().get("pending") if a.scheduled and a.notify else None  # an earlier run died before telling you
    n_owed = int(owed.get("n") or 1) if isinstance(owed, dict) else 0
    if a.scheduled and a.notify and shown:
        title, body = digest.notification(shown, out, n_owed)
        watch.note(pending={"title": title, "text": body, "n": len(shown) + n_owed})
    digest.note_told(conn, told_part)
    remember()
    watchlist.note_told(shown, fresh)
    digest.mark_emitted(conn, fresh)  # only after the digest was written (and before notifying: a notification
    told = "not requested"            # failure can never make the same changes re-append next run)
    if a.notify:  # one local notification, only when something changed and never in quiet hours
        told = digest.notify_result(shown, out, n_owed)
        if not shown and isinstance(owed, dict):
            told = digest.show(str(owed.get("title")), str(owed.get("text")))
        if a.scheduled and (shown or owed):
            watch.note(pending=None)
    sent = digest.send_out(shown) if a.notify else []  # optional email/webhook: off unless you configured them
    for m in sent:
        if not m.endswith(" sent"):
            print(safe(m), file=sys.stderr)
    if a.scheduled:
        now = time.time()
        told = "; ".join([told, *sent])
        watch.finish(last_run=now, last_digest=now, online=not a.offline, reason=reason, changes=len(shown), error="",
                     notification=told, skipped=skipped[:50],
                     **({"last_change": now, "last_change_notification": told} if shown else {}))
    # upstream-archive keys are kept when that check could not run, so they don't re-fire on the next good run
    live = {e.key for e in digest.new_candidate_events(conn, None, also_lower=True)}
    digest.prune_state(conn, events, also_live=live,
                       # told once, also when a search leaves it out for a day
                       keep_prefixes=("publisher:", "blocked:", "origin:",
                                      *(("deprecation:https://",) if skipped else ()),  # and findings in the unread
                                      *(f"security:{s.tree_hash}" for s in old)),
                       elsewhere=digest.seen_elsewhere(conn, live | {e.key for e in events}, items))
    if skipped:  # stdout stays silent when nothing changed; what could NOT be checked is said once per change
        note = "SkillMatchup digest: not everything could be checked:\n" + "\n".join(f"- {safe(x)}" for x in skipped)
        if digest.status_changed(note):
            print(note, file=sys.stderr)
            print(f"(status saved to {digest.write_status(note)})", file=sys.stderr)
    else:
        digest.clear_status()  # every check ran this time
    return 0


def _watch_notes(spec: watch.Spec) -> list[str]:
    """What this job will NOT do as it is set up (audits P9-A-2, P9-A-3, P9-A-6)."""
    out = []
    items = inventory.scan()
    if sys.platform == "darwin":  # a link into a folder of dotfiles, for example (audit A9-W-1)
        for d in ("Desktop", "Documents", "Downloads"):
            for n, p in inventory.default_roots():
                if not n.endswith("-project") and p.resolve().is_relative_to((Path.home() / d).resolve()):
                    out.append(f"note: {safe(str(p))} lies in ~/{d}, which macOS does not let background jobs read: "
                               "the job will not see those skills (its status says so). Move the folder, or run "
                               f"`{_P()} digest` in a terminal")
    if any(s.root in ("claude-project", "agents-project") for s in items):  # audit P9-F-3
        out.append("note: the job watches the skills of your user account, not the ones in this project folder; for "
                   f"those run `{_P()} digest` here")
    looks = digest.watched([s for s in items if not s.root.endswith("-project")])
    if spec.online and not looks and config.interests():  # audit P10-B-5
        out.append(f"note: there is nothing to look for: all your topics are muted or snoozed (`{_P()} watch list`)")
    elif spec.online and not looks and not config.from_skills():  # audit A13-4
        out.append("note: " + _no_topics())
    elif spec.online and not looks:  # audit P9-F-8
        out.append("note: there is nothing to look for yet: none of your skills fits a built-in topic. Save one first: "
                   f"`{_P()} watch add \"your topic\"`")
    if not spec.online:
        out.append("note: this job does not look for new or updated skills on the internet; it re-checks what is on "
                   "this computer. Add --online for that")
    else:
        conn = db.connect()
        lack = [x for x in ("skills.sh", "github") if not netguard.has_consent(conn, x)]
        if lack:
            out.append(f"note: you have not allowed requests to {' and '.join(lack)} yet, so nothing new can be found; "
                       + (f"run `{_P()} discover --mine --yes` once" if looks or not config.interests() else
                          f"add --allow-network to `{_P()} watch add <topic>`"))
    if config.get("notify.enabled") and digest.in_quiet_hours(config.get("notify.quiet_hours"), dt.time(*spec.hm)):
        out.append(f"note: {spec.at} is inside your quiet hours ({config.get('notify.quiet_hours')}), so this job will "
                   "never show a notification; `schedule --status` still says what changed")
    return out


def cmd_schedule(a: argparse.Namespace) -> int:
    if a.status:
        s = watch.status()
        _print(s, a.json, watch.status_text(s))
        return 0
    try:
        if a.uninstall or a.run_now:
            print(_esc("\n".join(watch.uninstall() if a.uninstall else watch.run_now())))
            return 2 if a.run_now and watch.state().get("error") else 0
        if a.daily and a.day:
            print("error: --day is for --weekly; a daily job runs every day", file=sys.stderr)
            return 2
        spec = watch.Spec("daily" if a.daily else "weekly", a.at, a.day or "mon", a.online)
        kind = "launchd" if a.launchd else watch.platform()
        if a.install and a.dir and kind == "launchd":  # a custom folder (tests, review): written only, not loaded
            print(f"wrote {_esc(watch.write_plist(spec, Path(os.path.expanduser(a.dir))))} (not loaded)")
            return 0
        if a.install:
            old = watch.installed_spec()
            print(_esc("\n".join([*watch.install(spec), *_watch_notes(spec)])))
            if old and old != spec:  # a bare `--install` means the defaults, not "as before" (audit P9-B-3)
                print(f"changed: it was {old.text()} (to go back: {_P()} {watch.install_command(old)})")
            print(f"see it: {_P()} schedule --status; try it now: {_P()} schedule --run-now; remove it: {_P()} "
                  "schedule --uninstall (also before you uninstall SkillMatchup itself)")
            return 0
    except watch.WatchError as e:
        print(f"refused: {_esc(e)}", file=sys.stderr)
        return 2
    flags = ("--daily" if a.daily else "--weekly") + (f" --at {a.at}" if a.at != "09:00" else "") + (
        f" --day {a.day}" if a.day not in (None, "mon") else "") + (" --online" if a.online else "")
    print(f"Change-only digest, {spec.text()}; silent unless something changed. Not installed.")
    print("\n".join(_esc(x) for x in _watch_notes(spec)))
    if kind == "cron":
        print("Run this to schedule it (not created automatically; cron does not make up missed runs):\n"
              + watch.cron_line(spec))
        return 0
    print(f"To install: {_P()} schedule --install {flags}")
    if kind == "launchd":
        at = watch.plist_path(Path(os.path.expanduser(a.dir)) if a.dir else None)
        print(f"It would write {at}:\n{watch.plist(spec)}")
    else:
        print(f"It would create the Task Scheduler task {watch.TASK}:\n{watch.task_xml(spec)}")
    return 0


def _installed_source_at(conn: Any, d: Path) -> str | None:
    """The one source rule (digest.installed_source) for the installed skill at `d`, if it is one."""
    from . import digest
    want = os.path.realpath(d)
    s = next((x for x in inventory.scan() if os.path.realpath(x.path) == want), None)
    return digest.installed_source(conn, s) if s is not None else None


def _facts_from_candidates(conn: Any, run_dir: Path, facts: dict[str, Any]) -> dict[str, Any]:
    """Fill repo facts for contestants not covered by --facts from what `discover` already stored locally. No
    network. A contestant matches a stored candidate by (1) its recorded source URL (canonical), (2) for an
    installed skill, its CURRENT confirmed upstream, or (3) identical normalised SKILL.md content - so the README
    flow (`eval run --skill label=<local dir>`) is matched too. Evidence links come from the stored rubric."""
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    rows = conn.execute("SELECT source_url, raw_url, stars, installs, pushed_at, license, norm_hash, rubric_json "
                        "FROM candidates").fetchall()
    out = dict(facts)
    for c in meta["contestants"]:
        if c["label"] in out:
            continue
        wants = {provenance.canonical(str(c.get("source_url") or ""))}
        nh = None
        d = Path(c["skill_dir"]) if c.get("skill_dir") else None
        if d is not None and os.path.isfile(d / "SKILL.md"):
            raw = (d / "SKILL.md").read_bytes()
            nh = frontmatter.sha256_bytes(frontmatter.normalise(raw.decode("utf-8", errors="replace")).encode())
            up = _installed_source_at(conn, d)
            if up:
                wants.add(provenance.canonical(up))
        for url, raw_url, stars, installs, pushed, lic, cand_nh, rj in rows:
            if provenance.canonical(url) in wants or (nh is not None and cand_nh == nh):
                comps = json.loads(rj or "{}").get("components", {})
                ev = {k: (comps.get(k) or {}).get("evidence", "") for k in ("maintenance", "popularity", "license")}
                out[c["label"]] = {"stars": stars, "installs": installs, "last_commit": pushed, "license": lic,
                                   "urls": {"repo": ev["popularity"] or url, "commits": ev["maintenance"],
                                            "license": ev["license"], "raw": raw_url or url}}
                break
    return out


def cmd_gate(a: argparse.Namespace) -> int:
    if a.online:
        print("NOTICE: --online runs pip-audit, which sends this project's package names and versions to PyPI's "
              "vulnerability service.", file=sys.stderr)
    res = gate.run(a.phase, online=a.online)
    if a.out:
        Path(a.out).write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1) if a.json else gate.human(res))
    return 0 if res["verdict"] == "PASS" else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="skillmatchup", description=__doc__)
    p.add_argument("--json", action="store_true", help="machine-readable JSON output (put it before the command)")
    p.add_argument("--version", action="version", version=f"skillmatchup {__version__}")
    p.add_argument("--home", help="state directory (default: $SKILLMATCHUP_HOME or ~/.skillmatchup)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check", help="START HERE: one plain report - what is installed, what is newer/better/"
                       "redundant, and what to do (read-only)")
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    s.set_defaults(fn=cmd_check)
    sub.add_parser("inventory", help="list installed skills (read-only)").set_defaults(fn=cmd_inventory)
    s = sub.add_parser("provenance", help="identify where each installed skill came from")
    s.add_argument("--confirm", nargs=2, metavar=("SKILL_PATH_OR_NAME", "SOURCE_URL"),
                   help="record the upstream of one installed skill (a name must be unambiguous; else use its path)")
    s.add_argument("--no-prompt", action="store_true", help="never ask; list possible upstreams instead")
    s.set_defaults(fn=cmd_provenance)
    s = sub.add_parser("find", help="find a skill for a goal in your own words; installs nothing by itself")
    s.add_argument("goal", nargs="*", metavar="GOAL", help="what the skill should do, e.g. \"extract tables from pdf\"")
    s.add_argument("--allow-network", action="store_true",
                   help="send the words of the goal to skills.sh and GitHub's search, for this one search")
    s.add_argument("--offline", action="store_true", help="use only what was read before; send nothing")
    s.add_argument("--limit", type=int, default=10, help="how many search hits are read and scored (default 10)")
    s.add_argument("--top", type=int, default=3, help="how many results are shown in full (default 3)")
    s.add_argument("--pick", type=int, metavar="N", help="the steps to review and install result N of the last search")
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    s.set_defaults(fn=cmd_find)
    s = sub.add_parser("discover", help="find and rank skills for a category or for your own words")
    s.add_argument("interest", nargs="*", metavar="INTEREST",
                   help=f"a category ({', '.join(sorted(gap.CATEGORIES))}) or any words, e.g. \"kubernetes helm\"")
    s.add_argument("--mine", action="store_true",
                   help="every category you have a skill in, plus your saved interests")
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    s.add_argument("--skill-md-only", action="store_true",
                   help="read only each SKILL.md (saves GitHub quota; the scan is then marked PARTIAL)")
    s.add_argument("--limit", type=int, default=20, help="max candidates fetched+scored (pool interleaves sources)")
    s.add_argument("--require-license", action="store_true", help="mark candidates without a license BLOCKED")
    s.add_argument("--offline", action="store_true", help="use cached data only; send nothing")
    s.add_argument("--yes", action="store_true", help="grant one-time consent for skills.sh / GitHub")
    s.add_argument("--extra", action="append", metavar="OWNER/REPO:PATH", help="also fetch this GitHub folder")
    s.set_defaults(fn=cmd_discover)
    for word, about in (("watch", "topics to hear about even with no skill for them: add, list, remove, mute, snooze"),
                        ("interests", "the same as `watch`")):
        s = sub.add_parser(word, help=about)
        s.add_argument("action", choices=["list", "add", "remove", "mute", "unmute", "snooze"], nargs="?",
                       default="list")
        s.add_argument("text", nargs="*", help="a category or your own words")
        s.add_argument("--days", type=int, help="with snooze: for how many days (1-365, default 7)")
        s.add_argument("--allow-network", action="store_true",
                       help="with add: let the scheduled digest send topic words to skills.sh and GitHub")
        s.set_defaults(fn=cmd_watch)
    s = sub.add_parser("suggest", help="propose topics to watch from the skills you have; adds none without your yes")
    s.add_argument("--projects", action="append", metavar="FOLDER", default=[],
                   help="also look at this folder of projects, on this computer only (repeat for more; without it no "
                        "project is looked at)")
    s.add_argument("--add", metavar="\"TOPIC, TOPIC\"",
                   help="add exactly these topics, which you approved; afterwards only watchlist topics are searched")
    s.add_argument("--words", metavar="\"TOPIC, TOPIC\"",
                   help="only tell which words a digest would send if you approved these topics too")
    s.add_argument("--allow-network", action="store_true",
                   help="with --add: let a digest send the topic words to skills.sh and GitHub")
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    s.set_defaults(fn=cmd_suggest)
    s = sub.add_parser("config", help="settings: notifications, quiet hours, optional email/webhook (off by default)")
    s.add_argument("action", choices=["list", "set", "unset"], nargs="?", default="list")
    s.add_argument("key", nargs="?")
    s.add_argument("value", nargs="?")
    s.set_defaults(fn=cmd_config)
    s = sub.add_parser("auth", help="optional GitHub login for a higher request limit: shows which one is in use")
    s.add_argument("--check", action="store_true", help="ask GitHub for the current limit (one request)")
    s.add_argument("--yes", action="store_true", help="with --check: allow requests to GitHub from now on")
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable output")
    s.set_defaults(fn=cmd_auth)
    s = sub.add_parser("scan", help="static security scan of a skill directory")
    s.add_argument("path", nargs="?", default=".", help="folder to scan (default: current folder)")
    s.add_argument("--self", dest="self_", action="store_true", help="secret-scan this repository")
    s.set_defaults(fn=cmd_scan)
    s = sub.add_parser("eval", help="head-to-head evals (run | replay | report)")
    s.add_argument("action", choices=["run", "replay", "report"],
                   help="run a live eval, replay a recorded one, or build its report")
    s.add_argument("--run-dir", required=True, help="folder of the eval run")
    s.add_argument("--skill", action="append", default=[], metavar="LABEL=PATH",
                   help="a contestant skill folder (repeat)")
    s.add_argument("--source", action="append", default=[], metavar="LABEL=https://...",
                   help="the skill's https upstream (found automatically for discovered candidates)")
    s.add_argument("--trials", type=int, default=2, help="trials per task (default 2)")
    s.add_argument("--workers", type=int, default=4, help="parallel runs (default 4)")
    s.add_argument("--model", default="sonnet", help="model for live runs (default sonnet)")
    s.add_argument("--category", choices=sorted(gap.CATEGORIES),
                   help="category of the report (default: the one the run's tasks belong to)")
    s.add_argument("--current", help="label of your installed skill in the run (default: the one that is installed)")
    s.add_argument("--facts", help="JSON of per-label facts (stars, license, last_commit, urls)")
    s.add_argument("--yes", action="store_true",
                   help="consent to sending the contents of these skills to Anthropic (this eval only)")
    s.add_argument("--suite", choices=list(suites.SUITES), default="base",
                   help="tasks to run: base/hard = Excel, docs = PDF and Word, coding, security, design, automation "
                        "= automation and data (default base)")
    s.add_argument("--claude", help="path to the claude CLI (default: `claude` on PATH)")
    s.set_defaults(fn=cmd_eval)
    s = sub.add_parser("trust", help="pin (allowlist) one exact skill content; everything else is untrusted")
    s.add_argument("action", choices=["add", "list"], help="pin a reviewed skill, or list pins")
    s.add_argument("path", nargs="?", help="skill folder to pin (add)")
    s.add_argument("--source", help="https URL the skill came from")
    s.add_argument("--commit", help="full 40-hex git commit SHA of that source")
    s.add_argument("--yes", action="store_true", help="skip the review prompt (you reviewed every file)")
    s.set_defaults(fn=cmd_trust)
    s = sub.add_parser("hygiene", help="duplicates, unused >90d, token budget (read-only)")
    s.add_argument("--out", help="also write the report as JSON to this file")
    s.set_defaults(fn=cmd_hygiene)
    s = sub.add_parser("plan", help="dry-run replace/install plan (changes nothing)")
    s.add_argument("--report", help="eval report.json: decision/reason/url/gap are taken from it (evidence-backed)")
    s.add_argument("--candidate-label", help="contestant label in --report")
    for k in ("candidate", "target-root", "name"):
        s.add_argument(f"--{k}", required=True, help={"candidate": "candidate skill folder",
                                                       "target-root": "skills folder to install into",
                                                       "name": "folder name to install as"}[k])
    s.add_argument("--manual-decision", choices=["REPLACE", "INSTALL", "KEEP", "INCONCLUSIVE"],
                   help="MANUAL OVERRIDE without eval evidence (apply then needs --accept-manual-override)")
    s.add_argument("--reason", help="why (shown in the plan)")
    s.add_argument("--url", help="https source of the candidate")
    s.add_argument("--category", help="skill category")
    s.add_argument("--current", help="installed skill folder being replaced")
    s.set_defaults(fn=cmd_plan)
    s = sub.add_parser("apply", help="apply a dry-run plan (quarantine + copy-only install)")
    s.add_argument("plan_id", help="plan id printed by plan/retire (e.g. p1a2b3c4d)")
    s.add_argument("--yes", action="store_true", help="do not ask (you reviewed the plan)")
    s.add_argument("--accept-non-replace", action="store_true", help="apply a plan whose decision is not REPLACE")
    s.add_argument("--accept-manual-override", action="store_true",
                   help="apply a plan made with --manual-decision (no eval/gap evidence)")
    s.set_defaults(fn=cmd_apply)
    s = sub.add_parser("retire", help="dry-run plan to move an old/redundant skill to quarantine (never deletes)")
    s.add_argument("path", help="skill folder to quarantine")
    s.add_argument("--reason", default="no longer needed (user request)", help="why (shown in the plan)")
    s.set_defaults(fn=cmd_retire)
    s = sub.add_parser("rollback", help="undo an applied plan (restores byte-identical)")
    s.add_argument("plan_id", help="plan id printed by plan/retire (e.g. p1a2b3c4d)")
    s.set_defaults(fn=cmd_rollback)
    s = sub.add_parser("digest", help="change-only digest; prints nothing when nothing changed")
    s.add_argument("--out", help="append the report as text to this file instead of printing it")
    s.add_argument("--offline", action="store_true", help="use cached upstream data only (no network)")
    s.add_argument("--peek", action="store_true",
                   help="only show what a digest would tell from what is stored: no network, nothing counts as told")
    s.add_argument("--notify", action="store_true",
                   help="also show ONE local desktop notification when (and only when) something changed")
    s.add_argument("--allow-upstream-check", action="store_true",
                   help="consent (remembered) to look for new versions of your installed skills at their source: "
                        "sends their repository names and folder paths to GitHub")
    s.set_defaults(fn=cmd_digest)
    s.add_argument("--scheduled", action="store_true", help=argparse.SUPPRESS)  # set by the installed job
    s = sub.add_parser("schedule", help="run the digest daily or weekly (prints the job; --install creates it)")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--install", action="store_true", help="create (or change) the job")
    g.add_argument("--status", action="store_true", help="is it installed, when did it last run, what happened")
    g.add_argument("--run-now", action="store_true", help="start the installed job now and wait for the result")
    g.add_argument("--uninstall", action="store_true", help="remove the job (your digests stay)")
    g = s.add_mutually_exclusive_group()
    g.add_argument("--daily", action="store_true", help="every day")
    g.add_argument("--weekly", action="store_true", help="once a week (default)")
    s.add_argument("--at", default="09:00", metavar="HH:MM", help="local time (default 09:00)")
    s.add_argument("--day", choices=watch.DAYS, help="weekly: which day (default mon)")
    s.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="machine-readable --status")
    s.add_argument("--online", action="store_true",
                   help="let the scheduled digest use services you already consented to (default: cached data only)")
    s.add_argument("--dir", help="macOS: write the launchd agent into this folder instead of ~/Library/LaunchAgents "
                                 "(written, not loaded)")
    s.add_argument("--launchd", action="store_true", help=argparse.SUPPRESS)  # tests on other platforms
    s.set_defaults(fn=cmd_schedule)
    s = sub.add_parser("gate", help="PASS/FAIL gate for a phase")
    s.add_argument("--phase", default="all", choices=[*map(str, gate.PHASES), "all"])
    s.add_argument("--online", action="store_true", help="also run pip-audit (network: PyPI); required for release")
    s.add_argument("--out", help="also write the report as JSON to this file")
    s.set_defaults(fn=cmd_gate)
    return p


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    if a.home:
        os.environ["SKILLMATCHUP_HOME"] = a.home
    for out in (sys.stdout, sys.stderr):  # Windows consoles without UTF-8: a sign they lack is escaped, never a crash
        if isinstance(out, io.TextIOWrapper) and (out.encoding or "").lower().replace("-", "") != "utf8":
            out.reconfigure(errors="backslashreplace")
    try:
        rc: int = a.fn(a)
        sys.stdout.flush()  # the last buffered write fails HERE, inside the handler, not at exit (audit Q8-L3-2)
    except (applymod.ApplyError, netguard.NetError, trust.TrustError) as e:
        print(f"error: {_esc(e)}", file=sys.stderr)
        return 2
    except FileNotFoundError as e:  # ordinary mistakes are a one-line message, never a traceback (battery B5-3)
        print(f"error: file or folder not found: {_esc(e.filename or e)}", file=sys.stderr)
        return 2
    except (NotADirectoryError, FileExistsError, IsADirectoryError, PermissionError) as e:
        print(f"error: cannot use {_esc(e.filename or '')}: {e.strerror} - choose another path", file=sys.stderr)
        return 2
    except digest.StateError as e:
        print(f"error: {_esc(e)}", file=sys.stderr)
        return 2
    except sqlite3.DatabaseError as e:  # battery B4-9
        print(f"error: SkillMatchup's database ({_esc(db.home() / 'skillmatchup.db')}) cannot be used: {_esc(e)} - if "
              "it is damaged, rename it and re-run (plans and the rollback journal live in it: keep the old file)",
              file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("interrupted; if an apply or rollback was running, re-run `rollback <plan-id>` to finish undoing it",
              file=sys.stderr)
        return 130
    except json.JSONDecodeError as e:
        print(f"error: not valid JSON ({_esc(e.msg)} at line {e.lineno}) - is it the file you meant?", file=sys.stderr)
        return 2
    except OSError as e:  # disk full, I/O error...: one line (battery B4-9); BrokenPipe handled below
        if isinstance(e, BrokenPipeError):  # `check | head`: the reader stopped; quiet exit (audit P8-L2-3)
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
            return 0
        print(f"error: {_esc(e.strerror or e)} ({_esc(e.filename or '')}) - nothing further was changed",
              file=sys.stderr)
        return 2
    return rc


if __name__ == "__main__":
    raise SystemExit(main())


_ = tasks  # tasks imported so `skillmatchup eval` errors surface at import time
