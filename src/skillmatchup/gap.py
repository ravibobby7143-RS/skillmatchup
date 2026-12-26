"""Capability gap check: COVERED / PARTIAL / MISSING per capability, before any replace."""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import wordforms

COVERED, PARTIAL, MISSING = "COVERED", "PARTIAL", "MISSING"


@dataclass(frozen=True)
class Capability:
    id: str
    required: bool
    patterns: tuple[str, ...]


@dataclass(frozen=True)
class Weak:
    """A word that belongs to the topic only in its context (P14.2): "testing" is software work in `api-testing` and
    audit work in `sox-testing`. A sign in the name decides first, then a word of another field in the name, then the
    description. Where no description is known (a search index) the word alone counts."""
    word: str
    sign: str  # in the name or the description: it is about this topic
    other: str  # in the name: it is about something else

    def fits(self, name: str, about: str | None) -> bool:
        def has(pattern: str, text: str) -> bool:
            return bool(re.search(pattern, text, re.I))
        return has(self.word, name) and (has(self.sign, name) or not has(self.other, name) and (
            about is None or has(self.sign, about)))


def words(name: str) -> str:
    """A name word by word: `code_review`, `codeReview` and `code-review` are one name (P14.2)."""
    return " ".join(re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z0-9])(?=[A-Z][a-z])|_", " ", name).split())


@dataclass(frozen=True)
class Category:
    id: str
    queries: tuple[str, ...]
    relevance: tuple[str, ...]  # a hit must match one of these in name/description
    capabilities: tuple[Capability, ...]
    weak: Weak | None = None


def _c(id_: str, req: bool, *pats: str) -> Capability:
    return Capability(id_, req, pats)


