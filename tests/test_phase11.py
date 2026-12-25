"""Phase 11: optional GitHub login. No real token, no network."""
from __future__ import annotations

import io
import json
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any

import pytest

from skillmatchup import cli, config, db, digest, discovery, inventory, login, netguard
from tests.conftest import make_skill
from tests.test_phase9 import HELM, Resp, World

TOKEN = "ghp_" + "NotARealTokenButNoOneMaySeeIt0123456789"  # in two parts: the export refuses anything like one


class Signed(World):
    """GitHub with an identity: 5,000 requests for a login it accepts, 60 for nobody."""

    def __init__(self) -> None:
        super().__init__()
        self.good, self.sso = {TOKEN}, False
        self.left = {"": 60, TOKEN: 5000}
        self.sent: list[tuple[str, str]] = []
        self.secret: list[dict[str, Any]] = []

    def open(self, req: Any, timeout: float = 0) -> Resp:
        t = str(req.get_header("Authorization") or "").removeprefix("Bearer ")
        self.sent.append((str(urllib.parse.urlsplit(req.full_url).hostname), t))
        if t and t not in self.good:
            raise urllib.error.HTTPError(req.full_url, 401, "Bad credentials", {}, None)  # type: ignore[arg-type]
        if t and self.sso and "/repos/" in req.full_url:
            raise urllib.error.HTTPError(req.full_url, 403, "SAML", {"x-github-sso": "required"}, None)  # type: ignore[arg-type]
        self.core = self.left[t]
        if "/rate_limit" in req.full_url:
            return self._ok({"resources": {"core": {"limit": 5000 if t else 60, "remaining": self.core}}})
        out = super().open(req, timeout)
        self.left[t] = self.core
        if self.secret and "/search/" in req.full_url:
            d = json.loads(out.read())
            d["items"] += self.secret
            return self._ok(d, "search", 9)
        return out


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Signed:
    w = Signed()
    monkeypatch.setattr(netguard._OPENER, "open", w.open)
    monkeypatch.setattr(netguard, "_sleep", lambda s: None)
    w.add("a/one", "helm-deploy", HELM)
    return w


def _gh(monkeypatch: pytest.MonkeyPatch, out: str = TOKEN, rc: int = 0) -> list[list[str]]:
    calls: list[list[str]] = []

    def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, rc, out + "\n", "")
    monkeypatch.setattr(login, "gh_path", lambda: "/opt/homebrew/bin/gh")
    monkeypatch.setattr(login.subprocess, "run", run)
    return calls


def _nowhere(capsys: pytest.CaptureFixture[str], *more: str) -> str:
    cap = capsys.readouterr()
    text = cap.out + cap.err + "".join(more)
    assert TOKEN not in text
    for f in db.home().rglob("*"):
        if f.is_file():
            assert TOKEN.encode() not in f.read_bytes(), f.name
    return text


