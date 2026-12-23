# Reproducer (audit A8-I-1), written by the loop-12 architect auditor:
#   uv run python evals/fuzz/rollback_any_order.py <seed> <n>
# A 'STUCK' whose error says a place is occupied by a NEW user skill made mid-chain is the correct refusal.
# Extension: skills folder starts WITHOUT pack (installs create pack/, pack/x/); the user sometimes makes their
# own skill inside pack between plans. Roll back in RANDOM order, retrying refused plans: every plan must eventually
# roll back
# (no STUCK) and every user skill (incl. ones made mid-chain) must end byte-identical in place.
import os
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")
sys.path.insert(0, "src")
from tests.conftest import make_skill
from tests.test_apply_digest import EVIDENCE

from skillmatchup import apply, db, frontmatter, trust


def one(rng):
    base = Path(os.path.realpath(tempfile.mkdtemp()))
    os.environ["SKILLMATCHUP_HOME"] = str(base / "srh")
    os.environ["SKILLMATCHUP_USER_HOME"] = str(base / "uh")
    skills = base / "uh" / ".claude" / "skills"
    skills.mkdir(parents=True)
    conn = db.connect()
    plans = []
    users = {}
    n = 0
    for _ in range(rng.choice([2, 3, 4])):
        n += 1
        if rng.random() < 0.35 and (skills / "pack").is_dir():
            u = skills / "pack" / f"u{n}"
            if not u.exists():
                make_skill(u.parent, u.name, body=f"U{n}")
                users[u] = frontmatter.tree_hash(u)
            continue
        rel = rng.choice(["pack/a", "pack/x/deep", "pack/sub", "pack/u1", "pack/u2", "pack/u3"])
        kind = rng.choice(["retire", "replace", "install"])
        p = skills / rel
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
        except (apply.ApplyError, OSError, ValueError, KeyError):
            continue
        plans.append((pl.plan_id, f"{kind} {rel}"))
    if len(plans) < 2:
        return "n/a"
    desc = [d for _, d in plans]
    left = list(plans)
    order = []
    while left:
        progressed = False
        for item in rng.sample(left, len(left)):
            try:
                apply.rollback(conn, item[0])
                left.remove(item)
                order.append(item[1])
                progressed = True
                break
            except apply.ApplyError:
                pass
        if not progressed:
            errs = []
            for item in left:
                try:
                    apply.rollback(conn, item[0])
                except apply.ApplyError as e:
                    errs.append(item[1] + ": " + str(e).replace(str(base), "<t>")[:150])
            return f"STUCK {desc} users={[u.name for u in users]} rolled={order} errs={errs}"
    keep = {skills} | {x for u in users for x in (u, *u.parents) if skills in x.parents or x == skills}
    extra = [x for x in skills.rglob("*") if x.is_dir() and x not in keep and not any(k in x.parents for k in users)]
    if extra:  # audit A8-J-1: folders a rolled-back plan created must not be left behind
        return f"LEFTOVER {desc} order={order} extra={[str(x.relative_to(skills)) for x in extra]}"
    for u, h in users.items():
        if not (u.is_dir() and frontmatter.tree_hash(u) == h):
            return f"USER SKILL WRONG {desc} order={order}"
    return "ok"


seed, N = int(sys.argv[1]), int(sys.argv[2])
rng = random.Random(seed)
cnt = {}
for _ in range(N):
    r = one(rng)
    k = r.split(" ")[0] if r not in ("ok", "n/a") else r
    cnt[k] = cnt.get(k, 0) + 1
    if r not in ("ok", "n/a") and cnt[k] <= 3:
        print(r)
print(f"seed {seed}: {N}", cnt)
