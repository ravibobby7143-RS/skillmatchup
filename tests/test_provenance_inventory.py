"""P2.8 provenance (exact, fuzzy, one-time confirm), inventory, locks, usage, hygiene."""

import datetime as dt
import json
import os
from pathlib import Path

from skillmatchup import db, hygiene, inventory, provenance
from tests.conftest import make_skill

UPSTREAM = ("---\nname: xl\ndescription: excel skill\n---\n# Excel\nUse openpyxl to edit workbooks. Always preserve "
            "existing formulas and never hardcode computed values. Apply number formats carefully and verify "
            "outputs by recalculating. Keep templates intact and document assumptions in a notes sheet.\n")


def _skill_row(conn, d: Path) -> int:
    inventory.store(conn, inventory.scan([("t", d.parent)]))
    return conn.execute("SELECT id FROM skills WHERE path=?", (str(d),)).fetchone()[0]


def test_exact_match_ignores_whitespace_and_crlf() -> None:
    known = [provenance.Known("https://github.com/a/b", UPSTREAM)]
    m = provenance.identify(UPSTREAM.replace("\n", "\r\n").replace("  ", " "), "xl", {}, known)
    assert m[0].method == "exact" and m[0].confirmed


def test_fuzzy_match_on_edited_copy() -> None:
    edited = UPSTREAM.replace("Keep templates intact", "Keep company templates intact") + "Local note.\n"
    m = provenance.identify(edited, "xl", {}, [provenance.Known("https://github.com/a/b", UPSTREAM),
                                               provenance.Known("https://github.com/c/d", "unrelated text " * 30)])
    assert m and m[0].method == "fuzzy" and not m[0].confirmed and m[0].source_url.endswith("a/b")
    assert m[0].similarity >= provenance.FUZZY_THRESHOLD


def test_unrelated_not_matched() -> None:
    assert provenance.identify("totally different skill about cooking recipes " * 10, "x", {},
                               [provenance.Known("u", UPSTREAM)]) == []


def test_one_time_confirmation_is_stored_and_reused(tmp_path: Path) -> None:
    conn = db.connect()
    d = make_skill(tmp_path / "skills", "xl")
    (d / "SKILL.md").write_text(UPSTREAM + "edited\n", encoding="utf-8")
    sid = _skill_row(conn, d)
    ch = conn.execute("SELECT content_hash FROM skills WHERE id=?", (sid,)).fetchone()[0]
    matches = provenance.identify(UPSTREAM + "edited\n", "xl", {}, [provenance.Known("https://g/a", UPSTREAM)])
    asked = []
    r = provenance.resolve(conn, sid, ch, matches, lambda m: asked.append(m) or True)
    assert r and r.method == "user" and len(asked) == 1
    r2 = provenance.resolve(conn, sid, ch, matches, lambda m: asked.append(m) or True)
    assert r2 and r2.source_url == "https://g/a" and len(asked) == 1  # not asked again
    # content changes -> asked once more
    r3 = provenance.resolve(conn, sid, "otherhash", matches, lambda m: asked.append(m) or False)
    assert r3 is None and len(asked) == 2
    # a decline is remembered for that content: not asked again
    r4 = provenance.resolve(conn, sid, "otherhash", matches, lambda m: asked.append(m) or True)
    assert r4 is None and len(asked) == 2


def test_exact_reuse_requires_same_content(tmp_path: Path) -> None:
    conn = db.connect()
    d = make_skill(tmp_path / "skills", "xl")
    sid = _skill_row(conn, d)
    provenance.save(conn, sid, provenance.Match("https://g/a", "exact", 1.0, True), "h1")
    assert provenance.stored(conn, sid, "h1") is not None
    assert provenance.stored(conn, sid, "h2") is None  # content changed: exact match must be re-derived


def test_lock_and_metadata_win(tmp_path: Path) -> None:
    lock = tmp_path / "skills-lock.json"
    lock.write_text(json.dumps({"version": 2, "skills": {"xl": {"source": "o/r", "sourceType": "github",
                                                                "computedHash": "h", "skillPath": "s/xl"}}}))
    locks = inventory.read_locks([lock])
    m = provenance.identify("x", "xl", {}, [], locks, inventory.lock_source_url)
    assert m[0].method == "lock" and m[0].source_url == "https://github.com/o/r/tree/HEAD/s/xl"
    m = provenance.identify("x", "other", {"metadata.source": "https://x/y"}, [], locks, inventory.lock_source_url)
    assert m[0].method == "metadata"


