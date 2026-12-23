"""Dry-run plans, quarantine-based replace, copy-only install, one-command rollback.

Hard rails (THREAT_MODEL T2, T3, T5):
- never deletes user files: replaced skills are MOVED to quarantine;
- install copies files, never executes them (no subprocess in this module);
- every destination path is resolved and asserted inside its root;
- apply requires a stored dry-run plan id, and refuses if anything changed since the plan;
- deny by default (phase 6): apply refuses any candidate whose exact content the user has not pinned with
  `skillmatchup trust add`. EVERY file of a candidate can carry code; the static scan is advisory - a finding can
  block, a clean scan never allows.
"""

from __future__ import annotations

import json
import os
import secrets
import shlex
import shutil
import sqlite3
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import db, frontmatter, security, trust
from .invoke import prog as _P
from .invoke import safe, unsafe, unsafe_names


class ApplyError(RuntimeError):
    pass


@dataclass
class Plan:
    plan_id: str
    data: dict[str, Any]

    def text(self, header: str = "dry-run - nothing has been changed", override: bool = False) -> str:
        d = self.data
        if d.get("kind") == "retire":
            return "\n".join([
                f"PLAN {self.plan_id}  ({header})",
                f"  action:     REMOVE-OLD (retire) - {safe(d['reason'])}",
                f"  quarantine: {safe(d['current']['path'])}  ->  {safe(d['quarantine_path'])}",
                f"  files:      {len(d['current']['files'])} (moved as they are; nothing is deleted or executed)",
                f"  to apply:   {_P()} apply {self.plan_id}",
                f"  to undo:    {_P()} rollback {self.plan_id}   (restores it byte-identical, hash verified)"])
        ev = d.get("evidence")
        lines = [f"PLAN {self.plan_id}  ({header})",
                 f"  decision: {d['decision']}  ({safe(d['reason'])})",
                 f"  evidence: {safe(ev['report'])}" if ev else
                 "  evidence: NONE - MANUAL OVERRIDE (no eval/gap evidence)"]
        if ev:
            lines.append("  gap check: " + ", ".join(f"{g['capability']}={g['status']}{'*' if g['required'] else ''}"
                                                     for g in ev["gap"]) + "  (* = required)")
        if d.get("current"):
            lines.append(f"  quarantine: {safe(d['current']['path'])}  ->  {safe(d['quarantine_path'])}")
        lines.append(f"  install:    {safe(d['candidate']['local_dir'])}  ->  {safe(d['target_path'])}")
        lines.append(f"  source:     {safe(str(d['candidate']['url']))}")
        code = d["candidate"].get("code_files", d["candidate"]["files"])
        lines.append(f"  files that can carry code: {len(code)} = ALL files (any file, whatever its extension or "
                     "magic bytes, can be run or read as instructions; copied, never executed by SkillMatchup - "
                     "review every one)")
        lines += [f"    - {safe(s)}" for s in code]
        lines.append(f"  advisory static scan (heuristic - 0 findings does NOT mean safe): {d['candidate']['security']}"
                     + ("  BLOCKED - apply will refuse" if d["candidate"].get("blocked") else ""))
        pin = d["candidate"].get("trusted")
        src_url = str(d["candidate"]["url"])
        src_arg = shlex.quote(src_url) if src_url.startswith("https://") and not unsafe(src_url) else "<https URL>"
        lines.append(f"  trust: PINNED by you ({safe(pin['source_url'])}"
                     + (f" @ {pin['commit_sha'][:12]}" if pin.get("commit_sha") else "") + ")" if pin else
                     "  trust: UNTRUSTED - apply is denied until you review every file and run "
                     f"`{_P()} trust add {shlex.quote(d['candidate']['local_dir'])} --source "
                     f"{src_arg}"
                     " [--commit <40-hex sha>]`")
        if not pin:
            lines.append(f"  next: review every file listed above, then `{_P()} trust add` (apply refuses "
                         "until then)")
        elif d["decision"] in ("REPLACE", "INSTALL"):
            flag = "" if ev else " --accept-manual-override"  # manual override needs the flag (P2-3)
            lines.append(f"  to apply:  {_P()} apply {self.plan_id}{flag}")
        elif override:
            lines.append(f"  decision is {d['decision']} - applying ONLY because you passed --accept-non-replace "
                         "(manual override, not backed by eval evidence)")
        else:
            lines.append(f"  decision is {d['decision']} - nothing to apply")
        return "\n".join(lines)


def _inside(child: Path, root: Path) -> bool:
    return child.resolve().is_relative_to(root.resolve())


def _dev(p: Path) -> int:
    """Device of p, or of its nearest existing parent."""
    while not p.exists():
        p = p.parent
    return p.stat().st_dev


