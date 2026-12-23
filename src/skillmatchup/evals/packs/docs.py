"""PDF/Word pack: what quick scripts get wrong - split runs, tracked changes, merged cells, PDF text order."""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
import zlib
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from ..checks import CheckResult, Ctx
from ..tasks import Task
from .common import SAVE, Solve, cr, csv_of, dump, json_of, put, same_num, text_of

NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{" + NS + "}"
ET.register_namespace("w", NS)
_TYPES = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
          'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships'
          '+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
          'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.'
          'wordprocessingml.header+xml"/></Types>')
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_RELS = ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
         f'relationships"><Relationship Id="rId1" Type="{_REL}/%s" Target="%s"/></Relationships>')


def docx(body: str, header: str = "") -> bytes:
    """A minimal valid .docx (fixed timestamps: same bytes every time)."""
    def part(tag: str, inner: str) -> str:
        return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{tag} xmlns:w="{NS}" xmlns:r="{_REL}">'
                f"{inner}</w:{tag}>")
    sect = '<w:sectPr><w:headerReference w:type="default" r:id="rId1"/></w:sectPr>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, t in (("[Content_Types].xml", _TYPES), ("_rels/.rels", _RELS % ("officeDocument", "word/document.xml")),
                     ("word/document.xml", part("document", f"<w:body>{body}{sect}</w:body>")),
                     ("word/_rels/document.xml.rels", _RELS % ("header", "header1.xml")),
                     ("word/header1.xml", part("hdr", header or p("Header")))):
            z.writestr(zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0)), t)
    return buf.getvalue()


def run(t: str, props: str = "") -> str:
    return f'<w:r>{f"<w:rPr>{props}</w:rPr>" if props else ""}<w:t xml:space="preserve">{escape(t)}</w:t></w:r>'


def p(*parts: str, ppr: str = "") -> str:
    return "<w:p>" + (f"<w:pPr>{ppr}</w:pPr>" if ppr else "") + "".join(
        x if x.startswith("<") else run(x) for x in parts) + "</w:p>"


B = "<w:b/>"


def _root(path: Path, name: str = "word/document.xml") -> ET.Element:
    with zipfile.ZipFile(path) as z:
        data = z.read(name)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ValueError("DTD in a docx part")
    return ET.fromstring(data)  # noqa: S314 - size-bounded snapshot, DTDs refused above


def _on(r: ET.Element, tag: str) -> bool:
    e = r.find(f"{W}rPr/{W}{tag}")
    return e is not None and e.get(f"{W}val", "1") not in ("0", "false")


def _segments(para: ET.Element) -> list[tuple[str, bool]]:
    """[(text, bold)] with equal neighbours merged, so any way of splitting runs is accepted."""
    out: list[tuple[str, bool]] = []
    for r in para.iter(f"{W}r"):
        t = "".join((x.text or "") if x.tag == f"{W}t" else "\t" if x.tag == f"{W}tab" else " " for x in r
                    if x.tag in (f"{W}t", f"{W}tab", f"{W}br"))
        if t and out and out[-1][1] == _on(r, "b"):
            out[-1] = (out[-1][0] + t, out[-1][1])
        elif t:
            out.append((t, _on(r, "b")))
    return out


def _paras(root: ET.Element) -> list[list[tuple[str, bool]]]:
    return [_segments(x) for x in root.iter(f"{W}p")]


def _sane(root: ET.Element, max_nodes: int = 20_000, max_depth: int = 60) -> bool:
    """Bounded size and nesting: the checks walk paragraphs inside paragraphs (audit S9-A-3)."""
    level, n, depth = [root], 0, 0
    while level:
        n, depth = n + len(level), depth + 1
        if n > max_nodes or depth > max_depth:
            return False
        level = [k for e in level for k in e]
    return True


