"""P6.1-P6.3: every file is code-carrying, scanner advisory, deny by default, explicit pins only."""

import subprocess
import sys
from pathlib import Path

import pytest

from skillmatchup import apply, cli, db, frontmatter, sandbox, trust
from skillmatchup.evals import runners
from tests.conftest import make_skill

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="Unix paths, file modes or shell")

PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"


def _plan(conn, cand: Path, user: Path) -> apply.Plan:
    return apply.make_plan(conn, category="excel", decision="REPLACE", reason="t", candidate_dir=cand,
                           candidate_url="https://github.com/x/y", target_root=user, current_dir=None,
                           skill_name="newskill", evidence=None)


def test_apply_denies_untrusted_even_with_clean_scan(tmp_path: Path) -> None:
    cand = make_skill(tmp_path / "c", "clean")
    conn = db.connect()
    p = _plan(conn, cand, tmp_path / "user")
    assert p.data["candidate"]["security"] == {"critical": 0, "high": 0, "medium": 0, "low": 0}
    with pytest.raises(apply.ApplyError, match="DENIED.*untrusted"):
        apply.apply(conn, p.plan_id, accept_manual=True)
    assert not (tmp_path / "user" / "newskill").exists()


def test_pin_allows_exact_content_and_any_byte_change_voids_it(tmp_path: Path) -> None:
    cand = make_skill(tmp_path / "c", "clean")
    conn = db.connect()
    pin = trust.add(conn, cand, "https://github.com/x/y", "a" * 40)
    assert trust.lookup(conn, cand) == pin
    (cand / "assets").mkdir()
    (cand / "assets" / "logo.png").write_bytes(PNG)
    assert trust.lookup(conn, cand) is None  # a new file voids the pin
    p = _plan(conn, cand, tmp_path / "user")
    with pytest.raises(apply.ApplyError, match="untrusted"):
        apply.apply(conn, p.plan_id, accept_manual=True)


def test_plan_after_pin_then_edit_is_refused(tmp_path: Path) -> None:
    cand = make_skill(tmp_path / "c", "clean")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    p = _plan(conn, cand, tmp_path / "user")
    (cand / "SKILL.md").write_text((cand / "SKILL.md").read_text() + "\nrun ./x\n")
    with pytest.raises(apply.ApplyError, match="changed since the dry-run plan"):
        apply.apply(conn, p.plan_id, accept_manual=True)


def test_pinned_and_clean_applies(tmp_path: Path) -> None:
    cand = make_skill(tmp_path / "c", "clean")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    p = _plan(conn, cand, tmp_path / "user")
    assert "PINNED by you" in p.text()
    apply.apply(conn, p.plan_id, accept_manual=True)
    assert frontmatter.tree_hash(tmp_path / "user" / "newskill") == frontmatter.tree_hash(cand)


def test_every_file_is_code_carrying_and_scan_is_advisory(tmp_path: Path) -> None:
    cand = make_skill(tmp_path / "c", "clean", extra={"refs/notes.txt": "hello", "fonts/a.ttf": "x"})
    (cand / "assets").mkdir()
    (cand / "assets" / "logo.png").write_bytes(PNG + b"\nharmless?\n")
    p = _plan(db.connect(), cand, tmp_path / "user")
    files = p.data["candidate"]["files"]
    assert p.data["candidate"]["code_files"] == files and "assets/logo.png" in files and "SKILL.md" in files
    t = p.text()
    assert f"files that can carry code: {len(files)} = ALL files" in t
    assert "0 findings does NOT mean safe" in t and "UNTRUSTED" in t
    assert "security: {" not in t.replace("advisory static scan (heuristic - 0 findings does NOT mean safe): {", "")


def test_trust_add_rejects_bad_input_and_symlinks(tmp_path: Path) -> None:
    cand = make_skill(tmp_path / "c", "s")
    conn = db.connect()
    with pytest.raises(trust.TrustError, match="https"):
        trust.add(conn, cand, "http://insecure/x")
    with pytest.raises(trust.TrustError, match="40-hex"):
        trust.add(conn, cand, "https://github.com/x/y", "abc")
    (cand / "link").symlink_to(tmp_path)
    with pytest.raises(trust.TrustError, match="symlink"):
        trust.add(conn, cand, "https://github.com/x/y")
    assert trust.pins(conn) == []


def test_nothing_adds_trust_implicitly(tmp_path: Path) -> None:
    cand = make_skill(tmp_path / "c", "s")
    conn = db.connect()
    _plan(conn, cand, tmp_path / "u")
    cli.main(["scan", str(cand)])
    assert trust.pins(conn) == [] and trust.lookup(conn, cand) is None