def test_frontmatter_metadata_parsed(tmp_path: Path) -> None:
    d = tmp_path / "s" / "a"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("---\nname: a\ndescription: >\n  multi\n  line\nmetadata:\n  source: https://x\n"
                                "  version: 1.2\n---\nbody", encoding="utf-8")
    it = inventory.scan([("t", tmp_path / "s")])[0]
    assert it.doc.description == "multi line"
    assert it.doc.meta["metadata.source"] == "https://x" and it.doc.meta["metadata.version"] == "1.2"


def test_param_queries_resist_injection(tmp_path: Path) -> None:
    conn = db.connect()
    d = make_skill(tmp_path / "sk", "evil'); DROP TABLE skills;--")
    _skill_row(conn, d)
    assert "skills" in db.table_names(conn)


def test_usage_from_transcripts_and_unused(tmp_path: Path) -> None:
    pdir = Path(os.environ["SKILLMATCHUP_USER_HOME"]) / ".claude" / "projects" / "p"
    pdir.mkdir(parents=True)
    lines = [
        {"timestamp": "2026-12-01T10:00:00Z", "message": {"content": [
            {"type": "tool_use", "name": "Skill", "input": {"skill": "anthropic-skills:xlsx"}}]}},
        {"timestamp": "2026-01-01T10:00:00Z", "message": {"content": [
            {"type": "tool_use", "name": "Skill", "input": {"skill": "pdf"}}]}},
    ]
    (pdir / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
    now = dt.datetime(2026, 12, 20, tzinfo=dt.UTC)
    u = inventory.usage_from_transcripts(today=now)
    assert u["xlsx"]["uses_90d"] == 1 and u["pdf"]["uses_90d"] == 0
    root = tmp_path / "skills"
    for n in ("xlsx", "pdf", "never"):
        make_skill(root, n, body=f"unique body for {n} " * 5)
    items = inventory.scan([("t", root)])
    names = {x["name"] for x in hygiene.unused(items, u, now)}
    assert names == {"pdf", "never"}


def test_duplicates_exact_fuzzy_same_name(tmp_path: Path) -> None:
    a = tmp_path / "r1"
    b = tmp_path / "r2"
    body = UPSTREAM + " ".join(f"step {i} verify sheet {i * 7} totals before saving" for i in range(40))
    make_skill(a, "xl", body=body)
    make_skill(b, "xl", body=body)  # exact
    make_skill(a, "xl2", body=body + " tiny edit")  # fuzzy
    make_skill(b, "solo", body="cooking " * 40)
    (b / "solo2").mkdir()
    (b / "solo2" / "SKILL.md").write_text("---\nname: solo\ndescription: d\n---\nsomething else " * 3)
    items = inventory.scan([("1", a), ("2", b)])
    kinds = {g.kind for g in hygiene.duplicates(items)}
    assert kinds == {"exact", "fuzzy", "same-name"}


def test_token_budget() -> None:
    tb = hygiene.token_budget([])
    assert tb["skills"] == 0 and "estimate" in tb["note"]


def test_unused_low_confidence_without_evidence(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    make_skill(root, "a")
    items = inventory.scan([("t", root)])
    now = dt.datetime(2026, 12, 20, tzinfo=dt.UTC)
    u = inventory.usage_from_transcripts(today=now)  # no transcripts at all
    assert u["__coverage__"]["files"] == 0
    assert hygiene.unused(items, u, now)[0]["confidence"] == "low"


def test_plugin_marketplace_catalog_not_inventoried() -> None:
    h = Path(os.environ["SKILLMATCHUP_USER_HOME"])
    make_skill(h / ".claude" / "plugins" / "marketplaces" / "m" / "skills", "catalog-only")
    make_skill(h / ".claude" / "plugins" / "cache" / "p" / "skills", "installed")
    names = {s.name for s in inventory.scan()}
    assert "installed" in names and "catalog-only" not in names


def test_non_interactive_run_is_not_a_decline(tmp_path: Path) -> None:
    conn = db.connect()
    d = make_skill(tmp_path / "skills", "xl")
    sid = _skill_row(conn, d)
    matches = provenance.identify(UPSTREAM + "edited\n", "xl", {}, [provenance.Known("https://g/a", UPSTREAM)])
    assert provenance.resolve(conn, sid, "h", matches, lambda m: None) is None  # scheduled / --no-prompt
    asked = []
    r = provenance.resolve(conn, sid, "h", matches, lambda m: asked.append(m) or True)
    assert r and r.method == "user" and len(asked) == 1


def test_metadata_source_is_rederived(tmp_path: Path) -> None:
    conn = db.connect()
    d = make_skill(tmp_path / "skills", "xl")
    sid = _skill_row(conn, d)
    old = provenance.identify("x", "xl", {"metadata.source": "https://github.com/old/x"}, [])
    assert provenance.resolve(conn, sid, "h1", old, None).source_url == "https://github.com/old/x"
    new = provenance.identify("y", "xl", {"metadata.source": "https://github.com/new/y"}, [])
    assert provenance.resolve(conn, sid, "h2", new, None).source_url == "https://github.com/new/y"


def test_transcript_scan_survives_unreadable_dirs(tmp_path: Path, monkeypatch) -> None:
    import os as _os
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "a.jsonl").write_text('{"timestamp":"2026-12-01T00:00:00Z"}\n')
    real = _os.walk

    def walk(top, onerror=None, **kw):
        yield from real(top, onerror=onerror, **kw)
        if onerror:
            onerror(FileNotFoundError(3, "path too long", str(tmp_path / "p" / ("x" * 300))))
    monkeypatch.setattr(inventory.os, "walk", walk)
    u = inventory.usage_from_transcripts(tmp_path / "p")
    assert u["__coverage__"]["files"] == 1 and u["__coverage__"]["unreadable_dirs"] == 1


def test_confirm_by_ambiguous_name_is_refused(tmp_path: Path, monkeypatch, capsys) -> None:
    from skillmatchup import cli
    monkeypatch.setenv("SKILLMATCHUP_USER_HOME", str(tmp_path / "u"))
    make_skill(tmp_path / "u" / ".claude" / "skills", "xlsx", body="Anthropic copy")
    make_skill(tmp_path / "u" / ".agents" / "skills", "xlsx", body="Company internal helper")
    rc = cli.main(["provenance", "--no-prompt", "--confirm", "xlsx", "https://github.com/a/b/tree/HEAD/xlsx"])
    assert rc == 2 and "DIFFERENT skills" in capsys.readouterr().err
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM provenance WHERE method='user'").fetchone()[0] == 0
    path = str(tmp_path / "u" / ".claude" / "skills" / "xlsx")
    assert cli.main(["provenance", "--no-prompt", "--confirm", path, "https://github.com/a/b/tree/HEAD/xlsx"]) == 0
    assert conn.execute("SELECT COUNT(*) FROM provenance WHERE method='user'").fetchone()[0] == 1


def test_canonical_url_ignores_ref() -> None:
    assert provenance.canonical("https://github.com/A/b/tree/HEAD/x") == \
        provenance.canonical("https://github.com/a/b/tree/main/x/")


def _mac_desktop_layout(user: Path) -> Path:
    """Claude Desktop on macOS, as found on a real Mac: plugins in <org>/<user>/rpm, synced skills in skills-plugin."""
    lams = user / "Library" / "Application Support" / "Claude" / "local-agent-mode-sessions"
    make_skill(lams / "org1" / "user1" / "rpm" / "plugin_01A" / "skills", "plug-skill")
    make_skill(lams / "skills-plugin" / "user1" / "org1" / "skills", "synced-skill")
    return lams


def test_mac_desktop_roots_found_on_macos(monkeypatch) -> None:
    lams = _mac_desktop_layout(Path(os.environ["SKILLMATCHUP_USER_HOME"]))
    monkeypatch.setattr(inventory, "_is_macos", lambda: True)
    roots = inventory.default_roots()
    assert ("desktop-plugins", lams / "org1" / "user1" / "rpm") in roots
    assert ("desktop-skills", lams / "skills-plugin") in roots
    found = {(s.root, s.name) for s in inventory.scan() if s.root.startswith("desktop")}
    assert found == {("desktop-plugins", "plug-skill"), ("desktop-skills", "synced-skill")}
    # No Windows Desktop root on a Mac. Compare below the sandbox home: on Windows the pytest temp home itself
    # lives under ...\AppData\Local\Temp, so a substring test on the absolute path is a false failure.
    user = Path(os.environ["SKILLMATCHUP_USER_HOME"])
    paths = [Path(r["path"]) for r in inventory.roots_report()]
    rel = [p.relative_to(user).parts for p in paths if p.is_relative_to(user)]
    assert not any("AppData" in parts or "Claude-Data" in parts for parts in rel)
    assert not any("Claude-Data" in r["path"] for r in inventory.roots_report())


def test_mac_roots_reported_not_scanned_when_absent(monkeypatch) -> None:
    monkeypatch.setattr(inventory, "_is_macos", lambda: True)
    rep = {r["root"]: r for r in inventory.roots_report()}
    assert rep["desktop-plugins"]["scanned"] is False and "<org>" in rep["desktop-plugins"]["path"]
    assert [s for s in inventory.scan() if s.root.startswith("desktop")] == []


def test_windows_desktop_roots_unchanged_and_mac_layout_ignored_off_macos(monkeypatch) -> None:
    user = Path(os.environ["SKILLMATCHUP_USER_HOME"])
    _mac_desktop_layout(user)
    prof = user / "AppData" / "Local" / "Claude-Data" / "profile1"
    make_skill(prof / "rpm" / "plugin_01B" / "skills", "win-plug-skill")
    make_skill(prof / "local-agent-mode-sessions" / "skills-plugin" / "u" / "o" / "skills", "win-synced-skill")
    monkeypatch.setattr(inventory, "_is_macos", lambda: False)
    assert [r for r in inventory.default_roots() if r[0].startswith("desktop")] == [
        ("desktop-plugins", prof / "rpm"),
                                         ("desktop-skills", prof / "local-agent-mode-sessions" / "skills-plugin")]
    assert {s.name for s in inventory.scan() if s.root.startswith("desktop")} == {"win-plug-skill",
                                                                                  "win-synced-skill"}


def _lock_setup(tmp_path: Path) -> tuple[Path, Path]:
    user = Path(os.environ["SKILLMATCHUP_USER_HOME"])
    skill = make_skill(user / ".claude" / "skills", "foo")
    lock = user / ".agents" / ".skill-lock.json"
    lock.parent.mkdir(parents=True)
    lock.write_text(json.dumps({"version": 3, "skills": {"foo": {"source": "ownerA/repo", "sourceType": "github",
                                                                 "skillPath": "skills/foo"}}}), encoding="utf-8")
    return skill, lock


def _upstream_fresh(skill: Path) -> str | None:
    conn = db.connect()  # a NEW connection: sees only what earlier runs committed
    h = conn.execute("SELECT content_hash FROM skills WHERE path=?", (str(skill),)).fetchone()[0]
    up = provenance.current_upstream(conn, str(skill), h)
    conn.close()
    return up


def test_removed_lock_entry_stops_winning_across_processes(tmp_path: Path, monkeypatch) -> None:
    """loop-5 architect stale3: lock A, lock file deleted, re-run -> no upstream (was still ownerA)."""
    from skillmatchup import cli
    monkeypatch.chdir(tmp_path)
    skill, lock = _lock_setup(tmp_path)
    assert cli.main(["provenance", "--no-prompt"]) == 0
    assert "ownerA" in (_upstream_fresh(skill) or "")
    lock.unlink()
    assert cli.main(["provenance", "--no-prompt"]) == 0
    assert _upstream_fresh(skill) is None


def test_confirm_after_lock_removed_replaces_stale_lock(tmp_path: Path, monkeypatch) -> None:
    """loop-5 architect stale2: lock removed + --confirm ownerB -> ownerB, also after a plain re-run."""
    from skillmatchup import cli
    monkeypatch.chdir(tmp_path)
    skill, lock = _lock_setup(tmp_path)
    assert cli.main(["provenance", "--no-prompt"]) == 0
    lock.unlink()
    assert cli.main(["provenance", "--confirm", str(skill), "https://github.com/ownerB/repo"]) == 0
    assert _upstream_fresh(skill) == "https://github.com/ownerB/repo"
    assert cli.main(["provenance", "--no-prompt"]) == 0
    assert _upstream_fresh(skill) == "https://github.com/ownerB/repo"
    conn = db.connect()
    methods = {r[0] for r in conn.execute("SELECT method FROM provenance")}
    assert "lock" not in methods