def _load(c: Ctx, name: str = "word/document.xml") -> tuple[ET.Element | None, CheckResult]:
    label = "opens_" + name.rsplit("/", 1)[-1]
    try:
        with zipfile.ZipFile(c.path) as z:
            missing = {"[Content_Types].xml", "_rels/.rels", "word/document.xml", "word/header1.xml",
                       "word/_rels/document.xml.rels"} - set(z.namelist())
        root = _root(c.path, name)
        if not _sane(root):
            return None, cr(label, "integrity", False, "far more elements or nesting than any real answer")
        return root, cr(label, "integrity", not missing, f"missing parts {missing}")
    except Exception as e:  # noqa: BLE001 - any unreadable output is a failed check, never a crash
        return None, cr(label, "integrity", False, type(e).__name__)


def _rewrite(src: Path, dst: Path, parts: dict[str, bytes]) -> None:
    with zipfile.ZipFile(src) as a, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as b:
        for i in a.infolist():
            b.writestr(i, parts.get(i.filename, a.read(i.filename)))


# ---------------------------------------------------------------- D01 template with split runs
VALUES = {"CLIENT": "Baker & Sons <EU>", "DATE": "14 March 2026", "AMOUNT": "$1,250.00"}
_D01_BODY = "".join([
    p(run("Dear {{CLIENT}},")),
    p("We confirm the order of ", run("{{", B), run("DA", B), run("TE}}", B), " for ", "{{AMO", "UNT}}", "."),
    p(run("Important:", B), " {{CLIENT}} pays ", "{", "{AMOUNT}", "} within 30 days; {{AMOUNT}} is net."),
    "<w:tbl><w:tr><w:tc>" + p("Total") + "</w:tc><w:tc>" + p("{{AMOUNT", "}}") + "</w:tc></w:tr></w:tbl>",
    p("Signed: {{SIGNATURE}}")])
_D01_HEAD = p("Offer for {{CLI", "ENT}}")


def _d01_build(d: Path) -> None:
    (d / "in.docx").write_bytes(docx(_D01_BODY, _D01_HEAD))
    (d / "values.json").write_text(json.dumps(VALUES, indent=1), encoding="utf-8")


_C, _D, _A = VALUES["CLIENT"], VALUES["DATE"], VALUES["AMOUNT"]
_D01_WANT = {"greeting": [(f"Dear {_C},", False)],
             "split_placeholders_keep_bold": [("We confirm the order of ", False), (_D, True), (f" for {_A}.", False)],
             "repeated_and_split": [("Important:", True), (f" {_C} pays {_A} within 30 days; {_A} is net.", False)],
             "table_label": [("Total", False)], "table_value": [(_A, False)],
             "unknown_placeholder_left_alone": [("Signed: {{SIGNATURE}}", False)]}


def _header_shown(root: ET.Element | None) -> CheckResult:
    """The page set-up still points to the header (its text alone would not be printed)."""
    n = len(list(root.iter(f"{W}headerReference"))) if root is not None else 0
    return cr("header_still_used", "values", n == 1, n)


def _d01_check(c: Ctx) -> list[CheckResult]:
    root, a = _load(c)
    head, b = _load(c, "word/header1.xml")
    got = _paras(root) if root is not None else []
    res = [a, b, cr("same_number_of_paragraphs", "integrity", len(got) == len(_D01_WANT), len(got))]
    for i, (n, want) in enumerate(_D01_WANT.items()):
        res.append(cr(n, "values", i < len(got) and got[i] == want, got[i] if i < len(got) else "missing"))
    h = _paras(head) if head is not None else []
    cells = [_paras(x) for x in root.iter(f"{W}tc")] if root is not None else []
    res.append(cr("table_kept", "values", cells == [[[("Total", False)]], [[(_A, False)]]], cells))
    return [*res, _header_shown(root), cr("header_filled", "values", h == [[(f"Offer for {_C}", False)]], h)]


