"""Phase 12: the new name, the license, and an export that can be exported again."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from skillmatchup import gate, sandbox, security

ROOT = Path(__file__).resolve().parents[1]
OLD = "Skill" + "Radar"


def test_the_former_name_is_found_where_it_may_not_be(tmp_path: Path) -> None:
    link = f"[{OLD}](https://github.com/changchangidea-oss/{OLD})"
    files = {"README.md": f"compared with {link}", "CHANGELOG.md": OLD, "docs/NAMES.md": OLD, "audits/a.json": OLD,
             "evals/live/x.json": OLD, "src/a.py": OLD.upper() + "_HOME", "docs/B.md": f"see {link}",
             "evals/demo/demo-output.txt": OLD.lower(), "c.py": 'home() / "radar' + '.db"', f"src/{OLD.lower()}.py": "",
             "d.py": "".join(f"[{c.upper()}{c}]" for c in OLD.lower())}
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert gate.former_name(tmp_path, sorted(files)) == [
        "c.py", "d.py", "docs/B.md", "evals/demo/demo-output.txt", "src/a.py", f"src/{OLD.lower()}.py"]
    (tmp_path / "README.md").write_text(f"{link} {OLD}", encoding="utf-8")
    assert gate.former_name(tmp_path, ["README.md"]) == ["README.md"]


def test_the_license_names_the_owner_on_github(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert gate.mit_everywhere() == []
    for f in ("LICENSE", "pyproject.toml", "README.md"):
        (tmp_path / f).write_bytes((ROOT / f).read_bytes())
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    assert gate.mit_everywhere() == []
    lic, py = tmp_path / "LICENSE", tmp_path / "pyproject.toml"
    lic.write_text("\n".join(lic.read_text(encoding="utf-8").splitlines()[:5]), encoding="utf-8")
    py.write_text(py.read_text(encoding="utf-8").replace(" }]", ' }, { name = "Someone" }]', 1), encoding="utf-8")
    assert gate.mit_everywhere() == ["LICENSE", "pyproject.toml"]


def test_a_secret_in_the_recorded_runs_is_found(tmp_path: Path) -> None:
    """S12-2: they are published, so the self-scan reads them."""
    run = tmp_path / "evals" / "excel" / "runs" / "x"
    run.mkdir(parents=True)
    (run / "agent.json").write_text('{"result": "ghp_' + "a1B2" * 9 + '"}', encoding="utf-8")
    assert security.scan_dir(tmp_path, security.SECRET_RULES, skip=security.SELF_SKIP)


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the export script is for macOS and Linux")
def test_only_the_public_author_is_no_private_identifier(tmp_path: Path) -> None:
    """The public author is in LICENSE and in every public commit. Exact lines only (S12-4)."""
    text = (ROOT / "scripts" / "export_public.sh").read_text(encoding="utf-8")
    a = text.index('grep -v -x -F -e "${author')
    keep = text[a:text.index("|| true)", a)]
    names = f"{gate.HOLDER}\n{gate.HOLDER_MAIL}\nPrivate Person\n1+private@users.noreply.github.com\nx{gate.HOLDER}\n"
    cp = subprocess.run(["bash", "-c", f'builder=b; author="{gate.HOLDER} <{gate.HOLDER_MAIL}>"; {keep}'], input=names,
                        capture_output=True, text=True, check=True)
    assert cp.stdout.splitlines() == ["Private Person", "1+private@users.noreply.github.com", f"x{gate.HOLDER}"]


@pytest.mark.skipif(sys.platform.startswith("win"), reason="the export script is for macOS and Linux")
@pytest.mark.parametrize("plant", ["", "document", "file name", "git address", "public git address"])
def test_the_export_hides_ids_and_finds_names_everywhere(plant: str, tmp_path: Path) -> None:
    """S12-3, S12-5, S12-6, S12-7, S12-8: the real script on a small repository; `uv run` is this Python."""
    repo, tools, out = tmp_path / "repo", tmp_path / "tools", tmp_path / "out"
    (repo / "scripts").mkdir(parents=True)
    (repo / "scripts" / "export_public.sh").write_bytes((ROOT / "scripts" / "export_public.sh").read_bytes())
    (repo / "evals" / "live").mkdir(parents=True)
    (repo / "evals" / "demo").mkdir()
    (repo / "evals" / "demo" / "demo-output.txt").write_text("no demo here\n", encoding="utf-8")
    rec = {"session_id": "11112222-3333", "tool": "toolu_01AbCdEfGh", "at": "2026-01-02T20:00:00-05:00"}
    (repo / "evals" / "live" / "agent.json").write_text(json.dumps(rec), encoding="utf-8")
    if plant == "document":
        with zipfile.ZipFile(repo / "evals" / "a.docx", "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", "<w>zebraperson</w>" * 9)
    if plant == "file name":
        (repo / "zebraperson.md").write_text("x", encoding="utf-8")
    # the address in git's settings is an identifier, unless it is the public author's own (2026-12-25)
    mail = {"git address": "zebra@example.invalid", "public git address": gate.HOLDER_MAIL}.get(plant)
    if mail:
        (repo / "contact.md").write_text(mail, encoding="utf-8")
    tools.mkdir()
    (tools / "uv").write_text(f'#!/bin/sh\nshift 3\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    (tools / "uv").chmod(0o755)
    who = {f"GIT_{x}_{y}": "someone@example.invalid" for x in ("AUTHOR", "COMMITTER") for y in ("NAME", "EMAIL")}
    env = {**os.environ, **who, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
           "PYTHONPATH": str(ROOT / "src"), "SKILLMATCHUP_EXPORT_EXTRA": "zebraperson"}
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"]):
        subprocess.run(["git", *args], cwd=repo, env=env, check=True)
    if mail:
        subprocess.run(["git", "config", "user.email", mail], cwd=repo, env=env, check=True)
    cp = subprocess.run(["bash", "scripts/export_public.sh", str(out)], cwd=repo, env=env, capture_output=True,
                        text=True, check=False)
    if plant not in ("", "public git address"):
        hit = "HIT (an owner/machine identifier)" if plant == "git address" else "HIT in a document or a file name"
        assert cp.returncode == 1 and hit in cp.stderr, cp.stderr
        assert not (out / ".git").exists() and (out / "EXPORT_FAILED.txt").is_file()
        return
    assert cp.returncode == 0, cp.stderr
    got = json.loads((out / "evals" / "live" / "agent.json").read_text(encoding="utf-8"))
    assert got["at"] == "2026-01-03T01:00:00+00:00" and got["session_id"].startswith("redacted-")
    assert got["tool"].startswith("toolu_") and got["tool"] != rec["tool"]
    log = subprocess.run(["git", "log", "--format=%an|%ae|%cn|%ce|%ad"], cwd=out, capture_output=True, text=True,
                         check=True).stdout.strip()
    assert log.startswith("|".join([gate.HOLDER, gate.HOLDER_MAIL] * 2)) and log.endswith("+0000")


@pytest.mark.skipif(not sandbox.available(), reason="needs the macOS sandbox")
def test_homebrews_python_can_load_its_libraries_and_nothing_else(tmp_path: Path,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """Public CI, 2026-12-23: sqlite3 could not be imported, so a right SQL answer scored 0."""
    cellar = tmp_path.resolve() / "home+brew" / "Cellar"
    lib = cellar / "sqlite" / "3.51" / "lib"
    names = {"lib": lib / "libsqlite3.dylib", "other file": lib / "notes.txt", "deeper": lib / "x" / "a.dylib",
             "config": cellar / "sqlite" / "3.51" / "etc.dylib", "outside": cellar.parent / "etc" / "lib" / "a.dylib",
             "no match for a dot or plus": tmp_path.resolve() / "homeebrew/Cellar/a/1/lib/a.dylib"}
    for p in names.values():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()
    (work / "probe.py").write_text(f"""
import json
out = {{}}
for k, p in {({k: str(p) for k, p in names.items()})!r}.items():
    try:
        out[k] = open(p).read()
    except OSError:
        out[k] = "denied"
print(json.dumps(out))
""", encoding="utf-8")
    real = sandbox.interpreter_dirs()
    denied = json.loads(sandbox.run(["python3", "probe.py"], work, tmp_path / "ctl1").stdout)
    assert set(denied.values()) == {"denied"}  # another Python: no Homebrew folder is opened
    monkeypatch.setattr(sandbox, "interpreter_dirs", lambda: [*real, str(cellar / "python@3.14" / "3.14.1" / "F")])
    got = json.loads(sandbox.run(["python3", "probe.py"], work, tmp_path / "ctl2").stdout)
    assert got.pop("lib") == "x" and set(got.values()) == {"denied"}
