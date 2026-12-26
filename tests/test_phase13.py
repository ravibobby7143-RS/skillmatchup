"""Phase 13: `suggest`, `digest --peek` and the agent skill (ACCEPTANCE P13.1-P13.7)."""
from __future__ import annotations

import builtins
import json
import os
import re
import shlex
import shutil
import socket
import sys
import time
import urllib.parse
from pathlib import Path

import pytest

from skillmatchup import cli, config, db, digest, frontmatter, inventory, netguard, security, suggest, watchlist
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
    assert got["excel"]["evidence"] == ["1 installed skill (in the name): xlsx-tools"]
    assert got["excel"]["searched_as"] == ["excel", "xlsx", "spreadsheet"]
    assert got["docker"]["searched_as"] == ["docker"]
    assert config.interests() == [] and _consent() == []


@pytest.mark.parametrize("about,topics", [
    ("react to customer incidents. React to them fast. A swift answer to SWIFT messages; rust removal", set()),
    ("Do NOT use for docker or kubernetes. Works without terraform; docker-free", set()),
    ("Not for beginners. Writes React and SwiftUI apps, Swift too, with LaTeX papers", {"react", "swift", "latex"}),
    ("Deploys to kubernetes, not docker", {"kubernetes"}),
    ("Don't use it for docker", set()),
    ("No-code builds with React", {"react"}),
    ("Not only docker but kubernetes", {"docker", "kubernetes"}),
])
def test_everyday_words_and_denials_are_no_topics(about: str, topics: set[str], tmp_path: Path) -> None:
    d = make_skill(_user(tmp_path), "notes-x")
    (d / "SKILL.md").write_text(f"---\nname: helper\ndescription: {about}\n---\n", encoding="utf-8")
    assert set(suggest.from_skills(inventory.scan())) == topics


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