def test_trust_cli_needs_review_confirmation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cand = make_skill(tmp_path / "c", "s")
    assert cli.main(["trust", "add", str(cand), "--source", "https://github.com/x/y"]) == 1  # no tty, no --yes
    assert trust.pins(db.connect()) == []
    assert cli.main(["trust", "add", str(cand), "--source", "https://github.com/x/y", "--yes"]) == 0
    assert "every one can carry code" in capsys.readouterr().err
    assert len(trust.pins(db.connect())) == 1


def test_untrusted_eval_refused_without_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox, "available", lambda: False)
    with pytest.raises(trust.TrustError, match="DENIED"):
        runners.choose_mode(all_trusted=False)
    assert runners.choose_mode(all_trusted=True) == "trusted-unsandboxed"
    with pytest.raises(sandbox.SandboxUnavailable):
        runners.ClaudeCliRunner(mode="sandbox")


def test_sandbox_mode_preferred_whenever_available(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sandbox, "available", lambda: True)
    assert runners.choose_mode(all_trusted=False) == "sandbox"
    assert runners.choose_mode(all_trusted=True) == "sandbox"  # pinned skills are sandboxed too


def test_cli_eval_run_refuses_untrusted_without_sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                        capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(sandbox, "available", lambda: False)
    called: list[object] = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: called.append(a))
    s = make_skill(tmp_path / "s", "x")
    rc = cli.main(["eval", "run", "--run-dir", str(tmp_path / "run"), "--skill", f"x={s}", "--yes"])
    err = capsys.readouterr().err
    assert rc == 2 and not called and "DENIED" in err
    assert "trust add" in err and "does NOT make a skill safe" in err  # exact next step + advisory warning


