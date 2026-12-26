"""The ONLY module allowed to make network calls (THREAT_MODEL T4, gate G0.7).

- One-time consent per service, stored in SQLite, before any request leaves the machine.
- Response cache with TTL; `offline=True` serves cache only.
- HTTPS only, allow-listed hosts only, size-capped responses.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.client
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from . import db, login

ALLOWED_HOSTS = {
    "skills.sh": "skills.sh",
    "www.skills.sh": "skills.sh",
    "api.github.com": "github",
    "raw.githubusercontent.com": "github",
    "registry.npmjs.org": "npm",
    "github.com": "github",
}
MAX_BYTES = 2_000_000
USER_AGENT = "skillmatchup/0.1 (+https://github.com/ravibobby7143-RS/skillmatchup)"


class ConsentRequired(RuntimeError):
    pass


class NetError(RuntimeError):
    pass


class RateLimited(NetError):
    """GitHub's request quota is used up; nothing more is sent before `reset` (epoch seconds)."""

    def __init__(self, resource: str, reset: float) -> None:
        resource = resource.split("#")[0]
        self.resource, self.reset = resource, reset
        at = time.strftime("%H:%M", time.localtime(reset))
        super().__init__(f"GitHub {resource} quota used up until {at} (local time); what was already fetched is kept "
                         "and cached - re-run after that to continue")


MAX_WAIT = 65.0  # the search quota is per minute: waiting it out once is fine; the hourly core quota is not
_sleep = time.sleep


def _quota_file() -> Path:
    return db.home() / "github_quota.json"


MAX_RESET = 2 * 3600.0  # GitHub's windows are at most an hour: a later reset is a broken record, not a limit


def _who() -> str:
    """Quotas belong to an identity: '' without a token, else a short one-way tag of it (audit A9-A-4)."""
    t = login.token()
    return "#" + login.tag(t) if t else ""


def quota() -> dict[str, dict[str, float]]:
    """Last known {resource: {remaining, reset}} from GitHub's own response headers (shared by later runs)."""
    try:
        d = json.loads(_quota_file().read_text(encoding="utf-8"))
        out = {str(k): {"remaining": float(v["remaining"]), "reset": float(v["reset"])} for k, v in d.items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}
    return {k: v for k, v in out.items() if v["reset"] < time.time() + MAX_RESET}  # also drops inf / nan


def core_left() -> float | None:
    """Requests left in GitHub's current hour, when known."""
    q = quota().get("core" + _who())
    return q["remaining"] if q and q["reset"] > time.time() else None


def core_reset() -> float | None:
    """When the current hour of the identity in use ends (epoch), when known."""
    q = quota().get("core" + _who())
    return q["reset"] if q else None


def _save_quota(res: str, rem: float, reset: float, who: str | None = None) -> None:
    try:
        # gh renews its token every few hours: limits of a login that have ended are dropped
        kept = {k: v for k, v in quota().items() if "#" not in k or v["reset"] > time.time()}
        db.write_atomic(_quota_file(), json.dumps({**kept, res + (_who() if who is None else who): {
            "remaining": rem, "reset": reset}}))
    except OSError:
        pass  # only an optimisation