CATEGORIES: dict[str, Category] = {
    "excel": Category("excel", ("excel", "xlsx", "spreadsheet"), (r"\bexcel\b", r"xlsx", r"spreadsheet"), (
        _c("read_write_xlsx", True, r"\bopenpyxl\b", r"\.xlsx\b", r"\bworkbook\b"),
        _c("formulas", True, r"\bformulas?\b", r"=SUM\(", r"\bSUMIF"),
        _c("preserve_existing", True, r"\bpreserv", r"existing (formulas|formatting|template)", r"keep_vba",
           r"do not (overwrite|hardcode)", r"\btemplate"),
        _c("formatting", True, r"number_format", r"\bformatting\b", r"\bfont\b", r"\bbold\b", r"\bstyles?\b"),
        _c("charts", False, r"\bcharts?\b", r"BarChart|LineChart"),
        _c("recalc", False, r"\brecalc", r"libreoffice", r"recalculat"),
        _c("csv_tsv", False, r"\bcsv\b", r"\btsv\b"),
        _c("data_validation_cf", False, r"data validation", r"conditional format"),
    )),
    "docs": Category("docs", ("pdf", "docx", "word document"),
                     (r"\bpdfs?\b|\bdocx\b|word.?doc",), (
        _c("extract", True, r"\bextract", r"\bread(ing)?\b", r"\bpars(e|ing)\b"),
        _c("edit", True, r"\bedit", r"\bmodif", r"\bfill", r"\breplac", r"\brotat", r"\bmerg"),
        _c("create", False, r"\bcreat", r"\bgenerat"),
        _c("tables", False, r"\btables?\b"),
        _c("tracked_changes", False, r"tracked changes?", r"\bredlin", r"w:ins|w:del"),
    )),
    "security": Category("security", ("security audit", "vulnerability", "secure code"),
                         (r"secur|vulnerab|pentest|threat|owasp|\bsast\b|secrets?.?scan",), (
        _c("find_vulns", True, r"vulnerab", r"\binjection\b", r"\bowasp\b", r"\bcwe\b"),
        _c("fix", True, r"\bfix", r"\bremediat", r"\bmitigat", r"\bpatch"),
        _c("dependencies", False, r"\bdependenc", r"\badvisor", r"\bcve\b"),
        _c("secrets", False, r"\bsecrets?\b", r"\bcredential", r"\bapi keys?\b"),
    )),
    "coding": Category("coding", ("code review", "refactor", "debugging", "testing"),
                       # not every "...-review" skill is about code (a contract or pipeline review is not)
                       (r"\bcod(e|ing)\b|refactor|debug|\btdd\b|test.?driven|pull.?request",), (
        _c("review", False, r"\breview"), _c("tests", True, r"\btests?\b"), _c("security", False, r"secur"),
        _c("implement", True, r"\bimplement", r"\bfix", r"\brefactor", r"\bwrit(e|ing)\b"),
        _c("edge_cases", False, r"edge.?cases?", r"\bboundar", r"\binvalid\b"),
    ), Weak(r"\btest(s|ing|ers?|ify|cases?|suites?)?\b",
            r"\b(code|coding|software|developers?|unit|e2e|end.to.end|integration|regression|smoke|load|mutation|contract|fuzz|"
            r"snapshot|qa|apis?|sdks?|cli|programs?|scripts?|"
            r"(web.?)?apps?|web|browser|frontend|backend|ui|playwright|cypress|selenium|jest|vitest|pytest|junit|mocks?|"
            r"bugs?|debug\w*|features?|refactor\w*|coverage|ci|tdd|test.driven|"
            r"(write|run|fix|failing|broken|flaky) tests?|test.?fix\w*|test (plans?|suites?|cases?|strateg\w+)|"
            r"python|javascript|typescript|golang|rust|swift|kotlin|java|csharp|cpp|perl|php|ruby|flutter|dart|react|vue)\b",
            r"\b(sox|audits?|auditing|controls?|compliance|itgc|a.?b|ad|ads|creative|trad(e|es|ing)|"
            r"hypothes[ie]s|statistical|usability|users?|blood|lab|medical|clinical|drugs?|food|water|soil|substantive|"
            r"impairment|stress|market)\b")),
    "memory": Category("memory", ("memory", "knowledge base", "notes"), (r"memor|knowledge|notes?",), (
        _c("persist", True, r"persist|store|save"), _c("recall", True, r"recall|retriev|search"),
    )),
    "finance": Category("finance", ("finance", "accounting", "reconciliation"),
                        (r"financ|\baccounting\b|reconcil|ledger|journal.?entr",), (
        _c("reconcile", True, r"reconcil"), _c("journal", False, r"journal entr"),
        _c("statements", False, r"balance sheet|income statement|p&l"),
        # SoX is an audio program too
    ), Weak(r"\bsox\b", r"\b(test(s|ing)?|audit\w*|controls?|compliance|404|financ\w*|itgc)\b",
            r"\b(audio|sound|music|convert\w*)\b")),
    "trading": Category("trading", ("trading", "stock analysis", "backtesting"),
                        (r"\btrad(e|es|ing|er|ers)\b|trading|\bstocks?\b|backtest",), (
        _c("trade", True, r"\btrad(e|es|ing|er|ers)\b", r"\bstocks?\b", r"\bbacktest"),
        _c("risk", False, r"stop.?loss", r"position.?siz", r"\bdrawdown", r"risk management"),
        _c("analysis", False, r"technical analysis", r"\bindicators?\b", r"\brsi\b", r"moving average"),
        _c("backtest", False, r"\bbacktest"),
        _c("market_data", False, r"market data", r"\bohlcv?\b", r"\bprices?\b", r"\bquotes?\b"),
    )),
    # "crypto" in a name is as often cryptography: the text must be about coins (seen live: CTF and CryptoKit skills)
    "crypto": Category("crypto", ("crypto", "cryptocurrency", "defi"),
                       (r"crypto(?![ _-]?(graph|kit|logy))|bitcoin|\bbtc\b|ethereum|\bdefi\b|blockchain|\bweb3\b|"
                        r"solana",), (
        _c("coins", True, r"\bbitcoin", r"\bbtc\b", r"\bethereum\b", r"cryptocurrenc", r"\bdefi\b", r"\bon-?chain\b",
           r"\bblockchain", r"\bweb3\b", r"\bsolana\b", r"\bstablecoin", r"\baltcoin"),
        _c("market_data", False, r"market data", r"\bprices?\b", r"\bvolume\b", r"market cap"),
        _c("risk", False, r"\brisks?\b", r"\bscams?\b", r"\brug.?pull", r"stop.?loss"),
        _c("wallets", False, r"\bwallets?\b", r"\btransactions?\b"),
    )),
    "design": Category("design", ("frontend design", "ui design", "design system"), (r"design|\bui\b|frontend",), (
        _c("ui", True, r"\bui\b|interface|component"), _c("accessibility", False, r"accessib|wcag|a11y|contrast"),
        _c("tokens", False, r"design tokens?", r"css variables?", r"--[a-z]+-[a-z]+", r"\bpalette\b"),
        _c("html_css", False, r"\bhtml\b", r"\bcss\b"),
    )),
    "data": Category("data", ("data analysis", "sql", "csv analysis"), (r"\bdata\b|sql|analy",), (
        _c("sql", True, r"\bsql\b"), _c("viz", False, r"chart|plot|visuali"),
        _c("cleaning", False, r"\bclean", r"\bdedup", r"\bduplicat", r"\bnulls?\b|missing values?"),
    )),
    "automation": Category("automation", ("automation", "workflow", "browser automation"),
                           (r"automat|workflow|playwright|browser",), (
        _c("browser", False, r"browser|playwright|puppeteer"), _c("schedule", False, r"cron|schedul"),
        _c("steps", True, r"workflow|steps?|pipeline"),
    )),
}


