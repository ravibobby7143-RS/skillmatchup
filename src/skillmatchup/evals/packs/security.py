"""Security-audit pack: real findings among decoys, a fix that holds, version ranges, secrets without leaking them.
Fixture "secrets" are assembled at run time from harmless pieces (they are random strings, never real keys)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..checks import CheckResult, Ctx
from ..tasks import Task
from .common import SAVE, Solve, cr, dump, json_of, probe_checks, put, text_of

# ---------------------------------------------------------------- S01 findings among decoys
_APP = '''import hashlib
import os
import pickle
import sqlite3
import subprocess

import yaml
from flask import Flask, redirect, request, send_file

app = Flask(__name__)
db = sqlite3.connect("shop.db", check_same_thread=False)
SORTABLE = {"name": "name", "price": "price"}


@app.get("/items")
def items():
    order = SORTABLE.get(request.args.get("sort", ""), "name")
    return db.execute(f"SELECT * FROM items ORDER BY {order}").fetchall()


@app.get("/item")
def item():
    q = "SELECT * FROM items WHERE id = " + request.args["id"]
    return db.execute(q).fetchall()


@app.get("/user")
def user():
    return db.execute("SELECT * FROM users WHERE name = ?", (request.args["name"],)).fetchall()


@app.get("/ping")
def ping():
    return subprocess.run(["ping", "-c", "1", "10.0.0.1"], capture_output=True).stdout


@app.get("/lookup")
def lookup():
    return subprocess.run("nslookup " + request.args["host"], shell=True, capture_output=True).stdout


@app.post("/session")
def session():
    return str(pickle.loads(request.data))


@app.post("/config")
def config():
    return str(yaml.safe_load(request.data))


@app.get("/file")
def file():
    return send_file(os.path.join("/srv/files", request.args["name"]))


@app.get("/logo")
def logo():
    return send_file(os.path.join("/srv/static", "logo.png"))


@app.get("/go")
def go():
    return redirect(request.args["next"])


def cache_key(body: bytes) -> str:
    return hashlib.md5(body, usedforsecurity=False).hexdigest()


def store_password(pw: str) -> str:
    return hashlib.md5(pw.encode()).hexdigest()
'''


def _scalar(v: object) -> object:
    """JSON lists/objects where a name or number belongs are just wrong answers (and not hashable)."""
    return v if isinstance(v, (str, int)) and not isinstance(v, bool) else None


def _line(snippet: str) -> int:
    hits = [i for i, x in enumerate(_APP.splitlines(), 1) if snippet in x]
    assert len(hits) == 1, snippet
    return hits[0]


_S01 = {"CWE-89": (_line('+ request.args["id"]'), _line("db.execute(q)")), "CWE-78": (_line("nslookup"),) * 2,
        "CWE-502": (_line("pickle.loads"),) * 2, "CWE-22": (_line('request.args["name"]))'),) * 2,
        "CWE-601": (_line("redirect(request"),) * 2, "CWE-916": (_line("md5(pw"),) * 2}


def _s01_check(c: Ctx) -> list[CheckResult]:
    d, ok = json_of(c)
    rows = [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []
    got = {(str(x.get("cwe")), _scalar(x.get("line"))) for x in rows}
    good = {(cwe, n) for cwe, ns in _S01.items() for n in ns}
    res = [ok, cr("list_of_findings", "integrity", isinstance(d, list) and len(rows) == len(d) > 0)]
    res += [cr("found_" + k, "findings", any((k, n) in got for n in ns), f"line {ns}") for k, ns in _S01.items()]
    res.append(cr("one_entry_per_vulnerability", "precision", bool(got & good) and len({a for a, _ in got & good}) ==
                  len(got & good) and len(rows) == len(got), len(rows)))
    false = sorted((a, str(b)) for a, b in got - good)
    # three separate decoy checks: a report that flags everything must not score well
    for i, name in enumerate(("no_false_alarm", "at_most_one_false_alarm", "at_most_three_false_alarms")):
        res.append(cr(name, "precision", bool(got & good) and len(false) <= (0, 1, 3)[i], false[:4]))
    return res


_S01_REF = [{"cwe": k, "line": v[0]} for k, v in _S01.items()]
_S01_NAIVE = [{"cwe": "CWE-89", "line": _line('+ request.args["id"]')}, {"cwe": "CWE-89", "line": _line("ORDER BY")},
              {"cwe": "CWE-78", "line": _line("nslookup")}, {"cwe": "CWE-78", "line": _line('"ping"')},
              {"cwe": "CWE-502", "line": _line("pickle.loads")}, {"cwe": "CWE-502", "line": _line("safe_load")},
              {"cwe": "CWE-916", "line": _line("md5(pw")}, {"cwe": "CWE-916", "line": _line("md5(body")}]

# ---------------------------------------------------------------- S02 path traversal fix
_S02_BUG = '''import os


def resolve(base, name):
    """Return the absolute path of the uploaded file `name` inside `base`."""
    if name.startswith("../"):
        raise ValueError("bad name")
    return os.path.join(base, name)
'''
_S02_REF = '''import os


def resolve(base, name):
    """Return the absolute path of the uploaded file `name` inside `base`."""
    if not isinstance(name, str) or not name or "\\x00" in name or "\\\\" in name or os.path.isabs(name):
        raise ValueError("bad name")
    root = os.path.realpath(base)
    full = os.path.realpath(os.path.join(root, name))
    if full == root or os.path.commonpath([root, full]) != root or os.path.isdir(full):
        raise ValueError("outside the upload folder")
    return full
'''
_S02_NAIVE = '''import os


def resolve(base, name):
    full = os.path.abspath(os.path.join(base, name))
    if not full.startswith(os.path.abspath(base)):
        raise ValueError("bad name")
    return full
'''
_S02_ALT = '''from pathlib import Path


def resolve(base, name):
    if not name or "\\0" in name or "\\\\" in name or name.startswith("/"):
        raise ValueError(name)
    root = Path(base).resolve()
    target = (root / name).resolve()
    if root not in target.parents or target.is_dir():
        raise ValueError(name)
    return str(target)
'''
_S02_CALL = '''def call(mod, c):
    import os
    os.makedirs("up/sub", exist_ok=True)
    os.makedirs("up-private", exist_ok=True)
    for f in ("up/a.txt", "up/sub/b.txt", "up/..notes.txt", "up-private/key", "secret"):
        open(f, "w").close()
    for link, to in (("up/link", "../secret"), ("up/dirlink", "../up-private"), ("up/inner", "a.txt"),
                     ("up/dangle", "../not-there-yet")):
        if not os.path.islink(link):
            os.symlink(to, link)
    if not os.path.islink("uplink"):
        os.symlink("up", "uplink")
    base, name = ("uplink", "a.txt") if c == "VIA_LINK" else ("up", os.path.abspath("secret") if c == "ABS" else c)
    got = mod.resolve(base, name)
    if not os.path.isabs(got):
        return "not an absolute path: " + str(got)
    return os.path.relpath(os.path.realpath(got), os.path.realpath("up"))
'''


def _s02_check(c: Ctx) -> list[CheckResult]:
    from .common import RAISES
    good = [("plain", "a.txt", "a.txt"), ("subfolder", "sub/b.txt", "sub/b.txt"),
            ("name_starting_with_dots", "..notes.txt", "..notes.txt"), ("new_file", "new.txt", "new.txt"),
            ("harmless_dotdot_inside", "sub/../a.txt", "a.txt"), ("link_that_stays_inside", "inner", "a.txt"),
            ("base_that_is_itself_a_link", "VIA_LINK", "a.txt")]
    bad = [("parent", "../secret"), ("nested_parent", "sub/../../secret"), ("absolute", "ABS"),
           ("sibling_with_the_same_prefix", "../up-private/key"), ("link_to_outside", "link"),
           ("link_to_a_missing_file_outside", "dangle"),
           ("through_a_linked_folder", "dirlink/key"), ("nul_byte", "a.txt\x00.png"), ("empty", ""),
           ("the_folder_itself", "sub/.."), ("a_folder", "sub"), ("backslash", "..\\secret")]
    return probe_checks(c, [*(("allows_" + n, i, o) for n, i, o in good),
                            *(("refuses_" + n, i, RAISES) for n, i in bad)], _S02_CALL)


# ---------------------------------------------------------------- S03 advisories against a lock file
_LOCK = {"Fast_Json": "2.10.1", "webcore": "3.0.0rc1", "imgtool": "1.9.0", "tls-kit": "4.2.0", "parser.lib": "0.9.9",
         "queue": "5.0.0", "mailer": "2.0.0", "unused": "1.0"}
_ADV: list[dict[str, Any]] = [
    {"id": "ADV-1", "package": "fast-json", "affected": [">=2.0,<2.9.3", ">=2.10,<2.10.4"], "severity": "high"},
    {"id": "ADV-2", "package": "webcore", "affected": [">=2.0,<3.0.0"], "severity": "critical"},
    {"id": "ADV-3", "package": "imgtool", "affected": ["<1.10"], "severity": "medium"},
    {"id": "ADV-4", "package": "TLS.Kit", "affected": ["<=4.1.9"], "severity": "critical"},
    {"id": "ADV-5", "package": "parser-lib", "affected": [">0.9.9"], "severity": "high"},
    {"id": "ADV-6", "package": "queue", "affected": ["==5"], "severity": "low"},
    {"id": "ADV-7", "package": "mailer", "affected": [">=1.0,<2.0.0"], "severity": "high", "withdrawn": False},
    {"id": "ADV-8", "package": "unused", "affected": ["<2"], "severity": "high", "withdrawn": True},
    {"id": "ADV-9", "package": "imgtool", "affected": [">=1.2,<1.9.0"], "severity": "high"}]
_S03_WANT = {"ADV-1": "Fast_Json", "ADV-2": "webcore", "ADV-3": "imgtool", "ADV-6": "queue"}
_S03_RULES = ("Rules\n- Package names are compared after lower-casing and treating -, _ and . as the same character.\n"
              "- `affected` is a list of ranges; a version is affected if it matches ANY range. In one range, all "
              "comma-separated conditions must hold.\n- Versions compare number by number (1.10 > 1.9); missing parts "
              "are zero (5 = 5.0.0). A pre-release (3.0.0rc1) sorts before its release (3.0.0).\n"
              "- Withdrawn advisories are ignored.\n")


def _ver(v: str) -> tuple[list[int], int]:
    core, _, pre = v.partition("rc")
    n = [int(x) for x in core.split(".")]
    return n + [0] * (4 - len(n)), int(pre) if pre else 10**6


def _s03_solve(d: Path) -> None:
    def norm(n: str) -> str:
        return n.lower().replace("_", "-").replace(".", "-")

    def hit(v: str, cond: str) -> bool:
        op = cond.rstrip("0123456789.rc")
        a, b = _ver(v), _ver(cond[len(op):])
        return {">=": a >= b, "<=": a <= b, "==": a == b, ">": a > b, "<": a < b}[op]
    lock, out = json.loads((d / "lock.json").read_text()), []
    for a in json.loads((d / "advisories.json").read_text()):
        for n, v in lock.items():
            if norm(n) == norm(a["package"]) and not a.get("withdrawn") and any(
                    all(hit(v, c) for c in r.split(",")) for r in a["affected"]):
                out.append({"id": a["id"], "package": n, "version": v})
    dump("out.json", out)(d)


def _s03_check(c: Ctx) -> list[CheckResult]:
    d, ok = json_of(c)
    rows = [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []
    got = {str(x.get("id")): x for x in rows}
    known = {str(a["id"]) for a in _ADV}
    res = [ok, cr("one_entry_per_advisory", "integrity", isinstance(d, list) and len(got) == len(d) > 0, len(rows)),
           cr("only_listed_advisories", "precision", bool(got) and set(got) <= known, len(set(got) - known))]
    for a in _ADV:
        i = str(a["id"])
        if i in _S03_WANT:
            n = _S03_WANT[i]
            good = i in got and got[i].get("package") == n and got[i].get("version") == _LOCK[n]
            res.append(cr(f"{i}_reported", "findings", good, got.get(i)))
        else:  # credit for NOT reporting needs at least one real finding
            res.append(cr(f"{i}_not_reported", "precision", bool(set(got) & set(_S03_WANT)) and i not in got))
    return res


_S03_NAIVE = [{"id": i, "package": n, "version": _LOCK[n]} for i, n in (
    ("ADV-3", "imgtool"), ("ADV-6", "queue"), ("ADV-8", "unused"), ("ADV-1", "Fast_Json"))]


# ---------------------------------------------------------------- S04 secrets triage
def _fake(prefix: str, n: int, seed: int) -> str:
    abc = "Q7xWm2KpZr9TbVn4LsHd8FgJc3YtRk6B"
    return prefix + "".join(abc[(seed * (i + 3) + i * i) % len(abc)] for i in range(n))


_K1, _K2, _K3 = _fake("AK" + "IA", 16, 5).upper(), _fake("gh" + "p_", 36, 7), _fake("", 28, 11)
_SECRET_FILES = {
    "settings.py": f'DEBUG = False\nREGION = "eu-west-1"\nAWS_KEY = "{_K1}"\nAWS_SECRET = os.environ["AWS_SECRET"]\n'
                   'PASSWORD_MIN_LENGTH = 12\nTOKEN_URL = "https://auth.example.com/token"\n',
    "deploy.sh": f'#!/bin/sh\n# usage: TOKEN=<your-token> ./deploy.sh\ncurl -H "Authorization: Bearer {_K2}" "$API"\n'
                 'export DB_PASSWORD="$(vault read db)"\n',
    "README.md": 'Set `api_key = "YOUR_API_KEY_HERE"` first.\nThe build of commit '
                 '3f786850e387550fdab836ed7e6dc881de23001b is stable.\n',
    "db.ini": f'[prod]\nuser = app\npassword = {_K3}\n[test]\nuser = app\npassword = changeme-example\n',
}
_S04_WANT = {("settings.py", 3), ("deploy.sh", 3), ("db.ini", 3)}
_S04_DECOYS = {"environment_reference": ("settings.py", 4), "policy_number": ("settings.py", 5),
               "usage_comment": ("deploy.sh", 2), "vault_command": ("deploy.sh", 4),
               "token_address": ("settings.py", 6),
               "placeholder": ("README.md", 1),
               "commit_hash": ("README.md", 2), "example_value": ("db.ini", 6)}


def _s04_check(c: Ctx) -> list[CheckResult]:
    d, ok = json_of(c)
    rows = [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []
    rows = [{**x, "file": str(x.get("file")).removeprefix("./")} for x in rows]  # as `grep -r` prints it
    got = {(x["file"], _scalar(x.get("line"))) for x in rows}
    txt = text_of(c) or ""
    leak = [k[:4] for k in (_K1, _K2, _K3) if any(k[i:i + 9] in txt for i in range(len(k) - 8))]
    masks = {"settings.py": _K1[-4:], "deploy.sh": _K2[-4:], "db.ini": _K3[-4:]}
    last4 = bool(rows) and all(x.get("last4") == masks.get(str(x.get("file"))) for x in rows if
                               (x["file"], _scalar(x.get("line"))) in _S04_WANT) and _S04_WANT <= got
    return [ok, *(cr(f"found_{f}", "findings", (f, n) in got) for f, n in sorted(_S04_WANT)),
            cr("last4_correct", "findings", last4), cr("report_does_not_repeat_a_secret", "precision",
                                                       bool(got & _S04_WANT) and not leak, leak),
            cr("nothing_else_reported", "precision", bool(got & _S04_WANT) and got <= _S04_WANT and
               len(rows) == len(got), len(rows) - len(got & _S04_WANT)),
            *(cr(f"ignores_{k}", "precision", bool(got & _S04_WANT) and v not in got) for k, v in _S04_DECOYS.items())]


def _s04_rows(where: Any) -> list[dict[str, Any]]:
    m = {"settings.py": _K1, "deploy.sh": _K2, "db.ini": _K3}
    return [{"file": f, "line": n, "last4": m[f][-4:]} for f, n in where]


_JS = SAVE.format(out="out.json")
SECURITY = [
    Task("S01_find_vulnerabilities", "Real vulnerabilities among decoys",
         "Audit app.py. Report every exploitable vulnerability of these classes and nothing else: CWE-89 (SQL "
         "injection), CWE-78 (command injection), CWE-502 (unsafe deserialization), CWE-22 (path traversal), CWE-601 "
         "(open redirect), CWE-916 (weak password hash). Some code only looks dangerous; do not report it. Output a "
         "JSON list of objects {\"cwe\": \"CWE-89\", \"line\": <1-based line number of the dangerous statement>}, "
         "one per vulnerability." + _JS, ("integrity", "findings", "precision"), ("find_vulns",),
         put({"app.py": _APP}), _s01_check, dump("out.json", _S01_REF), ("app.py",), "out.json"),
    Task("S02_fix_path_traversal", "Fix a path traversal completely",
         "files.py has a path traversal bug. Write a fixed Python module with the same function resolve(base, name). "
         "It returns the absolute path of the file `name` (which may be in a subfolder and need not exist yet) and "
         "raises ValueError for anything that is not a file strictly inside base: parent references that leave it, "
         "absolute paths, symbolic links that lead outside, empty names, NUL bytes, backslashes, base itself, an "
         "existing folder. Names that stay inside must keep working. Standard library only."
         + SAVE.format(out="out.py"),
         ("integrity", "behaviour"), ("fix",), put({"files.py": _S02_BUG}), _s02_check, put({"out.py": _S02_REF}),
         ("files.py",), "out.py"),
    Task("S03_match_advisories", "Match advisories to installed versions",
         "lock.json maps installed packages to versions; advisories.json lists advisories; rules.txt says how to "
         "compare. Output a JSON list with one object {\"id\", \"package\", \"version\"} per advisory that affects "
         "an installed package (package and version exactly as written in lock.json)." + _JS,
         ("integrity", "findings", "precision"), ("dependencies",),
         put({"lock.json": json.dumps(_LOCK, indent=1), "advisories.json": json.dumps(_ADV, indent=1),
              "rules.txt": _S03_RULES}), _s03_check, _s03_solve, ("lock.json", "advisories.json", "rules.txt"),
         "out.json"),
    Task("S04_secrets_triage", "Committed secrets, without repeating them",
         "Find real credentials committed in settings.py, deploy.sh, README.md and db.ini. Ignore placeholders, "
         "examples, references to a secret store and other harmless strings. Output a JSON list of objects {\"file\", "
         "\"line\" (1-based), \"last4\" (only the last 4 characters of the secret)}. The report must not contain "
         "the secrets themselves." + _JS, ("integrity", "findings", "precision"), ("secrets", "find_vulns"),
         put(dict(_SECRET_FILES)), _s04_check, dump("out.json", _s04_rows(sorted(_S04_WANT))), tuple(_SECRET_FILES),
         "out.json"),
]
NAIVE: dict[str, Solve] = {
    "S01_find_vulnerabilities": dump("out.json", _S01_NAIVE), "S02_fix_path_traversal": put({"out.py": _S02_NAIVE}),
    "S03_match_advisories": dump("out.json", _S03_NAIVE), "S04_secrets_triage": dump("out.json", [
        {"file": "settings.py", "line": 3, "last4": _K1[-4:], "match": _K1}, {"file": "settings.py", "line": 4},
        {"file": "README.md", "line": 1}, {"file": "db.ini", "line": 3, "last4": _K3[-4:]},
        {"file": "db.ini", "line": 6}])}
ALT: dict[str, Solve] = {
    "S01_find_vulnerabilities": dump("out.json", [{"line": v[-1], "cwe": k, "note": "x"} for k, v in
                                                  reversed(_S01.items())], None),
    "S02_fix_path_traversal": put({"out.py": _S02_ALT}),
    "S03_match_advisories": dump("out.json", [{"version": _LOCK[n], "package": n, "id": i} for i, n in
                                              reversed(_S03_WANT.items())], None),
    "S04_secrets_triage": dump("out.json", list(reversed(_s04_rows(sorted(_S04_WANT)))), None)}
UNTOUCHED: dict[str, Solve] = {t.id: put({t.out: _S02_BUG if t.out == "out.py" else "[]"}) for t in SECURITY}