def _note_quota(headers: Any, who: str | None = None) -> tuple[str, float, float] | None:
    try:
        res = str(headers.get("x-ratelimit-resource") or "core")
        rem, reset = float(headers["x-ratelimit-remaining"]), float(headers["x-ratelimit-reset"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if not reset < time.time() + MAX_RESET:
        return None
    _save_quota(res, rem, reset, who)
    return res, rem, reset


def _respect_quota(url: str, who: str | None = None) -> None:
    """Never send a request GitHub already said it will refuse."""
    u = urllib.parse.urlsplit(url)
    if u.hostname != "api.github.com" or u.path == "/rate_limit":  # asking for the limit is free (audit A11-5)
        return
    known = quota()
    for res in ("secondary", "search" if u.path.startswith("/search/") else "core"):
        q = known.get(res + (_who() if who is None else who))
        if not q or q["remaining"] > 0 or q["reset"] <= time.time():
            continue
        wait = q["reset"] - time.time() + 1
        if wait > MAX_WAIT:
            raise RateLimited(res, q["reset"])
        _sleep(wait)


LOG_MAX = 1_000_000


def request_log() -> Path:
    return db.home() / "network.log"


def _log(method: str, url: str, result: str) -> None:
    """Every request that leaves this machine, one JSON line each, kept on this machine only."""
    f = request_log()
    try:
        if f.exists() and f.stat().st_size > LOG_MAX:
            os.replace(f, f.with_suffix(".log.1"))
        with f.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": db.now(), "method": method, "url": url, "result": result}) + "\n")
    except OSError:
        pass  # a full disk never blocks the answer the user asked for


def service_for(url: str) -> str:
    u = urllib.parse.urlparse(url)
    if u.scheme != "https":
        raise NetError(f"refusing non-https url: {url}")
    host = (u.hostname or "").lower()
    if host not in ALLOWED_HOSTS:
        raise NetError(f"host not allow-listed: {host}")
    return ALLOWED_HOSTS[host]


def has_consent(conn: sqlite3.Connection, service: str) -> bool:
    return service in _now or conn.execute(
        "SELECT 1 FROM consent WHERE service=?", (service,)).fetchone() is not None or (
        _for is not None and _for.split(":")[0] == service and has_consent(conn, _for))


_for: str | None = None
_now: frozenset[str] = frozenset()


@contextlib.contextmanager
def once(*services: str) -> Iterator[None]:
    """A yes for what happens inside this block only: nothing is remembered."""
    global _now
    old, _now = _now, frozenset(services)
    try:
        yield
    finally:
        _now = old


@contextlib.contextmanager
def under(consent: str) -> Iterator[None]:
    """Inside this block a yes to `service:purpose` covers the requests for that purpose, also without a yes to the
    service's general one: the person who gave it was told exactly these requests (audit A9-E-2)."""
    global _for
    old, _for = _for, consent
    try:
        yield
    finally:
        _for = old


def grant(conn: sqlite3.Connection, service: str) -> None:
    conn.execute("INSERT OR REPLACE INTO consent(service, granted_at) VALUES (?, ?)", (service, db.now()))
    conn.commit()


def _cache_path(url: str) -> Path:
    d = db.home() / "cache"
    d.mkdir(exist_ok=True)
    return d / (hashlib.sha256(url.encode()).hexdigest() + ".json")


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to https allow-listed hosts; drop Authorization when the host changes."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any,
                         newurl: str) -> urllib.request.Request | None:
        if service_for(newurl) != service_for(req.full_url):  # raises NetError for http or non-allow-listed hosts
            raise NetError(f"{urllib.parse.urlsplit(req.full_url).hostname} redirects to another service")  # S9-E-5
        _log("GET", newurl, "redirected here")
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).hostname != urllib.parse.urlsplit(req.full_url).hostname:
            new.remove_header("Authorization")
        return new


_max_age: float = 86_400  # how old a cached answer may be when the caller does not say


@contextlib.contextmanager
def max_age(seconds: float) -> Iterator[None]:
    """Inside this block cached answers older than `seconds` are fetched again. The daily job uses it: with a cache
    of one day it would find yesterday's answers still valid and look at nothing (audit A9-B-2)."""
    global _max_age
    old, _max_age = _max_age, seconds
    try:
        yield
    finally:
        _max_age = old


def cached_at(url: str) -> float | None:
    """When the stored answer for this address was fetched (epoch), or None."""
    c = _read_cache(_cache_path(url), None)
    return float(c["t"]) if c else None


def forget(url: str) -> None:
    """Drop the stored answer for this address."""
    with contextlib.suppress(OSError):
        _cache_path(url).unlink()


_OPENER = urllib.request.build_opener(_GuardedRedirect)


def _is_limit(e: urllib.error.HTTPError) -> bool:
    if e.headers and e.headers.get("x-github-sso"):
        return False
    if e.headers and (e.headers.get("retry-after") or e.headers.get("x-ratelimit-remaining") == "0"):
        return True
    try:
        return b"rate limit" in e.read(4000).lower()
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False


