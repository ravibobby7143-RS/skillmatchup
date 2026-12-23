# Reproducer (audits A8-F-1, A8-G-1..3): run from the repo root with
# `uv run python evals/fuzz/rollback_nested_chains.py [seed] [n]`.
"""Random 2-3 plan chains (retire / REPLACE / fresh install) on nested skills pack, pack/sub, pack/a, spelled
through the real path, a symlinked skill folder (skills/pack -> code/pack) or another letter case. Checks:
(1) rolling back an OLDER plan while a newer overlapping plan is open is refused with nothing changed;
(2) rolling back newest-first succeeds and restores every byte and every folder name exactly."""

import os
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "src")


def snapshot(base: Path) -> list:
    out = []
    for root, dirs, files in [w for top in ("uh", "code") for w in os.walk(base / top)]:
        for n in sorted(dirs + files):
            p = Path(root) / n
            out.append(
                (
                    str(p.relative_to(base)),
                    os.readlink(p) if p.is_symlink() else (p.read_bytes() if p.is_file() else None),
                )
            )
        dirs[:] = [d for d in dirs if not (Path(root) / d).is_symlink()]
    return sorted(out, key=lambda x: x[0])


def one(rng: random.Random) -> str:
    base = Path(os.path.realpath(tempfile.mkdtemp()))
    os.environ["SKILLMATCHUP_HOME"] = str(base / "srh")
    os.environ["SKILLMATCHUP_USER_HOME"] = str(base / "uh")
    from tests.conftest import make_skill
    from tests.test_apply_digest import EVIDENCE

    from skillmatchup import apply, db, frontmatter, trust

    skills = base / "uh" / ".claude" / "skills"
    skills.mkdir(parents=True)
    linked = rng.random() < 0.5
    real_pack = (base / "code" / "pack") if linked else (skills / "pack")
    make_skill(real_pack.parent, "pack", body="ORIG PACK")
    make_skill(real_pack, "sub", body="ORIG SUB")
    if linked:
        (skills / "pack").symlink_to(real_pack, target_is_directory=True)
    start = snapshot(base)
    conn = db.connect()

    def spell(rel: str) -> Path:
        way = rng.choice(["real", "link", "case"])
        root = skills / "pack" if way == "link" and linked else real_pack
        spelled.append(way)
        parts = rel.split("/")[1:]
        p = root.joinpath(*parts) if parts else root
        if way == "case":
            p = p.parent / p.name.upper()
        return p

    def truth(p: Path) -> str:
        return os.path.join(os.path.realpath(p.parent), p.name).casefold()

    plans, n, spelled = [], 0, []
    for _ in range(rng.choice([2, 3])):
        n += 1
        rel = rng.choice(["pack", "pack/sub", "pack/a", "pack/x/deep"])  # pack/x/deep: install creates pack/x
        kind = rng.choice(["retire", "replace", "install"])
        p = spell(rel)
        if rel == "pack" and p.is_symlink():
            p = real_pack  # SkillMatchup refuses a symlink leaf; the user is sent to the real folder
        try:
            if kind == "retire":
                pl = apply.make_retire_plan(conn, p, reason="x")
                apply.apply(conn, pl.plan_id)
            else:
                cand = make_skill(base / f"c{n}", f"c{n}", body=f"C{n}")
                trust.add(conn, cand, f"https://github.com/x/c{n}")
                cur = p if kind == "replace" else None
                ev = (
                    {**EVIDENCE, "current_label": p.name, "current_tree_hash": frontmatter.tree_hash(p)}
                    if cur
                    else None
                )
                pl = apply.make_plan(
                    conn,
                    category="excel",
                    decision="REPLACE",
                    reason="t",
                    candidate_dir=cand,
                    candidate_url=f"https://github.com/x/c{n}",
                    target_root=p.parent,
                    current_dir=cur,
                    skill_name=p.name,
                    evidence=ev,
                )
                apply.apply(conn, pl.plan_id, accept_manual=cur is None)
        except (apply.ApplyError, OSError):
            continue
        plans.append((pl.plan_id, truth(p), f"{kind} {rel} via {spelled[-1]}{' (linked)' if linked else ''}"))
        if rng.random() < 0.2 and real_pack.is_dir():  # Finder at work between plans (audit A8-H-1)
            (real_pack / ".DS_Store").write_bytes(b"Bud1")
            start = [x for x in start if not x[0].endswith(".DS_Store")]
    if len(plans) < 2:
        return "n/a"

    def overlap(x: str, y: str) -> bool:
        return x == y or x.startswith(y + "/") or y.startswith(x + "/")

    desc = [d for _, _, d in plans]
    for i, (pid, t, _) in enumerate(plans[:-1]):
        if any(overlap(t, t2) for _, t2, _ in plans[i + 1 :]):
            before = snapshot(base)
            try:
                apply.rollback(conn, pid)
                return f"OUT-OF-ORDER ACCEPTED {desc}"
            except apply.ApplyError:
                pass
            if snapshot(base) != before:
                return "REFUSAL CHANGED FILES"
    for pid, _, _ in reversed(plans):
        try:
            apply.rollback(conn, pid)
        except apply.ApplyError as e:
            return f"NEWEST-FIRST REFUSED {desc}: {str(e)[:90]}"
    end = [x for x in snapshot(base) if not x[0].endswith(".DS_Store")]  # Finder's file may stay or be set aside
    return "ok" if end == start else f"WRONG END {desc}"


if __name__ == "__main__":
    seed, n = (int(sys.argv[1]) if len(sys.argv) > 1 else 1), (int(sys.argv[2]) if len(sys.argv) > 2 else 1500)
    rng, cnt = random.Random(seed), {}
    for _ in range(n):
        r = one(rng)
        k = r.split(" ")[0] if r not in ("ok", "n/a") else r
        cnt[k] = cnt.get(k, 0) + 1
        if r not in ("ok", "n/a") and cnt[k] <= 3:
            print(r)
    print(f"seed {seed}: {n} chains", cnt)
