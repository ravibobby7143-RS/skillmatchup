"""Look into the built packages before they are published: one wheel and one sdist, nothing in them but the code.

  python scripts/check_dist.py <dist folder>

Fails on an unexpected file, other metadata than pyproject.toml, a link that PyPI cannot follow, a secret or somebody's
home folder. The scan uses the rules of `skillmatchup gate` (G0.4)."""

import email
import email.policy
import re
import sys
import tarfile
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from skillmatchup import security  # noqa: E402

CODE = r"skillmatchup/(\w+/)*(\w+\.py|schema\.sql)"
HOME = re.compile(r"(/Users/|/home/|[A-Z]:\\+Users\\+)(?!runner\b)[A-Za-z0-9][\w.-]*[/\\]")


def problems(dist: Path) -> list[str]:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    stem = f"{project['name']}-{project['version']}"
    names = sorted(p.name for p in dist.iterdir())
    if names != [f"{stem}-py3-none-any.whl", f"{stem}.tar.gz"]:
        return [f"not one wheel and one sdist of {stem}: {names}"]
    bad, files = [], {}
    with zipfile.ZipFile(dist / names[0]) as z:
        files.update({("wheel", n): z.read(n) for n in z.namelist()})
    with tarfile.open(dist / names[1]) as t:
        for m in t.getmembers():
            f = t.extractfile(m) if m.isfile() else None
            if f is None:
                bad.append(f"sdist: not a plain file: {m.name}")
            else:
                files["sdist", m.name.removeprefix(f"{stem}/")] = f.read()
    info = rf"{re.escape(stem)}\.dist-info/(METADATA|WHEEL|RECORD|entry_points\.txt|licenses/LICENSE)"
    extra = r"PKG-INFO|README\.md|LICENSE|CHANGELOG\.md|pyproject\.toml|hatch_build\.py|\.gitignore"
    allowed = {"wheel": rf"{CODE}|{info}", "sdist": rf"src/{CODE}|{extra}"}
    source = {p.relative_to(ROOT / "src").as_posix(): p.read_bytes() for p in (ROOT / "src" / "skillmatchup").rglob("*")
              if p.is_file() and "__pycache__" not in p.parts}
    for kind, prefix in (("wheel", ""), ("sdist", "src/")):
        got = {n: b for (k, n), b in files.items() if k == kind}
        bad += [f"{kind}: unexpected file {n}" for n in got if not re.fullmatch(allowed[kind], n)]
        bad += [f"{kind}: missing or changed {n}" for n, b in source.items() if got.get(prefix + n) != b]
        head = email.message_from_bytes(got.get("PKG-INFO") or got.get(f"{stem}.dist-info/METADATA") or b"",
                                        policy=email.policy.default)
        who = project["authors"][0]
        want = {"Name": project["name"], "Version": project["version"], "Summary": project["description"],
                "License-Expression": project["license"], "Requires-Python": project["requires-python"],
                "Author-email": f"{who['name']} <{who['email']}>", "Description-Content-Type": "text/markdown"}
        bad += [f"{kind}: {k} is {head[k]!r}" for k, v in want.items() if str(head[k]) != v]
        text = files[kind, "PKG-INFO" if kind == "sdist" else f"{stem}.dist-info/METADATA"].decode("utf-8")
        bad += [f"{kind}: PyPI cannot follow {x}" for x in re.findall(r"\]\((?!https://)[^)]*\)", text)]
        bad += [f"{kind}: PyPI cannot show {x}" for x in ("```mermaid", "> [!") if x in text]
    with tempfile.TemporaryDirectory() as tmp:
        for (kind, n), b in files.items():
            p = Path(tmp) / kind / n
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b)
            bad += [f"{kind}: a home folder in {n}: {m[0]}" for m in HOME.finditer(b.decode("utf-8", "ignore"))]
        bad += [f"a secret: {h}" for h in security.scan_dir(Path(tmp), security.SECRET_RULES)]
    return bad


if __name__ == "__main__":
    found = problems(Path(sys.argv[1]))
    print("\n".join(found) or "OK: one wheel and one sdist with the code only")
    sys.exit(bool(found))