def _check_movable(src: Path, dst: Path) -> None:
    """Refuse BEFORE anything changes unless src can be renamed to dst in one atomic step (battery B4-1): a
    cross-volume or permission-denied move would otherwise copy-then-delete the user's files in place."""
    if _dev(src) != _dev(dst.parent):
        raise ApplyError(f"{safe(str(src))} and SkillMatchup's quarantine ({safe(str(dst.parent))}) are on different "
                         "volumes; a move there could not be undone atomically - nothing was changed. Put "
                         "SKILLMATCHUP_HOME on the same volume as your skills folder")
    for folder in (src.parent, _existing(dst.parent)):
        if not os.access(folder, os.W_OK | os.X_OK):
            raise ApplyError(f"no permission to move files in {safe(str(folder))} - nothing was changed")


def _existing(p: Path) -> Path:
    while not p.exists():
        p = p.parent
    return p


def _move(src: Path, dst: Path) -> None:
    """Atomic rename only - never shutil.move's copy+delete fallback (battery B4-1). It happens fully or not at all."""
    try:
        os.rename(src, dst)
    except OSError as e:
        raise ApplyError(f"could not move {safe(str(src))} -> {safe(str(dst))}: {e.strerror}; that move did not "
                         "happen") from e


class _Lock:
    """One SkillMatchup change at a time per SKILLMATCHUP_HOME (battery B4-7): apply, rollback and digest."""

    def __init__(self, what: str) -> None:
        self.what, self.fd = what, -1

    def __enter__(self) -> _Lock:
        path = db.home() / "lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(self.fd)
            self.fd = -1
            raise ApplyError(f"another SkillMatchup apply/rollback/digest is running; {self.what} was not started - "
                             "try again when it finishes") from None
        return self

    def __exit__(self, *exc: object) -> None:
        if self.fd >= 0:
            os.close(self.fd)  # closing releases the lock


def make_plan(conn: sqlite3.Connection, *, category: str, decision: str, reason: str,
              candidate_dir: Path, candidate_url: str, target_root: Path,
              current_dir: Path | None, skill_name: str, evidence: dict[str, Any] | None = None) -> Plan:
    if not candidate_dir.joinpath("SKILL.md").is_file():
        raise ApplyError(f"candidate has no SKILL.md: {safe(str(candidate_dir))}")
    if decision == "INSTALL" and (current_dir is not None or os.path.lexists(target_root / skill_name)):
        raise ApplyError("INSTALL is for a skill you do not have yet; to replace one use --manual-decision REPLACE "
                         "with --current")
    if why := trust.incomplete(candidate_dir, candidate_url):
        raise ApplyError(f"no plan made: {why}")
    if bad := unsafe_names(candidate_dir):
        raise ApplyError("candidate names contain control/invisible, blank-padded or non-ASCII characters that "
                         "could hide files from your "
                         f"review - rename them first: {', '.join(bad[:5])}")
    if not skill_name or skill_name in (".", "..") or "/" in skill_name or "\\" in skill_name \
            or Path(skill_name).is_absolute() or Path(skill_name).drive:
        raise ApplyError(f"--name must be a plain folder name, not a path: {skill_name!r}")
    # absolute, normalised paths (no symlink following) so a plan does not depend on the working directory
    candidate_dir, target_root = _abs(candidate_dir), _real(target_root)
    current_dir = _ondisk(_real_parent(current_dir)) if current_dir is not None else None
    for what, p in (("--current", current_dir), ("--target-root", target_root),
                    ("install target", current_dir if current_dir is not None else target_root / skill_name)):
        _refuse_app_managed(what, p)
    findings = security.scan_dir(candidate_dir)
    if evidence and evidence.get("tree_hash") and evidence["tree_hash"] != frontmatter.tree_hash(candidate_dir):
        raise ApplyError("candidate files differ from the version that was evaluated in the report; re-evaluate")
    if evidence:  # ANY decision cited from a report must be about the skill that report evaluated
        cur_h = evidence.get("current_tree_hash")
        if current_dir is None:
            raise ApplyError("a plan backed by an eval report must name --current (the installed skill the report "
                             f"evaluated as {evidence.get('current_label')!r}); otherwise use a manual plan")
        if current_dir is not None and not cur_h:
            raise ApplyError("the report has no hash of its current skill; it cannot back a change to --current")
        if evidence["decision"] == "REPLACE" and (current_dir is None or not cur_h):
            raise ApplyError("an evidence-backed REPLACE needs --current and the report's hash of the current skill")
        if current_dir is not None and frontmatter.tree_hash(current_dir) != cur_h:
            raise ApplyError(f"--current {current_dir} is not the skill evaluated as {evidence.get('current_label')!r} "
                             "in the report (tree hash differs); the evidence does not apply to it")
        _refuse_overruled(evidence)
    plan_id = "p" + secrets.token_hex(4)
    target = (current_dir if current_dir is not None else target_root / skill_name)
    files = sorted(p.relative_to(candidate_dir).as_posix() for p in candidate_dir.rglob("*") if p.is_file())
    data: dict[str, Any] = {
        "category": category, "decision": decision, "reason": reason, "skill_name": skill_name,
        "evidence": evidence,
        "target_path": str(target),
        "quarantine_path": str(db.home() / "quarantine" / plan_id / skill_name),
        "current": None if current_dir is None else {
            "path": str(current_dir), "tree_hash": frontmatter.tree_hash(current_dir)},
        "candidate": {
            "local_dir": str(candidate_dir), "url": candidate_url,
            "tree_hash": frontmatter.tree_hash(candidate_dir), "files": files,
            "code_files": files,  # phase 6: every file is code-carrying
            "security": security.summary(findings), "scan_is_advisory": True, "blocked": security.blocked(findings),
            "trusted": (lambda pin: pin.__dict__ if pin else None)(trust.lookup(conn, candidate_dir)),
        },
    }
    conn.execute("INSERT INTO plans(plan_id, created_at, plan_json) VALUES (?,?,?)",
                 (plan_id, db.now(), json.dumps(data)))
    conn.commit()
    return Plan(plan_id, data)


