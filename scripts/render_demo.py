"""Turn the recorded demo (evals/demo/recording.json) into docs/assets: demo.cast (asciinema), demo.gif, report.png and
notification.png. Drawn from text with macOS's own CoreText: no screen capture, no other app, no network.

The text of every command and its output is the recorded one. Added: typing, colours and shortened waiting times;
output lines that do not fit are wrapped."""
import json
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs" / "assets"
COLS, ROWS, LINE, PAD, BAR = 108, 26, 19, 14, 30
W, H = 900, BAR + 2 * PAD + ROWS * LINE
TEXT, WHITE, GREEN, YELLOW, RED, BLUE, PURPLE, GREY = ("#c9d1d9", "#f0f6fc", "#3fb950", "#e3b341", "#ff7b72", "#58a6ff",
                                                       "#d2a8ff", "#8b949e")
COLOURS = {"link": GREEN, "why": GREEN, "pros": GREEN, "install": GREEN, "cons": YELLOW, "risks": RED}
Run = tuple[str, str, bool]  # text, colour, bold


def wrap(line: str, cols: int = COLS) -> list[str]:
    """Like a terminal, but at a space when there is one near the end; the rest keeps its indentation."""
    pad, out = " " * min(len(line) - len(line.lstrip()) + 2, 12), []
    while len(line) > cols:
        cut = line.rfind(" ", cols - 30, cols)
        cut = cut if cut > len(pad) else cols
        out.append(line[:cut])
        line = pad + line[cut:].lstrip()
    return [*out, line]


def paint(line: str) -> list[Run]:
    if line.startswith("$ "):
        return [("$ ", GREEN, False), (line[2:], WHITE, True)]
    if re.match(r"SkillMatchup (digest|check)", line):
        return [(line, PURPLE, True)]
    out: list[Run] = []
    for part in re.split(r"(https://[^\s)&]+|best \w+ skill found:|^    (?:link|why|pros|install|cons|risks)\b)", line):
        if part.startswith("https://"):
            out.append((part, BLUE, False))
        elif re.fullmatch(r"best \w+ skill found:", part):
            out.append((part, PURPLE, True))
        elif part:
            out.append((part, COLOURS.get(part.strip(), TEXT) if part.startswith("    ") else TEXT, False))
    return out


def box(x: float, y: float, w: float, h: float, colour: str, radius: float = 0) -> dict[str, object]:
    return {"box": [x, y, w, h], "colour": colour, "radius": radius}


def words(x: float, y: float, runs: list[Run], font: str = "Menlo", size: float = 13) -> dict[str, object]:
    return {"at": [x, y], "runs": [{"text": t, "colour": c, "bold": b} for t, c, b in runs], "font": font, "size": size}


def frame(lines: list[str], title: str = "skillmatchup", h: int = H) -> dict[str, object]:
    dots = [box(12 + 20 * i, 9, 12, 12, c, 6) for i, c in enumerate(("#ff5f57", "#febc2e", "#28c840"))]
    return {"w": W, "h": h, "scale": 1, "draw": [
        box(0, 0, W, h, "#0d1117"), box(0, 0, W, BAR, "#161b22"), *dots,
        words(W / 2 - 3.1 * len(title), 19, [(title, GREY, False)], "Helvetica Neue", 12),
        *[words(PAD, BAR + PAD + LINE * i + 14, paint(x)) for i, x in enumerate(lines) if x]]}


def draw(what: dict[str, object]) -> None:
    """scripts/draw.swift draws boxes and text into a picture file: no app, no screen, no window."""
    with tempfile.TemporaryDirectory() as t:
        spec = Path(t) / "spec.json"
        spec.write_text(json.dumps(what), encoding="utf-8")
        subprocess.run(["swift", str(ROOT / "scripts" / "draw.swift"), str(spec)], check=True, timeout=180)