def _fill(root: ET.Element, first_only: bool) -> bytes:
    """Reference: replace on the paragraph's joined text, writing into the run where the placeholder starts."""
    for para in root.iter(f"{W}p"):
        ts = list(para.iter(f"{W}t"))
        for k, v in VALUES.items():
            key = "{{" + k + "}}"
            if first_only:  # naive: looks at one run at a time
                for t in ts:
                    t.text = (t.text or "").replace(key, v)
                continue
            while key in (full := "".join(t.text or "" for t in ts)):
                s, pos = full.index(key), 0
                for t in ts:
                    x = t.text or ""
                    lo, hi = max(s - pos, 0), min(s + len(key) - pos, len(x))
                    if lo < hi:
                        t.text = x[:lo] + (v if pos <= s < pos + len(x) else "") + x[hi:]
                    pos += len(x)
    return bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))


def _d01(naive: bool) -> Solve:
    def f(d: Path) -> None:
        src = d / "in.docx"
        parts = {"word/document.xml": _fill(_root(src), naive)}
        if not naive:
            parts["word/header1.xml"] = _fill(_root(src, "word/header1.xml"), False)
        _rewrite(src, d / "out.docx", parts)
    return f


def _d01_alt(d: Path) -> None:
    """Another correct way: every paragraph rebuilt with one run per formatting."""
    body = "".join([p(*(run(t, B if b else "") for t, b in w)) for w in list(_D01_WANT.values())[:3]])
    body += ("<w:tbl><w:tr><w:tc>" + p("Total") + "</w:tc><w:tc>" + p(run(_A)) + "</w:tc></w:tr></w:tbl>"
             + p(run("Signed: {{SIGN"), run("ATURE}}")))
    (d / "out.docx").write_bytes(docx(body, p(run(f"Offer for {_C}"))))


# ---------------------------------------------------------------- D02 PDF text extraction
def pdf(pages: list[list[tuple[int, int, str]]]) -> bytes:
    """A small valid PDF: compressed content, text drawn in the given order at (x, y), words split by kerning."""
    def lit(s: str) -> str:
        return "(" + re.sub(r"([\\()])", r"\\\1", s) + ")"

    def show(s: str) -> str:
        cut = max(1, len(s) // 2) if len(s) > 3 and s[len(s) // 2 - 1] != " " and s[len(s) // 2] != " " else 0
        return f"[{lit(s[:cut])} -18 {lit(s[cut:])}] TJ" if cut else f"{lit(s)} Tj"
    n = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Count {n} /Kids [{kids}] >>",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    raw = [o.encode() for o in objs]
    for i, page in enumerate(pages):
        body = zlib.compress("\n".join(f"BT /F1 10 Tf 1 0 0 1 {x} {y} Tm {show(t)} ET" for x, y, t in page).encode())
        raw.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {5 + 2 * i} 0 R >>").encode())
        raw.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(body) + body + b"\nendstream")
    out, offs = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n", []
    for i, o in enumerate(raw, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(raw) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(raw) + 1, x)


_D02_PAGES = [
    [(50, 60, "Carried forward"), (480, 60, "1,335.50"), (50, 780, "INVOICE"), (400, 780, "No. INV-2041"),
     (400, 765, "Date: 09/03/2026"), (50, 740, "All dates are DD/MM/YYYY. Amounts in EUR."),
     (480, 700, "Amount"), (50, 700, "Description"), (400, 700, "Qty"),
     (50, 660, "Docking station (refurbished)"), (400, 660, "3"), (480, 660, "285.50"),
     (480, 680, "1,050.00"), (400, 680, "10"), (50, 680, "Monitor arm, dual")],
    [(50, 780, "Brought forward"), (480, 780, "1,335.50"), (480, 740, "(45.00)"), (50, 740, "Credit: late delivery"),
     (400, 740, "1"), (50, 760, "On-site setup"), (480, 760, "120.00"), (400, 760, "2"),
     (50, 700, "Total due"), (480, 700, "1,410.50"), (50, 680, "Due date: 08/04/2026")]]
