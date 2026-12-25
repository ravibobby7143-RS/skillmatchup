"""Phase 13: `suggest`, `digest --peek` and the agent skill (ACCEPTANCE P13.1-P13.7)."""
from __future__ import annotations

import builtins
import json
import os
import re
import shlex
import socket
import sys
import urllib.parse
from pathlib import Path

import pytest

from skillmatchup import cli, config, db, digest, frontmatter, inventory, netguard, security, suggest
from tests.conftest import make_skill
from tests.test_phase7 import _user
from tests.test_phase9 import World, _run, world  # noqa: F401 - `world` is a fixture
from tests.test_phase10 import GOOD, online  # noqa: F401 - a fixture

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "skillmatchup" / "SKILL.md"
SECRET = "zebracorp"  # stands for every private name


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(netguard._OPENER, "open", lambda *a, **k: pytest.fail("a request was sent"))
    monkeypatch.setattr(socket.socket, "connect", lambda *a, **k: pytest.fail("a connection was opened"))


@pytest.fixture
def projects(tmp_path: Path) -> Path:
    """A folder of projects in which every name and every content of the user holds SECRET."""
    p = tmp_path / f"{SECRET}-work"
    api = p / f"{SECRET}-api"
    files = {"Dockerfile": f"FROM {SECRET}", "pyproject.toml":
             f'[project]\nname = "{SECRET}"\ndependencies = ["fastapi>=1", "{SECRET}-lib", "ccxt"]\n',
             f"{SECRET}.tf": SECRET, "a.tf": "x", "b.tf": "x", f"{SECRET}.pdf": "x",
             "web/package.json": json.dumps({"name": SECRET, "dependencies": {"react": "1", f"@{SECRET}/ui": "1"}}),
             ".github/workflows/ci.yml": SECRET, ".env": f"KEY={SECRET}", ".hidden/Cargo.toml": "x",
             "node_modules/vue/package.json": '{"dependencies": {"vue": "1"}}'}
    for name, text in files.items():
        (api / name).parent.mkdir(parents=True, exist_ok=True)
        (api / name).write_text(text, encoding="utf-8")
    return p


def _tty(monkeypatch: pytest.MonkeyPatch, *answers: str) -> list[str]:
    asked: list[str] = []
    left = list(answers)

    def answer(prompt: str = "") -> str:
        asked.append(prompt)
        if not left:
            raise EOFError
        return left.pop(0)
    monkeypatch.setattr(builtins, "input", answer)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    return asked


def _consent() -> list[str]:
    return [r[0] for r in db.connect().execute("SELECT service FROM consent ORDER BY service")]


# ---- P13.1

