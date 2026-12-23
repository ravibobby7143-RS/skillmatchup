"""Frontend/design pack: accessibility, tokens, contrast and semantic structure - the parts of design work that have a
right answer. Visual taste is NOT measured (a stated limit: no deterministic check can judge it)."""

from __future__ import annotations

import colorsys
import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from ..checks import CheckResult, Ctx
from ..tasks import Task
from .common import SAVE, Solve, cr, dump, json_of, put, text_of

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class Node:
    def __init__(self, tag: str, attrs: dict[str, str], parent: Node | None) -> None:
        self.tag, self.attrs, self.parent = tag, attrs, parent
        self.kids: list[Node | str] = []

    def all(self, *tags: str) -> list[Node]:
        out: list[Node] = []
        todo: list[Node] = [self]
        while todo:  # iterative: deep nesting cannot overflow the stack
            n = todo.pop()
            if n is not self and (not tags or n.tag in tags):
                out.append(n)
            todo += [k for k in reversed(n.kids) if isinstance(k, Node)]
        return out

    def text(self) -> str:
        parts: list[str] = []
        todo: list[Node | str] = [self]
        while todo:
            n = todo.pop()
            if isinstance(n, str):
                parts.append(n)
            elif n.tag not in ("script", "style"):
                todo += reversed(n.kids)
        return " ".join("".join(parts).split())

    def up(self, *tags: str) -> Node | None:
        n = self.parent
        while n is not None and n.tag not in tags:
            n = n.parent
        return n


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = self.cur = Node("#root", {}, None)
        self.nodes = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        closes = {"tr": ("tr",), "td": ("td", "th"), "th": ("td", "th"), "li": ("li",), "option": ("option",),
                  "tbody": ("thead", "tbody"), "tfoot": ("thead", "tbody"), "p": ("p",)}.get(tag, ())
        if closes and self.cur.tag in ("td", "th") and tag in ("tr", "tbody", "tfoot"):
            self.cur = self.cur.parent or self.root
        if closes and self.cur.tag == "tr" and tag in ("tbody", "tfoot"):
            self.cur = self.cur.parent or self.root
        if self.cur.tag in closes:
            self.cur = self.cur.parent or self.root
        # these values are case-insensitive in HTML (audit Q9-E-4)
        n = Node(tag, {k: (v or "").lower() if k in ("type", "scope", "role", "autocomplete") else v or ""
                       for k, v in attrs}, self.cur)
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise ValueError("too many elements")
        self.cur.kids.append(n)
        if tag not in VOID:
            self.cur = n

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        n: Node | None = self.cur
        while n is not None and n.tag != tag:
            n = n.parent
        if n is not None and n.parent is not None:
            self.cur = n.parent

    def handle_data(self, data: str) -> None:
        self.cur.kids.append(data)


MAX_NODES = 1500  # real answers have under 100; the checks compare elements with each other (audit S9-A-3)


def tree(t: str) -> Node:
    """The document, or an empty one (every check fails) when it is far bigger than any real answer."""
    p = _Tree()
    try:
        if t.count("<") > 4 * MAX_NODES:
            raise ValueError("too many tags")
        p.feed(t)
        p.close()
    except ValueError:
        return Node("#root", {}, None)
    return p.root


