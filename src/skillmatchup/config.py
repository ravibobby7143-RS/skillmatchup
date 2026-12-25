"""User settings in SKILLMATCHUP_HOME/config.json. Everything that could send data off this machine is OFF by default.

Only the keys below exist; every value is validated when it is set AND when it is read (a hand-edited bad value
falls back to the default, it never turns something on)."""

from __future__ import annotations

import datetime as dt
import json
import re
import time
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import db


class ConfigError(ValueError):
    pass


def _bool(v: str) -> bool:
    if v.lower() in ("on", "true", "yes", "1"):
        return True
    if v.lower() in ("off", "false", "no", "0"):
        return False
    raise ConfigError("use on or off")


def _choice(*allowed: str) -> Callable[[str], str]:
    def f(v: str) -> str:
        if v not in allowed:
            raise ConfigError("use one of: " + ", ".join(allowed))
        return v
    return f


HOURS = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")


def _hours(v: str) -> str:
    if v and not HOURS.match(v):
        raise ConfigError("use HH:MM-HH:MM in local time, e.g. 22:00-08:00 (or an empty value for none)")
    if v and v[:5] == v[6:]:
        raise ConfigError("start and end are the same; to turn notifications off use `notify.enabled off`")
    return v


def _url(v: str) -> str:
    """https only; plain http is accepted for a receiver on this machine (nothing leaves it)."""
    if not v:
        return v
    try:
        u = urllib.parse.urlsplit(v)
        _ = u.port
    except ValueError as e:  # e.g. "https://[x"
        raise ConfigError(f"not a valid URL ({e})") from e
    local = u.hostname in ("127.0.0.1", "localhost", "::1")
    if any(c.isspace() or ord(c) < 32 for c in v) or not u.hostname or u.username or \
            not (u.scheme == "https" or (u.scheme == "http" and local)):
        raise ConfigError("use an https:// URL without a user name or spaces")
    return v