CUSTOM = "custom:"
GOAL = "goal:"  # a one-time search with `find`: kept apart from the topics you watch
# words that say what to do, not what it is about: they never make a search hit relevant alone
_DO = frozenset("add automatically build change check clean convert create do easily edit extract file files fix "
                "generate handle improve keep learn make manage open organise organize prepare process quickly read "
                "run save set setup show start turn update use work write writing".split())
_FILL = frozenset("them they their into onto out via per all don does not no yes want wants wanted needs "
                  "needed using used able every each which while over from but there here these those "
                  "own helps helping way ways thing things then than up down off over again only etc "
                  "against between without within during before after through across under above around among "
                  "toward towards along behind below near since until upon".split())
_STOP = frozenset("a an and or the for of in on to with my me i skill skills agent agents claude better best new find "
                  "tool tools help that this from by using use about how do does did what which when where why who can "
                  "could should would will want need needs please make get is are be it its we us our you your me some "
                  "any good great something someone like more most very really just also at as if so".split())


def _terms(text: str) -> list[str]:
    out: list[str] = []
    for w in re.findall(r"[\w+#.-]+", text.lower()):
        w = w.strip(".-")
        if len(w) >= 2 and w not in _STOP and w not in out:
            out.append(w)
    return out[:6]


def category_id(text: str) -> str:
    """A built-in category name, or `custom:<text>` for any other interest. Raises ValueError on unusable text."""
    t = " ".join(text.removeprefix(CUSTOM).split())
    if t.lower() in CATEGORIES:
        return t.lower()
    if not t or len(t) > 80 or not all(c.isprintable() for c in t) or not _terms(t):
        raise ValueError("an interest is a category name or 1-80 printable characters with at least one real word, "
                         "e.g. \"kubernetes helm\"")
    return CUSTOM + t.lower()


def own_words(cid: str) -> bool:
    """A topic or a goal in the user's words, not a built-in category."""
    return cid.startswith((CUSTOM, GOAL))


def label(cid: str) -> str:
    return cid.removeprefix(CUSTOM).removeprefix(GOAL)


def core(terms: list[str]) -> list[str]:
    """The words that say what a goal is about: "extract tables from pdf" is about tables and pdf, but "change
    management", "machine learning" and "running coach" are names."""
    out = []
    for i, w in enumerate(terms):
        after = terms[i + 1] if i + 1 < len(terms) else ""
        if w in ("file", "files"):
            name = bool(_NAMED.search(after))
        elif w in _ALSO_NOUNS:
            name = not after or bool(_NAMED.search(after))
        elif w in _DO:
            name = False
        else:  # another form of such a verb says what to do only at the start: "extracting tables"
            verbs = wordforms.forms(w) & _DO
            name = bool(i or not verbs or verbs & _ALSO_NOUNS)
        out += [w] if name else []
    return out or terms