def _fold(name: str) -> str:
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())


def _ondisk(p: Path) -> Path:
    """`p` with its last name spelled as the folder entry is on disk (audit A8-G-3: --current skills/PACK for the
    folder `pack` must not rename it to PACK on rollback)."""
    try:
        with os.scandir(p.parent) as it:
            for e in it:
                if e.name != p.name and _fold(e.name) == _fold(p.name) and os.path.samefile(e.path, p):
                    return p.parent / e.name
    except OSError:
        pass
    return p


def _real(p: Path) -> Path:
    """The real folder (symlinks followed): a plan and its journal name the place itself, so a symlink that later
    dangles or is re-pointed cannot hide which folder a plan touched (audit A8-G-1)."""
    return Path(os.path.realpath(p))


def _real_parent(p: Path) -> Path:
    """`p` inside its real parent folder; the last name is kept, so a symlinked skill folder itself is still
    seen (and refused) as a symlink."""
    a = _abs(p)
    return Path(os.path.realpath(a.parent)) / a.name


def _abs(p: Path) -> Path:
    return Path(os.path.abspath(p))


def _refuse_app_managed(what: str, p: Path | None) -> None:
    """Folders owned by a plugin / the desktop app / app sync are never moved or written by SkillMatchup (T11)."""
    from . import inventory
    root = inventory.app_managed_root(p) if p is not None else None
    if root:
        raise ApplyError(f"{what} {p} is managed by an app ({root}); SkillMatchup never moves or writes app-managed "
                         "folders - disable it in that app, and install a replacement into your own skills folder "
                         "(e.g. ~/.claude/skills) instead")


def make_retire_plan(conn: sqlite3.Connection, skill_dir: Path, reason: str) -> Plan:
    """REMOVE-OLD as a dry-run plan: `apply` MOVES the skill into quarantine (journaled), `rollback` restores it.
    Nothing is ever deleted (ACCEPTANCE P7.4)."""
    if skill_dir.is_symlink() or not skill_dir.is_dir() or not (skill_dir / "SKILL.md").is_file():
        raise ApplyError(f"not a skill folder (needs SKILL.md, no symlink): {skill_dir}")
    _refuse_app_managed("skill", skill_dir)
    d = _ondisk(skill_dir.resolve())
    if d.is_relative_to(db.home().resolve()):
        raise ApplyError("refusing to retire something inside SkillMatchup's own state directory")
    plan_id = "p" + secrets.token_hex(4)
    files = sorted(p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file())
    data: dict[str, Any] = {
        "kind": "retire", "decision": "RETIRE", "reason": reason, "skill_name": d.name, "evidence": None,
        "category": None, "target_path": None,
        "quarantine_path": str(db.home() / "quarantine" / plan_id / d.name),
        "current": {"path": str(d), "tree_hash": frontmatter.tree_hash(d), "files": files},
    }
    conn.execute("INSERT INTO plans(plan_id, created_at, plan_json) VALUES (?,?,?)",
                 (plan_id, db.now(), json.dumps(data)))
    conn.commit()
    return Plan(plan_id, data)


def _apply_retire(conn: sqlite3.Connection, plan_id: str, d: dict[str, Any]) -> list[str]:
    cur, q = Path(d["current"]["path"]), Path(d["quarantine_path"])
    if not cur.is_dir() or cur.is_symlink() or frontmatter.tree_hash(cur) != d["current"]["tree_hash"]:
        raise ApplyError("the skill changed (or moved) since the dry-run plan; re-plan")
    _refuse_app_managed("skill", cur)
    if not _inside(q, db.home() / "quarantine") or q.exists():
        raise ApplyError("bad quarantine path")
    q.parent.mkdir(parents=True, exist_ok=True)
    _check_movable(cur, q)
    _journal(conn, plan_id, "quarantine", d["skill_name"], cur, q, d["current"]["tree_hash"])  # before the move
    _move(cur, q)
    if frontmatter.tree_hash(q) != d["current"]["tree_hash"]:
        raise ApplyError(f"quarantined copy hash mismatch; it is at {q} - run `{_P()} rollback {plan_id}`")
    conn.execute("UPDATE plans SET applied_at=? WHERE plan_id=?", (db.now(), plan_id))
    conn.commit()
    return [f"moved {cur} -> {q} (nothing deleted)", f"undo: {_P()} rollback {plan_id}"]


