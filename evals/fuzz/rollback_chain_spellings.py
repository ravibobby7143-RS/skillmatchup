# Reproducer (audit A8-E-1): run from the repo root with `uv run python evals/fuzz/rollback_chain_spellings.py`.
"""Every 2-plan chain (REPLACE/install/retire) x spelling pairs x both rollback orders: oldest-first must be refused
with nothing changed; newest-first must succeed and restore the starting bytes."""

import itertools
import os
import sys
import tempfile
import unicodedata
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "src")
NAME = "résumé"


def run(kind1, kind2, sp1, sp2):
    base = Path(os.path.realpath(tempfile.mkdtemp()))
    os.environ["SKILLMATCHUP_HOME"] = str(base / "srh")
    os.environ["SKILLMATCHUP_USER_HOME"] = str(base / "uh")
    from tests.conftest import make_skill  # noqa
    from tests.test_apply_digest import EVIDENCE

    from skillmatchup import apply, db, frontmatter, trust

    user = base / "uh" / ".claude" / "skills"
    user.mkdir(parents=True)
    (base / "link").symlink_to(user)
    sp = {
        "nfc": lambda: user,
        "link": lambda: base / "link",
        "pcase": lambda: user.parent / "SKILLS",
        "fl": lambda: Path("/System/Volumes/Data" + str(user)),
        "dotdot": lambda: user / ".." / "skills",
        "tmp": lambda: Path(str(user).replace("/private/var", "/var", 1)),
    }
    nm = {"nfc": unicodedata.normalize("NFC", NAME)}
    conn = db.connect()
    n = [0]
    start = None

    def name_for(s):
        return unicodedata.normalize("NFD", NAME) if s == "nfd" else unicodedata.normalize("NFC", NAME)

    def root_for(s):
        return sp.get(s, sp["nfc"])()

    if kind1 != "install":
        make_skill(user, nm["nfc"], body="ORIGINAL")
    start = frontmatter.tree_hash(user / nm["nfc"]) if (user / nm["nfc"]).exists() else None

    def do(kind, s):
        n[0] += 1
        r, name = root_for(s), name_for(s)
        if kind == "retire":
            p = apply.make_retire_plan(conn, r / name, reason="x")
            apply.apply(conn, p.plan_id)
            return p
        cand = make_skill(base / f"c{n[0]}", f"c{n[0]}", body=f"C{n[0]}")
        trust.add(conn, cand, f"https://github.com/x/c{n[0]}")
        cur = (r / name) if kind == "replace" else None
        ev = {**EVIDENCE, "current_label": name, "current_tree_hash": frontmatter.tree_hash(cur)} if cur else None
        p = apply.make_plan(
            conn,
            category="excel",
            decision="REPLACE",
            reason="t",
            candidate_dir=cand,
            candidate_url=f"https://github.com/x/c{n[0]}",
            target_root=r,
            current_dir=cur,
            skill_name=name,
            evidence=ev,
        )
        apply.apply(conn, p.plan_id, accept_manual=cur is None)
        return p

    try:
        a = do(kind1, sp1)
        b = do(kind2, sp2)
    except apply.ApplyError:
        return "n/a"
    snap = sorted((str(x), x.is_file() and x.read_bytes()) for x in base.rglob("*") if "srh" not in str(x))
    try:
        apply.rollback(conn, a.plan_id)
        return "OUT-OF-ORDER ACCEPTED"
    except apply.ApplyError:
        pass
    if sorted((str(x), x.is_file() and x.read_bytes()) for x in base.rglob("*") if "srh" not in str(x)) != snap:
        return "REFUSAL CHANGED FILES"
    apply.rollback(conn, b.plan_id)
    apply.rollback(conn, a.plan_id)
    end = frontmatter.tree_hash(user / nm["nfc"]) if (user / nm["nfc"]).exists() else None
    return "ok" if end == start else f"WRONG END {end} != {start}"


kinds = [
    ("replace", "replace"),
    ("replace", "retire"),
    ("install", "replace"),
    ("install", "retire"),
    ("retire", "install"),
]
sps = ["nfc", "nfd", "link", "pcase", "fl", "dotdot", "tmp"]
bad = 0
tot = 0
cnt = {}
for (k1, k2), s1, s2 in itertools.product(kinds, sps, sps):
    r = run(k1, k2, s1, s2)
    tot += 1
    cnt[r] = cnt.get(r, 0) + 1
    if r not in ("ok", "n/a"):
        bad += 1
        print(k1, k2, s1, s2, r)
print(f"{tot} chains, {bad} bad", cnt)
