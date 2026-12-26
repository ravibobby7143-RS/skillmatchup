"""The forms of an English word, spelled out: "making" is "make", "copies" is "copy", but "notes" is never "not" and
"letter" is never "let". Endings that make another word (-ion, -er, -ment) count only for the words in `_FAMILIES`."""

from __future__ import annotations

import functools
import re

# words that only look like a plural, an -ing or an -ed form of another one
_AS_IT_IS = frozenset(
    "news ios aws sas dns cms sms tls https gas canvas pandas windows kubernetes postgres jenkins analytics physics "
    "mathematics economics series always less does goes meeting accounting marketing setting spring string king ring "
    "during evening morning wedding nothing something everything thing housing banking clothing meaning landing "
    "bing wing need feed speed seed indeed exceed proceed succeed united limited advanced hundred red bed shed".split())
# the only -s of these is their own: "analysis", "status"; but "apis" and "gpus" are plurals
_ONE = re.compile(r"(?:ss|[sx]is|(?:tenn|red|ir|debr|tetr|par)is|(?<![cgt]p)(?<!men)us)$")
_FAMILIES = [f.split() for f in """
analyze analyse analysis analyses analyzer
animate animation
annotate annotation annotator
anonymize anonymization anonymizer
audit auditor
authenticate authentication
authorize authorization
automate automation
build built builder
calculate calculation calculator
categorize categorization
classify classification classifier
clean cleaner cleanup
compile compiler compilation
compress compression compressor
configure configuration config
convert converter conversion
crawl crawler
create creation creator
debug debugger
deploy deployment
design designer
detect detection detector
develop development developer
document documentation
edit editor
embed embedded embedding
encrypt encryption
evaluate evaluation evaluator
extract extraction extractor
format formatter
generate generation generator
illustrate illustration illustrator
index indices
install installation installer
integrate integration
lint linter
localize localization
make made maker
manage management manager
matrix matrices
migrate migration
negotiate negotiation
normalize normalization
optimize optimization optimizer
parse parser
pay paid payment
person people
plan planner
predict prediction
recommend recommendation
reconcile reconciliation
remind reminder
research researcher
review reviewer
run ran runner
schedule scheduler
schema schemata
scrape scraper
segment segmentation
sell sold seller
send sent sender
simulate simulation simulator
split splitter
summarize summary summarization summarizer
test tester
track tracker
train trainer
transcribe transcription transcript transcriber
transform transformation transformer
translate translation translator
validate validation validator
visualize visualization visualizer
write wrote written writer
""".strip().splitlines()]
_FAMILY = {w: tuple(f) for f in _FAMILIES for w in f}
_SHORT = re.compile(r"[^aeiou]*[aeiou][^aeiouwxy]")  # one short syllable: "planning" but "making"


def known(word: str) -> bool:
    return word in _FAMILY


def bases(word: str) -> frozenset[str]:
    """The word, and what it can be a form of. Some are no words ("extracte"); those are found in no text."""
    w = word.lower()
    out = {w}
    if not (w.isascii() and w.isalpha()) or w in _AS_IT_IS or w in _FAMILY:
        return frozenset(out)
    if w.endswith("s") and len(w) > 2 and not _ONE.search(w):
        out.add(w[:-1])
        if w.endswith("ies") and len(w) > 4:
            out.add(w[:-3] + "y")
        elif re.search(r"(?:s|x|z|ch|sh|o)es$", w):
            out.add(w[:-2])
    for plain in tuple(out):  # also "meetings", "recordings"
        end = next((e for e in ("ing", "ed") if plain.endswith(e)), "")
        rest = plain[:len(plain) - len(end)]
        if plain.endswith("eed") and plain not in _AS_IT_IS:
            out.add(plain[:-1])  # agreed
        if not end or plain in _AS_IT_IS or len(rest) < 2 or rest.endswith("e") and end == "ed" or not re.search(
                "[aeiouy]", rest):
            continue
        if rest[-1] == rest[-2] and rest[-1] not in "aeiousfdz":
            out |= {rest[:-1], rest} if rest[-1] == "l" else {rest[:-1]}
        elif rest.endswith("dd") and len(rest) > 3:  # embedding; "adding" is "add"
            out |= {rest, rest[:-1]}
        elif rest.endswith("i"):
            out.add(rest[:-1] + "y")
        elif _SHORT.fullmatch(rest):
            out.add(rest + "e")
        else:
            out |= {rest, rest + "e"}
    return frozenset(x for x in out if len(x) > 1)