_ALSO_NOUNS = frozenset({"build", "change", "open", "process", "run", "work"})
_NAMED = re.compile(r"(?:ment|ion|ing|manager|converter|organi[sz]er|system|log|logs|process|pipeline|source)$")


def plain(word: str) -> str:
    """ "reviewing contracts" is watched as "review contracts": a topic counts every word that starts with its words."""
    known = [b for b in wordforms.bases(word) if b != word and word.startswith(b) and (b in _DO or wordforms.known(b))]
    return max(known, key=len) if word.endswith("ing") and known else word


def pattern(word: str) -> str:
    return r"(?<!\w)" + re.escape(word[:-1] if len(word) > 4 and word.endswith("s") else word)


MOST_WORDS = 10  # of a goal
_SUBJECTS = frozenset("skill skills agent agents claude tool tools".split())  # "create a skill"; see find._FRAME


def goal_terms(text: str) -> list[str]:
    """Every word of a goal that says something, also "R" and "C"; the caller tells when there are too many."""
    out: list[str] = []
    text = re.sub(r"['\u2019](?:s|t|re|ve|ll|d|m)\b", "", text.lower())
    text = re.sub(r"\bset(?:ting)?[- ]up\b", "setup", text)
    for w in re.findall(r"\ba/b\b|[\w+#.-]+", text):
        w = w.strip(".-")
        says = (len(w) > 1 or w.isalpha() and w not in "aist") and (w not in _STOP or w in _SUBJECTS)
        if says and w not in _FILL and w not in out:
            out.append(w)
    return out


def category(cid: str) -> Category:
    """The built-in category, or one derived from the user's own words: every word is a capability a candidate must
    show (COVERED / PARTIAL / MISSING in its SKILL.md), and a hit must contain at least one of them."""
    if cid in CATEGORIES:
        return CATEGORIES[cid]
    if cid.startswith(GOAL):
        terms = goal_terms(cid.removeprefix(GOAL))
        about = core(terms)
        return Category(cid, (" ".join(terms),), tuple(wordforms.pattern(w) for w in about),
                        tuple(Capability(w, w in about, (wordforms.pattern(w),)) for w in terms))
    if not cid.startswith(CUSTOM):
        raise KeyError(cid)
    text = category_id(cid).removeprefix(CUSTOM)
    terms = _terms(text)
    pats = [f"(?:{pattern(w)}|{wordforms.singular_or_plural(w)})" for w in terms]
    return Category(cid, (text,), tuple(pats), tuple(Capability(w, True, (p,)) for w, p in zip(terms, pats,
                                                                                               strict=True)))


@dataclass
class GapRow:
    capability: str
    required: bool
    status: str
    text_hits: int
    eval_pass: float | None


def check(category: str, skill_text: str, eval_pass_by_cap: dict[str, float] | None = None,
          required_override: set[str] | None = None) -> list[GapRow]:
    """Text evidence + eval evidence. Eval evidence (when present) dominates text claims:
    pass >= 0.8 COVERED, 0.5-0.8 PARTIAL, < 0.5 MISSING. Without evals: >=2 pattern hits COVERED,
    1 hit PARTIAL, 0 MISSING."""
    cat = _category(category)
    rows: list[GapRow] = []
    for cap in cat.capabilities:
        hits = sum(len(re.findall(p, skill_text, re.I)) for p in cap.patterns)
        ev = (eval_pass_by_cap or {}).get(cap.id)
        if ev is not None:
            status = COVERED if ev >= 0.8 else PARTIAL if ev >= 0.5 else MISSING
        else:
            status = COVERED if hits >= 2 else PARTIAL if hits == 1 else MISSING
        req = cap.required if required_override is None else cap.id in required_override
        rows.append(GapRow(cap.id, req, status, hits, ev))
    return rows


_category = category  # `check` has a parameter of the same name


def loses(rows: list[GapRow]) -> list[str]:
    """Required capabilities the candidate is MISSING -> it loses regardless of score."""
    return [r.capability for r in rows if r.required and r.status == MISSING]