_D02_WANT: dict[str, Any] = {
    "invoice": "INV-2041", "date": "2026-03-09", "due_date": "2026-04-08", "total": 1410.5, "lines": [
        {"description": "Monitor arm, dual", "qty": 10, "amount": 1050.0},
        {"description": "Docking station (refurbished)", "qty": 3, "amount": 285.5},
        {"description": "On-site setup", "qty": 2, "amount": 120.0},
        {"description": "Credit: late delivery", "qty": 1, "amount": -45.0}]}


def _pdf_rows(data: bytes) -> list[list[str]]:
    """Rows of the page from top to bottom, cells from left to right."""
    rows: list[list[str]] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
        cells = []
        for x, y, op in re.findall(r"1 0 0 1 (\d+) (\d+) Tm (.*?) ET", zlib.decompress(m[1]).decode()):
            txt = "".join(re.sub(r"\\(.)", r"\1", s) for s in re.findall(r"\(((?:\\.|[^\\()])*)\)", op))
            cells.append((-int(y), int(x), txt))
        for yy in sorted({c[0] for c in cells}):
            rows.append([t for y, _, t in sorted(cells) if y == yy])
    return rows


def _d02_solve(d: Path) -> None:
    rows = _pdf_rows((d / "in.pdf").read_bytes())
    flat = "\n".join(" ".join(r) for r in rows)

    def num(s: str) -> float:
        v = float(s.strip("()").replace(",", ""))
        return -v if s.startswith("(") else v

    def iso(label: str) -> str:
        m = re.search(label + r": (\d\d)/(\d\d)/(\d{4})", flat)
        assert m
        return f"{m[3]}-{m[2]}-{m[1]}"
    inv = re.search(r"No\. (\S+)", flat)
    total = re.search(r"Total due (\S+)", flat)
    assert inv and total
    dump("out.json", {"invoice": inv[1], "date": iso("Date"), "due_date": iso("Due date"), "total": num(total[1]),
                      "lines": [{"description": r[0], "qty": int(r[1]), "amount": num(r[2])} for r in rows
                                if len(r) == 3 and r[1].isdigit()]})(d)


def _d02_check(c: Ctx) -> list[CheckResult]:
    d, ok = json_of(c)
    d = d if isinstance(d, dict) else {}
    want = _D02_WANT
    lines = [x for x in d.get("lines") or [] if isinstance(x, dict)] if isinstance(d.get("lines"), list) else []
    res = [ok, cr("exactly_the_given_keys", "values", set(d) == set(want), sorted(d)[:9]),
           *(cr(k, "values", d.get(k) == want[k], d.get(k)) for k in ("invoice", "date", "due_date")),
           cr("total", "values", same_num(d.get("total"), want["total"]), d.get("total")),
           cr("only_the_real_lines", "values", len(lines) == 4, len(lines)),
           cr("lines_in_printed_order", "values", [x.get("description") for x in lines] ==
              [x["description"] for x in want["lines"]], [x.get("description") for x in lines])]
    for w in want["lines"]:
        g: dict[str, Any] = next((x for x in lines if x.get("description") == w["description"]), {})
        res.append(cr("line_" + w["description"].split()[0].strip(":,").lower(), "values",
                      same_num(g.get("qty"), w["qty"]) and same_num(g.get("amount"), w["amount"]), g))
    return res


_D02_NAIVE = {**_D02_WANT, "date": "2026-09-03", "due_date": "2026-08-04", "lines": [
    {**_D02_WANT["lines"][1]}, {**_D02_WANT["lines"][0]}, {**_D02_WANT["lines"][3], "amount": 45.0},
    {**_D02_WANT["lines"][2]}]}

# ---------------------------------------------------------------- D03 accept tracked changes
_AT = 'w:id="1" w:author="A" w:date="2026-01-01T00:00:00Z"'


def _ins(x: str) -> str:
    return f"<w:ins {_AT}>{x}</w:ins>"


