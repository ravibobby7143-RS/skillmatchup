from pathlib import Path

import pytest

from skillmatchup import login


@pytest.fixture(autouse=True)
def sandbox_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own SKILLMATCHUP_HOME and fake user home (criterion P2.7)."""
    home = tmp_path / "srhome"
    user = tmp_path / "userhome"
    user.mkdir()
    monkeypatch.setenv("SKILLMATCHUP_HOME", str(home))
    monkeypatch.setenv("SKILLMATCHUP_USER_HOME", str(user))
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    login.reset()
    return home


def make_skill(root: Path, name: str, body: str = "Use openpyxl. Preserve formulas.",
               extra: dict | None = None) -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Does {name} things for spreadsheets\n---\n\n{body}\n",
                                encoding="utf-8")
    for rel, txt in (extra or {}).items():
        p = d / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
    return d