def _refuse_overruled(ev: dict[str, Any]) -> None:
    """The newest eval counts here too, not only in `check` (audit Q9-N-1)."""
    from . import digest
    if ev["decision"] == "REPLACE" and (now := digest.overruled(ev)):
        raise ApplyError(f"a newer eval of the same two versions does not say REPLACE for this skill any more "
                         f"({safe(str(now['decision']))} for {safe(str(now['candidate']))}, "
                         f"{safe(str(now.get('report') or ''))}): this older report no longer counts. Run the eval "
                         "again, or make a manual plan if you want the change anyway")


def evidence_from_report(report_path: Path, label: str) -> dict[str, Any]:
    """Decision, reason, gap rows and evaluated tree hash for one contestant, taken from an eval report."""
    try:
        return _evidence(report_path, label)
    except (KeyError, TypeError, AttributeError, ValueError) as e:  # corrupt/partial report (battery B3-17)
        raise ApplyError(f"{safe(str(report_path))} is not a valid SkillMatchup eval report ({type(e).__name__}: "
                         f"{safe(str(e))[:80]}); re-run `{_P()} eval report` for that run") from e


def _evidence(report_path: Path, label: str) -> dict[str, Any]:
    r = json.loads(report_path.read_text(encoding="utf-8"))
    dec = next((d for d in r.get("decisions", []) if d["candidate"] == label), None)
    if dec is None or label not in r.get("contestants", {}):
        raise ApplyError(f"no decision for candidate {label!r} in {report_path}")
    c = r["contestants"][label]
    if dec["decision"] == "REPLACE" and (c["gap_missing_required"] or c["score"]["blocked"]):
        raise ApplyError("report is inconsistent: REPLACE with a missing required capability or a security block")
    hashes = report_path.parent / "skill_hashes.json"
    hmap = json.loads(hashes.read_text(encoding="utf-8")) if hashes.exists() else {}
    th = c.get("tree_hash") or hmap.get(label)
    cur_label = dec["current"]
    cur_h = (r["contestants"].get(cur_label) or {}).get("tree_hash") or hmap.get(cur_label)
    return {"report": str(report_path), "label": label, "decision": dec["decision"], "reason": dec["reason"],
            "url": dec["url"], "category": dec["category"], "gap": c["gap"],
            "missing_required": c["gap_missing_required"], "blocked": c["score"]["blocked"], "tree_hash": th,
            "current_label": cur_label, "current_tree_hash": cur_h, "started": _started(report_path)}


def _started(report_path: Path) -> str:
    try:
        return str(json.loads((report_path.parent / "meta.json").read_text(encoding="utf-8")).get("started") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def load_plan(conn: sqlite3.Connection, plan_id: str) -> tuple[Plan, str | None]:
    r = conn.execute("SELECT plan_json, applied_at FROM plans WHERE plan_id=?", (plan_id,)).fetchone()
    if r is None:
        raise ApplyError(f"no such plan {plan_id!r}: run `{_P()} plan` first (dry-run is mandatory)")
    return Plan(plan_id, json.loads(r[0])), r[1]


def _journal(conn: sqlite3.Connection, plan_id: str, action: str, name: str, src: Path, dst: Path, th: str) -> None:
    """Each step is committed immediately so a crash mid-apply always leaves a rollback-able journal."""
    conn.execute("""INSERT INTO journal(plan_id, action, skill_name, src_path, dst_path, tree_hash, created_at)
                    VALUES (?,?,?,?,?,?,?)""", (plan_id, action, name, str(src), str(dst), th, db.now()))
    conn.commit()


def _copy_tree(src: Path, dst: Path, allowed: set[str] | None = None) -> None:
    """Copy regular files only (no symlinks), refusing anything that escapes dst or is not in the plan."""
    for p in sorted(src.rglob("*")):
        if p.is_file() and allowed is not None and p.relative_to(src).as_posix() not in allowed:
            raise ApplyError(f"file not in the dry-run plan: {p.relative_to(src).as_posix()}")
        if p.is_symlink():
            raise ApplyError(f"refusing symlink in candidate: {p}")
        rel = p.relative_to(src)
        out = dst / rel
        if not _inside(out, dst):
            raise ApplyError(f"path escapes destination: {rel}")
        if p.is_dir():
            out.mkdir(parents=True, exist_ok=True)
        elif p.is_file():
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, out)


def apply(conn: sqlite3.Connection, plan_id: str, *, accept_non_replace: bool = False,
          accept_manual: bool = False) -> list[str]:
    with _Lock(f"apply {plan_id}"):
        return _apply(conn, plan_id, accept_non_replace=accept_non_replace, accept_manual=accept_manual)