def _addr(v: str) -> str:
    if v and not re.fullmatch(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", v):
        raise ConfigError("not an email address")
    return v


def _host(v: str) -> str:
    if v and not re.fullmatch(r"[A-Za-z0-9.-]+", v):
        raise ConfigError("not a host name")
    return v


def _port(v: str) -> int:
    if not v.isdigit() or not 0 < int(v) < 65536:
        raise ConfigError("not a port number")
    return int(v)


def _text(v: str) -> str:
    if any(ord(c) < 32 for c in v):
        raise ConfigError("control characters are not allowed")
    return v


# key -> (default, parser, help)
KEYS: dict[str, tuple[Any, Callable[[str], Any], str]] = {
    "github.content": ("raw", _choice("raw", "api"),
                       "where candidate files are read from: raw = raw.githubusercontent.com (no quota), api = only "
                       "api.github.com (uses the hourly quota, every file checked against its git hash)"),
    "github.login": ("env", _choice("env", "gh", "off"),
                     "optional GitHub login for a higher limit: env = GITHUB_TOKEN or GH_TOKEN when set, gh = also the "
                     "login of the gh command, off = never"),
    "watch.from_skills": (True, _bool, "also look for the topics of the skills you have; off = only the topics on your "
                          "watchlist (an approval in `suggest` turns it off)"),
    "notify.enabled": (True, _bool, "desktop notification when a scheduled digest has changes"),
    "notify.quiet_hours": ("", _hours, "no notification in this local time window, e.g. 22:00-08:00"),
    "webhook.enabled": (False, _bool, "POST the digest summary as JSON to webhook.url (off by default)"),
    "webhook.url": ("", _url, "https address that receives it"),
    "email.enabled": (False, _bool, "send the digest summary by email through your own mail server (off by default)"),
    "email.to": ("", _addr, "recipient"),
    "email.from": ("", _addr, "sender"),
    "email.host": ("", _host, "your SMTP server"),
    "email.port": (587, _port, "its port (STARTTLS; 465 = TLS from the start)"),
    "email.user": ("", _text, "login name; empty = no login"),
    "email.password_file": ("", _text, "file holding only the password, readable by you alone (chmod 600)"),
}


def path() -> Path:
    return db.home() / "config.json"


def _raw() -> dict[str, Any]:
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _write(d: dict[str, Any]) -> None:
    if path().exists():
        try:
            ok = isinstance(json.loads(path().read_text(encoding="utf-8")), dict)
        except (OSError, ValueError, RecursionError):
            ok = False
        if not ok:  # a typo in a hand edit must not silently erase everything else (audit A9-A-8)
            raise ConfigError(f"{path()} is not readable as JSON, so nothing was changed; correct it, or rename it to "
                              "start with default settings")
    db.write_atomic(path(), json.dumps(d, indent=1, sort_keys=True))


def _as_text(v: Any) -> str:
    return ("on" if v else "off") if isinstance(v, bool) else str(v)


def get(key: str) -> Any:
    default, parse, _ = KEYS[key]
    if key == "watch.from_skills":
        return from_skills()
    v = _raw().get(key)
    if v is None:
        return default
    try:
        return parse(_as_text(v))
    except ConfigError:
        return default


def damaged() -> bool:
    """There is a settings file, and it cannot be read as one."""
    try:
        return not isinstance(json.loads(path().read_text(encoding="utf-8")), dict)
    except FileNotFoundError:
        return False
    except (OSError, ValueError, RecursionError):
        return True


def from_skills() -> bool:
    """`watch.from_skills`, and off whenever it cannot be known: a yes may have limited the searches (audit Q13-1)."""
    v = _raw().get("watch.from_skills", True)
    try:
        return not damaged() and v is not None and bool(_bool(_as_text(v)))
    except ConfigError:
        return False


def set_value(key: str, value: str) -> Any:
    if key not in KEYS:
        raise ConfigError(f"unknown setting {key!r}; known: {', '.join(KEYS)}")
    try:
        v = KEYS[key][1](value)
    except ConfigError as e:
        raise ConfigError(f"{key}: {e}") from e
    _write({**_raw(), key: v})
    return v


def missing(channel: str) -> list[str]:
    """Settings `webhook` / `email` still needs before anything can be sent."""
    need = ["webhook.url"] if channel == "webhook" else ["email.to", "email.host"]
    if channel == "email" and get("email.user"):
        need.append("email.password_file")
    return [k for k in need if not get(k)]


def unset(key: str) -> None:
    if key not in KEYS:
        raise ConfigError(f"unknown setting {key!r}; known: {', '.join(KEYS)}")
    _write({k: v for k, v in _raw().items() if k != key})


# ---- saved interests (what `discover --mine` and the scheduled digest look for, besides your installed skills)
MAX_INTERESTS = 20
MAX_MUTED = 100  # muted ones cost nothing and do not count: every topic can be silenced (audit P10-F-5)


def interests() -> list[str]:
    from . import gap
    out: list[str] = []
    got = _raw().get("interests")
    for x in got if isinstance(got, list) else []:
        try:
            cid = gap.category_id(str(x))
        except ValueError:
            continue
        if cid not in out:
            out.append(cid)
    off, n = paused(), 0
    keep = []
    for cid in out[:MAX_MUTED + MAX_INTERESTS]:
        n += off.get(cid) != MUTED
        if n <= MAX_INTERESTS or off.get(cid) == MUTED:
            keep.append(cid)
    return keep


def _full(cid: str) -> bool:
    off = paused()
    return sum(off.get(x) != MUTED for x in interests() if x != cid) >= MAX_INTERESTS


MUTED = "muted"


def paused() -> dict[str, str]:
    """Topics that are not looked at now: "muted", or the time a snooze ends (ISO, with its offset)."""
    got, out = _raw().get("paused"), {}
    for k, v in got.items() if isinstance(got, dict) else []:
        try:
            if v == MUTED or dt.datetime.fromisoformat(str(v)).tzinfo:
                out[str(k)] = str(v)
        except ValueError:
            continue
    return out


def active_interests(now: float | None = None) -> list[str]:
    now, off = time.time() if now is None else now, paused()
    return [x for x in interests()
            if x not in off or (off[x] != MUTED and dt.datetime.fromisoformat(off[x]).timestamp() <= now)]


def pause(cid: str, until: str | None) -> None:
    """`until`: MUTED, the end of a snooze, or None to go on."""
    if until != MUTED and paused().get(cid) == MUTED and _full(cid):
        raise ConfigError(f"at most {MAX_INTERESTS} interests that are not muted; remove or mute one first")
    left = {k: v for k, v in paused().items() if k != cid}
    _write({**_raw(), "paused": {**left, cid: until} if until else left})


def add_interest(text: str, muted: bool = False) -> str:
    from . import gap
    cid = gap.category_id(text)
    cur = interests()
    if cid not in cur:
        if not muted and _full(cid):
            raise ConfigError(f"at most {MAX_INTERESTS} interests; remove one first")
        _write({**_raw(), "interests": [*cur, cid], "paused": {**paused(), **({cid: MUTED} if muted else {})}})
    return cid


def approve(texts: list[str], hold: bool = False, searched: bool = True) -> list[str]:
    """Add topics the user approved as one list, all or none, and from now on search for watchlist topics only. A topic
    that was muted or snoozed is active again. `hold`: without a yes to requests the new and the snoozed ones wait
    muted; one that is already searched stays as it is. `searched`: some service may be asked already."""
    from . import gap
    cur, off = interests(), paused()
    chosen = list(dict.fromkeys(gap.category_id(t) for t in texts))
    new = [c for c in chosen if c not in cur]
    wait = [c for c in chosen if c in new or c in off or not searched]
    off = {**off, **dict.fromkeys(wait, MUTED)} if hold else {k: v for k, v in off.items() if k not in chosen}
    if len(chosen) > MAX_INTERESTS or sum(off.get(x) != MUTED for x in [*cur, *new]) > MAX_INTERESTS:
        raise ConfigError(f"at most {MAX_INTERESTS} interests that are not muted; pick fewer or remove one first")
    if len(cur) + len(new) > MAX_MUTED + MAX_INTERESTS:
        raise ConfigError("your watchlist is full; remove a topic first")
    _write({**_raw(), "interests": [*cur, *new], "paused": off, "watch.from_skills": False})
    return new


def remove_interest(text: str) -> bool:
    from . import gap
    cid = gap.category_id(text)
    cur = interests()
    if cid in cur:
        _write({**_raw(), "interests": [x for x in cur if x != cid],
                "paused": {k: v for k, v in paused().items() if k != cid}})
    return cid in cur