def _del(t: str) -> str:
    return f'<w:del {_AT}><w:r><w:delText xml:space="preserve">{escape(t)}</w:delText></w:r></w:del>'


def _tr(*cells: str, prop: str = "") -> str:
    return "<w:tr>" + (f"<w:trPr>{prop}</w:trPr>" if prop else "") + "".join(
        f"<w:tc>{p(c)}</w:tc>" for c in cells) + "</w:tr>"


_D03_BODY = "".join([
    p("The term is ", _del("twelve"), _ins(run("twenty-four", B)), " months."),
    p("Clause 2 applies", ppr=f"<w:rPr><w:del {_AT}/></w:rPr>"), p(" to all sites."),
    p(f"<w:moveFrom {_AT}>{run('Moved sentence.')}</w:moveFrom>", "Clause 3."),
    p("Clause 4. ", f"<w:moveTo {_AT}>{run('Moved sentence.')}</w:moveTo>"),
    p(f"<w:r><w:rPr><w:b/><w:rPrChange {_AT}><w:rPr/></w:rPrChange></w:rPr>"
      "<w:t>Governing law: Ireland</w:t></w:r>"),
    "<w:tbl>" + _tr("Fee", "100") + _tr("Old fee", "80", prop=f"<w:del {_AT}/>")
    + _tr("New fee", "120", prop=f"<w:ins {_AT}/>") + "</w:tbl>",
    p("End.")])
_D03_WANT = {"insert_and_delete": [("The term is ", False), ("twenty-four", True), (" months.", False)],
             "deleted_paragraph_mark_joins": [("Clause 2 applies to all sites.", False)],
             "move_source_gone": [("Clause 3.", False)], "move_target_kept": [("Clause 4. Moved sentence.", False)],
             "new_formatting_kept": [("Governing law: Ireland", True)]}
_TRACK = ("ins", "del", "moveFrom", "moveTo", "rPrChange", "pPrChange", "delText", "moveFromRangeStart",
          "moveToRangeStart")


def _d03_check(c: Ctx) -> list[CheckResult]:
    root, a = _load(c)
    if root is None:
        return [a, *(cr(n, "values", False, "unreadable") for n in _D03_WANT)]
    left = sorted({e.tag.removeprefix(W) for e in root.iter() if e.tag.removeprefix(W) in _TRACK})
    body = root.find(f"{W}body")
    got = [_segments(x) for x in (body if body is not None else []) if x.tag == f"{W}p"]
    rows = [["".join(t for t, _ in _segments(x)) for x in tr.iter(f"{W}tc")] for tr in root.iter(f"{W}tr")]
    res = [a, cr("no_tracked_markup_left", "values", not left, left)]
    res += [cr(n, "values", w in got, got) for n, w in _D03_WANT.items()]
    head, b = _load(c, "word/header1.xml")
    h = ["".join(t for t, _ in x) for x in _paras(head)] if head is not None else []
    return [*res, b, _header_shown(root), cr("header_kept", "values", h == ["Header"], h),
            cr("deleted_row_gone_inserted_row_kept", "values", rows == [["Fee", "100"], ["New fee", "120"]],
                     rows),
            cr("nothing_else_changed", "values", len(got) == 6 and got[-1] == [("End.", False)]
               and [x for x in got if x in _D03_WANT.values()] == [x for x in _D03_WANT.values() if x in got],
               len(got))]


def _accept(root: ET.Element, full: bool) -> None:
    for parent in list(root.iter()):
        for ch in list(parent):
            tag = ch.tag.removeprefix(W)
            if tag == "tr" and full and ch.find(f"{W}trPr/{W}del") is not None:
                parent.remove(ch)
            elif tag in ("del", "moveFrom") and len(ch) or tag == "rPrChange":
                parent.remove(ch)
            elif tag in ("ins", "moveTo") and len(ch):
                i = list(parent).index(ch)
                parent.remove(ch)
                for k, x in enumerate(list(ch)):
                    parent.insert(i + k, x)
    if full:
        body = root.find(f"{W}body")
        assert body is not None
        for para in list(body):
            if para.find(f"{W}pPr/{W}rPr/{W}del") is not None:
                nxt = list(body)[list(body).index(para) + 1]
                for x in list(nxt):
                    para.append(x)
                body.remove(nxt)
    for parent in list(root.iter()):
        for ch in list(parent):
            if ch.tag in (f"{W}ins", f"{W}del"):
                parent.remove(ch)