def _apply(conn: sqlite3.Connection, plan_id: str, *, accept_non_replace: bool, accept_manual: bool) -> list[str]:
    plan, applied = load_plan(conn, plan_id)
    d = plan.data
    if applied:
        raise ApplyError(f"plan {plan_id} already applied at {applied}")
    if conn.execute("SELECT 1 FROM journal WHERE plan_id=?", (plan_id,)).fetchone():
        raise ApplyError(f"plan {plan_id} was already started (interrupted or rolled back); run "
                         f"`{_P()} rollback {plan_id}` if anything is left, then make a new plan")
    if d.get("kind") == "retire":
        return _apply_retire(conn, plan_id, d)
    if d["decision"] not in ("REPLACE", "INSTALL") and not accept_non_replace:
        raise ApplyError(f"plan decision is {d['decision']}, not REPLACE; pass --accept-non-replace to override")
    ev = d.get("evidence")
    if ev is None and not accept_manual:
        raise ApplyError("plan has no eval/gap evidence (manual override); pass --accept-manual-override to proceed")
    if ev is not None and (ev["missing_required"] or ev["blocked"]):
        raise ApplyError(f"candidate loses: missing required {ev['missing_required']} / blocked={ev['blocked']}")
    if ev is not None:
        _refuse_overruled(ev)  # also a plan made before the newer eval
    cand = Path(d["candidate"]["local_dir"])
    if frontmatter.tree_hash(cand) != d["candidate"]["tree_hash"]:
        raise ApplyError("candidate files changed since the dry-run plan; re-plan")
    pin = trust.lookup(conn, cand)
    if pin is None or pin.tree_hash != d["candidate"]["tree_hash"]:
        raise ApplyError(trust.untrusted_message(cand, "apply", conn, str(d["candidate"].get("url") or "")))
    findings = security.scan_dir(cand)
    if security.blocked(findings):
        raise ApplyError("candidate is blocked by the security gate (includes unscannable/oversize files): "
                         + ", ".join(sorted({f.rule for f in findings if f.severity in ("critical", "high")})))
    target = Path(d["target_path"])
    _refuse_app_managed("install target", target)  # re-checked at apply time (the plan may predate a new app root)
    done: list[str] = []
    q = Path(d["quarantine_path"])
    if not _inside(q, db.home() / "quarantine") or q.exists():
        raise ApplyError("bad quarantine path")
    stage = _work(plan_id) / "staging"  # built here, then renamed into place in one step (battery B4-3)
    q.parent.mkdir(parents=True, exist_ok=True)
    stage.parent.mkdir(parents=True, exist_ok=True)
    if stage.exists():
        raise ApplyError("bad quarantine path")
    if d["current"]:
        cur = Path(d["current"]["path"])
        if not cur.is_dir() or cur.is_symlink() or frontmatter.tree_hash(cur) != d["current"]["tree_hash"]:
            raise ApplyError("installed skill changed since the dry-run plan; re-plan")
        _check_movable(cur, q)
    elif target.exists():
        raise ApplyError(f"target exists and is not part of the plan: {target}")
    _check_movable(stage, target)  # same volume and writable, BEFORE any folder is created (audit S8-D-2)
    created = [x for x in reversed(target.parent.parents) if not x.exists()] + (
        [target.parent] if not target.parent.exists() else [])
    rec = _work(plan_id) / "created-folders.json"
    if created:  # recorded BEFORE creating them, so rollback can set them aside again (audit A8-H-1)
        db.write_atomic(rec, json.dumps([{"path": str(x), "id": None} for x in created]))
    target.parent.mkdir(parents=True, exist_ok=True)
    if created:  # ...and the identity of each folder WE created: only that folder is ever set aside (S8-D-1)
        db.write_atomic(rec, json.dumps([{"path": str(x), "id": _ident(x)} for x in created]))
    try:
        stage.mkdir()
        _copy_tree(cand, stage, set(d["candidate"]["files"]))
        if frontmatter.tree_hash(stage) != d["candidate"]["tree_hash"]:
            # the candidate changed between the checks above and the copy: never install unpinned bytes (S3/A6)
            raise ApplyError("installed copy does not match the pinned/planned tree hash (candidate changed "
                             "during apply); nothing was installed")
    except BaseException:
        _set_aside(stage, plan_id)  # never in your skills folder; kept in quarantine, never deleted
        raise
    if d["current"]:
        _journal(conn, plan_id, "quarantine", d["skill_name"], cur, q, d["current"]["tree_hash"])  # before the move
        try:
            _move(cur, q)
        except ApplyError:  # the atomic rename did not happen: your skill is in place; close the plan's journal
            conn.execute("UPDATE journal SET rolled_back_at=? WHERE plan_id=?", (db.now(), plan_id))
            conn.commit()
            _set_aside(stage, plan_id)
            raise
        done.append(f"quarantined {cur} -> {q}")
    # journaled BEFORE the rename: an interrupted apply always leaves a journal rollback understands (B4-3)
    _journal(conn, plan_id, "install", d["skill_name"], cand, target, d["candidate"]["tree_hash"])
    try:
        if target.exists():
            raise ApplyError(f"target appeared during apply and is not part of the plan: {target}")
        _move(stage, target)
    except BaseException:
        _undo_failed_install(conn, plan_id, d, target)
        raise
    conn.execute("UPDATE plans SET applied_at=? WHERE plan_id=?", (db.now(), plan_id))
    conn.commit()
    done.append(f"installed {cand} -> {target} (files copied, nothing executed)")
    done.append(f"rollback: {_P()} rollback {plan_id}")
    return done


