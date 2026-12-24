"""What goes to PyPI: the code only, a README that works there, and a workflow without a token."""
from __future__ import annotations

import importlib.util
import io
import re
import sys
import tarfile
import tomllib
import types
import zipfile
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def load(path: str) -> Any:
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def for_pypi(monkeypatch: pytest.MonkeyPatch) -> Any:
    name = "hatchling.metadata.plugin.interface"  # the build tool is not installed here
    for i in range(1, 5):
        monkeypatch.setitem(sys.modules, ".".join(name.split(".")[:i]), types.ModuleType("x"))
    monkeypatch.setattr(sys.modules[name], "MetadataHookInterface", object, raising=False)
    return load("hatch_build.py").for_pypi


def test_the_readme_on_pypi_has_full_links_only(for_pypi: Any) -> None:
    page, raw = "https://github.com/ravibobby7143-RS/skillmatchup", "https://raw.githubusercontent.com/ravibobby7143-RS"
    text = ("[a](docs/A.md#x) [![b](https://b.example/b.svg)](LICENSE) ![c](docs/c.png) [d](#limits) [e](https://e.example)\n"
            "<!-- note -->\n> [!NOTE]\n> read\n\n```mermaid\nflowchart LR\n```\n")
    assert for_pypi(text, "1.2.3") == (
        f"[a]({page}/blob/v1.2.3/docs/A.md#x) [![b](https://b.example/b.svg)]({page}/blob/v1.2.3/LICENSE) "
        f"![c]({raw}/skillmatchup/v1.2.3/docs/c.png) [d]({page}#limits) [e](https://e.example)\n"
        f"> **Note**\n>\n> read\n\n[See the diagram on GitHub]({page}#how-it-works).\n")
    readme = for_pypi((ROOT / "README.md").read_text(encoding="utf-8"), VERSION)
    assert not re.findall(r"\]\((?!https://)[^)]*\)", readme)
    assert "```mermaid" not in readme and "> [!" not in readme


def built(dist: Path, extra: dict[str, bytes], readme: str = "[a](https://a.example)") -> Path:
    """Packages as the build makes them, with `extra` files in the wheel."""
    head = (f"Metadata-Version: 2.4\nName: skillmatchup\nVersion: {VERSION}\n"
            "Summary: Know when a better agent skill exists. See the reasons before you change anything.\n"
            "Author-email: ravibobby7143-RS <276118698+ravibobby7143-RS@users.noreply.github.com>\n"
            "License-Expression: MIT\nRequires-Python: >=3.11\nDescription-Content-Type: text/markdown\n\n" + readme)
    src = {p.relative_to(ROOT / "src").as_posix(): p.read_bytes() for p in (ROOT / "src" / "skillmatchup").rglob("*")
           if p.is_file() and "__pycache__" not in p.parts}
    dist.mkdir()
    with zipfile.ZipFile(dist / f"skillmatchup-{VERSION}-py3-none-any.whl", "w") as z:
        for n, b in {**src, f"skillmatchup-{VERSION}.dist-info/METADATA": head.encode(), **extra}.items():
            z.writestr(n, b)
    with tarfile.open(dist / f"skillmatchup-{VERSION}.tar.gz", "w:gz") as t:
        for n, b in {**{f"src/{k}": v for k, v in src.items()}, "PKG-INFO": head.encode()}.items():
            i = tarfile.TarInfo(f"skillmatchup-{VERSION}/{n}")
            i.size = len(b)
            t.addfile(i, io.BytesIO(b))
    return dist


def test_only_the_code_is_published(tmp_path: Path) -> None:
    check = load("scripts/check_dist.py").problems
    assert check(built(tmp_path / "good", {})) == []
    key, home = b"ghp_" + b"a1B2" * 9, b"/Us" + b"ers/somebody/x"
    bad = check(built(tmp_path / "bad", {"audits/raw/x.md": b"x", "skillmatchup/new.py": key,
                                         "skillmatchup/cli.py": home}, "[a](docs/A.md)"))
    for part in ("unexpected file audits/raw/x.md", "missing or changed skillmatchup/cli.py", "a home folder in",
                 "a secret", "PyPI cannot follow"):
        assert any(part in b for b in bad), (part, bad)
    (tmp_path / "good" / "other.whl").write_bytes(b"")
    assert "not one wheel and one sdist" in check(tmp_path / "good")[0]


def test_publishing_needs_no_token() -> None:
    text = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    build, publish = text.split("\n  publish:\n    if:")
    assert "id-token" not in build and publish.count("id-token: write") == 1 and "contents: write" not in text
    assert "name: pypi" in publish and "pypa/gh-action-pypi-publish@" in publish and "checkout" not in publish
    assert not re.search(r"secrets\.|password|api-token", text)
    uses = re.findall(r"uses: (\S+)", text)
    assert uses and all(re.fullmatch(r"[\w-]+/[\w-]+@[0-9a-f]{40}", u) for u in uses)