def test_topics_come_from_installed_skills_with_evidence(tmp_path: Path, no_network: None,
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    d = make_skill(_user(tmp_path), "ship-it")
    (d / "SKILL.md").write_text("---\nname: ship-it\ndescription: Builds Docker images; github-actions too\n---\nx\n",
                                encoding="utf-8")
    assert cli.main(["suggest", "--json"]) == 0
    r = json.loads(capsys.readouterr().out)
    got = {p["topic"]: p for p in r["proposed"]}
    assert set(got) == {"excel", "docker", "github actions"} and r["added"] == [] and r["projects_looked_at"] is False
    assert got["excel"]["evidence"] == ["1 installed skill: xlsx-tools"]
    assert got["excel"]["searched_as"] == ["excel", "xlsx", "spreadsheet"]
    assert got["docker"]["searched_as"] == ["docker"]
    assert config.interests() == [] and _consent() == []


def test_a_word_inside_another_word_is_no_topic(tmp_path: Path) -> None:
    d = make_skill(_user(tmp_path), "notes")
    (d / "SKILL.md").write_text("---\nname: dockerless\ndescription: overreact, reactive, my-react-ive pythonic\n---\n",
                                encoding="utf-8")
    assert suggest.from_skills(inventory.scan()) == {}


def test_every_topic_is_from_the_fixed_list_and_can_be_watched() -> None:
    every = {*suggest.FILES, *suggest.ENDINGS, *suggest.PACKAGES, *suggest.WORDS, "github actions"}
    for t in every:
        assert suggest.searched_as(t) and "," not in t, t
    assert not {"react", "docker"} - set(suggest.WORDS)


def test_a_crafted_skill_name_draws_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    d = make_skill(_user(tmp_path), "x")
    (d / "SKILL.md").write_text("---\nname: excel\x1b[2J\u202e\ndescription: x\n---\n", encoding="utf-8")
    assert cli.main(["suggest"]) == 0
    o = capsys.readouterr().out
    assert "excel" in o and "\x1b" not in o and "\u202e" not in o


# ---- P13.2

def test_no_project_is_looked_at_without_the_option(tmp_path: Path, projects: Path, monkeypatch: pytest.MonkeyPatch,
                                                    no_network: None, capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    monkeypatch.chdir(projects)
    monkeypatch.setattr(suggest, "from_projects", lambda *a: pytest.fail("projects were looked at"))
    for args in (["suggest"], ["suggest", "--json"], ["suggest", "--add", "docker"], ["check"], ["digest", "--peek"],
                 ["watch", "list"], ["digest", "--offline"]):
        assert cli.main(args) == 0
    assert "your projects: not looked at" in capsys.readouterr().out
    asked = _tty(monkeypatch, "", "")  # Enter at the question is a no
    assert cli.main(["suggest"]) == 0
    assert "Folder with your projects" in asked[0] and config.interests() == ["custom:docker"]


def test_without_the_option_no_file_of_a_project_is_opened(tmp_path: Path, projects: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """Not only our own function: no listing and no reading below the folder, by whatever way."""
    make_skill(_user(tmp_path), "xlsx-tools")
    monkeypatch.chdir(projects)
    touched: list[str] = []
    on = [True]

    def hook(event: str, args: tuple[object, ...]) -> None:
        if on[0] and event in ("open", "os.listdir", "os.scandir") and args and f"{SECRET}-api" in str(args[0]):
            touched.append(str(args[0]))
    sys.addaudithook(hook)
    try:
        assert cli.main(["suggest"]) == 0
        assert touched == []
        assert cli.main(["suggest", "--projects", str(projects)]) == 0  # the hook does see a real look
        assert touched
    finally:
        on[0] = False


def test_projects_give_topics_and_counts_but_no_name(projects: Path, no_network: None,
                                                     capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["suggest", "--projects", str(projects), "--json"]) == 0
    raw = capsys.readouterr()
    got = {p["topic"]: p["evidence"] for p in json.loads(raw.out)["proposed"]}
    assert got["docker"] == ["your projects: Dockerfile (1x)"]
    assert got["terraform"] == ["your projects: *.tf files (3x)"]
    assert got["react"] == ["your projects: the package react (1x)"]
    assert {"fastapi", "trading", "python", "javascript", "github actions"} <= set(got)
    assert not {"rust", "vue", "docs"} & set(got)  # hidden, generated, and one PDF only
    assert cli.main(["suggest", "--projects", str(projects)]) == 0
    raw2 = capsys.readouterr()
    assert "on this computer only" in raw2.out
    for text in (raw.out, raw.err, raw2.out, raw2.err):
        assert SECRET not in text and str(projects) not in text


def test_nothing_about_projects_is_stored(projects: Path, no_network: None) -> None:
    assert cli.main(["suggest", "--projects", str(projects)]) == 0
    assert cli.main(["suggest", "--add", "docker, react"]) == 0
    for f in db.home().rglob("*"):
        assert SECRET not in f.name and (not f.is_file() or SECRET.encode() not in f.read_bytes()), f


@pytest.mark.parametrize("bad", ["home", "above", "root", "missing", "file"])
def test_a_home_folder_or_a_disk_is_not_a_project_folder(bad: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "f").write_text("x")
    where = {"home": tmp_path / "userhome", "above": tmp_path, "root": Path(tmp_path.anchor),
             "missing": tmp_path / "nope", "file": tmp_path / "f"}[bad]
    monkeypatch.setattr(suggest, "from_projects", lambda *a: pytest.fail("it was looked at"))
    assert cli.main(["suggest", "--projects", str(where)]) == 2
    assert "error: that is" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform.startswith("win"), reason="links need a right on Windows")
def test_links_out_of_the_folder_are_not_followed(tmp_path: Path) -> None:
    out, inside = tmp_path / "outside", tmp_path / "p"
    out.mkdir()
    inside.mkdir()
    (out / "Cargo.toml").write_text("x")
    (out / "package.json").write_text('{"dependencies": {"react": "1"}}')
    (inside / "link").symlink_to(out, target_is_directory=True)
    (inside / "package.json").symlink_to(out / "package.json")
    os.mkfifo(inside / "requirements.txt")  # opening it would wait for ever
    got, _ = suggest.from_projects([inside])
    assert "rust" not in got and "react" not in got


def test_broken_manifests_and_overlapping_folders(tmp_path: Path) -> None:
    for i, text in enumerate(("{", "[]", '{"dependencies": 5}', '{"dependencies": {"react": 1}}')):
        (tmp_path / f"p{i}").mkdir()
        (tmp_path / f"p{i}" / "package.json").write_text(text)
    (tmp_path / "p0" / "pyproject.toml").write_text('project = 5\n[tool]\npoetry = "x"\n')
    (tmp_path / "p1" / "pyproject.toml").write_bytes(b"\xff\xfe")
    (tmp_path / "p2" / "requirements.txt").write_text("# react\nDjango==5\n-r other.txt\n\n")
    got, notes = suggest.from_projects([tmp_path, tmp_path / "p3"])
    assert got["react"].evidence == ["your projects: the package react (1x)"] and "django" in got and notes == []


def test_a_huge_folder_is_cut_off_and_said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(suggest, "MAX_FILES", 5)
    for i in range(4):
        (tmp_path / str(i)).mkdir()
        for k in range(3):
            (tmp_path / str(i) / f"{k}.py").write_text("")
    assert suggest.from_projects([tmp_path])[1] == ["stopped after 5 files; the rest was not looked at"]


# ---- P13.3

def test_without_a_terminal_it_only_proposes(tmp_path: Path, no_network: None, monkeypatch: pytest.MonkeyPatch,
                                             capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    monkeypatch.setattr(builtins, "input", lambda *a: pytest.fail("it asked without a terminal"))
    assert cli.main(["suggest"]) == 0
    o = capsys.readouterr().out
    assert "nothing added" in o and config.interests() == [] and not config.path().exists()
    line = re.search(r"`(.* suggest --add .*)`", o)
    assert line
    argv = shlex.split(line[1])
    assert cli.main(argv[argv.index("skillmatchup") + 1 if "skillmatchup" in argv else argv.index("suggest"):]) == 0
    assert config.interests() == ["excel"] and _consent() == []


@pytest.mark.parametrize("answers,added,consent,rc", [
    (["", ""], [], [], 0),
    (["", "1", "n"], [], [], 1),
    (["", "1", ""], [], [], 1),
    (["", "1", "y", "n"], ["excel"], [], 0),
    (["", "1", "y"], ["excel"], [], 0),  # Ctrl-D at the network question is a no
    (["", "Kubernetes Helm, 1", "y", "y"], ["custom:kubernetes helm", "excel"], ["github", "skills.sh"], 0),
    (["", "all", "y", "n"], ["excel"], [], 0),
    (["", "7"], [], [], 2),
])
def test_the_user_picks_edits_and_confirms(answers: list[str], added: list[str], consent: list[str], rc: int,
                                           tmp_path: Path, no_network: None, monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    asked = _tty(monkeypatch, *answers)
    assert cli.main(["suggest"]) == rc
    assert config.interests() == added and _consent() == consent
    if len(answers) > 2:  # what would be searched is said before the yes
        assert "searched as: excel, xlsx, spreadsheet" in capsys.readouterr().out and "[y/N]" in asked[2]


def test_add_is_all_or_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    for bad in (["--add", "docker, the"], ["--add", ""], ["--add", " , "], ["--add", "all"], ["--add", "3"],
                ["--add", ", ".join(f"topic{i}" for i in range(21))], ["--allow-network"],
                ["--add", "docker", "--projects", "."]):
        assert cli.main(["suggest", *bad]) == 2, bad
        assert config.interests() == [] and _consent() == [] and config.get("watch.from_skills") is True
    assert cli.main(["suggest", "--add", "docker, Docker, excel"]) == 0
    assert config.interests() == ["custom:docker", "excel"]
    assert cli.main(["suggest", "--add", "docker"]) == 0 and "already" in capsys.readouterr().out


def test_what_is_watched_is_not_proposed_again(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    config.add_interest("excel", muted=True)
    assert cli.main(["suggest", "--json"]) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["proposed"] == [] and r["already"] == ["excel"]


# ---- P13.4

def _searched(w: World) -> set[str]:  # noqa: F811
    out = set()
    for u in w.urls:
        p = urllib.parse.urlsplit(u)
        q = urllib.parse.parse_qs(p.query).get("q", [""])[0]
        if p.hostname == "skills.sh":
            out.add(q)
        elif p.path.startswith("/search/") and "repo:" not in q:
            out.add(q.split(" skill in:")[0])
    return out


def test_only_approved_words_are_searched(world: World, tmp_path: Path, projects: Path,  # noqa: F811
                                          capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    make_skill(_user(tmp_path), f"{SECRET}-pdf")
    assert cli.main(["suggest", "--projects", str(projects)]) == 0
    assert cli.main(["digest"]) == 0 and world.urls == []  # no yes yet
    assert cli.main(["suggest", "--add", "docker"]) == 0
    assert "nothing is searched yet" in capsys.readouterr().out
    assert cli.main(["digest"]) == 0 and world.urls == []  # a yes to the topic is no yes to requests
    assert cli.main(["suggest", "--add", "docker, terraform", "--allow-network"]) == 0
    assert "GitHub's search: docker, terraform" in capsys.readouterr().out and world.urls == []
    assert cli.main(["digest"]) == 0
    assert _searched(world) == {"docker", "terraform"}
    assert SECRET not in urllib.parse.unquote(" ".join(world.urls)) + netguard.request_log().read_text()
    config.set_value("watch.from_skills", "on")
    assert cli.main(["digest"]) == 0
    assert {"excel", "pdf"} <= _searched(world)  # as before phase 13


def test_a_plain_watch_add_keeps_the_topics_of_your_skills(tmp_path: Path) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    config.add_interest("docker")
    assert digest.watched(inventory.scan()) == ["excel", "custom:docker"]
    config.approve(["docker"])
    assert digest.watched(inventory.scan()) == ["custom:docker"]
    assert digest.compared(inventory.scan()) == ["excel", "custom:docker"]


# ---- P13.5

def test_peek_shows_and_nothing_counts_as_told(online: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
                                               capsys: pytest.CaptureFixture[str]) -> None:
    online.add("a/one", "trading-best", GOOD, stars=1000)
    skill = make_skill(_user(tmp_path), "notes")
    before = frontmatter.tree_hash(skill)
    cli.main(["watch", "add", "trading"])
    o = _run(capsys, "digest", "--peek")
    assert "nothing new" in o and "never searched:" in o and "trading" in o and "not cached" not in o
    assert online.urls == []
    assert cli.main(["discover", "trading", "--yes"]) == 0  # something is stored now
    n = len(online.urls)
    state = {f.name: f.read_bytes() for f in db.home().glob("*.json")}
    told = db.connect().execute("SELECT * FROM digest_state ORDER BY 1").fetchall()
    first = _run(capsys, "digest", "--peek")
    assert "a/one/skills/trading-best" in first and _run(capsys, "digest", "--peek") == first
    assert len(online.urls) == n
    assert {f.name: f.read_bytes() for f in db.home().glob("*.json")} == state
    assert db.connect().execute("SELECT * FROM digest_state ORDER BY 1").fetchall() == told
    assert "a/one/skills/trading-best" in _run(capsys, "digest")  # the real one still tells it
    assert "nothing new" in _run(capsys, "digest", "--peek")
    assert frontmatter.tree_hash(skill) == before


@pytest.mark.parametrize("other", [["--notify"], ["--out", "x.txt"], ["--scheduled"], ["--allow-upstream-check"]])
def test_peek_stands_alone(other: list[str]) -> None:
    assert cli.main(["digest", "--peek", *other]) == 2 and _consent() == []


# ---- P13.6

def _commands(text: str) -> list[str]:
    return [x for b in re.findall(r"```bash\n(.*?)```", text, re.S) for x in b.splitlines() if x.strip()]


def test_the_agent_skill_is_well_formed_and_clean() -> None:
    doc = frontmatter.parse(SKILL.read_text(encoding="utf-8"))
    assert doc.name == SKILL.parent.name == "skillmatchup" and 100 < len(doc.description) <= 1024
    for word in ("outdated", "better skill", "update", "replace", "without explicit approval"):
        assert word in doc.description, word
    assert doc.meta["license"] == "MIT" and [p.name for p in SKILL.parent.iterdir()] == ["SKILL.md"]
    assert security.scan_dir(SKILL.parent) == []
    assert len(doc.raw.splitlines()) < 200


def test_every_command_of_the_agent_skill_is_a_real_one(tmp_path: Path, no_network: None,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    text = SKILL.read_text(encoding="utf-8")
    (tmp_path / "userhome" / "code").mkdir()
    ran = []
    for c in _commands(text):
        argv = shlex.split(c.replace("$HOME", str(tmp_path / "userhome").replace("\\", "/")))[1:]
        if argv == ["--version"]:
            continue
        if argv == ["digest"]:  # the one that searches: only after `--allow-network`
            assert any("--allow-network" in x for x in ran)
            continue
        assert cli.main(argv) == 0, c
        ran.append(c)
    assert len(ran) == 5
    parser = cli.build_parser()
    fill = {"<folder>": "f", "<url>": "https://x.example", "<sha>": "a" * 40, "<plan-id>": "p1a2b3c4d"}
    inline = [x for x in re.findall(r"`skillmatchup ([^`]+)`", text) if "..." not in x]
    assert len(inline) >= 5
    for x in inline:
        for k, v in fill.items():
            x = x.replace(k, v)
        parser.parse_args(shlex.split(x))


def test_the_agent_skill_looks_first_and_changes_last() -> None:
    text = SKILL.read_text(encoding="utf-8")
    look = text[text.index("## 1. Look"):text.index("## 2.")]
    assert _commands(look) == ["skillmatchup check", "skillmatchup digest --peek", "skillmatchup suggest"]
    before_change = text[:text.index("## 4.")]
    assert not re.search(r"skillmatchup (apply|plan|trust|retire|rollback|eval)", before_change)
    change = text[text.index("## 4."):]
    order = [change.index(f"skillmatchup {w}") for w in ("scan", "trust add", "plan", "apply", "rollback")]
    assert order == sorted(order) and change.count("Ask:") == 2
    assert text.index("## 3. Search, after a yes") < text.index("--allow-network")


def test_looking_changes_no_skill_and_no_setting(tmp_path: Path, no_network: None) -> None:
    skill = make_skill(_user(tmp_path), "xlsx-tools")
    before = frontmatter.tree_hash(skill)
    for c in ("check", "digest --peek", "suggest", "suggest --json"):
        assert cli.main(c.split()) == 0
    assert frontmatter.tree_hash(skill) == before and not config.path().exists() and _consent() == []


# ---- P13.7

def test_the_readme_starts_with_the_skill() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    install = text[text.index("\n## Install\n"):]
    skill, uv = install.index("npx skills add ravibobby7143-RS/skillmatchup"), install.index("uv tool install")
    assert skill < uv
    assert text.index("npx skills add ravibobby7143-RS/skillmatchup") < text.index("uv tool install skillmatchup")
    assert "skillmatchup suggest" in text