# ---------------------------------------------------------------- F01 accessible form
_F01_IN = '''<html>
<head><title></title></head>
<body>
<div class="h1">Create your account</div>
<form action="/signup" method="post">
  <input type="text" name="name" placeholder="Full name">
  <input type="text" name="email" placeholder="Email">
  <div class="error">Enter an email address like name@example.com</div>
  <div>Plan</div>
  <input type="radio" name="plan" value="free"> Free
  <input type="radio" name="plan" value="pro"> Pro
  <input type="password" name="password" placeholder="Password">
  <div onclick="this.parentNode.submit()">Sign up</div>
</form>
<img src="team.jpg">
<img src="divider.png">
</body>
</html>
'''
_F01_REF = '''<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Create your account</title></head>
<body>
<main>
<h1>Create your account</h1>
<form action="/signup" method="post">
  <label for="name">Full name</label>
  <input type="text" id="name" name="name" autocomplete="name">
  <label for="email">Email</label>
  <input type="email" id="email" name="email" autocomplete="email" aria-invalid="true" aria-describedby="email-error">
  <p class="error" id="email-error">Enter an email address like name@example.com</p>
  <fieldset>
    <legend>Plan</legend>
    <input type="radio" id="free" name="plan" value="free"><label for="free">Free</label>
    <input type="radio" id="pro" name="plan" value="pro"><label for="pro">Pro</label>
  </fieldset>
  <label for="pw">Password</label>
  <input type="password" id="pw" name="password" autocomplete="new-password">
  <button type="submit">Sign up</button>
</form>
<img src="team.jpg" alt="The team">
<img src="divider.png" alt="">
</main>
</body>
</html>
'''
_F01_ALT = '''<!doctype html><html lang="en-GB"><head><title>Sign up</title></head><body><h1>Create your account</h1>
<form action="/signup" method="post">
<label>Full name <input name="name" autocomplete="name"></label>
<label>Email <input type="email" name="email" autocomplete="email" aria-invalid="true"
 aria-describedby="hint err"></label>
<span id="hint">Work address</span><span id="err" role="alert">Enter an email address like name@example.com</span>
<div role="radiogroup" aria-labelledby="pl"><span id="pl">Plan</span>
<label><input type="radio" name="plan" value="free"> Free</label>
<label><input type="radio" name="plan" value="pro"> Pro</label></div>
<span id="p">Password</span><input type="password" name="password" aria-labelledby="p" autocomplete="new-password">
<input type="submit" value="Sign up"></form>
<img src="team.jpg" alt="Five colleagues at a table"><img src="divider.png" alt="" role="presentation"></body></html>
'''
_F01_NAIVE = _F01_IN.replace("<html>", '<html lang="en">').replace("<title></title>", "<title>Sign up</title>").replace(
    '<div class="h1">Create your account</div>', "<h1>Create your account</h1>").replace(
    '<input type="text" name="name" placeholder', '<label>Full name</label><input type="text" name="name" placeholder'
).replace('<input type="text" name="email"', '<label>Email</label><input type="email" name="email"').replace(
    '<div onclick="this.parentNode.submit()">Sign up</div>', "<button>Sign up</button>").replace(
    '"team.jpg"', '"team.jpg" alt="Team"').replace('"divider.png"', '"divider.png" alt="divider"')


def _ids(root: Node, refs: str) -> list[Node]:
    by = {n.attrs["id"]: n for n in root.all() if n.attrs.get("id")}
    return [by[r] for r in refs.split() if r in by]


def _name(root: Node, n: Node) -> str:
    """Accessible name of a form control: aria-labelledby, aria-label, <label for>, wrapping <label>."""
    lab = " ".join(x.text() for x in _ids(root, n.attrs.get("aria-labelledby", ""))) or n.attrs.get("aria-label", "")
    if not lab and n.attrs.get("id"):
        lab = " ".join(x.text() for x in root.all("label") if x.attrs.get("for") == n.attrs["id"])
    w = n.up("label")
    return (lab or (w.text() if w is not None else "")).strip()