def _set_aside(p: Path, plan_id: str) -> None:
    """Move a staging/partial copy to a fresh name inside the plan's quarantine folder (never deleted)."""
    if p.exists():
        aside = _work(plan_id) / ("failed-install-" + secrets.token_hex(3))
        try:  # housekeeping inside SkillMatchup's own quarantine: never hides the real error
            aside.parent.mkdir(parents=True, exist_ok=True)
            os.rename(p, aside)
        except OSError:
            pass  # it stays where it is, inside quarantine, never in your skills folder


def _undo_failed_install(conn: sqlite3.Connection, plan_id: str, d: dict[str, Any], target: Path) -> None:
    """The final rename failed: restore the quarantined original. If the rename DID happen (interrupted right
    after it), the install stands, journaled and rollback-able (audit A8-B-3)."""
    stage = _work(plan_id) / "staging"
    if not stage.exists() and target.is_dir() and frontmatter.tree_hash(target) == d["candidate"]["tree_hash"]:
        conn.execute("UPDATE plans SET applied_at=? WHERE plan_id=?", (db.now(), plan_id))
        conn.commit()
        return
    _set_aside(stage, plan_id)
    if d["current"]:
        q, cur = Path(d["quarantine_path"]), Path(d["current"]["path"])
        if q.exists() and not cur.exists() and frontmatter.tree_hash(q) == d["current"]["tree_hash"]:
            os.rename(q, cur)
    if not (d["current"] and Path(d["quarantine_path"]).exists()):
        conn.execute("UPDATE journal SET rolled_back_at=? WHERE plan_id=? AND rolled_back_at IS NULL",
                     (db.now(), plan_id))
        conn.commit()


def rollback(conn: sqlite3.Connection, plan_id: str) -> list[str]:
    with _Lock(f"rollback {plan_id}"):
        return _rollback(conn, plan_id)


def _work(plan_id: str) -> Path:
    """SkillMatchup's own folders for a plan (staging, set-aside copies), apart from quarantine/<plan>/<skill name>,
    so no skill name can collide with them (audit S8-B-2: a skill named `staging`)."""
    return db.home() / "quarantine" / f"{plan_id}.work"


def _aside_path(plan_id: str, jid: int) -> Path:
    """Fixed per journal row, so an interrupted rollback finds what it already moved (battery B4-2)."""
    return _work(plan_id) / f"rolled-back-install-{jid}"


def _case_insensitive(folder: Path) -> bool:
    """Whether names inside `folder` ignore letter case, tested on an entry of that same folder (so a mount
    point of a case-sensitive volume is judged by its own volume, audit A8-E-2). Unknown -> True: treating two
    names as one folder can only cause a refusal, never a wrong move."""
    try:
        with os.scandir(folder) as it:
            for e in it:
                flipped = e.name.swapcase()
                if flipped != e.name:
                    return os.path.lexists(folder / flipped) and os.path.samefile(e.path, folder / flipped)
    except OSError:
        pass
    return True


def _key(p: Path) -> str:
    """One key per folder, whatever its spelling (audits A8-C-1, S8-C-1, A8-D-1, A8-E-1). An EXISTING folder is
    keyed by its own identity (device, inode of the entry itself): every spelling of it - symlinked roots,
    /tmp vs /private/tmp, firmlinks, `..`, letter case, Unicode NFC vs NFD - gives the same key, and at one moment
    every spelling of one place either exists or does not. A missing folder is keyed by its nearest existing
    ancestor's identity plus the remaining names, Unicode-normalised (macOS volumes ignore normalisation) and
    case-folded unless that ancestor's volume is known to be case-sensitive."""
    a = Path(os.path.abspath(p))
    try:
        st = os.lstat(a)
        return f"={st.st_dev}:{st.st_ino}"
    except OSError:
        pass
    anc, rest = a.parent, [a.name]
    while not anc.exists() and anc != anc.parent:
        rest.insert(0, anc.name)
        anc = anc.parent
    try:
        st = os.stat(anc)
    except OSError:
        return str(a)
    tail = unicodedata.normalize("NFD", "/".join(rest))
    if _case_insensitive(anc):
        tail = unicodedata.normalize("NFD", tail.casefold())
    return f"{st.st_dev}:{st.st_ino}/{tail}"


def _later_owner(conn: sqlite3.Connection, plan_id: str, path: Path, after_id: int) -> str | None:
    """A plan journaled after `after_id`, not rolled back, that moved something out of or into `path`, or into a
    folder inside it or containing it (audit A8-F-1: nested skills such as pack/ and pack/sub/)."""
    want, want_up = _key(path), _up_keys(path)
    for pid, action, src, dst in conn.execute(
            "SELECT plan_id, action, src_path, dst_path FROM journal WHERE rolled_back_at IS NULL AND plan_id<>? "
            "AND id>? ORDER BY id DESC", (plan_id, after_id)).fetchall():
        other = Path(src if action == "quarantine" else dst)
        if _key(other) in want_up or want in _up_keys(other):
            return str(pid)
    return None


