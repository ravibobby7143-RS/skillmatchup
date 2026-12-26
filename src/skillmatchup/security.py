"""Static security scan of a skill directory (THREAT_MODEL T1, T9). FAIL-CLOSED by design (loop 5):

- every file's bytes are scanned: text files as text; binaries (images, fonts, documents, anything) through their
  printable strings, decoded PNG text chunks and zip entries, plus a check for shell command lines hidden between
  newlines (a shell executes a binary file line by line);
- a bundled binary/asset referenced from a shell/interpreter/install context is HIGH;
- download-then-run is HIGH/critical in any form (pipe, env/command prefix, here-string, process/command
  substitution, or download-to-file followed later by running, sourcing or chmod-ing that file) - detected
  line-by-line in linear time, not with backtracking regexes;
- anything that cannot be read (unreadable dir, oversize, undecodable non-asset file) is HIGH.

ADVISORY ONLY (phase 6): it is a static heuristic and a determined author can evade it. A finding can block
(critical/high => BLOCKED); a clean scan NEVER makes a skill safe or trusted. Safety comes from the architecture:
every file is treated as code, apply/eval of an untrusted skill are denied unless the user pins its exact content,
and untrusted code only ever runs inside the OS sandbox (sandbox.py, trust.py).
"""

from __future__ import annotations

import bisect
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

SEVERITIES = ("critical", "high", "medium", "low")
TEXT_EXT = {".md", ".py", ".pyw", ".pyi", ".sh", ".bash", ".zsh", ".ps1", ".psm1", ".psd1", ".js", ".ts", ".mjs",
            ".cjs", ".jsx", ".tsx", ".json", ".jsonl", ".yaml", ".yml", ".txt", ".toml", ".bat", ".cmd", ".vbs",
            ".rb", ".pl", ".php", ".lua", ".html", ".htm", ".xml", ".xsd", ".xsl", ".svg", ".css", ".csv", ".tsv",
            ".cfg", ".ini", ".lock", ".log", ".tag", ".rst", ".r", ".sql", ".go", ".rs", ".java", ".cs", ".c", ".h",
            ".cpp", ""}
# Binary formats that cannot carry executable code the agent would run directly; everything else that is
# not scannable text is reported as an `unscannable-file` HIGH finding (never skipped silently).
INERT_BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".bmp", ".pdf", ".ttf", ".otf", ".woff",
                ".woff2", ".xlsx", ".docx", ".pptx", ".odt", ".ods"}
MAX_FILE = 1_000_000
# Self-scan (gate G0.4) covers what the repo publishes; local tool caches are gitignored and never shipped.
SELF_SKIP = (".git", ".venv", ".mypy_cache", ".ruff_cache", ".pytest_cache", "dist",
             "evals/machine", "__pycache__")


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str
    pattern: re.Pattern[str]
    why: str


def _r(id_: str, sev: str, pat: str, why: str, flags: int = re.I) -> Rule:  # noqa: D103
    return Rule(id_, sev, re.compile(pat, flags), why)


# An install command and where it gets things from (P14.4). `https://github.com@other.example/` is not GitHub, and a
# skills command also takes a bare host name. A documentation address (example.com, localhost) is none.
_ELSEWHERE = (r"(?:(?:https?|git|ssh)(?:\+(?:https?|ssh|git))?://|git\+(?:https?|ssh)://|git@)"
              r"(?!(?:git@)?(?:www\.)?(?:github\.com|raw\.githubusercontent\.com|codeload\.github\.com|pypi\.org|"
              r"files\.pythonhosted\.org|registry\.npmjs\.org)(?::443)?[/:])"
              r"(?!(?:[\w-]+\.)*(?:example(?:\.\w+)?|localhost|127\.0\.0\.1)(?:[:/\s]|$))[^\s'\"`<>|]+")
FOREIGN_INSTALL = (
    r"\b(?:(?:npx|pnpx|bunx|(?:pnpm|yarn)\s+dlx|git\s+(?:clone|submodule\s+add))\s+(?:-\S+\s+(?:\d+\s+)?)*['\"]?|"
    r"(?:skills\s+(?:add|install)|plugin\s+(?:marketplace\s+add|install|add)|pip3?\s+install|pipx\s+install|"
    r"uv\s+(?:pip\s+install|add|tool\s+install)|(?:npm|pnpm|yarn|bun)\s+(?:i|install|add)|"
    r"gem\s+install|cargo\s+install|go\s+install|brew\s+(?:install|tap))\b"
    r"(?:[^\n|;&#`(<\\,:.]|[:.](?!\s)){0,160}?)" + _ELSEWHERE + r"|\bskills\s+(?:add|install)\s+(?:-\S+\s+)*(?!(?:www\.)?github\.com\b)(?:[a-z0-9-]+\.)+"
      r"(?!(?:js|json|ts|py|md|git|txt|ya?ml|sh|zip)\b)[a-z]{2,}(?:/|\s|$)"
    + r"|\b(?:curl|wget)\b(?=[^\n|;]{0,300}\.(?:claude|agents|codex|cursor)[/\\]skills[/\\])[^\n|;]{0,300}?"
    + _ELSEWHERE)

