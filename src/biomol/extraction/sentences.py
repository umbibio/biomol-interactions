"""Numbered text and the find_sentence tool.

    sentences = split_sentences(text)
    numbered = number_sentences(sentences)       # "[1] ...\n[2] ..."  <- what the model reads
    parse_numbered(numbered)                     # {1: "...", 2: "..."}
    find_sentence("words from it", parse_numbered(numbered))   # the 3 closest sentences, with their numbers
"""
from __future__ import annotations

import difflib
import re

from biomol.gene_recognition.text import normalize_cased

# A full stop after one of these does not end a sentence ("et al. 2019", "Fig. 2", "e.g. X").
ABBREVIATIONS = {"al", "e.g", "i.e", "fig", "figs", "ref", "refs", "vs", "cf", "approx", "ca", "dr", "no",
                 "nos", "suppl", "eq", "eqs", "sp", "spp", "st", "resp", "incl", "subsp"}
# A sentence ends at . ! or ? (maybe followed by a closing quote or bracket), then space, then a capital letter,
# a digit, an opening bracket or a quote. "P. falciparum" never ends one: the next word is lower case.
_END = re.compile(r"""[.!?]['")\]]*\s+(?=[A-Z0-9(\["'])""")
_LINE = re.compile(r"^\[(\d+)\] (.*)$")
_WORD = re.compile(r"[a-z0-9]+")


def split_sentences(text: str) -> list[str]:
    """Cut text into sentences. Whitespace (including newlines) is collapsed, so each sentence is one line."""
    text = re.sub(r"\s+", " ", text).strip()
    out, start = [], 0
    for m in _END.finditer(text):
        before = text[start:m.start() + 1]
        last = re.search(r"(\S+)\.$", before)
        if last and last.group(1).lower().lstrip("([") in ABBREVIATIONS:
            continue
        out.append(text[start:m.end()].strip())
        start = m.end()
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def number_sentences(sentences: list[str]) -> str:
    """[1] first sentence\\n[2] second sentence ..."""
    return "\n".join(f"[{i}] {s}" for i, s in enumerate(sentences, 1))


def parse_numbered(numbered: str) -> dict[int, str]:
    """The inverse of `number_sentences`."""
    out = {}
    for line in numbered.splitlines():
        m = _LINE.match(line)
        if m:
            out[int(m.group(1))] = m.group(2)
    return out


def _words(text: str) -> list[str]:
    return _WORD.findall(normalize_cased(text).casefold())


def _word_found(w: str, words: set[str]) -> bool:
    """Exact, or the same stem for longer words ('phosphorylated' finds 'phosphorylation')."""
    return w in words or (len(w) >= 6 and any(len(x) >= 6 and x[:6] == w[:6] for x in words))


def find_sentence(words: str, sentences: dict[int, str], n: int = 3) -> list[tuple[int, str]]:
    """The `n` sentences that best match `words`, best first, as (number, sentence). Loose: a sentence scores by
    the share of the query's words it contains (case, punctuation and word endings ignored), ties broken by how
    alike the two strings are, then by sentence number. A query with no words returns nothing."""
    q = _words(words)
    if not q:
        return []
    q_text = " ".join(q)
    scored = []
    for num, s in sentences.items():
        sw = _words(s)
        share = sum(_word_found(w, set(sw)) for w in q) / len(q)
        alike = difflib.SequenceMatcher(None, q_text, " ".join(sw), autojunk=False).ratio()
        scored.append((-share, -alike, num, s))
    scored.sort()
    return [(num, s) for _, _, num, s in scored[:n]]