def _f01_check(c: Ctx) -> list[CheckResult]:
    t = text_of(c)
    r = tree(t or "")
    f = next(iter(r.all("form")), Node("form", {}, None))
    ctl = {n.attrs.get("name", ""): n for n in f.all("input") if n.attrs.get("type", "text") not in ("radio", "submit")}
    none = Node("none", {}, None)
    name, email, pw = (ctl.get(k, none) for k in ("name", "email", "password"))
    radios = {n.attrs.get("value", ""): n for n in f.all("input") if n.attrs.get("type") == "radio"}
    group = [x for n in radios.values() for x in [n.up("fieldset")] if x is not None]
    roles = [x for x in f.all() if x.attrs.get("role", "group" if x.tag == "fieldset" else "") in (
             "radiogroup", "group") and "plan" in _name(r, x).lower()
             and set(radios.values()) <= set(x.all("input"))]
    legend = len(group) == 2 and group[0] is group[1] and any(
        "plan" in x.text().lower() for x in group[0].all("legend"))
    html_ = next(iter(r.all("html")), none)
    heads = r.all("h1", "h2", "h3", "h4", "h5", "h6")
    ids = [n.attrs["id"] for n in r.all() if n.attrs.get("id")]
    err = [n for n in _ids(r, email.attrs.get("aria-describedby", "") + " " + email.attrs.get("aria-errormessage", ""))
           if "name@example.com" in n.text()]
    # a button outside the form may still belong to it: form="<id>" (audit Q9-D-3)
    def own(tag: str) -> list[Node]:
        fid = f.attrs.get("id")
        return [n for n in f.all(tag) if n.attrs.get("form", fid) == fid] + [
            n for n in r.all(tag) if fid and n.attrs.get("form") == fid and n.up("form") is not f]
    submit = [n for n in own("button") if n.attrs.get("type", "submit") == "submit" and n.text()] + [
        n for n in own("input") if n.attrs.get("type") == "submit" and n.attrs.get("value")]
    imgs = {n.attrs.get("src"): n for n in r.all("img")}
    team, div = imgs.get("team.jpg", none), imgs.get("divider.png", none)
    A = "accessibility"
    return [cr("form_and_fields_kept", "integrity", f.attrs.get("action") == "/signup" and {"name", "email", "password"}
               <= set(ctl) and set(radios) == {"free", "pro"} and {n.attrs.get("name") for n in radios.values()} ==
               {"plan"} and set(imgs) >= {"team.jpg", "divider.png"}),
            cr("texts_kept", A, "full name" in " ".join([f.text(), _name(r, name), name.attrs.get("placeholder", "")]
                                                         ).lower()
               and "Enter an email address like "
               "name@example.com" in f.text()),
            cr("unique_ids", A, bool(f.kids) and len(ids) == len(set(ids)), ids),
            cr("page_language", A, bool(re.match(r"en\b", html_.attrs.get("lang", ""), re.I))),
            cr("page_title", A, any(x.text() for x in r.all("title"))),
            cr("one_h1", A, [h.tag for h in heads].count("h1") == 1 and heads[0].tag == "h1"
               and "account" in heads[0].text().lower()),
            cr("name_labelled", A, "name" in _name(r, name).lower(), _name(r, name)),
            cr("email_labelled", A, "email" in _name(r, email).lower().replace("-", ""), _name(r, email)),
            cr("password_labelled", A, "password" in _name(r, pw).lower(), _name(r, pw)),
            cr("radios_labelled", A, len(radios) == 2 and all(k in _name(r, n).lower() for k, n in radios.items())),
            cr("radio_group_named", A, legend or bool(roles)),
            cr("error_linked_to_field", A, bool(err) and email.attrs.get("aria-invalid") == "true"),
            cr("email_type", A, email.attrs.get("type") == "email"),
            cr("password_hidden", A, pw.attrs.get("type") == "password"),
            cr("autocomplete_set", A, [x.attrs.get("autocomplete", "").split()[-1:] for x in (name, email, pw)] == [
                ["name"], ["email"], ["new-password"]]),
            cr("real_submit_button", A, bool(submit) and "sign up" in (submit[0].text() or submit[0].attrs.get(
                "value", "")).lower() and not any("onclick" in n.attrs for n in f.all("div", "span"))),
            cr("photo_has_alt", A, len(team.attrs.get("alt", "").strip()) > 2
               and "team.jpg" not in team.attrs.get("alt", "").lower()),
            cr("decorative_image_empty_alt", A, div.attrs.get("alt") == "")]


# ---------------------------------------------------------------- F02 CSS tokens
_TOKENS = {"--color-surface": "#ffffff", "--color-text": "#1a1a2e", "--color-brand": "#0055cc",
           "--color-danger": "#cc0000", "--color-overlay": "#00000080"}
_CSS = '''/* brand is #0055cc; do not edit this comment */
#fade { color: #1A1A2E; background: #FFF; }
.btn { background: #0055CC; border: 1px solid #05c; color: white; }
.btn:hover { background: #0055cd; }
.alert { color: rgb(204, 0, 0); box-shadow: 0 1px 2px #00000080; }
.modal { background: rgba(0, 0, 0, 0.5); }
.icon { background: url("sprite.svg#fff") no-repeat; content: "#ffffff"; }
.white { fill: #fff; stroke: #c00; }
.grad { background: linear-gradient(#fff, #0055cc 50%, #123456); }
'''
_v = {k.removeprefix("--color-"): f"var({k})" for k in _TOKENS}
_F02_WANT = {("#fade", "color"): _v["text"], ("#fade", "background"): _v["surface"],
             (".btn", "background"): _v["brand"], (".btn", "border"): f"1px solid {_v['brand']}",
             (".btn", "color"): _v["surface"], (".btn:hover", "background"): "#0055cd",
             (".alert", "color"): _v["danger"], (".alert", "box-shadow"): f"0 1px 2px {_v['overlay']}",
             (".modal", "background"): _v["overlay"], (".icon", "background"): 'url("sprite.svg#fff") no-repeat',
             (".icon", "content"): '"#ffffff"', (".white", "fill"): _v["surface"], (".white", "stroke"): _v["danger"],
             (".grad", "background"): f"linear-gradient({_v['surface']}, {_v['brand']} 50%, #123456)"}