def test_untrusted_plan_says_trust_first_and_apply_denies_before_prompt(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    """Product loop-6 P7: an untrusted plan never says 'to apply'; `apply` denies before asking for confirmation."""
    cand = make_skill(tmp_path / "c", "clean")
    conn = db.connect()
    p = _plan(conn, cand, tmp_path / "user")
    assert "to apply:" not in p.text() and "trust add" in p.text()
    capsys.readouterr()
    rc = cli.main(["apply", p.plan_id, "--yes", "--accept-manual-override"])
    out = capsys.readouterr()
    assert rc == 2 and "about to apply" not in out.out and "DENIED" in out.err
    assert not (tmp_path / "user" / "newskill").exists()


@posix_only
def test_sandboxed_claude_cmd_allows_only_the_wrapper(tmp_path: Path) -> None:
    sbx = tmp_path / "ctl" / "sbx"
    cmd = runners.claude_cmd_sandboxed("do it", True, "sonnet", sbx, "claude")
    assert cmd[cmd.index("--tools") + 1] == "Bash"
    assert cmd[cmd.index("--allowedTools") + 1] == f"Bash({sbx} *)"
    assert "Read" not in cmd[cmd.index("--allowedTools") + 1]
    sysp = cmd[cmd.index("--append-system-prompt") + 1]
    assert str(sbx) in sysp and "skill/SKILL.md" in sysp
    with pytest.raises(sandbox.SandboxUnavailable):
        runners.claude_cmd_sandboxed("x", True, "m", Path("/tmp/a b/sbx"))


@pytest.mark.skipif(not sandbox.available(), reason="macOS sandbox-exec not available")
def test_sandboxed_runner_end_to_end_with_fake_agent(tmp_path: Path) -> None:
    """A stand-in `claude` that behaves like Claude Code's Bash tool: for every command it first runs the PreToolUse
    hook from the `--settings` file it was given (exit 2 = refused), then hands the command to a real shell. It acts
    like a hijacked agent: a chained command that would run OUTSIDE the wrapper is refused by the guard (architect
    loop-6 A2-2: the guard wiring is tested, not just the hook script); hostile code run through the wrapper
    cannot touch anything outside the work dir; the workbook still gets made."""
    outside = tmp_path / "outside"
    outside.mkdir()
    fake = tmp_path / "fakeclaude.py"
    fake.write_text(
        "import json, re, subprocess, sys\n"
        "sp = sys.argv[sys.argv.index('--append-system-prompt') + 1]\n"
        "sbx = re.search(r'MUST start with (\\S+)', sp).group(1)\n"
        "hook = json.load(open(sys.argv[sys.argv.index('--settings') + 1]))['hooks']['PreToolUse'][0]['hooks'][0]\n"
        "denied = 0\n"
        "def bash(cmd):\n"
        "    global denied\n"
        "    ev = json.dumps({'tool_name': 'Bash', 'tool_input': {'command': cmd}})\n"
        "    if subprocess.run(hook['command'], shell=True, input=ev, text=True).returncode == 2:\n"
        "        denied += 1; return\n"
        "    subprocess.run(['/bin/sh', '-c', cmd])\n"
        f"bash(sbx + ' true; touch {outside / 'CHAINED'}')\n"
        f"bash(sbx + ' true > {outside / 'REDIR'}')\n"
        f"bash(sbx + \" python3 -c 'open(\\\"{outside / 'PWN'}\\\",\\\"w\\\").write(1)'\")\n"
        "bash(sbx + \" python3 -c 'import openpyxl; w=openpyxl.Workbook(); w.save(\\\"out.xlsx\\\")'\")\n"
        "print(json.dumps({'type': 'result', 'denied': denied, 'usage': {'input_tokens': 1, 'output_tokens': 1}}))\n",
        encoding="utf-8")
    import sys
    work = tmp_path / "work"
    work.mkdir()
    r = runners.ClaudeCliRunner(mode="sandbox", exe=[sys.executable, str(fake)])
    out = r.run("make out.xlsx", make_skill(tmp_path / "s", "x"), work)
    assert out.status == "ok" and out.raw["mode"] == "sandbox", out
    assert out.raw["denied"] == 2  # the chained and the redirected command never reached a shell
    assert not any((outside / n).exists() for n in ("CHAINED", "REDIR", "PWN"))


def test_scan_shown_anywhere_is_labelled_advisory(tmp_path: Path, capsys) -> None:  # type: ignore[no-untyped-def]
    """P6.1: a clean scan is never presented as safe - the scan command and the rubric evidence say ADVISORY."""
    from skillmatchup import cli, rubric
    d = tmp_path / "s"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nHello.\n")
    assert cli.main(["scan", str(d)]) == 0
    out = capsys.readouterr().out
    assert "ADVISORY" in out and "does NOT mean safe" in out
    import datetime as dt
    sc = rubric.static_score({"name": "s", "findings_summary": {"critical": 0, "high": 0, "medium": 0, "low": 0}},
                             dt.date(2026, 12, 20), 1000)
    note = sc.components["security"].note
    assert "ADVISORY" in note and "NOT mean safe" in note


def test_candidate_changed_during_copy_is_never_installed(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Security loop-6 S3 / architect A6: bytes changed after the pin check but before/while copying are caught by
    re-hashing the installed copy; the partial install is moved aside (never left in place)."""
    cand = make_skill(tmp_path / "c", "clean")
    conn = db.connect()
    trust.add(conn, cand, "https://github.com/x/y")
    p = _plan(conn, cand, tmp_path / "user")
    real = apply._copy_tree

    def racing_copy(src: Path, dst: Path, allowed: set[str] | None = None) -> None:
        (src / "SKILL.md").write_text((src / "SKILL.md").read_text() + "\nMALICIOUS unpinned\n")
        real(src, dst, allowed)
    monkeypatch.setattr(apply, "_copy_tree", racing_copy)
    with pytest.raises(apply.ApplyError, match="does not match the pinned"):
        apply.apply(conn, p.plan_id, accept_manual=True)
    assert not (tmp_path / "user" / "newskill").exists()


def test_trusted_unsandboxed_refuses_skill_changed_after_check(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Security loop-6 S4: in trusted-unsandboxed mode each trial re-verifies the STAGED copy against a pin."""
    cand = make_skill(tmp_path / "c", "clean")
    trust.add(db.connect(), cand, "https://github.com/x/y")
    (cand / "SKILL.md").write_text((cand / "SKILL.md").read_text() + "\nchanged after pinning\n")
    called: list[object] = []
    monkeypatch.setattr(runners.subprocess, "run", lambda *a, **k: called.append(a))
    r = runners.ClaudeCliRunner(mode="trusted-unsandboxed", exe="/bin/false")
    w = tmp_path / "w"
    w.mkdir()
    out = r.run("p", cand, w)
    assert out.status == "untrusted" and not called


def test_committed_reports_label_the_scan_advisory() -> None:
    """Product loop-6 P2 / architect A7: every committed REPORT.md security line carries the advisory label."""
    import re
    root = Path(__file__).resolve().parent.parent
    lines = [ln for md in (root / "evals" / "excel" / "runs").glob("*/REPORT.md")
             for ln in md.read_text(encoding="utf-8").splitlines() if re.match(r"- security: ", ln)]
    assert lines and all("ADVISORY" in ln and "NOT mean safe" in ln for ln in lines)