def _inflect(b: str) -> set[str]:
    if b in _AS_IT_IS:
        return {b, b + "s"} if b.endswith(("ing", "ed")) else {b}
    out = {b, b + ("es" if re.search(r"(?:s|x|z|ch|sh)$", b) else "s")}
    if len(b) < 3:
        return out
    if b.endswith("o"):
        out.add(b + "es")
    if re.search(r"[^aeiou]y$", b):
        out |= {b[:-1] + "ies", b[:-1] + "ied", b + "ing"}
        return (out - {b + "s"}) | {b}
    if b.endswith("e") and not b.endswith("ee"):
        return out | {b[:-1] + "ing", b + "d"}
    if re.search(r"[^aeiou][aeiou][^aeiouwxy]$", b):
        out |= {b + b[-1] + "ing", b + b[-1] + "ed"}
    if not _SHORT.fullmatch(b):  # "caring" is no form of "car"
        out |= {b + "ing", b + "ed"}
    return out


def _british(words: set[str]) -> set[str]:
    return words | {re.sub(r"iz(?=e|ing|ation)", "is", w) for w in words if len(w) > 6}


@functools.lru_cache(maxsize=4096)
def forms(word: str) -> frozenset[str]:
    """Every form in which the word counts."""
    w = word.lower()
    if not (w.isascii() and w.isalpha()) or len(w) < 2:
        return frozenset({w})
    roots = set(bases(w))
    roots |= {re.sub(r"is(?=e$|er$|ation$)", "iz", r) for r in roots if len(r) > 5}
    for r in tuple(roots):
        roots |= set(_FAMILY.get(r, ()))
    itself = {r for r in roots if r in _AS_IT_IS}
    if len(bases(w)) > 1 and w.endswith(("s", "ing", "ed")):
        roots.discard(w)  # "notes" is a form itself, there is no "noteses"
    made: set[str] = {w, w + "s"} if w.endswith("ing") else {w}  # listings
    for r in roots:
        made |= _inflect(r)
    return frozenset(_british({m for m in made if m in (w, w + "s") or m in itself or m not in _AS_IT_IS}))


def _whole(found: set[str] | frozenset[str]) -> str:
    return rf"(?<![^\W\d_])(?:{'|'.join(sorted(found, key=lambda f: (-len(f), f)))})(?![^\W\d_]|[+#])"


def singular_or_plural(word: str) -> str:
    """For a topic you watch: "queries" and "query", but "running" is not "run", which every skill says."""
    w = word.lower()
    if not (w.isascii() and w.isalpha()):
        return re.escape(word)
    one = {w} if not w.endswith("s") else {b for b in bases(w) if not w.endswith(("ings", "eds")) or b + "s" == w}
    return _whole({w} | {f for b in one for f in _inflect(b) if f == b or f.endswith("s")})


@functools.lru_cache(maxsize=4096)
def pattern(word: str) -> str:
    """A regular expression for the word in any of its forms, as a whole word: "go" is not in "good"."""
    if not word.isascii():  # no blanks between words in every language
        return re.escape(word)
    if word.lower() == "setup":
        return _whole({"setups?", "set(?:s|ting)?[- ]up"})
    if word.isalpha():
        found_forms = forms(word)
        return _whole(found_forms | {f"e-{f[1:]}" for f in found_forms if f.startswith("email")})
    if re.search("[a-z]", word, re.I):  # "a/b", "10-k" and "node.js": also without the sign, but not "to do"
        found = re.sub(r"(?<=\w)(?:\\-|\\\.|/|_)(?=\w)", r"[-._/]?", re.escape(word)) + "s?"
    else:
        found = re.escape(word)
    return rf"(?<![^\W\d_])(?:{found})(?![^\W\d_]|[+#])"