def _empty_dir(p: Path, depth: int = 0) -> bool:
    """A real folder holding nothing but empty folders and Finder's `.DS_Store` files (audits A8-G-2, A8-H-1):
    e.g. parents a later, rolled-back install created. It is set aside whole (never deleted) before a restore."""
    try:
        if depth > 32 or not p.is_dir() or p.is_symlink():
            return False
        for e in p.iterdir():
            if e.name == ".DS_Store" and e.is_file() and not e.is_symlink():
                continue
            if not _empty_dir(e, depth + 1):
                return False
        return True
    except OSError:
        return False


def _up_keys(p: Path) -> set[str]:
    """The keys of `p` and of every folder containing it. A containing folder is keyed by the folder it really is
    (symlinks followed): skills/pack -> ~/code/pack makes skills/pack/sub a part of ~/code/pack (audit A8-G-1)."""
    a = Path(os.path.abspath(p))
    keys = {_key(a)}
    for x in a.parents:
        try:
            st = os.stat(x)
            keys.add(f"={st.st_dev}:{st.st_ino}")
        except OSError:
            keys.add(_key(x))
    return keys


def _rollback(conn: sqlite3.Connection, plan_id: str) -> list[str]:
    rows = conn.execute("""SELECT id, action, src_path, dst_path, tree_hash FROM journal
                           WHERE plan_id=? AND rolled_back_at IS NULL ORDER BY id DESC""", (plan_id,)).fetchall()
    if not rows:
        tidied = _tidy_created(conn, plan_id)  # an interrupted tidy resumes here (audit A8-I-2)
        if tidied:
            return tidied
        raise ApplyError(f"nothing to roll back for {plan_id}")
    applied = conn.execute("SELECT applied_at FROM plans WHERE plan_id=?", (plan_id,)).fetchone()
    finished = bool(applied and applied[0])
    first_id = min(r[0] for r in rows)
    orig_hash = next((r[4] for r in rows if r[1] == "quarantine"), None)
    # while the original still sits in quarantine, the folder holds the install even if its bytes match (A8-C-3)
    orig_in_q = any(r[1] == "quarantine" and Path(r[3]).exists() for r in rows)
    # 1) decide every step BEFORE moving anything (battery B4-4): a refusal changes nothing
    steps: list[tuple[int, str, Path, Path]] = []  # (journal id, kind, from, to)
    vacated: set[str] = set()
    for jid, action, src, dst, th in rows:
        src_p, dst_p = Path(src), Path(dst)
        if action == "install":
            aside = _aside_path(plan_id, jid)
            later = _later_owner(conn, plan_id, dst_p, first_id)
            if later:  # a later plan changed this folder: undo plans newest first (audit A8-B-1)
                raise ApplyError(f"plan {later} changed {safe(str(dst_p))} after this one - roll back {later} "
                                 f"first (`{_P()} rollback {later}`); nothing was changed")
            if dst_p.exists():
                here = frontmatter.tree_hash(dst_p)
                if orig_hash is not None and here == orig_hash and not orig_in_q:
                    steps.append((jid, "done", dst_p, aside))  # the original is already back (A8-B-4)
                    continue
                if aside.exists():
                    raise ApplyError(f"cannot roll back: {safe(str(aside))} already exists - nothing was changed")
                if here != th:  # backstop (S8-C-1): never file away another open plan's original or candidate
                    here_key = _key(dst_p)  # only plans that touched THIS folder (audit A8-D-2)
                    other = next(((pid,) for pid, act, sp, dp in conn.execute(
                        "SELECT plan_id, action, src_path, dst_path FROM journal WHERE rolled_back_at IS NULL "
                        "AND plan_id<>? AND tree_hash=?", (plan_id, here)).fetchall()
                        if _key(Path(sp if act == "quarantine" else dp)) == here_key), None)
                    if other:
                        raise ApplyError(f"{safe(str(dst_p))} holds what plan {other[0]} moved - roll back "
                                         f"{other[0]} first (`{_P()} rollback {other[0]}`); nothing was changed")
                _check_movable(dst_p, aside)
                steps.append((jid, "aside" if here == th else "aside-modified", dst_p, aside))
                vacated.add(_key(dst_p))
            else:  # moved aside before an interruption, never renamed in, or removed by you (A8-B-2)
                steps.append((jid, "done" if (aside.exists() or not finished) else "gone", dst_p, aside))
        else:  # quarantine: src = your skill's place, dst = its quarantined copy
            if dst_p.exists():
                if frontmatter.tree_hash(dst_p) != th:
                    raise ApplyError(f"the quarantined copy at {safe(str(dst_p))} was modified since it was moved "
                                     "there (hash mismatch); nothing was changed - inspect it yourself")
                later = _later_owner(conn, plan_id, src_p, first_id)  # even if the folder is empty now (A8-C-2)
                if later:
                    raise ApplyError(f"plan {later} changed {safe(str(src_p))} after this one - roll back {later} "
                                     f"first (`{_P()} rollback {later}`); nothing was changed")
                if src_p.exists() and _key(src_p) not in vacated and not _empty_dir(src_p):
                    raise ApplyError(f"cannot restore: {safe(str(src_p))} exists; move it away yourself, then "
                                     f"re-run `{_P()} rollback {plan_id}` - nothing was changed")
                if not src_p.exists() or _empty_dir(src_p):
                    _check_movable(dst_p, src_p)
                steps.append((jid, "restore", dst_p, src_p))
            elif src_p.exists() and _key(src_p) not in vacated and frontmatter.tree_hash(src_p) == th:
                steps.append((jid, "in-place", src_p, src_p))  # never moved, or already restored (hash verified)
            else:
                raise ApplyError(f"the quarantined copy {safe(str(dst_p))} is missing and {safe(str(src_p))} is not "
                                 "the original; nothing was changed")
    # 2) carry them out, committing each step
    msgs: list[str] = []
    for jid, kind, a, b in steps:
        if kind in ("aside", "aside-modified"):
            _move(a, b)
            msgs.append(f"moved installed copy {a} -> {b}" + (" (it was changed after install; your changes are kept "
                                                              "there)" if kind == "aside-modified" else ""))
        elif kind == "gone":
            msgs.append(f"{a}: the installed copy was already removed")
        elif kind == "restore":
            if _empty_dir(b):  # an empty folder left where the original belongs, e.g. created by a later install's
                # parents (audit A8-G-2): set aside, never deleted; a fresh name each time (audit A8-J-2)
                spare = _work(plan_id) / f"empty-folder-{jid}-{secrets.token_hex(3)}"
                spare.parent.mkdir(parents=True, exist_ok=True)
                _move(b, spare)
                msgs.append(f"set aside the empty folder {safe(str(b))} (only empty folders/.DS_Store) to "
                            f"{safe(str(spare))}")  # announced, like the tidy step (audit P8-D-3)
            b.parent.mkdir(parents=True, exist_ok=True)  # its folder may have been set aside meanwhile (A8-I-1)
            _move(a, b)
            msgs.append(f"restored {b} (hash verified before the move)")
        elif kind == "in-place":
            msgs.append(f"{a} is in place with its original content (hash verified); nothing to restore")
        else:
            msgs.append(f"{a}: already undone (an earlier rollback or apply was interrupted)")
        conn.execute("UPDATE journal SET rolled_back_at=? WHERE id=?", (db.now(), jid))
        conn.commit()  # per step: a failure later never loses the record of what was already undone
    msgs += _tidy_created(conn, plan_id)
    for f in sorted((db.home() / "quarantine").glob("*.work/created-folders.json")):  # folders an earlier
        done_pid = f.parent.name[: -len(".work")]  # rollback had to leave for a plan open then (audit A8-J-1)
        if done_pid != plan_id and not conn.execute(
                "SELECT 1 FROM journal WHERE plan_id=? AND rolled_back_at IS NULL", (done_pid,)).fetchone():
            msgs += _tidy_created(conn, done_pid)
    return msgs