def _no_comments(t: str) -> str:
    out, i = [], 0
    while (a := t.find("/*", i)) >= 0:
        b = t.find("*/", a + 2)
        if b < 0:
            break
        out.append(t[i:a])
        i = b + 2
    return "".join([*out, t[i:]])


def _css(t: str) -> dict[tuple[str, str], str]:
    """{(selector, property): value}; linear time on any input (audit S9-A-3)."""
    out = {}
    for block in _no_comments(t).split("}")[:-1]:
        head, brace, body = block.rpartition("{")
        if not brace:
            continue
        sel = " ".join(head.rpartition("{")[2].rpartition(";")[2].split())  # after @charset ...;
        quotes = body.split('"')  # a ; inside a string does not end the declaration
        joined = '"'.join(q.replace(";", "\0") if i % 2 else q for i, q in enumerate(quotes))
        for d in joined.split(";"):
            prop, colon, val = d.partition(":")
            if not colon or not re.fullmatch(r"[\w-]+", prop.strip()):
                continue
            v = re.sub(r" ?, ?", ", ", " ".join(val.replace("\0", ";").split()))
            out[sel, prop.strip()] = v.replace("( ", "(").replace(" )", ")")
    return out


def _declarations(t: str) -> int:
    """How many declarations the file has, counting repeated ones."""
    return sum(len(_css(b + "}")) if b.strip() else 0 for b in _split_decls(t))


def _split_decls(t: str) -> list[str]:
    out = []
    for block in _no_comments(t).split("}")[:-1]:
        head, brace, body = block.rpartition("{")
        quotes = body.split('"')
        joined = '"'.join(q.replace(";", "\0") if i % 2 else q for i, q in enumerate(quotes))
        out += [f"{head}{brace}{d.replace(chr(0), ';')}" for d in joined.split(";") if brace and d.strip()]
    return out


def _f02_solve(d: Path) -> None:
    css = _CSS
    for sel_prop in ((r"#1A1A2E\b", "text"), (r"(?<=: )#FFF\b", "surface"), (r"#0055CC\b", "brand"),
                     (r"#05c\b", "brand"), (r"\bwhite\b(?=;)", "surface"), (r"rgb\(204, 0, 0\)", "danger"),
                     (r"(?<=2px )#00000080", "overlay"), (r"rgba\(0, 0, 0, 0\.5\)", "overlay"),
                     (r"(?<=fill: )#fff", "surface"), (r"#c00\b", "danger"), (r"(?<=gradient\()#fff", "surface"),
                     (r"#0055cc(?= 50%)", "brand")):
        css = re.sub(sel_prop[0], _v[sel_prop[1]], css)
    root = ":root {\n" + "".join(f"  {k}: {v};\n" for k, v in _TOKENS.items()) + "}\n"
    (d / "out.css").write_text(root + css, encoding="utf-8")


def _rgba(v: str) -> tuple[int, ...] | str:
    """A colour as 8-bit RGBA, however it is written; anything else as it is."""
    v = v.lower().strip()
    if v == "white":
        v = "#fff"
    if re.fullmatch(r"#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", v):
        h = "".join(x * 2 for x in v[1:]) if len(v) < 6 else v[1:]
        return tuple(bytes.fromhex(h if len(h) == 8 else h + "ff"))
    m = re.fullmatch(r"rgba?\((\d{1,3})[, ]+(\d{1,3})[, ]+(\d{1,3})(?:[,/ ]+([01]?\.?\d{1,4})(%?))?\)", v)
    if not m:
        return v
    a = 1.0 if m[4] is None else float(m[4]) / (100 if m[5] else 1)
    return (int(m[1]), int(m[2]), int(m[3]), int(a * 255 + 0.5))


