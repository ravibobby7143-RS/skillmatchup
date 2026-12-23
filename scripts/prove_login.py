"""LIVE proof of the optional GitHub login (ACCEPTANCE P11.1): the same commands without a login and with the login of
the `gh` command. Uses temporary state folders; writes GitHub's own limit numbers, never a token or an account name.

  python scripts/prove_login.py <out.json>

The token is held in this process only, to look for it in everything SkillMatchup wrote or printed."""

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

ENV = {k: v for k, v in os.environ.items() if k not in ("GITHUB_TOKEN", "GH_TOKEN")}
TOPIC = "kubernetes helm"


def run(home: Path, *args: str) -> tuple[int, str]:
    env = {**ENV, "SKILLMATCHUP_HOME": str(home), "SKILLMATCHUP_USER_HOME": str(home / "nobody")}
    cp = subprocess.run([sys.executable, "-m", "skillmatchup.cli", *args], capture_output=True, text=True, env=env,
                        check=False, timeout=600)
    return cp.returncode, cp.stdout + cp.stderr


def way(home: Path, how: str, token: str) -> dict[str, object]:
    said = [run(home, "config", "set", "github.login", how), run(home, "config", "set", "github.content", "api")]
    rc, txt = run(home, "auth", "--check", "--yes", "--json")
    said.append((rc, txt))
    d = json.loads(txt)
    found = run(home, "discover", TOPIC, "--yes")
    said += [found, run(home, "auth"), run(home, "config", "list")]
    log = [json.loads(x) for x in (home / "network.log").read_text().splitlines()]
    text = "".join(t for _, t in said)
    kept = [f.name for f in home.rglob("*") if f.is_file() and token.encode() in f.read_bytes()]
    return {"signed_in": d["signed_in"], "source": d["source"], "github_says_limit": d["limit"],
            "discover_exit": found[0], "requests": len(log),
            "hosts": sorted({str(urllib.parse.urlsplit(r["url"]).hostname) for r in log}),
            "quota_ran_out": "quota is used up" in found[1],
            "token_in_output": token in text, "token_in_files": kept,
            "token_in_log": token in json.dumps(log)}


def main() -> int:
    token = subprocess.run(["gh", "auth", "token", "--hostname", "github.com"], capture_output=True, text=True,
                           env=ENV, check=False).stdout.strip()
    if len(token) < 20:
        sys.exit("gh is not signed in: sign in yourself with `gh auth login`, then run this again")
    with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
        out = {"what": "optional GitHub login, live",
               "code": subprocess.run(["git", "hash-object", "src/skillmatchup/login.py",
                                       "src/skillmatchup/netguard.py"],
                                      cwd=Path(__file__).parents[1], check=True, capture_output=True,
                                      text=True).stdout.split(),
               "at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
               "without": way(Path(a), "env", token), "with_gh": way(Path(b), "gh", token)}
    w, g = out["without"], out["with_gh"]
    assert isinstance(w, dict) and isinstance(g, dict)
    clean = not any(x["token_in_output"] or x["token_in_files"] or x["token_in_log"] for x in (w, g))
    out["passed"] = bool(clean and not w["signed_in"] and w["github_says_limit"] == 60 and w["discover_exit"] == 0 and
                         g["signed_in"] and g["source"] == "gh" and int(str(g["github_says_limit"])) >= 5000 and
                         g["discover_exit"] == 0 and not g["quota_ran_out"] and
                         w["hosts"] == g["hosts"] == ["api.github.com", "skills.sh"])
    text = json.dumps(out, indent=1)
    if token in text:
        sys.exit("the token would have been written; nothing was")
    Path(sys.argv[1]).write_text(text + "\n")
    print(text)
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