def _fetch(url: str, max_bytes: int) -> bytes:
    """One GET, with the user's GitHub login if there is one and the address is api.github.com."""
    try:
        return _get(url, max_bytes)
    except _LoginRefused:
        if not login.token():  # refused everywhere: from now on this run has no login
            return _get(url, max_bytes)
    try:
        return _get(url, max_bytes, anonymous=True)
    except RateLimited as e:  # the login still works for the others: they must not stop (audit A11-B-4)
        at = time.strftime("%H:%M", time.localtime(e.reset))
        raise NetError(f"the 60 requests without a login are used up until {at}; GitHub refuses yours here") from e


class _LoginRefused(NetError):
    """GitHub answers this address only without this login."""


def _get(url: str, max_bytes: int, *, anonymous: bool = False) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*"}
    api = urllib.parse.urlsplit(url).hostname == "api.github.com"
    token, where = login.find() if api and not anonymous else ("", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    who = "" if anonymous else None  # whose limits these are
    _respect_quota(url, who)
    req = urllib.request.Request(url, headers=headers)  # noqa: S310 - scheme checked by the caller
    try:
        with _OPENER.open(req, timeout=20) as resp:
            body: bytes = resp.read(max_bytes + 1)
            _note_quota(getattr(resp, "headers", None), who)
        _log("GET", url, f"{len(body)} bytes")
        return body
    except NetError:
        _log("GET", url, "redirect refused")
        raise
    except urllib.error.HTTPError as e:
        _log("GET", url, f"HTTP {e.code}")
        # 401: the token is wrong or expired. 403 that is no limit: an organisation refuses this login (X-GitHub-SSO, or
        # its rules for tokens) for data that anyone can read without one (audit A11-4)
        if token and (e.code == 401 or (e.code == 403 and not _is_limit(e))):
            if e.code == 401:
                login.refuse(token, where)
            raise _LoginRefused(f"HTTP {e.code} for {url}") from e
        noted = _note_quota(e.headers, who)
        if e.code in (403, 429):
            if noted and noted[1] <= 0:
                raise RateLimited(noted[0], noted[2]) from e
            after = str(e.headers.get("retry-after") or "") if e.headers else ""
            if after.isascii() and after.isdigit() and len(after) < 6:
                until = time.time() + min(int(after), 3600)
                _save_quota("secondary", 0, until, who)  # nothing more is sent until then (audit A9-A-10)
                raise RateLimited("secondary", until) from e
        raise NetError(f"HTTP {e.code} for {url}") from e
    except urllib.error.URLError as e:
        _log("GET", url, "no connection")
        raise NetError(f"network error for {url}: {e.reason}") from e
    except (ValueError, UnicodeError, OSError, http.client.HTTPException) as e:
        # invalid URL (InvalidURL is a ValueError), non-ASCII path, read timeout / reset, truncated body:
        # "could not check", never an aborted digest (battery B2-2, B4-5)
        _log("GET", url, f"failed: {type(e).__name__}")  # it may have reached the server (audit S9-A-6)
        raise NetError(f"could not fetch {url!r}: {type(e).__name__}") from e


def get_text(
    conn: sqlite3.Connection,
    url: str,
    *,
    offline: bool = False,
    ttl: float | None = None,
    ask: Callable[[str, str], bool] | None = None,
    purpose: str | None = None,
    validate: Callable[[str], object] | None = None,
    max_bytes: int = MAX_BYTES,
) -> str:
    """Fetch url as text via cache/consent. `ask(service, url)` returns True to grant consent. A `purpose`
    needs its own consent (`service:purpose`) in addition to the service's, for requests that reveal more
    than a search term (e.g. the upstream repos of installed skills)."""
    service = service_for(url)
    if purpose:
        service = f"{service}:{purpose}"
    cp = _cache_path(url)
    cached = _read_cache(cp, validate)
    if cached is not None:
        age = time.time() - float(cached["t"])
        # a negative age (clock moved back) is expired (battery B4-10)
        if offline or 0 <= age < (_max_age if ttl is None else ttl):
            return str(cached["body"])
    if offline:
        raise NetError(f"offline and not cached: {url}")
    if not has_consent(conn, service):
        if ask is None or not ask(service, url):
            raise ConsentRequired(
                f"SkillMatchup needs one-time consent to send requests to {service} "
                f"(the request reveals the search term / repo name). Re-run with --yes to grant."
            )
        grant(conn, service)
    body = _fetch(url, max_bytes)
    if len(body) > max_bytes:
        raise NetError(f"response too large: {url}")
    text: str = body.decode("utf-8", errors="replace")
    if validate is not None:
        try:
            validate(text)
        except (ValueError, RecursionError) as e:  # never cache a response we cannot use (battery B4-6)
            raise NetError(f"unexpected (non-JSON) response from {url}") from e
    db.write_atomic(cp, json.dumps({"t": time.time(), "url": url, "body": text}))
    return text


def _read_cache(cp: Path, validate: Callable[[str], object] | None) -> dict[str, Any] | None:
    """An unreadable or invalid cache entry is a cache miss, never a crash (battery B4-6)."""
    if not cp.exists():
        return None
    try:
        cached = json.loads(cp.read_text(encoding="utf-8"))
        if not isinstance(cached, dict) or "body" not in cached:
            return None
        float(cached["t"])
        if validate is not None:
            validate(str(cached["body"]))
        return cached
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        return None


def get_json(conn: sqlite3.Connection, url: str, **kw: object) -> object:
    return json.loads(get_text(conn, url, validate=json.loads, **kw))  # type: ignore[arg-type]


# ---- outbound summaries: ONLY to a receiver the user configured and switched on (skillmatchup.config) ----------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a: Any, **k: Any) -> None:
        return None  # the summary goes to the configured address or nowhere


def wait_online(tries: int = 6, pause: float = 20.0) -> bool:
    """Wait (up to ~2 minutes) until api.github.com can be resolved and reached; sends nothing but a TCP connect."""
    import socket
    for i in range(tries):
        try:
            socket.create_connection(("api.github.com", 443), timeout=10).close()
            _log("CONNECT", "https://api.github.com/", "reachable")
            return True
        except OSError:
            if i + 1 < tries:
                _sleep(pause)
    return False


def _origin(url: str) -> str:
    """A webhook address often IS the secret (a token in its path): only the host is written to the log."""
    u = urllib.parse.urlsplit(url)
    return f"{u.scheme}://{u.hostname}/..."


def post_webhook(url: str, payload: dict[str, Any]) -> None:
    from . import config
    config.KEYS["webhook.url"][1](url)  # https (or this machine) only
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",  # noqa: S310 - checked above
                                 headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        here = urllib.parse.urlsplit(url).hostname in ("localhost", "127.0.0.1", "::1")
        direct = [urllib.request.ProxyHandler({})] if here else []  # "this machine" never uses a proxy (audit S9-B-4)
        with urllib.request.build_opener(_NoRedirect, *direct).open(req, timeout=20) as resp:
            _log("POST", _origin(url), f"HTTP {resp.status}")
    except urllib.error.HTTPError as e:
        _log("POST", _origin(url), f"HTTP {e.code}")
        raise NetError(f"webhook answered HTTP {e.code}") from e
    except (OSError, ValueError, http.client.HTTPException) as e:
        _log("POST", _origin(url), "failed")
        raise NetError(f"webhook not reachable: {type(e).__name__}") from e


def send_email(host: str, port: int, sender: str, to: str, subject: str, body: str, user: str = "",
               password: str = "") -> None:
    """Plain-text mail through the user's own server. A login is only ever sent over TLS."""
    import smtplib
    import ssl
    from email.message import EmailMessage
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = sender, to, " ".join(subject.split())
    m.set_content(body)
    local = host in ("127.0.0.1", "localhost")
    try:
        ctx = ssl.create_default_context()
        smtp = smtplib.SMTP_SSL(host, port, timeout=20, context=ctx) if port == 465 else \
            smtplib.SMTP(host, port, timeout=20)
        with smtp:
            if port != 465:
                smtp.ehlo()
                if smtp.has_extn("starttls"):
                    smtp.starttls(context=ctx)
                    smtp.ehlo()
                elif user or not local:
                    _log("SMTP", f"{host}:{port}", "no encryption offered, nothing sent")
                    raise NetError("the mail server offers no encryption (STARTTLS); nothing was sent")
            if user:
                smtp.login(user, password)
            smtp.send_message(m)
        _log("SMTP", f"{host}:{port}", "sent")
    except (OSError, smtplib.SMTPException) as e:
        _log("SMTP", f"{host}:{port}", "failed")
        raise NetError(f"email not sent: {type(e).__name__}") from e