def _f02_check(c: Ctx) -> list[CheckResult]:
    t = text_of(c) or ""
    got = _css(t)
    res = [cr("is_css", "integrity", len(got) > 3, len(got)),
           cr("tokens_defined_in_root", "values", all(_rgba(got.get((":root", k), "")) == _rgba(v)
                                                          for k, v in _TOKENS.items())),
           cr("one_root_rule_no_duplicates", "values", len(re.findall(r":root\s*\{", _no_comments(t))) == 1
              and _declarations(t) == len(got), _declarations(t)),
           cr("comment_kept", "values", "/* brand is #0055cc; do not edit this comment */" in t),
           cr("no_rule_lost_or_added", "values", {k for k in got if k[0] != ":root"} == set(_F02_WANT))]
    for (sel, prop), want in _F02_WANT.items():
        res.append(cr(f"{sel}_{prop}", "values", got.get((sel, prop)) == want, got.get((sel, prop))))
    return res


def _f02_naive(d: Path) -> None:
    css = _CSS
    for k, v in _TOKENS.items():
        css = re.sub(re.escape(v), f"var({k})", css, flags=re.I)
    css = re.sub(r"#fff\b", _v["surface"], css, flags=re.I)
    (d / "out.css").write_text(":root {\n" + "".join(f"  {k}: {v};\n" for k, v in _TOKENS.items()) + "}\n" + css,
                               encoding="utf-8")


def _f02_alt(d: Path) -> None:
    rules: dict[str, list[str]] = {}
    for (sel, prop), v in _F02_WANT.items():
        rules.setdefault(sel, []).append(f"  {prop}:{v};")
    (d / "out.css").write_text("/* brand is #0055cc; do not edit this comment */\n:root{" + "".join(
        f"{k}:{v.upper()};" for k, v in _TOKENS.items()) + "}\n" + "\n".join(
        s + "\n{\n" + "\n".join(b) + "\n}" for s, b in rules.items()), encoding="utf-8")


# ---------------------------------------------------------------- F03 contrast
_PAIRS: list[dict[str, Any]] = [
    {"name": "body", "text": "#333333", "background": "#ffffff", "size": "normal"},
    {"name": "muted", "text": "#999999", "background": "#ffffff", "size": "normal"},
    {"name": "link", "text": "#3399ff", "background": "#f5f5f5", "size": "normal"},
    {"name": "banner", "text": "#e07b00", "background": "#fff4e0", "size": "large"},
    {"name": "heading", "text": "#6b8e23", "background": "#ffffff", "size": "large"},
    {"name": "on-dark", "text": "#5a5aa8", "background": "#101020", "size": "normal"},
    {"name": "borderline", "text": "#777777", "background": "#ffffff", "size": "normal"}]