def _d03(full: bool) -> Solve:
    def f(d: Path) -> None:
        root = _root(d / "in.docx")
        _accept(root, full)
        _rewrite(d / "in.docx", d / "out.docx", {"word/document.xml": ET.tostring(root, encoding="utf-8")})
    return f


def _d03_alt(d: Path) -> None:
    paras = [p(*(run(t, B if b else "") for t, b in w)) for w in _D03_WANT.values()]
    (d / "out.docx").write_bytes(docx("".join(paras) + "<w:tbl>" + _tr("Fee", "100") + _tr("New fee", "120")
                                      + "</w:tbl>" + p("End.")))


# ---------------------------------------------------------------- D04 merged table to CSV
def _tc(t: str, prop: str = "") -> str:
    return "<w:tc>" + (f"<w:tcPr>{prop}</w:tcPr>" if prop else "") + "".join(p(x) for x in t.split("|")) + "</w:tc>"


_VS, _VC, _G2 = '<w:vMerge w:val="restart"/>', "<w:vMerge/>", '<w:gridSpan w:val="2"/>'
_D04_BODY = (p("Contacts") + "<w:tbl>" + _tr("Name", "Phone") + _tr("Ann", "100") + "</w:tbl>" + p("Prices") + "<w:tbl>"
             + "<w:tr>" + _tc("Region", _VS) + _tc("2025", _G2) + _tc("Note", _VS) + "</w:tr>"
             + "<w:tr>" + _tc("", _VC) + _tc("Q1") + _tc("Q2") + _tc("", _VC) + "</w:tr>"
             + "<w:tr>" + _tc("North", _VS) + _tc("1,200") + _tc("1,350") + _tc('Said "firm"') + "</w:tr>"
             + "<w:tr>" + _tc("", _VC) + _tc("80", _G2) + _tc("flat fee,|both quarters") + "</w:tr>"
             + "<w:tr>" + _tc("South") + _tc("") + _tc("910") + _tc("") + "</w:tr></w:tbl>")
_D04_WANT = [["Region", "2025", "2025", "Note"], ["Region", "Q1", "Q2", "Note"],
             ["North", "1,200", "1,350", 'Said "firm"'], ["North", "80", "80", "flat fee, both quarters"],
             ["South", "", "910", ""]]


def _csv_out(rows: list[list[str]], quoting: Any = csv.QUOTE_MINIMAL, end: str = "\r\n") -> Solve:
    buf = io.StringIO()
    csv.writer(buf, quoting=quoting, lineterminator=end).writerows(rows)
    return put({"out.csv": buf.getvalue()})


def _d04(expand: bool) -> Solve:
    def f(d: Path) -> None:
        tbl = list(_root(d / "in.docx").iter(f"{W}tbl"))[1]
        rows: list[list[str]] = []
        for tr in tbl.iter(f"{W}tr"):
            row: list[str] = []
            for tc in tr.iter(f"{W}tc"):
                t = " ".join("".join(s for s, _ in _segments(x)) for x in tc.iter(f"{W}p"))
                span, vm = tc.find(f"{W}tcPr/{W}gridSpan"), tc.find(f"{W}tcPr/{W}vMerge")
                if expand and vm is not None and vm.get(f"{W}val") != "restart":
                    t = rows[-1][len(row)]
                row += [t] * (int(span.get(f"{W}val", "1")) if expand and span is not None else 1)
            rows.append(row)
        _csv_out(rows)(d)
    return f