@pytest.mark.parametrize("bad", ["home", "above", "root", "missing", "file", "empty"])
def test_a_home_folder_or_a_disk_is_not_a_project_folder(bad: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                         capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "f").write_text("x")
    where = {"home": tmp_path / "userhome", "above": tmp_path, "root": Path(tmp_path.anchor),
             "missing": tmp_path / f"{SECRET}-nope", "file": tmp_path / "f", "empty": " "}[bad]
    monkeypatch.setattr(suggest, "from_projects", lambda *a: pytest.fail("it was looked at"))
    assert cli.main(["suggest", "--projects", str(where)]) == 2
    err = capsys.readouterr().err
    assert "error: that is" in err and SECRET not in err
    if isinstance(where, Path) and where.is_dir() and os.path.isdir(str(where).swapcase()):  # one folder, two spellings
        assert cli.main(["suggest", "--projects", str(where).swapcase()]) == 2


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
    assert suggest.from_projects([tmp_path])[1] == ["stopped after 5 files and folders; the rest was not looked at"]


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
    (["", "7", "8", "9"], [], [], 2),
    (["", "7", "1", "y", "n"], ["excel"], [], 0),  # a slip does not end it
    (["/no/such/folder", "", "1", "y", "n"], ["excel"], [], 0),
])
def test_the_user_picks_edits_and_confirms(answers: list[str], added: list[str], consent: list[str], rc: int,
                                           tmp_path: Path, no_network: None, monkeypatch: pytest.MonkeyPatch,
                                           capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    asked = _tty(monkeypatch, *answers)
    assert cli.main(["suggest"]) == rc
    assert config.interests() == added and _consent() == consent
    if len(answers) > 2:  # what would be searched is said before the yes
        assert ("sends these words:" in capsys.readouterr().out) == ("y" in answers)
        assert rc == 2 or any("Add these" in q for q in asked)


def test_add_is_all_or_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    for bad in (["--add", "docker, the"], ["--add", ""], ["--add", " , "], ["--add", "all"], ["--add", "3"],
                ["--add", ", ".join(f"topic{i}" for i in range(21)), "--allow-network"], ["--allow-network"],
                ["--add", ", ".join(f"topic{i}" for i in range(21))],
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
    assert "--allow-network`" in capsys.readouterr().out and config.active_interests() == []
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
        if argv[0] == "find":  # phase 15: shows its words and sends nothing (3), or needs a yes or a search first
            assert "--allow-network" in argv or cli.main(argv) == (2 if "--pick" in argv else 3), c
            continue
        assert cli.main(argv) == 0, c
        ran.append(c)
    assert len(ran) == 7
    parser = cli.build_parser()
    fill = {"<folder>": "f", "<url>": "https://x.example", "<sha>": "a" * 40, "<plan-id>": "p1a2b3c4d",
            "<why>": "w", "<topic>": "excel", "<old-folder>": "o", "<skills-folder>": "s", "<name>": "n"}
    inline = [x for x in re.findall(r"`skillmatchup ([^`]+)`", text) if "..." not in x]
    assert len(inline) >= 6
    for x in inline:
        for k, v in fill.items():
            x = x.replace(k, v)
        parser.parse_args(shlex.split(x))


def test_the_agent_skill_looks_first_and_changes_last() -> None:
    text = SKILL.read_text(encoding="utf-8")
    look = text[text.index("## 2. Look"):text.index("## 3.")]
    assert _commands(look) == ["skillmatchup check", "skillmatchup watch list", "skillmatchup digest --peek",
                               "skillmatchup suggest"]
    before_change = text[:text.index("## 5.")]
    assert not re.search(r"skillmatchup (apply|plan|trust|retire|rollback|eval)", before_change)
    change = text[text.index("## 5."):]
    change = change[change.index("Then one at a time"):]
    order = [change.index(f"skillmatchup {w}") for w in ("scan", "trust add", "plan", "apply", "rollback")]
    assert order == sorted(order) and change.count("Ask:") == 2
    search = text.index("## 4. Watch topics, after a yes")
    assert search < text.index("skillmatchup suggest --add") and "--allow-network" not in look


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





def test_the_words_are_told_without_adding_or_sending(no_network: None, capsys: pytest.CaptureFixture[str]) -> None:
    config.add_interest("crypto")
    before = config.path().read_bytes()
    assert cli.main(["suggest", "--words", "trading, Kubernetes Helm", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["words"] == [
        "crypto", "cryptocurrency", "defi", "trading", "stock analysis", "backtesting", "kubernetes helm"]
    for bad in (["--allow-network"], ["--projects", "."], ["--add", "docker"]):
        assert cli.main(["suggest", "--words", "trading", *bad]) == 2
    assert config.path().read_bytes() == before and _consent() == []


def test_a_watch_add_says_what_else_is_searched(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    assert "also looks for the topics of skills you have: excel" in _run(capsys, "watch", "add", "trading",
                                                                         "--allow-network")
    config.set_value("watch.from_skills", "off")
    assert "also looks" not in _run(capsys, "watch", "add", "crypto", "--allow-network")


@pytest.mark.parametrize("late", [False, True])
def test_the_change_steps_of_the_agent_skill_work(late: bool, world: World, tmp_path: Path,  # noqa: F811
                                                  capsys: pytest.CaptureFixture[str]) -> None:
    """Step 4 as written, for a replacement without an eval, without a terminal, and undone."""
    old = make_skill(_user(tmp_path), "xlsx", body="Mine.")
    before = frontmatter.tree_hash(old)
    world.add("a/one", "xlsx-pro",
              "Use openpyxl; .xlsx workbook formulas; preserve templates; number_format.\n\n# Use\nx")
    assert cli.main(["suggest", "--add", "excel", "--allow-network"]) == 0
    if len(told := _run(capsys, "digest")) and late:  # told days ago: nothing repeats the commands (audit P13-7)
        assert "nothing new" in _run(capsys, "digest", "--peek")
        assert cli.main(["--json", "watch", "list"]) == 0
        copy = json.loads(capsys.readouterr().out)[0]["copy"]
        folder, url, sha = copy["folder"], copy["url"], copy["commit"]
        plain = _run(capsys, "watch", "list")
        assert folder in plain and f"commit {sha}" in plain
    else:
        folder = shlex.split(next(x for x in told.splitlines() if "skillmatchup" in x and " scan " in x))[-1]
        url, sha = "https://github.com/a/one/tree/main/skills/xlsx-pro", "a" * 40
    text = SKILL.read_text(encoding="utf-8")
    change = text[text.index("## 5."):]
    steps = [x for x in re.findall(r"`skillmatchup ([^`]+)`", change) if "..." not in x and "retire" not in x]
    plans = [x for x in steps if x.startswith("plan ")]
    assert ["INSTALL" in x for x in plans] == [True, False]
    steps = [x for x in steps if x not in plans]
    steps.insert(2, plans[1])
    steps[3] += " --accept-manual-override"
    fill = {"<folder>": folder, "<url>": url, "<sha>": sha, "<why>": "asked", "<topic>": "excel",
            "<old-folder>": str(old), "<skills-folder>": str(old.parent), "<name>": "xlsx"}
    after = {}
    for x in steps:
        argv = shlex.split(x)
        argv = [fill.get(a, a) for a in argv]
        out = _run(capsys, *argv)
        if m := re.search(r"\bPLAN (p[0-9a-f]{8,})\b", out):
            fill["<plan-id>"] = m[1]
        after[argv[0]] = frontmatter.tree_hash(old)
    assert after["plan"] == before != after["apply"] and after["rollback"] == before


@pytest.mark.parametrize("before", [False, True])
@pytest.mark.parametrize("way", ["terminal", "agent"])
@pytest.mark.parametrize("yes", [False, True])
def test_the_network_yes_is_about_everything_that_is_sent(before: bool, way: str, yes: bool, world: World,  # noqa: F811
                                                          monkeypatch: pytest.MonkeyPatch,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    """S13-1, S13-2: an older topic is named too, and an older yes to requests is no yes for new topics."""
    config.add_interest("older words")
    if before:
        for x in ("skills.sh", "github"):
            netguard.grant(db.connect(), x)
    if way == "agent":
        assert cli.main(["suggest", "--words", "docker"]) == 0
        assert "older words, docker" in capsys.readouterr().out
        assert cli.main(["suggest", "--add", "docker", *(["--allow-network"] if yes else [])]) == 0
    else:
        said: list[str] = []
        asked = _tty(monkeypatch, "", "docker", "y", "y" if yes else "n")
        real = builtins.input
        monkeypatch.setattr(builtins, "input", lambda q="": said.append(capsys.readouterr().out) or real(q))
        assert cli.main(["suggest"]) == 0
        assert len(asked) == 4 and "older words, docker" in said[3]  # before the answer, not after it
    assert cli.main(["digest"]) == 0
    assert _searched(world) == ({"older words", "docker"} if yes else {"older words"} if before else set())
    if before and not yes:
        capsys.readouterr()
        assert cli.main(["suggest", "--add", "docker, older words"]) == 0  # said again, for the muted one only
        o = capsys.readouterr().out
        assert "watch unmute docker" in o and "unmute 'older" not in o
        assert cli.main(["watch", "unmute", "docker"]) == 0 and "custom:docker" in config.active_interests()


@pytest.mark.parametrize("how", ["mute", "snooze"])
def test_an_approved_topic_is_active_again(how: str, capsys: pytest.CaptureFixture[str]) -> None:
    for x in ("add", how):
        assert cli.main(["watch", x, "docker"]) == 0
    assert config.active_interests() == []
    assert cli.main(["suggest", "--add", "docker", "--allow-network"]) == 0
    assert config.active_interests() == ["custom:docker"] and "search: docker" in capsys.readouterr().out


def test_peek_says_when_nothing_is_looked_for(world: World, tmp_path: Path,  # noqa: F811
                                              capsys: pytest.CaptureFixture[str]) -> None:
    assert "no topic is looked for" in _run(capsys, "digest", "--peek")
    assert cli.main(["suggest", "--add", "docker", "--allow-network"]) == 0
    assert "never searched: docker" in _run(capsys, "digest", "--peek")
    cli.main(["digest"])
    assert "never searched" not in _run(capsys, "digest", "--peek")


def test_an_empty_watchlist_is_the_reason_given(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    config.approve(["docker"])
    config.remove_interest("docker")
    assert cli.main(["discover", "--mine"]) == 2
    assert "watchlist are searched, and it is empty" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform.startswith("win"), reason="links and modes")
def test_an_error_names_no_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "work").symlink_to(tmp_path / f"{SECRET}-secret" / "x")
    for bad in (str(tmp_path / "work"), "x" * 5000, "a\0b"):
        assert cli.main(["suggest", "--projects", bad]) == 2
        c = capsys.readouterr()
        assert SECRET not in c.out + c.err and str(Path.cwd()) not in c.err and "Traceback" not in c.err


@pytest.mark.skipif(sys.platform.startswith("win"), reason="links need a right on Windows")
def test_a_folder_that_turns_into_a_link_is_not_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out, p = tmp_path / "outside", tmp_path / "p"
    for d in (out, p / "a", p / "b"):
        d.mkdir(parents=True)
    (out / "Cargo.toml").write_text("x")
    real = os.path.realpath

    def swap(x: str, **k: bool) -> str:
        if str(x).endswith("/a") and not (p / "b").is_symlink():
            (p / "b").rmdir()
            (p / "b").symlink_to(out)
        return real(x, **k)
    monkeypatch.setattr(os.path, "realpath", swap)
    assert suggest.from_projects([p])[0] == {} and (p / "b").is_symlink()


def test_many_folders_are_cut_off_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(suggest, "MAX_FILES", 5)
    for i in range(9):
        (tmp_path / str(i)).mkdir()
    assert len(suggest.from_projects([tmp_path])[1]) == 1


@pytest.mark.parametrize("text", ["{bad", "[]", '{"interests": ["custom:docker"], "watch.from_skills": "of"}',
                                  '{"interests": ["custom:docker"], "watch.from_skills": null}'])
def test_damaged_settings_never_widen_the_search(text: str, world: World, tmp_path: Path,  # noqa: F811
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    make_skill(_user(tmp_path), "xlsx-tools")
    assert cli.main(["suggest", "--add", "docker", "--allow-network"]) == 0
    config.path().write_text(text)
    o = _run(capsys, "digest")
    assert _searched(world) <= {"docker"}
    damaged = text in ("{bad", "[]")
    assert ("cannot be read as JSON" in o) == damaged and config.get("watch.from_skills") is False
    assert cli.main(["discover", "--mine", "--offline"]) == (2 if damaged else 0)
    assert ("cannot be read as JSON" in capsys.readouterr().err) == damaged


@pytest.mark.skipif(sys.platform.startswith("win") or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs modes")
def test_a_shut_folder_is_counted_not_named(projects: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shut = projects / f"{SECRET}-shut"
    shut.mkdir()
    shut.chmod(0)
    try:
        assert cli.main(["suggest", "--projects", str(projects)]) == 0
        c = capsys.readouterr()
    finally:
        shut.chmod(0o700)
    assert "1 folder(s) could not be opened" in c.out and SECRET not in c.out + c.err


def test_a_yes_to_one_service_is_no_yes_to_both(monkeypatch: pytest.MonkeyPatch) -> None:
    netguard.grant(db.connect(), "github")
    asked = _tty(monkeypatch, "", "docker", "y", "n")
    assert cli.main(["suggest"]) == 0 and len(asked) == 4 and _consent() == ["github"]


def test_other_muted_topics_stay_muted_and_do_not_count() -> None:
    for i in range(5):
        config.add_interest(f"old{i}", muted=True)
    config.approve([f"topic{i}" for i in range(20)])
    assert len(config.active_interests()) == 20 and not any("old" in x for x in config.active_interests())


@pytest.mark.parametrize("case", ["json", "output into a file"])
def test_it_asks_only_at_a_real_terminal(case: str, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _tty(monkeypatch, "", "docker", "y", "y")
    if case != "json":
        monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert cli.main(["suggest", *(["--json"] if case == "json" else [])]) == 0
    assert asked == [] and config.interests() == []


def test_add_answers_in_json_and_takes_quotes(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["suggest", "--add", "\"docker\", 'excel'", "--json"]) == 0
    r = json.loads(capsys.readouterr().out)
    assert r["added"] == ["docker", "excel"] == r["muted"] and r["requests_allowed"] == [] == r["words"]
    assert config.interests() == ["custom:docker", "excel"]


def test_a_damaged_database_adds_nothing() -> None:
    (db.home() / "skillmatchup.db").write_bytes(b"garbage" * 999)
    assert cli.main(["suggest", "--add", "docker"]) == 2 and config.interests() == []


def test_numbers_can_be_picked_with_spaces() -> None:
    offered = [suggest.Proposal("docker"), suggest.Proposal("excel")]
    assert suggest.pick("1 2", offered) == ["custom:docker", "excel"] == suggest.pick(" 1,2 ", offered)


def test_peek_says_that_a_source_was_never_asked(tmp_path: Path, no_network: None,
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    d = make_skill(_user(tmp_path), "notes")
    (d / "SKILL.md").write_text("---\nname: notes\ndescription: x\nmetadata:\n"
                                "  source: https://github.com/a/one/tree/main/skills/notes\n---\nx\n")
    assert "asked for newer versions" in _run(capsys, "digest", "--peek")


@pytest.mark.parametrize("service", ["skills.sh", "github"])
@pytest.mark.parametrize("way", ["terminal", "agent"])
def test_one_allowed_service_gets_no_declined_word(service: str, way: str, world: World,  # noqa: F811
                                                   monkeypatch: pytest.MonkeyPatch,
                                                   capsys: pytest.CaptureFixture[str]) -> None:
    netguard.grant(db.connect(), service)
    assert cli.main(["suggest", "--words", "docker"]) == 0
    assert "already allowed to " + ("GitHub's search" if service == "github" else service) in capsys.readouterr().out
    if way == "agent":
        assert cli.main(["suggest", "--add", "docker"]) == 0
    else:
        _tty(monkeypatch, "", "docker", "y", "n")
        assert cli.main(["suggest"]) == 0
    o = capsys.readouterr().out
    assert "watch unmute docker" in o and "nothing is searched yet" not in o
    cli.main(["digest"])
    assert _searched(world) == set() and _consent() == [service]


def test_a_snoozed_topic_is_named_before_the_yes(capsys: pytest.CaptureFixture[str]) -> None:
    for a in (["add", "older words"], ["snooze", "older words", "--days", "1"], ["add", "quiet"], ["mute", "quiet"]):
        assert cli.main(["watch", *a]) == 0
    capsys.readouterr()
    assert cli.main(["suggest", "--words", "docker"]) == 0
    o = capsys.readouterr().out
    assert "docker, older words (after its snooze: older words)" in o and "quiet" not in o


def test_a_hostile_description_costs_no_time() -> None:
    t = time.monotonic()
    assert suggest._named("docker", "x", "not " * 20_000 + "." + " not docker" * 20_000) == ""
    assert suggest._named("docker", "x", "." + " not docker" * 20_000) == ""
    assert time.monotonic() - t < 2


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS shows its disk twice")
@pytest.mark.parametrize("where", ["/System", "/System/Volumes", "/System/Volumes/Data"])
def test_the_disk_under_its_second_name_is_refused(where: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: Path("/Users/Shared"))  # on the data volume on every Mac
    with pytest.raises(suggest.ProjectsError, match="whole home folder or disk"):
        suggest.project_folder(where)


@pytest.mark.parametrize("how", ["mute", "snooze"])
def test_a_muted_topic_stays_muted_without_a_network_yes(how: str, capsys: pytest.CaptureFixture[str]) -> None:
    for x in ("skills.sh", "github"):
        netguard.grant(db.connect(), x)
    for a in ("add", how):
        assert cli.main(["watch", a, "docker"]) == 0
    assert cli.main(["suggest", "--add", "docker"]) == 0
    assert config.paused() == {"custom:docker": config.MUTED} and "watch unmute docker" in capsys.readouterr().out


def test_damaged_settings_are_named(capsys: pytest.CaptureFixture[str]) -> None:
    config.path().write_text("{bad")
    assert "cannot be read as JSON" in _run(capsys, "digest", "--peek")
    assert "cannot be read as JSON" in _run(capsys, "watch", "list")


def test_a_huge_manifest_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "package.json").write_text('{"dependencies": {"react": "1"}}')
    assert "react" in suggest.from_projects([tmp_path])[0]
    monkeypatch.setattr(suggest, "MAX_MANIFEST", 9)
    assert "react" not in suggest.from_projects([tmp_path])[0]


def test_a_topic_with_a_comma_is_one_phrase(capsys: pytest.CaptureFixture[str]) -> None:
    config.add_interest("docker, helm")
    assert cli.main(["suggest", "--words", "rust", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["words"] == ["docker, helm", "rust"]
    assert cli.main(["suggest", "--words", "rust"]) == 0
    assert 'search: "docker, helm", rust' in capsys.readouterr().out


@pytest.mark.parametrize("listed", [False, True])
def test_a_later_yes_to_something_else_sends_no_declined_word(listed: bool, world: World,  # noqa: F811
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    """S13-11, S13-12: declined before any service was allowed, also when it was on the watchlist before."""
    if listed:
        config.add_interest("older words")
    assert cli.main(["suggest", "--add", "older words"]) == 0
    for x in ("skills.sh", "github"):
        netguard.grant(db.connect(), x)
    cli.main(["digest"])
    assert _searched(world) == set()
    assert cli.main(["suggest", "--add", "older words", "--allow-network"]) == 0
    cli.main(["digest"])
    assert _searched(world) == {"older words"}


def test_the_named_copy_is_the_one_that_was_read(world: World,  # noqa: F811
                                                 capsys: pytest.CaptureFixture[str]) -> None:
    """Of the best skill, whole and as downloaded, or none at all (audits Q13-15, Q13-16)."""
    for repo, word in (("a/one", "docker"), ("a/two", "helm")):
        world.add(repo, f"{word}-tools", f"{word} charts: templates, values, releases, upgrades; {word}.\n\n"
                  "# Use\nExample\n\n## Steps\n1. lint\n2. test\n", stars=1000)
    assert cli.main(["suggest", "--add", "docker, helm", "--allow-network"]) == 0
    cli.main(["digest"])
    capsys.readouterr()
    rows = {r["topic"]: r for r in watchlist.rows()}
    for topic, name in (("docker", "docker-tools"), ("helm", "helm-tools")):
        assert rows[topic]["copy"]["url"].endswith(name) and name in rows[topic]["copy"]["folder"]
    folder = Path(rows["docker"]["copy"]["folder"])
    record = folder.parent / f"{folder.name}.skipped.txt"
    record.write_text("scripts/x.sh (not read yet)\n")
    assert watchlist.rows()[0]["copy"] is None
    record.unlink()
    assert watchlist.rows()[0]["copy"] is not None
    (folder / "SKILL.md").write_text("other text")
    assert watchlist.rows()[0]["copy"] is None
    shutil.rmtree(folder)
    assert watchlist.rows()[0]["copy"] is None and "downloaded copy" in _run(capsys, "watch", "list")


def test_a_full_watchlist_loses_no_topic() -> None:
    for i in range(0, 120, 20):
        config.approve([f"topic{j}" for j in range(i, i + 20)], hold=True)
    with pytest.raises(config.ConfigError, match="full"):
        config.approve(["docker"], hold=True)
    assert len(config.interests()) == 120