def stills(rec: list[dict[str, object]], said: str) -> list[dict[str, object]]:
    """A drawing of the notification with its recorded text, and the first finding of the report."""
    m = re.fullmatch(r'display notification "(.*)" with title "(.*)"', said)
    assert m, said
    text, title = (re.sub(r"\\(.)", r"\1", x) for x in m.groups())
    body = textwrap.wrap(text, 54)
    if len(body) > 4:
        body = [*body[:3], body[3][:53] + "\u2026"]
    dark, sans = "#1d1d1f", "Helvetica Neue"
    note = {"w": 500, "h": 150, "scale": 2, "out": str(ASSETS / "notification.png"), "draw": [
        box(0, 0, 500, 150, "#7d9ab8"), box(44, 24, 412, 110, "#f1f2f5", 18), box(58, 39, 34, 34, "#dcdce3", 8),
        words(65, 62, [(">_", "#6e6e78", False)], "Menlo", 16), words(102, 49, [(title, dark, True)], sans),
        *[words(102, 66 + 17 * i, [(x, dark, False)], sans) for i, x in enumerate(body)]]}
    rep = str(next(c["output"] for c in rec if "digest" in str(c["cmd"])))
    rep = rep[rep.index("SkillMatchup digest - "):]
    first = rep.split("\n- [")[1]
    lines = [w for x in (rep.split("\n")[0] + "\n- [" + first).split("\n") for w in wrap(x)]
    cut = next(i for i, x in enumerate(lines) if x.startswith("    install"))
    return [note, {**frame(lines[:cut], "digest report, first finding", BAR + 2 * PAD + cut * LINE), "scale": 2,
                   "out": str(ASSETS / "report.png")}]


def main() -> int:
    whole = json.loads((ROOT / "evals" / "demo" / "recording.json").read_text(encoding="utf-8"))
    rec = whole["commands"]
    ASSETS.mkdir(exist_ok=True)
    screen: list[str] = []
    frames: list[dict[str, object]] = []
    cast: list[list[object]] = []
    now = 0.0

    def show(cursor: str, hold: float) -> None:
        nonlocal now
        frames.append({**frame([*screen[-(ROWS - 1):], cursor] if cursor else screen[-ROWS:]), "seconds": hold})
        now += hold
    for c in rec:
        if c["cmd"] == "skillmatchup --version":
            continue
        cmd = str(c["cmd"])
        cast.append([round(now, 2), "o", "$ "])
        for n in (0, len(cmd) // 2, len(cmd)):
            show("$ " + cmd[:n] + "\u2588", 0.35 if n < len(cmd) else 0.9)
        cast.append([round(now - 0.9, 2), "o", cmd + "\r\n"])
        screen.append("$ " + cmd)
        text = str(c["output"]).rstrip("\n")
        out = [w for x in text.split("\n") for w in wrap(x)] if text else []
        step = 11
        for i in range(0, len(out), step):
            part = out[i:i + step]
            screen += part
            cast.append([round(now, 2), "o", "\r\n".join(part) + "\r\n"])
            show("", 2.6 if "digest" in cmd else 1.8)
        if not out:
            show("$ \u2588", 2.2)
        screen.append("")
        cast.append([round(now, 2), "o", "\r\n"])
    head = {"version": 2, "width": COLS, "height": ROWS, "title": "SkillMatchup: recorded output, shorter waits"}
    (ASSETS / "demo.cast").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [head, *cast]) + "\n",
                                      encoding="utf-8")
    draw({"gif": str(ASSETS / "demo.gif"), "frames": frames, "stills": stills(rec, whole["notifications"][0])})
    # ImageIO writes the features of GIF89a under the older name
    gif = (ASSETS / "demo.gif").read_bytes()
    (ASSETS / "demo.gif").write_bytes(b"GIF89a" + gif[6:])
    print(f"{len(frames)} frames, {now:.0f} s, {(ASSETS / 'demo.gif').stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