def _ident(p: Path) -> str | None:
    try:
        st = os.lstat(p)
        return f"{st.st_dev}:{st.st_ino}"
    except OSError:
        return None


def _tidy_created(conn: sqlite3.Connection, plan_id: str) -> list[str]:
    """Set aside (never delete) the parent folders this plan's install created, deepest first, while they hold
    nothing but empty folders and Finder's .DS_Store - the folder tree ends as it was (audit A8-H-1). Only a
    folder that is still the very one this plan created (same identity) is touched; once every recorded folder is
    dealt with the record is retired, so a folder you make later at that path is never moved (audit S8-D-1)."""
    f = _work(plan_id) / "created-folders.json"
    try:
        created = json.loads(f.read_text(encoding="utf-8"))
        entries = [(Path(e["path"]), e.get("id")) for e in created]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []
    # never a folder that holds (or will receive back) the place of any plan still open (audit A8-I-1)
    open_places = [Path(src if act == "quarantine" else dst) for act, src, dst in conn.execute(
        "SELECT action, src_path, dst_path FROM journal WHERE rolled_back_at IS NULL").fetchall()]
    needed = set().union(*(_up_keys(p) for p in open_places)) if open_places else set()
    msgs, pending = [], False
    for i, (d, ident) in enumerate(reversed(entries)):
        if ident is None or _ident(d) != ident:
            continue  # gone, replaced, or never confirmed as ours: not ours to move
        if not _empty_dir(d) or _key(d) in needed:
            pending = True  # still in use: tried again after a later rollback
            continue
        try:
            _move(d, _work(plan_id) / f"created-folder-{i}-{secrets.token_hex(3)}")
            msgs.append(f"set aside the empty folder {safe(str(d))} that this plan had created")
        except (ApplyError, OSError):
            pending = True
    if not pending:
        try:
            os.replace(f, f.with_name("created-folders.done.json"))
        except OSError:
            pass
    return msgs