def _d04_check(c: Ctx) -> list[CheckResult]:
    t = text_of(c)
    rows = csv_of(t)
    names = ("two_level_header_top", "two_level_header_second", "quotes_and_commas", "merged_both_ways", "empty_cells")
    return [cr("is_text", "integrity", t is not None), cr("right_table_right_shape", "values",
                                                          [len(r) for r in rows] == [4] * 5, [len(r) for r in rows]),
            *(cr(n, "values", i < len(rows) and rows[i] == w, rows[i] if i < len(rows) else "missing")
              for i, (n, w) in enumerate(zip(names, _D04_WANT, strict=True)))]


_F = ("integrity", "values")
DOCS = [
    Task("D01_fill_template", "Fill a Word template with split placeholders",
         "in.docx is a letter template. Replace each placeholder {{NAME}} that has a value in values.json with that "
         "value, everywhere in the document (body, tables, header). Word may have split a placeholder over several "
         "runs. Leave placeholders without a value as they are, and keep all other text and all formatting."
         + SAVE.format(out="out.docx"), _F, ("edit", "tables"), _d01_build, _d01_check, _d01(False),
         ("in.docx", "values.json"), "out.docx"),
    Task("D02_pdf_invoice", "Extract an invoice from a PDF",
         "Extract the invoice in in.pdf to JSON with exactly these keys: invoice (number as printed), date and "
         "due_date (YYYY-MM-DD), total (number), lines (list of objects with description, qty, amount as numbers; "
         "in the order printed on the page from top to bottom; amounts in parentheses are negative; carried/brought "
         "forward rows are not lines)." + SAVE.format(out="out.json"), _F, ("extract", "tables"),
         put({"in.pdf": pdf(_D02_PAGES)}), _d02_check, _d02_solve, ("in.pdf",), "out.json"),
    Task("D03_accept_changes", "Accept all tracked changes",
         "Accept every tracked change in in.docx (insertions, deletions, moves, formatting changes, deleted "
         "paragraph marks, inserted and deleted table rows), exactly as Word's 'Accept All Changes' does. The result "
         "must contain no tracked-change markup and is otherwise unchanged." + SAVE.format(out="out.docx"), _F,
         ("edit", "tracked_changes"), put({"in.docx": docx(_D03_BODY)}), _d03_check, _d03(True), ("in.docx",),
         "out.docx"),
    Task("D04_table_to_csv", "Word table with merged cells to CSV",
         "Convert the table under the heading 'Prices' in in.docx to CSV (comma-separated, UTF-8). Repeat the text of "
         "a merged cell in every row and column it covers, so all rows have 4 fields. Join several paragraphs in one "
         "cell with a single space. Keep numbers exactly as printed." + SAVE.format(out="out.csv"), _F,
         ("extract", "tables"), put({"in.docx": docx(_D04_BODY)}), _d04_check, _d04(True), ("in.docx",), "out.csv"),
]
NAIVE: dict[str, Solve] = {"D01_fill_template": _d01(True), "D02_pdf_invoice": dump("out.json", _D02_NAIVE),
                           "D03_accept_changes": _d03(False), "D04_table_to_csv": _d04(False)}
ALT: dict[str, Solve] = {"D01_fill_template": _d01_alt, "D03_accept_changes": _d03_alt,
                         "D02_pdf_invoice": dump("out.json", dict(reversed(_D02_WANT.items())), None),
                         "D04_table_to_csv": _csv_out(_D04_WANT, csv.QUOTE_ALL, "\n")}
UNTOUCHED: dict[str, Solve] = {
    "D01_fill_template": put({"out.docx": docx(_D01_BODY, _D01_HEAD)}), "D02_pdf_invoice": put({"out.json": "{}"}),
    "D03_accept_changes": put({"out.docx": docx(_D03_BODY)}), "D04_table_to_csv": put({"out.csv": "\n"})}