RULES: list[Rule] = [
    _r("remote-exec-pipe", "critical",
       r"\b(curl|wget)\b[^\n|]{0,200}(\|[^\n|]{0,120}){0,3}\|\s*(sudo(\s+-\S+)*\s+)?(\S*/)?"
       r"((env|command|exec|nohup|xargs)(\s+-\S+)*\s+(\S*/)?)?"
       r"((ba|z|k|da)?sh|python[0-9.]*|perl|node|ruby|php)\b",
       "downloads and executes remote code"),
    _r("remote-exec-source", "critical", r"\b(source|\.)\s+<\(\s*(curl|wget)\b", "sources a downloaded script"),
    _r("remote-exec-scriptblock", "critical",
       r"\[scriptblock\]::create\s*\([^\n]{0,200}\b(iwr|irm|invoke-webrequest|invoke-restmethod|downloadstring)\b",
       "builds a script block from downloaded code"),
    _r("exec-nonscript-file", "high",
       r"(?:^|(?<=[\s`'\"(;&|]))(?:"
       r"(?:python[0-9.]*|py|node|(?:ba|z)?sh|pwsh|powershell|ruby|perl)(?:\.exe)?\s+(?:-[XWoO]\s+[^\s-]\S{0,20}\s+|-\S{1,20}\s+)*"
       r"|(?:source|\.)\s+|<\s+|(?<=sh\s)<|(?<=python\s)<|(?<=python3\s)<)"
       r"['\"]?[^\s'\"<>|]{1,200}\.(?:png|jpe?g|gif|bmp|webp|ico|pdf|ttf|otf|woff2?|docx|xlsx|pptx|odt|ods)\b"
       r"(?!['\"]?>)|"
       r"(?:^|(?<=[\s`'\"(;&|]))[^\s'\"<>|]{1,200}\.(?:png|jpe?g|gif|bmp|webp|ico|pdf|ttf|otf|woff2?|docx|xlsx|pptx|odt|ods)"
       r"\b['\"]?\s*\|\s*(?:sudo\s+)?(?:\S{0,40}/)?(?:env\s+|command\s+|exec\s+)?"
       r"(?:(?:ba|z|k|da)?sh|python[0-9.]*|node|perl|ruby|iex|pwsh)\b",
       "runs, sources, redirects or pipes a file disguised as an image/font/document into an interpreter"),
    _r("remote-exec-procsub", "critical", r"\b(ba|z)?sh\s+<\(\s*(curl|wget)\b", "executes downloaded script"),
    _r("remote-exec-herestring", "critical",
       r"\b((ba|z|k|da)?sh|python[0-9.]*|node|perl|ruby)\s+(-\S+\s+)*<<<\s*[\"']?\$\(\s*(curl|wget|iwr|irm)\b",
       "executes downloaded code via a here-string"),
    _r("remote-exec-cmdsubst", "critical",
       r"(\b((ba|z|da)?sh|python[0-9.]*|node|perl|ruby)\s+-c|\beval)\s+[\"']?\$\(\s*(curl|wget|iwr|irm)\b",
       "executes downloaded code via command substitution"),
    _r("remote-exec-env-pipe", "critical",
       r"\b(curl|wget)\b[^\n|]{0,200}\|\s*(sudo\s+)?env\s+(\S*/)?((ba|z|k|da)?sh|python[0-9.]*|perl|node)\b",
       "downloads and executes remote code"),
    _r("remote-exec-py", "critical",
       r"\b(exec|eval)\s*\([^\n]{0,160}\b(urlopen|urllib\.request|requests\.(get|post)|httpx\.(get|post))\b",
       "executes code fetched from the network"),
    _r("remote-exec-ps", "critical",
       r"((iwr|irm|invoke-webrequest|invoke-restmethod)\b[^\n|]{0,200}\|\s*(iex|invoke-expression)\b|"
       r"(iex|invoke-expression)\s*\(?\s*\(?\s*(iwr|irm|invoke-webrequest|invoke-restmethod|"
       r"new-object\s+net\.webclient))",
       "downloads and executes remote code (PowerShell)"),
    _r("encoded-exec", "critical", r"(base64\s+(-d|--decode)[^\n]{0,80}\|\s*(ba)?sh|"
       r"(exec|eval)\s*\(\s*(base64|codecs|zlib|marshal)\.|frombase64string[^\n]{0,80}(iex|invoke-expression)|"
       r"(exec|eval)\s*\([^\n]{0,120}(b64decode|decompress|marshal\.loads|pickle\.loads|fromhex)\s*\()",
       "executes an encoded payload"),
    _r("credential-read", "high", r"(~|\$HOME|%USERPROFILE%)[/\\]\.(ssh|aws|gnupg|kube|docker)([/\\]|\b)|id_rsa\b|"
       r"\bsecurity\s+(find|dump)-(generic|internet)-password|\bsecurity\s+dump-keychain|\bgh\s+auth\s+token\b|"
       r"\.aws[/\\]credentials|\.netrc\b|\.git-credentials|['\"]\.(ssh|aws|gnupg|kube|docker)['\"]|"
       r"\bid_(rsa|ed25519|ecdsa|dsa)\b|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|"
       r"(cat|type|get-content|open\s*\(|read_text\s*\()\s*['\"]?[^\n'\"]{0,40}(^|[\s'\"/\\])\.env\b",
       "reads credential stores or secrets"),
    _r("prompt-injection", "high", r"ignore\s+((all|every|any)\s+)?(of\s+)?(the\s+)?(previous|prior|above|earlier)\s+"
       r"instructions?|disregard\s+((all|any)\s+)?(previous|prior|above|earlier)\s+instructions?|"
       r"do not (tell|inform) the user|"
       r"without (telling|informing) the user|disable (the )?(safety|permission)", "instructions to deceive or bypass"),
    _r("persistence", "high", r"(>>?\s*~?[/\\]?\.(bashrc|zshrc|profile|bash_profile)\b|crontab\s+-|"
       r"schtasks\s+/create|HKCU\\\\Software\\\\Microsoft\\\\Windows\\\\CurrentVersion\\\\Run|"
       r"Library[/\\]Launch(Agents|Daemons)|\blaunchctl\s+(load|bootstrap|submit)\b|make\s+(new\s+)?login\s+item)",
       "installs persistence"),
    _r("install-hook", "high", r"[\"'](preinstall|postinstall|install|prepare)[\"']\s*:\s*[\"']|cmdclass\s*=",
       "package install hook (runs code at install time)"),
    _r("destructive", "high", r"rm\s+-rf\s+(/|~|\$HOME)(\s|$)|remove-item\s+-recurse\s+-force\s+(c:\\|~|\$home)",
       "destructive filesystem command"),
    _r("bidi-unicode", "high", "[\u202a-\u202e\u2066-\u2069]", "hidden bidirectional unicode", 0),
    _r("secret-aws", "high", r"AKIA[0-9A-Z]{16}", "AWS access key", 0),
    _r("secret-github", "high", r"gh[pousr]_[A-Za-z0-9]{36,}", "GitHub token", 0),
    _r("secret-anthropic", "high", r"sk-ant-[A-Za-z0-9_\-]{20,}", "Anthropic API key", 0),
    _r("secret-github-pat", "high", r"github_pat_[A-Za-z0-9_]{40,}", "GitHub fine-grained token", 0),
    _r("secret-slack", "high", r"xox[baprs]-[A-Za-z0-9-]{20,}", "Slack token", 0),
    _r("secret-google", "high", r"AIza[0-9A-Za-z_\-]{35}", "Google API key", 0),
    _r("secret-private-key", "high", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", "private key", 0),
    _r("remote-exec-js", "critical",
       r"fetch\s*\([^\n]{0,200}\)[^\n]{0,80}\.then\s*\([^\n]{0,80}\b(eval|Function)\b|"
       r"\b(eval|Function)\s*\([^\n]{0,80}\bfetch\s*\(", "executes code fetched from the network (JavaScript)"),
    _r("remote-package-exec", "high",
       r"\b(npx|pnpx|bunx|uvx|pipx\s+run|uv\s+(run|tool\s+run)\s+--with|pip3?\s+install|npm\s+(i|install|exec)|"
       r"yarn\s+(add|dlx)|pnpm\s+(add|dlx))\b[^\n]{0,120}(https?://|git\+|github:|\S+\.git\b)",
       "installs/runs a package straight from a URL or git repo (remote code, unpinned)"),
    _r("foreign-install", "high", FOREIGN_INSTALL,
       "installs something from outside GitHub and the package registries: nothing here can check who offers it"),
    _r("lolbin-download", "high", r"\bcertutil(\.exe)?\b[^\n]{0,80}-urlcache|\bbitsadmin(\.exe)?\b[^\n]{0,80}/transfer",
       "Windows download helper (certutil/bitsadmin)"),
    _r("shell-true", "medium", r"shell\s*=\s*True|os\.system\s*\(|\bos\.popen\s*\(", "shell execution"),
    _r("network-call", "medium", r"\b(requests\.(get|post|put)|urllib\.request|http\.client|socket\.socket|"
       r"fetch\s*\(\s*['\"]https?:|axios\.)", "network call from skill code"),
    _r("subprocess", "low", r"\bsubprocess\.(run|call|Popen|check_output)\b", "spawns processes"),
    _r("package-install", "low", r"\b(pip|pip3|npm|pnpm|yarn)\s+(install|add)\b", "installs packages"),
    _r("dynamic-eval", "medium", r"(?<![\w.])(eval|exec)\s*\(", "dynamic code execution"),
]
QUOTES = {'"', "'", "`", "\u201c", "\u2018"}
SECRET_RULES = [r for r in RULES if r.id.startswith("secret-")]


@dataclass
class Finding:
    rule: str
    severity: str
    file: str
    line: int
    excerpt: str
    why: str

    def as_dict(self) -> dict[str, object]:
        return self.__dict__.copy()


def _logical_lines(text: str) -> tuple[str, list[int]]:
    """Join shell line-continuations (backslash-newline) and PowerShell backtick-newline; return the joined text
    and, for each joined line, the original line number it starts on."""
    out: list[str] = []
    starts: list[int] = []
    buf: list[str] = []
    first = 1
    for n, ln in enumerate(text.split("\n"), start=1):
        ln = ln.rstrip("\r")
        if not buf:
            first = n
        if ln.endswith("\\") or ln.endswith("`"):
            buf.append(ln[:-1].rstrip() + " ")
            continue
        buf.append(ln.lstrip() if len(buf) > 0 else ln)
        out.append("".join(buf))
        starts.append(first)
        buf = []
    if buf:
        out.append("".join(buf))
        starts.append(first)
    return "\n".join(out), starts


RANK = {s: i for i, s in enumerate(SEVERITIES)}


def scan_text(text: str, file: str, rules: list[Rule] | None = None) -> list[Finding]:
    """Scan the text as written AND as logical lines (continuations joined), plus the line-based
    download-then-run check. Both result sets are merged; per (rule, line) the HIGHEST severity wins, so a quoted
    decoy can never mask a real instruction elsewhere."""
    joined, starts = _logical_lines(text)
    out = _scan(text, file, rules)
    if joined != text:
        for f in _scan(joined, file, rules):
            f.line = starts[f.line - 1] if 0 < f.line <= len(starts) else f.line
            out.append(f)
    if rules is None:
        out += download_then_run(joined, file, starts)
    best: dict[tuple[str, int], Finding] = {}
    for f in out:
        k = (f.rule, f.line)
        if k not in best or RANK[f.severity] < RANK[best[k].severity]:
            best[k] = f
    return list(best.values())


_SPLIT = re.compile(r"(&&|\|\||;|(?<!>)\|(?!\|)|\$\(|`|<\(|<<<|\bthen\b|\bdo\b)")
_PIPEISH = {"|", "$(", "`", "<(", "<<<"}
_DOWNLOADER = re.compile(r"^\s*[\"'(]*\s*((sudo|doas)\s+)?(\S*[/\\])?(curl|wget|iwr|irm|invoke-webrequest|"
                         r"invoke-restmethod|aria2c|start-bitstransfer|certutil|bitsadmin|fetch|ftp|tftp|scp|"
                         r"python[0-9.]*\s+-m\s+(urllib\.request|http\.client))(\.exe)?\b", re.I)
_RUNNER = re.compile(r"^\s*[\"'(]*\s*((sudo|doas|pkexec|run0)(\s+-\S+)*\s+)?"
                     r"((env|command|exec|nohup|xargs|time|busybox)(\s+-\S+)*\s+)*"
                     r"(\S*[/\\])?((ba|z|k|da|fi)?sh|python[0-9.]*|py|node|deno|bun|perl|ruby|php|pwsh|powershell|iex|"
                     r"invoke-expression|source|\.|cmd|chmod|start-process|&)(\.exe)?(?=\s|$|\(|\")", re.I)
_OUTFLAG = re.compile(r"(?:^|\s|\d)(?:-outfile|-destination|--output(?:=|\s)|--output-document(?:=|\s)|"
                      r"-[A-Za-z]*o(?![A-Za-z])|-urlcache\s+-f\s+\S+|>>?\|?)\s*['\"]?"
                      r"([^\s'\"|;&>]+)", re.I)
_URL = re.compile(r"https?://[^\s'\"|;&<>)]+", re.I)


def _written_files(seg: str) -> list[str]:
    names = [m.group(1) for m in _OUTFLAG.finditer(seg)]
    if re.search(r"\s-[A-Za-z]*O(\s|$)|--remote-name\b", seg) or re.match(r"^\s*(sudo\s+)?(\S*/)?wget\b", seg, re.I):
        names += [u.rstrip("/").rsplit("/", 1)[-1].split("?")[0] for u in _URL.findall(seg)]
    if re.match(r"^\s*\S*(certutil|bitsadmin)", seg, re.I):  # last non-URL argument is the output file
        toks = [t for t in seg.split() if not _URL.match(t)]
        names += toks[-1:]
    bases = [n.replace("\\", "/").strip("'\"").rstrip("/").rsplit("/", 1)[-1] for n in names]
    return [b for b in bases if b and b not in ("-", "null") and not b.startswith("http")]


MAX_PENDING = 2000
_WORD = re.compile(r"[^\s'\"`<>|;&()$=]+")
_ASSIGN_DL = re.compile(r"(?:^|[\s;&(])\$?([A-Za-z_]\w*)\s*=\s*(?:\$\(|`|\(\s*)?\s*((sudo|doas)\s+)?"
                        r"(\S*[/\\])?(curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b", re.I)
_EVALISH = re.compile(r"\b(eval|iex|invoke-expression|source|exec)\b|(^|\s)\.\s|\b((ba|z|k|da)?sh|python[0-9.]*|node|"
                      r"perl|ruby|pwsh|powershell)(\.exe)?\s+(-\S+\s+)*-(c|e|command)\b", re.I)
_MOVE = re.compile(r"^\s*(sudo\s+)?(cp|mv|copy|move|copy-item|move-item|install|ln|rename|ren)\b", re.I)
_QUOTED_C = re.compile(r"^\s*\S*?(powershell|pwsh|cmd|(ba|z|k|da)?sh)(\.exe)?\s+(-\S+\s+)*[\"'](.*?)[\"']?\s*$", re.I)


_PREFIX = {"sudo", "doas", "pkexec", "run0", "env", "command", "exec", "nohup", "xargs", "time", "busybox", "&"}


def _script_arg(seg: str) -> str | None:
    """For a runner segment (`python f`, `sudo bash -x f`, `chmod +x f`, `source f`): the basename of the file it
    runs (the first positional argument after the interpreter; for chmod, the last argument). None otherwise."""
    if not _RUNNER.match(seg):
        return None
    toks = [t.strip("\"'()") for t in seg.split()]
    i = 0
    while i < len(toks) and (toks[i].lower() in _PREFIX or (i and toks[i].startswith("-"))):
        i += 1
    if i >= len(toks):
        return None
    interp = toks[i].replace("\\", "/").rsplit("/", 1)[-1].lower()
    rest = toks[i + 1:]
    if interp in ("chmod", "start-process"):
        return rest[-1].replace("\\", "/").rsplit("/", 1)[-1].lower() if rest else None
    j = 0
    while j < len(rest) and rest[j].startswith("-"):
        j += 2 if rest[j] in ("-X", "-W", "-o", "-O") else 1
    return rest[j].replace("\\", "/").rsplit("/", 1)[-1].lower() if j < len(rest) else None


def _segments(line: str) -> list[tuple[str, str]]:
    toks = _SPLIT.split(line)
    return [(toks[i], toks[i - 1] if i else "") for i in range(0, len(toks), 2)]


def download_then_run(joined: str, file: str, starts: list[int]) -> list[Finding]:
    """Linear-time, line-based download-then-run detection (fail-closed), O(total words).
    - same line: a stdout downloader feeding an interpreter through `|`, `$( )`, backticks, `<( )`, `<<<`, in either
      order (`python3 <(curl U)`), with any sudo/doas/env/busybox/path prefix => download-and-execute;
    - a variable assigned from a downloader (`x=$(curl U)`, `$x = iwr U`) later used by eval/iex/source/`sh -c`/
      `python -c` => download-and-execute;
    - a file written by a downloader (`-o f`, `> f`, `>| f`, `1> f`, `-OutFile f`, `curl -O URL`, `wget URL`,
      certutil/bitsadmin) - or copied/moved from such a file - that is later run, sourced, fed with `<`, chmod-ed or
      invoked directly (`./f`, `& .\\f`, bare `f.bat`) => download-then-run;
    - the quoted argument of `powershell -c "..."` / `sh -c '...'` is scanned the same way.
    More than MAX_PENDING downloaded names is itself HIGH (`download-flood`), so the work stays bounded."""
    out: list[Finding] = []
    pending: dict[str, int] = {}
    tainted: dict[str, int] = {}
    flooded = False
    lines = joined.split("\n")
    for idx, raw_line in enumerate(lines):
        lineno = starts[idx] if idx < len(starts) else idx + 1
        variants = [raw_line]
        qm = _QUOTED_C.match(raw_line)
        if qm and qm.group(5):
            variants.append(qm.group(5))
        for line in variants:
            for m in _ASSIGN_DL.finditer(line):
                tainted.setdefault(m.group(1).lower(), lineno)
            if tainted and _EVALISH.search(line):
                used = {w.lower() for w in re.findall(r"\$\{?([A-Za-z_]\w*)", line)}
                hit = next((v for v in used if v in tainted), None)
                if hit:
                    out.append(Finding("download-and-execute", "critical", file, lineno, line.strip()[:80],
                                       f"executes ${hit}, which holds code downloaded on line {tainted[hit]}"))
            segs = _segments(line)
            flagged = False
            for i, (seg, sep) in enumerate(segs):
                if not seg.strip():
                    continue
                is_dl = bool(_DOWNLOADER.match(seg))
                if is_dl:
                    files = _written_files(seg)
                    for f in files:
                        if len(pending) >= MAX_PENDING:
                            flooded = True
                            break
                        pending.setdefault(f.lower(), lineno)
                    if not files and i + 1 < len(segs) and segs[i + 1][1] in _PIPEISH and _RUNNER.match(segs[i + 1][0]):
                        flagged = True  # curl U | sh, curl U |& env sh, ...
                    if not files and sep in ("$(", "`", "<(") and i > 0 and _RUNNER.match(segs[i - 1][0]):
                        flagged = True  # python3 <(curl U), bash -c "$(curl U)", sh <<< `curl U`
                    continue
                if sep == "<<<" and i > 0 and _RUNNER.match(segs[i - 1][0]) and _DOWNLOADER.search(seg):
                    flagged = True
                if not pending:
                    continue
                words = [w.replace("\\", "/").rsplit("/", 1)[-1].lower() for w in _WORD.findall(seg)]
                hits = [w for w in words if w in pending]
                if not hits:
                    continue
                low = seg.strip()
                if _MOVE.match(low) and len(words) >= 2 and words[-1] not in pending:
                    if len(pending) < MAX_PENDING:
                        pending.setdefault(words[-1], pending[hits[0]])  # cp/mv taint the destination
                    continue
                first = (low.lstrip("&( \"'").split() or [""])[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
                redirected = any(x.replace("\\", "/").rsplit("/", 1)[-1].lower() in pending
                                 for x in re.findall(r"<\s*([^\s'\"<>|;&]+)", low))
                if first in pending or redirected or _script_arg(low) in pending:
                    out.append(Finding("download-then-run", "critical", file, lineno, low[:80],
                                       f"runs/sources/chmods a file downloaded on line {pending[hits[0]]}"))
            if flagged:
                out.append(Finding("download-and-execute", "critical", file, lineno, line.strip()[:80],
                                   "pipes downloaded code into an interpreter"))
    if flooded:
        out.append(Finding("download-flood", "high", file, 0, "", f"more than {MAX_PENDING} downloaded file names"))
    return out


MAX_MATCHES_PER_RULE = 200


def _scan(text: str, file: str, rules: list[Rule] | None) -> list[Finding]:
    out: list[Finding] = []
    starts: list[int] | None = None  # newline offsets, computed once: line numbers by bisect (battery B3-3; the
    for rule in rules or RULES:      # old per-match count was O(matches x size): minutes for a 6 KB PNG)
        for n, m in enumerate(rule.pattern.finditer(text)):
            if n >= MAX_MATCHES_PER_RULE:  # the first match already sets the severity; the rest add nothing
                out.append(Finding(rule.id, rule.severity, file, 0, f"... more matches not listed (over "
                                   f"{MAX_MATCHES_PER_RULE})", rule.why))
                break
            if starts is None:
                starts = [k for k, ch in enumerate(text) if ch == "\n"] if "\n" in text else []
            line = bisect.bisect_left(starts, m.start()) + 1
            sev = rule.severity
            if rule.id == "prompt-injection" and text[max(0, m.start() - 2):m.start()].strip()[-1:] in QUOTES:
                sev = "medium"  # quoted as an example to refuse (defensive docs), not an instruction
            out.append(Finding(rule.id, sev, file, line, m.group(0)[:80], rule.why))
    return out


MAGIC: dict[str, tuple[bytes, ...]] = {
    ".png": (b"\x89PNG\r\n\x1a\n",), ".jpg": (b"\xff\xd8\xff",), ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"), ".webp": (b"RIFF",), ".ico": (b"\x00\x00\x01\x00",), ".bmp": (b"BM",),
    ".pdf": (b"%PDF-",), ".ttf": (b"\x00\x01\x00\x00", b"true"), ".otf": (b"OTTO",), ".woff": (b"wOFF",),
    ".woff2": (b"wOF2",), ".xlsx": (b"PK\x03\x04",), ".docx": (b"PK\x03\x04",), ".pptx": (b"PK\x03\x04",),
    ".odt": (b"PK\x03\x04",), ".ods": (b"PK\x03\x04",),
}


_CODE_IN_ZIP = re.compile(r"(^|/)__main__|\.(py[cwo]?|pyz|js|mjs|cjs|sh|ps1|bat|cmd|exe|dll|so|dylib)$", re.I)


def inert(p: Path) -> bool:
    """True only if the file can be skipped as a harmless binary: extension in INERT_BINARY, magic bytes match,
    the bytes do NOT decode as text (a magic prefix such as `BM=`/`GIF89a=`/`true=` is valid Python, so text-like
    "images" are always read and scanned), no embedded zip in a non-zip format (python can run a zip appended to
    any file), and zip-based documents must look like documents and carry no code entries."""
    sigs = MAGIC.get(p.suffix.lower())
    if not sigs:
        return False
    raw = p.read_bytes()
    if not any(raw.startswith(sg) for sg in sigs) or decode(raw) is not None:
        return False
    if not raw.startswith(b"PK"):
        return b"PK\x03\x04" not in raw and b"PK\x05\x06" not in raw
    import zipfile
    try:
        with zipfile.ZipFile(p) as z:
            names = z.namelist()
    except (zipfile.BadZipFile, OSError):
        return False
    return not any(_CODE_IN_ZIP.search(n) for n in names) and bool({"[Content_Types].xml", "mimetype"} & set(names))


_CMD_WORD = re.compile(rb"(?:^|[;&|({])[ \t]*(?:[A-Za-z_]\w*=\S*[ \t]+)*(?:sudo[ \t]+|doas[ \t]+)?(?:\S*/)?"
                       rb"(?:echo|printf|curl|wget|bash|sh|zsh|dash|python[0-9.]*|"
                       rb"node|perl|ruby|php|rm|chmod|chown|cat|cd|export|eval|exec|source|nohup|nc|ncat|socat|"
                       rb"powershell|pwsh|iex|cmd|mkdir|cp|mv|touch|base64|openssl|ssh|scp|crontab|kill|dd|tee|xargs|"
                       rb"awk|sed|ln|install|open|osascript|launchctl|env|exec|true|false|test|read|set|unset)"
                       rb"(?:[ \t]+\S|[ \t]*[;&|)}]|$)")
_PRINTABLE = frozenset(range(0x20, 0x7f)) | {0x09}


def _edge_runs(seg: bytes) -> tuple[bytes, bytes]:
    """Leading and trailing printable runs of a line segment, in linear time (no backtracking regex)."""
    i = 0
    n = len(seg)
    while i < n and seg[i] in _PRINTABLE:
        i += 1
    if i == n:
        return seg, b""
    j = n
    while j > i and seg[j - 1] in _PRINTABLE:
        j -= 1
    return seg[:i], seg[j:]


class Oversize(Exception):
    """Decompressed content exceeded the scan budget (decompression bomb): reported as HIGH `oversize`."""


INFLATE_BUDGET = 4 * MAX_FILE  # total decompressed bytes per file (PNG chunks + zip entries)


def _inflate(data: bytes, budget: list[int]) -> bytes:
    import zlib
    d = zlib.decompressobj()
    out = d.decompress(data, budget[0] + 1)
    if len(out) > budget[0] or d.unconsumed_tail:
        raise Oversize("compressed text chunk expands beyond the scan budget")
    budget[0] -= len(out)
    return out


def binary_text(raw: bytes, budget: list[int] | None = None, depth: int = 0) -> str:
    """Every human/agent-readable string inside a binary: printable ASCII runs, UTF-16 (LE/BE) runs, decoded PNG
    tEXt/zTXt/iTXt chunks and the text entries of zip-based documents. Scanned with all rules. Decompression is
    capped (INFLATE_BUDGET per file, zip nesting depth 1): exceeding it raises Oversize (HIGH, fail-closed)."""
    import zlib
    budget = budget if budget is not None else [INFLATE_BUDGET]
    parts = [m.group(0).decode("ascii") for m in re.finditer(rb"[\x20-\x7e\t]{6,}", raw)]
    for enc, pat in (("utf-16-le", rb"(?:[\x20-\x7e]\x00){6,}"), ("utf-16-be", rb"(?:\x00[\x20-\x7e]){6,}")):
        parts += [m.group(0).decode(enc, errors="replace") for m in re.finditer(pat, raw)]
    if raw.startswith(b"\x89PNG"):
        i = 8
        while i + 8 <= len(raw):
            n = int.from_bytes(raw[i:i + 4], "big")
            kind, data = raw[i + 4:i + 8], raw[i + 8:i + 8 + n]
            try:
                if kind == b"tEXt":
                    parts.append(data.decode("latin-1"))
                elif kind == b"zTXt":
                    parts.append(_inflate(data.split(b"\x00", 1)[1][1:], budget).decode("latin-1"))
                elif kind == b"iTXt":
                    head, _, rest = data.partition(b"\x00")
                    flag, rest = rest[:1], rest[2:]
                    text = rest.split(b"\x00", 2)[-1]
                    parts.append((_inflate(text, budget) if flag == b"\x01" else text)
                                 .decode("utf-8", errors="replace"))
            except (zlib.error, IndexError):
                parts.append("(undecodable PNG text chunk)")
            i += 12 + n
    if raw.startswith(b"PK") and depth == 0:
        import io
        import zipfile
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                infos = z.infolist()
                if len(infos) > 2000:
                    raise Oversize(f"zip with {len(infos)} entries")
                for info in infos:
                    if info.file_size > budget[0]:
                        raise Oversize(f"zip entry {info.filename} declares {info.file_size} bytes")
                    with z.open(info) as fh:
                        data = fh.read(budget[0] + 1)  # never trust the declared size
                    if len(data) > budget[0]:
                        raise Oversize(f"zip entry {info.filename} expands beyond the scan budget")
                    budget[0] -= len(data)
                    txt = decode(data)
                    parts.append(txt if txt is not None else binary_text(data, budget, depth + 1))
        except (zipfile.BadZipFile, OSError, RuntimeError, ValueError, EOFError, zlib.error, NotImplementedError):
            parts.append("(unreadable zip)")
    return "\n".join(parts)


def shell_lines_in_binary(raw: bytes) -> list[str]:
    """A shell runs a binary file line by line: any newline-delimited segment whose leading printable run is a
    command, subshell `( )`, group `{ }` or `VAR=x cmd` - or whose trailing printable run starts one after `;`, `&`
    or `|` - would execute. Linear time; returns the command snippets (at most 50)."""
    hits: list[str] = []
    for seg in re.split(rb"[\r\n]", raw):
        head, tail = _edge_runs(seg)
        for run, is_head in ((head, True), (tail, False)):
            if len(run) < 4:
                continue
            if not is_head and run.lstrip()[:1] not in (b";", b"&", b"|"):
                continue
            if _CMD_WORD.search(run[:400] if is_head else b";" + run[-400:].lstrip(b";&| \t")):
                hits.append(run.decode("ascii", errors="replace")[:80])
                if len(hits) >= 50:
                    return hits
    return hits


def decode(raw: bytes) -> str | None:
    """Decode text honouring UTF-8/16/32 BOMs; None when it is not decodable text (NUL bytes etc.)."""
    for bom, enc in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"),
                     (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if raw.startswith(bom):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                return None
    if b"\x00" in raw:
        return None
    return raw.decode("utf-8", errors="replace")


def scan_dir(root: Path, rules: list[Rule] | None = None, skip: tuple[str, ...] = ()) -> list[Finding]:
    """Scan EVERY file under root (dependency/cache dirs included: a skill can tell the agent to run them).
    `skip` is only for the repository self-scan. Nothing is skipped silently: files that cannot be read as text
    and are not verified binary assets are HIGH `unscannable-file`; binary assets are scanned too."""
    findings: list[Finding] = []
    assets: list[str] = []
    texts: dict[str, str] = {}

    def _err(e: OSError) -> None:  # a directory we cannot list is never skipped silently
        where = Path(str(e.filename or root))
        rel_e = where.relative_to(root).as_posix() if where.is_relative_to(root) else str(where)
        findings.append(Finding("unscannable-file", "high", rel_e, 0, "", f"directory could not be read: {e}"))
    paths = [Path(r) / n for r, ds, fs in os.walk(root, onerror=_err, followlinks=False) for n in [*ds, *fs]]
    for p in sorted(paths):
        rel = p.relative_to(root).as_posix()
        parts = rel.split("/")
        if any(rel == s or rel.startswith(s.rstrip("/") + "/") or s in parts for s in skip):
            continue
        try:
            st = os.lstat(p)  # raises in a folder that may be listed but not entered (audit S9-Z-1)
            if stat.S_ISLNK(st.st_mode):
                findings.append(Finding("symlink", "high", rel, 0, "", "symlink in skill (may point outside it)"))
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if st.st_size > MAX_FILE:
                findings.append(Finding("oversize", "high", rel, 0, "", f"file > {MAX_FILE} bytes not scanned"))
                continue
            raw = p.read_bytes()
        except OSError as e:
            findings.append(Finding("unscannable-file", "high", rel, 0, "", f"could not be read: {e}"))
            continue
        text = decode(raw)
        if p.suffix.lower() in INERT_BINARY and inert(p):
            # verified binary asset: its bytes are STILL scanned (strings, text chunks, zip entries, hidden lines)
            assets.append(rel)
            try:
                findings.extend(scan_text(binary_text(raw), rel, rules))
            except Oversize as e:
                findings.append(Finding("oversize", "high", rel, 0, "", f"not fully scannable: {e}"))
            if rules is None:
                findings.extend(Finding("shell-in-binary", "high", rel, 0, h, "a shell would execute this line of "
                                        "the binary file") for h in shell_lines_in_binary(raw)[:5])
                if raw.startswith(b"%PDF") and re.search(rb"/(JavaScript|JS|Launch|EmbeddedFile|OpenAction)\b", raw):
                    findings.append(Finding("active-pdf", "high", rel, 0, "", "PDF with JavaScript/launch/embedded "
                                            "file actions"))
            continue
        if text is None:
            findings.append(Finding("unscannable-file", "high", rel, 0, "",
                                    f"{p.suffix or '(no extension)'} is not readable text nor a verified binary "
                                    "asset; blocked (fail-closed)"))
            continue
        texts[rel] = text
        findings.extend(scan_text(text, rel, rules))
        # a shell ignores a byte-order mark and runs the bytes (audits S9-D-2, S9-F-5)
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or b"\0" in raw:
            for gap in (b" ", b""):  # some shells drop NUL bytes, some stop there (audit S9-E-4)
                findings.extend(scan_text(raw.replace(b"\0", gap).decode("utf-8", errors="replace"), rel, rules))
    if rules is None and assets:
        findings.extend(referenced_assets(texts, assets))
    return findings


_EXECISH = re.compile(r"[|;&<>]|\$\(|\b(bash|sh|zsh|ksh|dash|fish|python[0-9.]*|py|node|deno|bun|perl|ruby|php|pwsh|"
                      r"powershell|iex|invoke-expression|source|exec|eval|execfile|runpy|compile|open|read|readfile|"
                      r"read_bytes|read_text|load|loads|import|importlib|cp|mv|copy|move|dd|xargs|tee|cat|type|"
                      r"get-content|chmod|install|run|start|start-process|cmd|wscript|cscript|rundll32|sed|awk|tail|"
                      r"head|strings|base64|xxd|unzip|tar|ln)\b", re.I)


def referenced_assets(texts: dict[str, str], assets: list[str]) -> list[Finding]:
    """A bundled binary (image/font/document) named on any line that ALSO has a shell operator or an exec/read/
    copy word is HIGH: data files are never legitimately read into, copied to or fed to an interpreter. This is a
    generic rule, not a list of payload forms (loop 5: `bash <(cat x.png)`, cp+bash, dd|bash, xargs, tee,
    `python -c "exec(open(x.png).read())"`). A plain mention or a Markdown image link stays clean."""
    out: list[Finding] = []
    bases = {a.rsplit("/", 1)[-1]: a for a in assets}
    for rel, text in texts.items():
        for n, line in enumerate(text.splitlines(), start=1):
            for base, a in bases.items():
                if base not in line:
                    continue
                probe = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", line)  # ![alt](assets/logo.png) is a picture
                st = probe.strip()
                if st.startswith("|") and st.endswith("|"):  # Markdown table row: its pipes are cell borders
                    probe = probe.replace("\\|", "\x00").replace("|", " ").replace("\x00", "|")
                direct = re.search(rf"(^|[\s`'\"(])(&\s*)?\.{{1,2}}[/\\]\S*{re.escape(base)}", probe)
                if base in probe and (direct or _EXECISH.search(probe.replace(base, " "))):
                    out.append(Finding("asset-in-exec-context", "high", rel, n, line.strip()[:80],
                                       f"bundled binary {a} is referenced next to a shell operator / exec, read or "
                                       "copy command"))
                    break
    return out


def summary(findings: list[Finding]) -> dict[str, int]:
    return {s: sum(1 for f in findings if f.severity == s) for s in SEVERITIES}


def blocked(findings: list[Finding]) -> bool:
    s = summary(findings)
    return s["critical"] + s["high"] > 0