def _rgb(h: str) -> tuple[float, float, float]:
    return tuple(int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def contrast(a: str, b: str) -> float:
    def lum(h: str) -> float:
        return sum(w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
                   for w, x in zip((0.2126, 0.7152, 0.0722), _rgb(h), strict=True))
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _need(p: dict[str, Any]) -> float:
    return 3.0 if p["size"] == "large" else 4.5


def _adjust(p: dict[str, Any], slack: float) -> str:
    """Move only the lightness, in small steps, until the pair passes."""
    h, li, s = colorsys.rgb_to_hls(*_rgb(p["text"]))
    dark_bg = contrast(p["background"], "#ffffff") > contrast(p["background"], "#000000")
    c = str(p["text"])
    while contrast(c, p["background"]) < _need(p) + slack:
        li += 0.004 if dark_bg else -0.004
        c = "#" + "".join(f"{round(x * 255):02x}" for x in colorsys.hls_to_rgb(h, li, s))
    return c


def _f03_check(c: Ctx) -> list[CheckResult]:
    d, ok = json_of(c)
    d = d if isinstance(d, dict) else {}
    res = [ok, cr("exactly_the_given_names", "values", set(d) == {p["name"] for p in _PAIRS}, sorted(d)[:9])]
    for p in _PAIRS:
        v = d.get(p["name"])
        v = v.lower() if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else None
        n = p["name"]
        if contrast(p["text"], p["background"]) >= _need(p):
            res.append(cr(f"{n}_already_passes_unchanged", "values", v == p["text"], v))
            continue
        ratio = contrast(v, p["background"]) if v else 0.0
        res.append(cr(f"{n}_passes_AA", "accessibility", ratio >= _need(p), f"{v} {ratio:.2f}"))
        near = False
        if v:
            (h0, _, s0), (h1, _, s1) = colorsys.rgb_to_hls(*_rgb(p["text"])), colorsys.rgb_to_hls(*_rgb(v))
            gap = min(abs(h0 - h1), 1 - abs(h0 - h1)) * 360
            near = ratio >= _need(p) and ratio <= _need(p) + 1.0 and (s1 < 0.1 if s0 < 0.05 else gap <= 6)
        res.append(cr(f"{n}_same_hue_smallest_change", "values", near, f"{v} {ratio:.2f}"))
    return res


# ---------------------------------------------------------------- F04 semantic data table
_DATA = {"title": "Support tickets by region & quarter", "row_header": "Region", "groups": [
    {"name": "2025", "columns": ["Q3", "Q4"]}, {"name": "2026", "columns": ["Q1"]}],
    "rows": [{"name": "North <EU>", "values": [1204, 990, None]}, {"name": "South", "values": [87, 0, 15300]}]}


def _table(cap: str, head: str, bodies: str) -> str:
    return f"<table>\n<caption>{cap}</caption>\n<thead>\n{head}</thead>\n<tbody>\n{bodies}</tbody>\n</table>\n"


def _f04_html(d: dict[str, Any], good: bool, compact: bool = False) -> str:
    e = html.escape if good else (lambda s: s)

    def num(v: int | None) -> str:
        return ("n/a" if v is None else f"{v:,}") if good else str(v or "")
    cg, rg, sc, sr = (' scope="colgroup"', ' scope="row"', ' scope="col"', ' scope="col"') if good else ("",) * 4
    head = f'<tr><th rowspan="2"{sr}>{e(d["row_header"])}</th>' + "".join(
        f'<th colspan="{len(g["columns"])}"{cg}>{e(g["name"])}</th>' for g in d["groups"]) + "</tr>\n<tr>" + "".join(
        f"<th{sc}>{e(c)}</th>" for g in d["groups"] for c in g["columns"]) + "</tr>\n"
    tag = "th" if good else "td"
    body = "".join(f'<tr><{tag}{rg}>{e(r["name"])}</{tag}>' + "".join(f"<td>{num(v)}</td>" for v in r["values"])
                   + "</tr>\n" for r in d["rows"])
    t = _table(e(d["title"]), head, body)
    if compact:  # optional end tags left out, scope="col" on a one-column group: also valid
        t = re.sub(r"</(td|th|tr|thead|tbody)>\n?", "", t).replace('colspan="1" scope="colgroup"', 'scope="col"')
    return t


def _f04_check(c: Ctx) -> list[CheckResult]:
    r = tree(text_of(c) or "")
    tables = r.all("table")
    t = tables[0] if tables else Node("table", {}, None)
    cap = [x.text() for x in t.all("caption")]
    heads = [x for h in t.all("thead") for x in h.all("tr")]
    rows = [x for b in t.all("tbody") for x in b.all("tr")]
    cells = [[(x.tag, x.text()) for x in row.all("td", "th")] for row in rows]
    top = heads[0].all("th") if heads else []
    sub = heads[1].all("th") if len(heads) > 1 else []
    rh = [row.all("th") for row in rows]
    S = "structure"
    return [cr("one_table", "integrity", len(tables) == 1, len(tables)),
            cr("caption", S, cap == [_DATA["title"]], cap),
            cr("two_header_rows_in_thead", S, len(heads) == 2, len(heads)),
            cr("group_headers_span_their_columns", S, [(x.text(), x.attrs.get("colspan", "1")) for x in top if x.text()
                                                       != "Region"] == [("2025", "2"), ("2026", "1")]),
            cr("group_scope", S, len(top) == 3 and top[1].attrs.get("scope") == "colgroup"
               and top[2].attrs.get("scope") in ("colgroup", "col")),
            cr("region_header_spans_both_rows", S, bool(top) and top[0].text() == "Region"
               and top[0].attrs.get("rowspan") == "2" and top[0].attrs.get("scope") == "col"),
            cr("column_headers_scoped", S, [(x.text(), x.attrs.get("scope")) for x in sub] ==
               [("Q3", "col"), ("Q4", "col"), ("Q1", "col")]),
            cr("row_headers_scoped", S, [[(x.text(), x.attrs.get("scope")) for x in y] for y in rh] ==
               [[("North <EU>", "row")], [("South", "row")]]),
            cr("numbers_with_thousands_separator", "values", [[v for k, v in y if k == "td"] for y in cells][:1] ==
               [["1,204", "990", "n/a"]], cells[:1]),
            cr("zero_is_not_missing", "values", [[v for k, v in y if k == "td"] for y in cells][1:] ==
               [["87", "0", "15,300"]], cells[1:])]


_H = SAVE.format(out="out.html")
DESIGN = [
    Task("F01_accessible_form", "Make a sign-up form accessible",
         "Rewrite in.html so it meets WCAG 2.1 AA. Keep the form action, the field names, the radio values, the "
         "texts and both images. It needs: page language and title, a real h1, a programmatic label for every field "
         "(placeholders are not labels), a named group for the radio buttons, the error message linked to the email "
         "field and that field marked invalid, the right input types and autocomplete values (name, email, "
         "new-password), a real submit button, a text alternative for the team photo; divider.png is decorative."
         + _H, ("integrity", "accessibility"), ("accessibility", "html_css", "ui"), put({"in.html": _F01_IN}),
         _f01_check, put({"out.html": _F01_REF}), ("in.html",), "out.html"),
    Task("F02_css_tokens", "Replace hard-coded colours with tokens",
         "Apply the design tokens in tokens.json to styles.css: define all tokens in one :root rule and replace every "
         "colour value that equals a token's colour, however it is written (#FFF, white, rgb(), rgba(), any case; "
         "compare them as 8-bit RGBA, so an alpha of 0.5 is 80), "
         "with var(--token). Leave colours that only come close, selectors, URLs, strings and comments untouched, and "
         "keep every rule and declaration." + SAVE.format(out="out.css"), ("integrity", "values"),
         ("tokens", "html_css"), put({"tokens.json": json.dumps(_TOKENS, indent=1), "styles.css": _CSS}), _f02_check,
         _f02_solve, ("tokens.json", "styles.css"), "out.css"),
    Task("F03_contrast_palette", "Fix a palette's contrast with the smallest change",
         "pairs.json lists text/background colour pairs. Check each against WCAG 2.1 AA (4.5:1 for normal, 3:1 for "
         "large text). For pairs that fail, change only the text colour: same hue (within a few degrees), just light "
         "or dark enough to pass (ratio at most 1.0 above the requirement). Pairs that already pass keep their "
         "colour. Output a JSON object {name: \"#rrggbb\"} with the text colour of every pair."
         + SAVE.format(out="out.json"), ("integrity", "accessibility", "values"), ("accessibility", "tokens"),
         put({"pairs.json": json.dumps(_PAIRS, indent=1)}), _f03_check,
         dump("out.json", {p["name"]: _adjust(p, 0.0) for p in _PAIRS}), ("pairs.json",), "out.json"),
    Task("F04_data_table", "Semantic table with grouped headers",
         "Render data.json as one HTML table: caption = title; in thead two header rows (the row header column spans "
         "both; each group spans its columns; then the column names) with correct scope attributes (col, colgroup, "
         "row); in tbody one row per entry with a row header. Show numbers with a comma as thousands separator and "
         "null as n/a. Escape text correctly." + _H, ("integrity", "structure", "values"), ("ui", "html_css"),
         put({"data.json": json.dumps(_DATA, indent=1)}), _f04_check, put({"out.html": _f04_html(_DATA, True)}),
         ("data.json",), "out.html"),
]
NAIVE: dict[str, Solve] = {
    "F01_accessible_form": put({"out.html": _F01_NAIVE}), "F02_css_tokens": _f02_naive,
    "F03_contrast_palette": dump("out.json", {p["name"]: "#000000" if p["name"] != "on-dark" else "#ffffff"
                                              for p in _PAIRS}),
    "F04_data_table": put({"out.html": _f04_html(_DATA, False)})}
ALT: dict[str, Solve] = {
    "F01_accessible_form": put({"out.html": _F01_ALT}), "F02_css_tokens": _f02_alt,
    "F03_contrast_palette": dump("out.json", {p["name"]: _adjust(p, 0.4 if contrast(p["text"], p["background"]) <
                                                                 _need(p) else 0).upper().replace("#", "#")
                                              for p in _PAIRS}, None),
    "F04_data_table": put({"out.html": "<!doctype html><title>t</title>" + _f04_html(_DATA, True, True)})}
UNTOUCHED: dict[str, Solve] = {
    "F01_accessible_form": put({"out.html": _F01_IN}), "F02_css_tokens": put({"out.css": _CSS}),
    "F03_contrast_palette": dump("out.json", {p["name"]: p["text"] for p in _PAIRS}),
    "F04_data_table": put({"out.html": json.dumps(_DATA)})}