def test_without_a_login_nothing_changes(github: Signed, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["discover", "kubernetes helm", "--yes", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["candidates"]) == 1
    assert {t for _, t in github.sent} == {""}
    assert digest.refresh_limit() == digest.REFRESH_LIMIT and login.problem() == ""


@pytest.mark.parametrize("name", ["GITHUB_TOKEN", "GH_TOKEN"])
def test_a_token_goes_to_the_api_host_only_and_is_kept_nowhere(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                               capsys: pytest.CaptureFixture[str], name: str) -> None:
    monkeypatch.setenv(name, TOKEN)
    assert cli.main(["discover", "kubernetes helm", "--yes"]) == 0
    assert cli.main(["watch", "add", "kubernetes helm", "--allow-network"]) == 0
    assert cli.main(["digest"]) == 0
    assert cli.main(["auth", "--check"]) == 0
    assert cli.main(["config", "list"]) == 0
    hosts = {h for h, t in github.sent if t}
    assert hosts == {"api.github.com"} and {h for h, t in github.sent if not t} == {
        "skills.sh", "raw.githubusercontent.com"}
    assert f"GitHub login: {name}" in _nowhere(capsys)


def test_gh_is_asked_only_after_it_was_switched_on(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                   capsys: pytest.CaptureFixture[str]) -> None:
    calls = _gh(monkeypatch)
    assert cli.main(["discover", "kubernetes helm", "--yes"]) == 0 and calls == []
    config.set_value("github.login", "gh")
    assert cli.main(["discover", "kubernetes helm", "--yes"]) == 0
    assert cli.main(["auth", "--check"]) == 0
    assert calls == [["/opt/homebrew/bin/gh", "auth", "token", "--hostname", "github.com"]]  # once, no secret in it
    text = _nowhere(capsys)
    assert "GitHub login: gh" in text and "5000 requests an hour" in text
    login.reset()
    config.set_value("github.login", "off")
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    assert login.token() == "" and len(calls) == 1 and login.problem() == ""


@pytest.mark.parametrize("why", ["no gh", "signed out", "junk"])
def test_gh_that_cannot_help_is_said_and_costs_nothing(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                       capsys: pytest.CaptureFixture[str], why: str) -> None:
    _gh(monkeypatch, out="two words\nand a line" if why == "junk" else "", rc=1 if why == "signed out" else 0)
    if why == "no gh":
        monkeypatch.setattr(login, "gh_path", lambda: None)
    config.set_value("github.login", "gh")
    assert cli.main(["discover", "kubernetes helm", "--yes", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["candidates"]) == 1
    assert {t for _, t in github.sent} == {""}
    assert "going on without a GitHub login" in login.problem()
    assert cli.main(["auth"]) == 0 and "none (" in capsys.readouterr().out


def test_a_refused_token_is_said_once_and_the_run_goes_on(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                          capsys: pytest.CaptureFixture[str]) -> None:
    github.good = set()
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    assert cli.main(["discover", "kubernetes helm", "--yes", "--json"]) == 0
    cap = capsys.readouterr()
    assert len(json.loads(cap.out)["candidates"]) == 1 and cap.err.count("GitHub refused GITHUB_TOKEN") == 1
    assert sum(1 for _, t in github.sent if t) == 1  # not tried again
    assert cli.main(["watch", "add", "kubernetes helm", "--allow-network"]) == 0
    out = db.home() / "digest.txt"
    assert cli.main(["digest", "--out", str(out)]) == 0
    assert "refused GITHUB_TOKEN" in digest.status_path().read_text()
    _nowhere(capsys, cap.out, cap.err)


def test_an_organisation_that_wants_sso_is_read_without_the_login(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    github.sso = True
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    assert cli.main(["discover", "kubernetes helm", "--yes", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["candidates"]) == 1
    assert login.token() == TOKEN  # still good for everyone else


def test_private_repositories_are_never_candidates(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                   capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    github.secret = [{"full_name": "me/secret-helm-skill", "private": True, "stargazers_count": 1,
                      "default_branch": "main", "license": None, "description": "helm skill"}]
    assert cli.main(["discover", "kubernetes helm", "--yes"]) == 0
    assert "secret-helm" not in capsys.readouterr().out
    assert not any("/repos/me/" in u for u in github.urls)
    searches = [u for u in github.urls if "api.github.com/search/" in u]
    assert searches and all("is%3Apublic" in u for u in searches)
    assert "secret-helm" not in (db.home() / "repositories.json").read_text()


@pytest.mark.parametrize("content", ["raw", "api"])
def test_a_private_repository_that_the_index_still_lists_is_not_read(
        github: Signed, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], content: str) -> None:
    config.set_value("github.content", content)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    github.add("me/closed", "helm-internal", HELM)
    plain = github.open

    def closed(req: Any, timeout: float = 0) -> Resp:
        if req.full_url.endswith("/repos/me/closed"):
            github.urls.append(req.full_url)
            return github._ok({"full_name": "me/closed", "private": True, "default_branch": "main",
                             "description": "TOPSECRET", "stargazers_count": 3, "license": None})
        out = plain(req, timeout)
        if "/search/repositories" in req.full_url:
            d = json.loads(out.read())
            d["items"] = [i for i in d["items"] if i["full_name"] != "me/closed"]
            return github._ok(d, "search", 9)
        return out
    monkeypatch.setattr(netguard._OPENER, "open", closed)
    cli.main(["discover", "kubernetes helm", "--yes"])
    assert "helm-internal (static" not in capsys.readouterr().out
    assert any(u.endswith("/repos/me/closed") for u in github.urls)
    assert not any("me/closed/" in u for u in github.urls)
    assert not list(db.home().glob("candidates/me__closed*"))
    assert not any(b"TOPSECRET" in f.read_bytes() for f in db.home().rglob("*") if f.is_file())


def test_a_login_has_its_own_limit(github: Signed, monkeypatch: pytest.MonkeyPatch) -> None:
    """The limit nobody has must not hold back the login, nor the other way round."""
    netguard._save_quota("core", 0, github.reset)
    assert netguard.core_left() == 0
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    assert netguard.core_left() is None
    netguard._save_quota("core", 4000, github.reset)
    assert netguard.core_left() == 4000 and netguard.core_reset() == github.reset
    assert digest.refresh_limit() == digest.REFRESH_LIMIT * digest.SIGNED_IN
    monkeypatch.delenv("GITHUB_TOKEN")
    assert netguard.core_left() == 0


@pytest.mark.parametrize("content", ["raw", "api"])
def test_a_login_that_runs_out_says_when_it_goes_on(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                    capsys: pytest.CaptureFixture[str], content: str) -> None:
    config.set_value("github.content", content)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    github.add("b/two", "helm-two", HELM, extra={f"n{i}.md": "x" for i in range(5)})
    said = 0
    for left in range(1, 12):
        for old in ("cache", "candidates"):
            shutil.rmtree(db.home() / old, ignore_errors=True)
        for f in db.home().glob("*.json"):
            if f.name != "config.json":
                f.unlink()
        github.left[TOKEN] = left
        assert cli.main(["discover", "kubernetes helm", "--yes"]) == 0
        said += "quota is used up until" in capsys.readouterr().out
    assert said >= 3


@pytest.mark.parametrize("bad", ["a b", "x\ny: z", "é", "t" * 5000])
def test_a_token_that_cannot_be_one_is_never_sent(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                  capsys: pytest.CaptureFixture[str], bad: str) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", bad)
    assert cli.main(["discover", "kubernetes helm", "--yes"]) == 0
    assert {t for _, t in github.sent} == {""}
    text = capsys.readouterr()
    assert bad not in text.out + text.err and "does not look like a token" in login.problem()


def test_auth_asks_before_it_sends(github: Signed, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["auth"]) == 0 and github.sent == []
    assert "60 requests an hour" not in capsys.readouterr().err
    assert cli.main(["auth", "--check"]) == 3 and github.sent == []
    assert cli.main(["auth", "--check", "--yes", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["limit"] == 60 and d["signed_in"] is False and d["accepted"] is False


def test_gh_is_never_taken_from_the_current_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    here = tmp_path / "work"
    here.mkdir()
    exe = here / ("gh.exe" if sys.platform.startswith("win") else "gh")
    exe.write_text("#!/bin/sh\necho x\n")
    exe.chmod(0o755)
    monkeypatch.chdir(here)
    monkeypatch.setattr(login, "PLACES", ())
    for path in (".", "", str(here)):
        monkeypatch.setenv("PATH", path)
        assert login.gh_path() is None
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(here))
    assert login.gh_path() == str(exe)


def test_ended_limits_of_old_logins_are_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    netguard._save_quota("core", 5, 1.0)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN + "2")
    netguard._save_quota("core", 5, 2.0)
    assert len(netguard.quota()) == 1


def test_offline_never_asks_gh(github: Signed, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _gh(monkeypatch)
    config.set_value("github.login", "gh")
    assert cli.main(["watch", "add", "kubernetes helm"]) == 0
    assert cli.main(["digest", "--offline"]) == 0 and calls == []
    assert cli.main(["auth"]) == 0
    assert github.sent == [] and len(calls) == 1  # `auth` itself


def test_search_drops_private_rows_even_from_the_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = {"items": [{"full_name": "a/b"}, {"full_name": "me/x", "private": True}]}
    monkeypatch.setattr(netguard, "get_json", lambda *a, **k: rows)
    assert [r["full_name"] for r in discovery.search_github(None, "x", offline=True, ask=None)] == ["a/b"]  # type: ignore[arg-type]


def test_a_run_from_the_home_folder_counts_each_skill_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                           capsys: pytest.CaptureFixture[str]) -> None:
    home = tmp_path / "userhome"
    make_skill(home / ".claude" / "skills", "haiku")
    make_skill(home / ".agents" / "skills", "limerick")
    monkeypatch.chdir(home)
    assert sorted(s.root for s in inventory.scan()) == ["agents-global", "claude-user"]
    assert cli.main(["hygiene"]) == 0 and "Duplicates: 0" in capsys.readouterr().out
    (home / "project").mkdir()
    make_skill(home / "project" / ".claude" / "skills", "own")
    monkeypatch.chdir(home / "project")
    assert len(inventory.scan()) == 3


@pytest.mark.parametrize("first", ["with", "without"])
def test_what_was_fetched_is_found_offline_whatever_the_login(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str], first: str) -> None:
    """Q11-1: the address of a search must not depend on the login."""
    def as_(who: str) -> None:
        monkeypatch.setenv("GITHUB_TOKEN", TOKEN) if who == "with" else monkeypatch.delenv("GITHUB_TOKEN", False)
    as_(first)
    assert cli.main(["watch", "add", "kubernetes helm", "--allow-network"]) == 0
    assert cli.main(["discover", "kubernetes helm", "--yes"]) == 0
    as_("without" if first == "with" else "with")
    capsys.readouterr()
    n = len(github.urls)
    assert cli.main(["discover", "kubernetes helm", "--offline", "--json"]) == 0
    out = capsys.readouterr().out
    assert len(json.loads(out)["candidates"]) == 1 and "not cached" not in out
    assert cli.main(["digest", "--offline"]) == 0
    assert "not everything could be checked" not in capsys.readouterr().out and len(github.urls) == n


def test_a_refused_login_reads_no_more_than_no_login(github: Signed, monkeypatch: pytest.MonkeyPatch) -> None:
    """A11-2: known before the first topic is read, so the 60 requests are shared by all topics."""
    _gh(monkeypatch)
    config.set_value("github.login", "gh")
    seen: list[int] = []
    real = discovery.discover

    def spy(*a: Any, **k: Any) -> Any:
        seen.append(k["limit"])
        return real(*a, **k)
    monkeypatch.setattr(discovery, "discover", spy)
    for t in ("kubernetes helm", "trading"):
        assert cli.main(["watch", "add", t, "--allow-network"]) == 0
    for good, limit in ((set(), digest.REFRESH_LIMIT), ({TOKEN}, digest.REFRESH_LIMIT * digest.SIGNED_IN)):
        github.good = good
        login.reset()
        seen.clear()
        assert cli.main(["digest"]) == 0
        assert len(seen) == 2 and all(limit <= n <= limit + 2 for n in seen)


def test_a_refused_gh_login_is_not_used_again(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                              capsys: pytest.CaptureFixture[str]) -> None:
    _gh(monkeypatch)
    github.good = set()
    config.set_value("github.login", "gh")
    assert cli.main(["auth", "--check", "--yes", "--json"]) == 0
    cap = capsys.readouterr()
    d = json.loads(cap.out)
    assert (d["signed_in"], d["accepted"], d["limit"]) == (True, False, 60)
    assert cli.main(["discover", "kubernetes helm", "--yes"]) == 0
    assert sum(1 for _, t in github.sent if t) == 1
    assert (cap.err + capsys.readouterr().err).count("GitHub refused gh's login") == 1


def test_a_gh_that_fails_or_hangs_gives_no_login(monkeypatch: pytest.MonkeyPatch) -> None:
    config.set_value("github.login", "gh")
    _gh(monkeypatch, rc=1)
    assert login.token() == "" and "not signed in" in login.problem()
    login.reset()

    def late(cmd: list[str], **kw: Any) -> None:
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    monkeypatch.setattr(login.subprocess, "run", late)
    assert login.token() == "" and "did not answer" in login.problem()


@pytest.mark.parametrize("body,used", [("forbids access via a personal access token (classic)", True),
                                       ("You have exceeded a secondary rate limit", False)])
def test_a_login_an_organisation_forbids_is_left_out_but_a_limit_is_not_dodged(
        github: Signed, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], body: str,
        used: bool) -> None:
    """A11-4 / Q11-5."""
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    plain = github.open

    def forbid(req: Any, timeout: float = 0) -> Resp:
        if req.get_header("Authorization") and "/repos/" in req.full_url:
            github.sent.append(("refused", TOKEN))
            raise urllib.error.HTTPError(req.full_url, 403, "no", {"x-ratelimit-remaining": "4990"},  # type: ignore[arg-type]
                                         io.BytesIO(body.encode()))
        return plain(req, timeout)
    monkeypatch.setattr(netguard._OPENER, "open", forbid)
    cli.main(["discover", "kubernetes helm", "--yes", "--json"])
    d = json.loads(capsys.readouterr().out)
    assert bool(d["candidates"]) is used
    assert any(h == "api.github.com" and not t for h, t in github.sent) is used


def test_a_used_up_limit_holds_back_only_its_owner(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                   capsys: pytest.CaptureFixture[str]) -> None:
    netguard._save_quota("core", 0, github.reset)
    assert cli.main(["auth", "--check", "--yes"]) == 0  # asking for the limit is free (A11-5)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    capsys.readouterr()
    assert cli.main(["discover", "kubernetes helm", "--yes", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["candidates"]) == 1


def test_a_lock_file_in_the_home_folder_names_the_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A11-1: `npx skills add` run in the home folder; found from any folder."""
    home = tmp_path / "userhome"
    for r in (".claude", ".agents"):
        make_skill(home / r / "skills", "helm-deploy")
    (home / "skills-lock.json").write_text(json.dumps({"version": 1, "skills": {"helm-deploy": {
        "source": "a/one", "sourceType": "github", "skillPath": "skills/helm-deploy/SKILL.md",
        "computedHash": "0" * 64}}}))
    (home / "work").mkdir()
    for cwd in (home, home / "work"):
        monkeypatch.chdir(cwd)
        got = [digest.installed_source(db.connect(), s) for s in inventory.scan()]
        assert got == ["https://github.com/a/one/tree/HEAD/skills/helm-deploy"] * 2


@pytest.mark.parametrize("content", ["raw", "api"])
def test_the_update_check_of_a_private_source_says_that_it_is_private(
        github: Signed, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path,
        content: str) -> None:
    """A11-B-1: no invented HTTP 404."""
    config.set_value("github.content", content)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    home = tmp_path / "userhome"
    make_skill(home / ".agents" / "skills", "helm-mine")
    (home / "skills-lock.json").write_text(json.dumps({"skills": {"helm-mine": {
        "source": "me/own", "sourceType": "github", "skillPath": "skills/helm-mine/SKILL.md"}}}))
    monkeypatch.chdir(tmp_path)
    plain = github.open

    def mine(req: Any, timeout: float = 0) -> Resp:
        if req.full_url.endswith("/repos/me/own"):
            return github._ok({"full_name": "me/own", "private": True, "default_branch": "main",
                               "description": "TOPSECRET"})
        assert "me/own" not in req.full_url
        return plain(req, timeout)
    monkeypatch.setattr(netguard._OPENER, "open", mine)
    assert cli.main(["digest", "--allow-upstream-check"]) == 0
    cap = capsys.readouterr()
    assert "a private repository is not read" in cap.out + cap.err and "HTTP 404" not in cap.out + cap.err
    assert not any(b"TOPSECRET" in f.read_bytes() for f in db.home().rglob("*") if f.is_file())  # S11-C-2


def test_two_lock_files_that_disagree_need_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A11-B-2: never an update to another author's skill."""
    home, conn = tmp_path / "userhome", db.connect()
    make_skill(home / ".agents" / "skills", "helm-deploy")

    def lock(path: Path, repo: str) -> None:
        path.write_text(json.dumps({"skills": {"helm-deploy": {"source": repo, "sourceType": "github",
                                                              "skillPath": "skills/helm-deploy/SKILL.md"}}}))
    lock(home / "skills-lock.json", "old/home")
    lock(home / ".agents" / ".skill-lock.json", "new/global")
    monkeypatch.chdir(tmp_path)
    s = inventory.scan()[0]
    assert digest.lock_entry(conn, s) is None
    for who in ("old/home", "new/global"):
        conn.execute("DELETE FROM candidates")
        conn.execute("INSERT INTO candidates(name, category, source_url, norm_hash, fetched_at) VALUES(?,?,?,?,?)",
                     (f"{who}/skills/helm-deploy", "x", f"https://github.com/{who}/tree/HEAD/skills/helm-deploy",
                      s.norm_hash, "2026-01-01"))
        e = digest.lock_entry(conn, s)
        assert e and e["source"] == who
    conn.execute("DELETE FROM candidates")
    for entry in ({"source": "New/Global", "skillPath": "skills/helm-deploy/SKILL.md"}, {"source": "new/global"}):
        (home / "skills-lock.json").write_text(json.dumps({"skills": {"helm-deploy": entry}}))  # A11-C-1: they agree
        e = digest.lock_entry(conn, s)
        assert e and inventory.lock_source_url(e).lower().endswith("new/global/tree/head/skills/helm-deploy")
    lock(home / "skills-lock.json", "new/global")
    assert (digest.lock_entry(conn, s) or {})["source"] == "new/global"


def test_the_limit_without_a_login_is_kept_when_a_login_is_refused_for_some(
        github: Signed, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """A11-B-4 / S11-B-3: said, not asked again and again, and the login goes on for the others."""
    github.sso = True
    github.left[""] = 1
    for i in range(6):
        github.add(f"o/r{i}", f"helm-{i}", HELM)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    cli.main(["discover", "kubernetes helm", "--yes"])
    assert "the 60 requests without a login are used up until" in capsys.readouterr().out
    assert sum(1 for h, t in github.sent if h == "api.github.com" and not t) == 1
    assert netguard.quota()["core"]["remaining"] == 0 and netguard.core_left() != 0


def test_the_secondary_limit_of_the_retry_is_not_charged_to_the_login(
        github: Signed, monkeypatch: pytest.MonkeyPatch) -> None:
    """Q11-B-4."""
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    plain = github.open

    def slow_down(req: Any, timeout: float = 0) -> Resp:
        if "/repos/o/" in req.full_url:
            head = {"x-github-sso": "required"} if req.get_header("Authorization") else {"retry-after": "600"}
            raise urllib.error.HTTPError(req.full_url, 403, "no", head, None)  # type: ignore[arg-type]
        return plain(req, timeout)
    monkeypatch.setattr(netguard._OPENER, "open", slow_down)
    conn = db.connect()
    netguard.grant(conn, "github")
    with pytest.raises(netguard.NetError):
        netguard.get_json(conn, "https://api.github.com/repos/o/r")
    assert netguard.get_json(conn, "https://api.github.com/repos/a/one")
    assert netguard.quota()["secondary"]["remaining"] == 0


def test_auth_gives_advice_that_fits_the_reason(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    """Q11-4, Q11-B-3."""
    def said(*args: str) -> str:
        assert cli.main(["auth", *args]) == 0
        return capsys.readouterr().out
    assert "config set github.login gh" in said()
    config.set_value("github.login", "gh")
    _gh(monkeypatch, rc=1)
    assert "60: `gh auth login`" in said()
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    github.good = set()
    assert "GitHub refused this login" in said("--check", "--yes")
    assert "replace GITHUB_TOKEN, or unset it" in said()
    config.set_value("github.login", "off")
    assert "config set github.login env" in said()


@pytest.mark.skipif(sys.platform.startswith("win"), reason="a shell script stands in for gh")
def test_gh_is_found_with_the_short_path_of_a_scheduled_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "brew" / "gh"
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setattr(login, "PLACES", (str(exe.parent),))
    monkeypatch.setenv("PATH", "/nowhere")
    assert login.gh_path() == str(exe)


def test_every_eval_asks_before_it_sends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                         capsys: pytest.CaptureFixture[str]) -> None:
    """P11-C-1: a yes for two skills is no yes for others."""
    from skillmatchup.evals import harness, runners
    ran: list[str] = []
    monkeypatch.setattr(runners, "choose_mode", lambda pinned: "sandbox")
    monkeypatch.setattr(runners, "ClaudeCliRunner", lambda **k: None)  # needs the sandbox when it is made
    monkeypatch.setattr(harness, "run_matrix", lambda cs, *a, **k: ran.append(cs[0].label) or [])
    monkeypatch.setattr(harness, "summarise", lambda *a: {})
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    for n in ("one", "two"):
        make_skill(tmp_path / "s", n)
    cmd = ["eval", "run", "--run-dir", str(tmp_path / "r"), "--skill", f"one={tmp_path / 's' / 'one'}"]
    assert cli.main([*cmd, "--yes"]) == 0 and ran == ["one"]
    cmd = ["eval", "run", "--run-dir", str(tmp_path / "r2"), "--skill", f"two={tmp_path / 's' / 'two'}"]
    assert cli.main(cmd) == 3 and ran == ["one"]
    assert "consent required" in capsys.readouterr().err


@pytest.mark.parametrize("home_first", [True, False])
def test_a_similar_skill_from_the_other_source_is_no_edit_of_yours(
        github: Signed, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path,
        home_first: bool) -> None:
    """Q11-C-1: day 1 one source, later a fork of it from the other: never an update back to the first."""
    home = tmp_path / "userhome"
    locks = [home / "skills-lock.json", home / ".agents" / ".skill-lock.json"]
    repos = ["old/one", "new/two"]
    text = HELM + " " + " ".join(f"Step {i}: check the chart values." for i in range(30))
    github.add(repos[0], "helm-deploy", text)
    github.add(repos[1], "helm-deploy", text + "\nOne more line.")
    folder = home / ".agents" / "skills" / "helm-deploy"
    folder.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    for repo, lock in zip(repos, locks if home_first else locks[::-1], strict=True):
        (folder / "SKILL.md").write_text(github.repos[repo]["skills/helm-deploy/SKILL.md"])
        lock.write_text(json.dumps({"skills": {"helm-deploy": {"source": repo, "sourceType": "github",
                                                              "skillPath": "skills/helm-deploy/SKILL.md"}}}))
        shutil.rmtree(db.home() / "cache", ignore_errors=True)
        capsys.readouterr()
        assert cli.main(["digest", "--allow-upstream-check"]) == 0
        assert "update_available" not in capsys.readouterr().out
        src = digest.installed_source(db.connect(), inventory.scan()[0])
        assert src is None and repo == repos[1] or src and repo in src
    assert cli.main(["check"]) == 0 and "UPDATE helm" not in capsys.readouterr().out


def test_a_private_hit_does_not_keep_a_topic_open() -> None:
    """Q11-C-3."""
    from skillmatchup import watchlist
    assert watchlist.SETTLED.search(f"{discovery.PRIVATE} is not read (https://github.com/me/closed)")


def test_the_export_tells_a_home_folder_from_a_repository_called_home() -> None:
    """S11-C-1."""
    text = (ROOT / "scripts" / "export_public.sh").read_text(encoding="utf-8")
    found = re.findall(r"-e '(\S*/home/\S*)'", text)
    assert len(found) == 2
    for p in found:
        assert not re.search(p, "https://github.com/old/home" + "/tree/main/skills/x")
        assert all(re.search(p, x + "/home" + "/someone/x") for x in (r"first line\n", r"a\t", r"\u001b[0m"))  # S11-D-1
        assert re.search(p, 'path": "' + "/home" + "/someone/x") and re.search(p, "/home" + "/someone/x")


def test_the_suites_that_need_the_sandbox_are_known(monkeypatch: pytest.MonkeyPatch) -> None:
    """P11-D-1: exactly those with a check that cannot be graded without it, whatever the answer."""
    from skillmatchup import sandbox
    from skillmatchup.evals import suites
    packs = ROOT / "src" / "skillmatchup" / "evals" / "packs"
    runs = {n for n in suites.PACKS if re.search(r"\b(run_code|probe_checks)\(", (packs / f"{n}.py").read_text(
        encoding="utf-8"))}
    assert runs == suites.NEED_SANDBOX
    from skillmatchup import check
    monkeypatch.setattr(sandbox, "available", lambda: False)
    assert {c for c in check.EVAL_SUITES if check.can_decide(c)} == {"excel", "docs", "design"}
    assert "NOT sandboxed" in check._eval_note()
    monkeypatch.setattr(sandbox, "available", lambda: True)
    assert all(map(check.can_decide, check.EVAL_SUITES)) and not check.can_decide("trading")


@pytest.mark.parametrize("suite,there", [("coding", False), ("coding", True), ("design", False)])
def test_an_eval_that_cannot_decide_says_so_before_it_asks(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], suite: str,
        there: bool) -> None:
    from skillmatchup import sandbox
    from skillmatchup.evals import runners
    monkeypatch.setattr(runners, "choose_mode", lambda pinned: "sandbox" if there else "trusted-unsandboxed")
    monkeypatch.setattr(sandbox, "available", lambda: there)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    make_skill(tmp_path / "s", "one")
    assert cli.main(["eval", "run", "--suite", suite, "--run-dir", str(tmp_path / "r"), "--skill",
                     f"one={tmp_path / 's' / 'one'}"]) == 3
    err = capsys.readouterr().err
    assert ("no decision is possible here" in err) == (suite == "coding" and not there)
    assert err.index("aborted: consent") > err.find("no decision")


def test_a_copy_for_one_app_from_another_source_is_no_edit(github: Signed, monkeypatch: pytest.MonkeyPatch,
                                                           capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """Q11-D-2: only the copy in ~/.claude/skills was replaced."""
    home = tmp_path / "userhome"
    text = HELM + " " + " ".join(f"Step {i}: check the chart values." for i in range(30))
    github.add("old/one", "helm-deploy", text)
    github.add("new/two", "helm-deploy", text + "\nOne more line.")
    monkeypatch.chdir(tmp_path)

    def put(app: str, repo: str) -> None:
        d = home / app / "skills" / "helm-deploy"
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(github.repos[repo]["skills/helm-deploy/SKILL.md"])

    def lock(p: Path, repo: str) -> None:
        p.write_text(json.dumps({"skills": {"helm-deploy": {"source": repo, "sourceType": "github",
                                                            "skillPath": "skills/helm-deploy/SKILL.md"}}}))
    put(".agents", "old/one")
    put(".claude", "old/one")
    lock(home / ".agents" / ".skill-lock.json", "old/one")
    assert cli.main(["digest", "--allow-upstream-check"]) == 0
    put(".claude", "new/two")
    lock(home / "skills-lock.json", "new/two")
    shutil.rmtree(db.home() / "cache", ignore_errors=True)
    capsys.readouterr()
    assert cli.main(["digest", "--allow-upstream-check"]) == 0 and "update_available" not in capsys.readouterr().out
    src = {s.root.split("-")[0]: digest.installed_source(db.connect(), s) for s in inventory.scan()}
    assert "old/one" in str(src["agents"]) and "old/one" not in str(src["claude"])


def test_the_gate_for_all_is_the_newest_phase(monkeypatch: pytest.MonkeyPatch) -> None:
    """Q11-D-1."""
    from skillmatchup import gate
    newest = max(gate.PHASES)
    ok = {p: (lambda: [gate.Check("x", True, "")]) for p in gate.PHASES}
    monkeypatch.setattr(gate, "audits", lambda p: gate.Check("audits", True, ""))
    monkeypatch.setattr(gate, "common", lambda p: [gate.Check("common", True, "")])
    monkeypatch.setattr(gate, "PHASES", ok)
    assert {gate.run(x)["verdict"] for x in ("all", str(newest))} == {"PASS"}
    monkeypatch.setattr(gate, "common", lambda p: [gate.Check("G0.5 pip-audit", None, "SKIP")])
    assert {gate.run(x)["verdict"] for x in ("all", str(newest))} == {"FAIL"}
    monkeypatch.setattr(gate, "common", lambda p: [gate.Check("common", True, "")])
    monkeypatch.setattr(gate, "PHASES", ok | {newest: lambda: [gate.Check("x", False, "")]})
    assert gate.run("all")["verdict"] == "FAIL" and gate.run(str(newest - 1))["verdict"] == "PASS"


def test_the_export_sees_a_windows_home_folder_in_json() -> None:
    """S11-E-1: JSON writes every backslash twice."""
    text = (ROOT / "scripts" / "export_public.sh").read_text(encoding="utf-8")
    found = re.findall(r"-e '(\S*Users\\\S*)'", text)
    assert len(found) == 2
    path = "C:" + "\\Users" + "\\someone"
    assert all(re.search(p, x) for p in found for x in (path, json.dumps(path)))


def test_the_export_marks_each_run_once(tmp_path: Path) -> None:
    """An id that was replaced by "redacted" before got a second mark, which gate P8.6 refuses."""
    text = (ROOT / "scripts" / "export_public.sh").read_text(encoding="utf-8")
    code = text.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    ids = ["redacted", "0a1b2c3d-0000-4000-8000-000000000001", "0a1b2c3d-0000-4000-8000-000000000002"]
    for n, i in enumerate(ids):
        (tmp_path / str(n)).mkdir()
        (tmp_path / str(n) / "agent.json").write_text(json.dumps({"session_id": i, "uuid": ids[1], "result": i}),
                                                      encoding="utf-8")
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], check=True, timeout=60)
    got = [json.loads((tmp_path / str(n) / "agent.json").read_text(encoding="utf-8")) for n in range(3)]
    assert got[0]["session_id"] == "redacted" and len({g["session_id"] for g in got}) == 3
    assert all(re.fullmatch(r"redacted(-[0-9a-f]{12})?", g[k]) for g in got for k in ("session_id", "uuid"))
    assert not any(i in json.dumps(got) for i in ids[1:])


def test_the_data_model_page_names_every_table() -> None:
    page = (ROOT / "docs" / "DATA_MODEL.md").read_text(encoding="utf-8")
    assert [t for t in db.table_names(db.connect()) if f"`{t}`" not in page] == []


ROOT = Path(__file__).parent.parent
PAGES = [p for p in ROOT.rglob("*.md") if not {"audits", "evals", ".venv", "node_modules"} & set(
    p.relative_to(ROOT).parts)] + [ROOT / "evals" / "live" / f"phase{n}" / "README.md" for n in (9, 10, 11, 13)]


def _anchors(text: str) -> set[str]:
    heads = re.findall(r"^#{1,6} (.+?)\s*$", re.sub(r"```.*?```", "", text, flags=re.S), re.M)
    return {re.sub(r"[^\w\- ]", "", re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", h).lower()).replace(" ", "-") for h in heads}


def test_every_relative_link_and_anchor_in_the_docs_works() -> None:
    bad = []
    for page in PAGES:
        text = re.sub(r"```.*?```|`[^`\n]*`", "", page.read_text(encoding="utf-8"), flags=re.S)
        for link in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"[a-z]+:", link):
                continue
            path, _, anchor = link.partition("#")
            to = (page.parent / path).resolve() if path else page
            if not to.exists() or (anchor and anchor not in _anchors(to.read_text(encoding="utf-8"))):
                bad.append(f"{page.relative_to(ROOT)}: {link}")
    assert len(PAGES) > 20 and bad == []


def test_the_readme_has_every_part() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for head in ("The problem", "How it works", "60-second quickstart", "Install", "Commands", "Safety model", "Limits",
                 "Compared with other tools", "FAQ", "Roadmap", "Contributing", "License"):
        assert f"\n## {head}\n" in text, head
    for part in ("img.shields.io", "docs/assets/demo.gif", "docs/assets/notification.png", "```mermaid",
                 "watch add trading", "watch add crypto", "schedule --install --daily", "--weekly",
                 "https://github.com/vercel-labs/skills", "https://github.com/tomaszboloz/SkillSync",
                 "[MIT](LICENSE)", "A drawing, not a screenshot"):
        assert part in text, part
    assert len(text.splitlines()) < 330


def test_the_pictures_show_recorded_output_only() -> None:
    rec = json.loads((ROOT / "evals" / "demo" / "recording.json").read_text(encoding="utf-8"))["commands"]
    cast = [json.loads(x) for x in (ROOT / "docs/assets/demo.cast").read_text(encoding="utf-8").splitlines()]
    shown = re.sub(r"\s+", "", "".join(e[2] for e in cast[1:]))
    said = re.sub(r"\s+", "", "".join(f"$ {c['cmd']}\n{c['output']}" for c in rec[1:]))
    assert shown == said
    report = (ROOT / "examples/digest-report.txt").read_text(encoding="utf-8")
    assert report in [c["output"] for c in rec]
    assert (ROOT / "docs/assets/demo.gif").read_bytes()[:6] == b"GIF89a"
    for name in ("notification.png", "report.png"):
        assert (ROOT / "docs/assets" / name).read_bytes()[:4] == b"\x89PNG"


def test_a_private_repository_starts_no_ci_by_itself() -> None:
    text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert "os: [ubuntu-latest, macos-latest, windows-latest]" in text
    assert 'python: ["3.11", "3.12", "3.13", "3.14"]' in text
    jobs = text.split("\njobs:\n")[1]
    assert len(re.findall(r"^  \w+:$", jobs, re.M)) == 1 and "github.event.repository.private" in jobs
