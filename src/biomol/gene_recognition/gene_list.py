"""A gene dictionary: every name of every gene of one organism, looked up by a normalised key. No AI.

One file per organism, genes/<organism>/gene_dictionary.tsv, one row per name:
    gene_id  name  name_type  ambiguous  source
`name_type` is one of NAME_TYPES. `ambiguous` is 'yes' when another gene has a name with the same key (whole names
and subphrases are counted apart, as the recogniser looks them up apart). The file is the source of truth: to add a
name, add a row and run `uv run python -m biomol.gene_recognition.gene_list`, which recomputes `ambiguous` (see
`refresh`). The gene ID itself is always a name and has no row.

Every name is kept, even one many genes share: telling those apart is the recogniser's job (it marks them
ambiguous), not the dictionary's.

**Subphrases** are phrases inside a product description: 'dihydrofolate reductase' inside 'bifunctional
dihydrofolate reductase-thymidylate synthase'. The recogniser tries them in a second pass: a subphrase may take words
no whole name covers, or replace whole names it fully contains, never cut one. The rule that cut them when the
dictionary was built is `description_subphrases`.
"""
from __future__ import annotations

import collections
import csv
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .text import normalize_cased

ROOT = Path(__file__).resolve().parents[3]

LISTS = {
    "pfalciparum": {
        "path": ROOT / "genes" / "plasmodium" / "gene_dictionary.tsv",
        "taxon": "36329",
        "prefixes": ("Pf",),
        "lowercase_symbols": True,    # Plasmodium genes are written in lower case by convention ('var', 'msp1')
    },
    "tgondii": {
        "path": ROOT / "genes" / "toxoplasma" / "gene_dictionary.tsv",
        "taxon": "508771",            # T. gondii ME49
        "prefixes": ("Tg",),
        "lowercase_symbols": False,
    },
}

COLUMNS = ["gene_id", "name", "name_type", "ambiguous", "source"]
NAME_TYPES = ("symbol", "old ID", "product description", "alias", "subphrase")   # a merge keeps the first that applies
WHOLE = frozenset(NAME_TYPES[:4])     # whole names; subphrases are looked up apart
FULL = frozenset({"product description", "alias"})   # names like 'insulin' (see GeneList.add)

MIN_LOWERCASE_SYMBOL = 5

# The subphrase rule (description_subphrases). Word counts are numbers of genes whose descriptions hold the word.
GENERIC_SHARE = 0.05      # a word in the descriptions of 5%+ of genes is generic ('protein', 'putative', 'domain')
SPECIFIC_MAX_GENES = 5    # a word in the descriptions of at most 5 genes is specific ('dihydrofolate', 'P0')
FUNCTION_WORDS = frozenset("a an and as at by for from in into of on or the to via with".split())
_IDENTIFIER = re.compile(r"\S*\d\S*|[A-Za-z]|[IVX]+")   # '1', 'P0', '3b', 'B', 'II'
_NAME_END = re.compile(r",\s|;|\s\(")


_ROMAN = {"II": "2", "III": "3", "IV": "4"}
_ROMAN_END = re.compile(r"(?<=[A-Z\s\-])(III|II|IV)$")


def key(name: str) -> str:
    """Case, hyphens, spaces, dots, slashes, underscores and Greek letters do not matter: 'IL-6', 'il6', 'IL 6' ->
    'il6'; 'TGF-β' and 'TGF-beta' -> 'tgfbeta'. A Roman number at the end is a digit: 'HRPII', 'HRP II' -> 'hrp2'."""
    name = _ROMAN_END.sub(lambda m: _ROMAN[m.group(1)], normalize_cased(name))
    return re.sub(r"[^a-z0-9]", "", name.lower())


def letters_only_lowercase(name: str) -> bool:
    return bool(re.fullmatch(r"[a-z][a-z\s\-]*", name.strip()))


@dataclass
class GeneList:
    symbol: dict[str, str] = field(default_factory=dict)                  # gene ID -> symbol
    taxon: dict[str, str] = field(default_factory=dict)                   # gene ID -> taxon ID
    index: dict[str, set[str]] = field(default_factory=lambda: collections.defaultdict(set))  # key -> gene IDs
    lowercase_ok: set[str] = field(default_factory=set)   # keys a gene writes in lower case ('insulin', 'maspin')
    spaced: set[str] = field(default_factory=set)         # keys of names written as several words ('hnRNP K')
    prefixes: tuple[str, ...] = ()                         # organism prefixes that may stand before a name ('Pf')
    lowercase_symbols: bool = False                        # a lower-case word may be any name, not only those in
                                                           # `lowercase_ok` (organisms that write genes in lower case)
    sub_index: dict[str, set[str]] = field(default_factory=dict)   # subphrase key -> gene IDs (never a name's key)

    def add(self, gid: str, symbol: str, taxon: str, names: Iterable[str], full_names: Iterable[str] = ()) -> None:
        """`full_names` are names like 'insulin' or 'tumor necrosis factor'. A lower-case word in a sentence counts
        only if a gene writes it in lower case as a full name, or as a symbol of 5+ letters ('maspin'): the short
        lower-case symbols ('we', 'to', 'act') are English words."""
        self.symbol[gid], self.taxon[gid] = symbol, taxon
        full = {n.strip() for n in full_names}
        for n in list(names) + sorted(full):
            n = n.strip()
            if not n or n in ("-", "N/A"):
                continue
            k = key(n)
            if len(k) < 2 or k.isdigit():
                continue
            self.index[k].add(gid)
            if letters_only_lowercase(n) and (n in full or len(k) >= MIN_LOWERCASE_SYMBOL):
                self.lowercase_ok.add(k)
            if re.search(r"[a-z0-9][\s\-]+[a-z0-9]", n, re.I):
                self.spaced.add(k)

    def lookup(self, k: str) -> set[str]:
        return self.index.get(k, set())

    def lookup_subphrase(self, k: str) -> set[str]:
        return self.sub_index.get(k, set())

    def add_subphrase(self, gid: str, k: str) -> None:
        self.sub_index.setdefault(k, set()).add(gid)
        self.spaced.add(k)                    # a subphrase is always several words


def _words(description: str) -> list[str]:
    """Every word of a description, for counting: cut as `_name_parts` cuts, so 'poly(A)' is one word in both."""
    return [w for w in re.split(r",\s+|;|\s+", description) if w and w != "|"]


def _name_parts(description: str) -> list[list[str]]:
    """The name part of each description ('a | b' holds two), as lists of words. The name part is the text before the
    first ', ', ';' or ' (': what follows is a qualifier, a symbol or a note ('putative', 'PfEMP1', 'exon 2'). A word
    keeps its hyphens and slashes ('calcium-dependent', 'serine/threonine'), except after 'bifunctional', where a
    hyphen or slash between two words of 4+ letters cuts the two enzymes apart ('reductase-thymidylate')."""
    out = []
    for d in description.split(" | "):
        name = _NAME_END.split(d.strip(), maxsplit=1)[0]
        if name.lower().startswith("bifunctional "):
            name = re.sub(r"(?<=[A-Za-z]{4})[-/](?=[A-Za-z]{4})", " | ", name)
        for piece in name.split(" | "):
            if piece.split():
                out.append(piece.split())
    return out


def _parts(word: str) -> set[str]:
    w = word.lower()
    return {w} | {p for p in re.split(r"[-/]", w) if p}


def description_subphrases(descriptions: dict[str, list[str]]) -> dict[str, tuple[str, set[str]]]:
    """Subphrases of product descriptions that may stand for the gene: key -> (the phrase as written, gene IDs).
    The rule:
    0. Only protein-coding genes give subphrases (the caller passes only theirs); word counts are over their
       descriptions.
    1. Only the name part of a description is used, the text before the first ', ', ';' or ' (' (see `_name_parts`).
       A subphrase is a run of 2+ consecutive words of it (a run whose key is already a whole name stays a name: the
       caller drops those).
    2. Its first and last words are not generic: not an English function word ('of', 'and'), and neither the word nor
       a hyphen/slash part of it is in the descriptions of 5%+ of genes ('protein', 'putative', 'conserved',
       'Plasmodium', 'domain', 'containing', 'subunit', 'unknown', 'function', '1').
    3. It ends where the name part ends, or where only identifiers follow (a word with a digit, a single letter, a Roman
       number: 'pantothenate kinase' from 'pantothenate kinase 1'). Names are head-last, so a run that stops before
       the head noun is a modifier, not a name: 'liver stage' from 'liver stage antigen 1', 'amino acid' from 'amino
       acid transporter'. Its first word is not a bare number ('16 kDa').
    4. At least one of its words is specific: in the descriptions of at most 5 genes, and not a bare number or a
       single letter.
    5. It goes to every gene whose description holds it, with hyphen and slash parts as words, not only to the gene
       it was cut from; one held by more than 5 genes is dropped. A subphrase several genes share stays with all of
       them (the recogniser marks it ambiguous)."""
    count: collections.Counter[str] = collections.Counter()
    for ds in descriptions.values():
        count.update({p for d in ds for w in _words(d) for p in _parts(w)})
    generic_at = GENERIC_SHARE * len(descriptions)

    def generic(w: str) -> bool:
        return w.lower() in FUNCTION_WORDS or any(count[p] >= generic_at for p in _parts(w))

    def specific(w: str) -> bool:
        return count[w.lower()] <= SPECIFIC_MAX_GENES and len(w) >= 2 and not w.isdigit()

    out: dict[str, set[str]] = collections.defaultdict(set)
    text: dict[str, str] = {}
    for g, ds in descriptions.items():
        for words in (part for d in ds for part in _name_parts(d)):
            head = len(words)                    # where the name part ends, before any trailing identifiers
            while head > 1 and _IDENTIFIER.fullmatch(words[head - 1]):
                head -= 1
            for i in range(len(words)):
                for j in range(max(i + 2, head), len(words) + 1):
                    run = words[i:j]
                    if (generic(run[0]) or generic(run[-1]) or run[0].isdigit()
                            or not any(specific(w) for w in run)):
                        continue
                    k = key(" ".join(run))
                    out[k].add(g)
                    text.setdefault(k, " ".join(run))
    # 5. The phrase goes to every gene with a description that holds it, counting hyphen and slash parts as words:
    #    'lactate dehydrogenase' (from 'lactate dehydrogenase 2', LDH2) also goes to 'L-lactate dehydrogenase' (LDH).
    held = _ngram_genes(descriptions, max((len(k) for k in out), default=0))
    out = {k: ids | held.get(k, set()) for k, ids in out.items()}
    return {k: (text[k], ids) for k, ids in out.items() if len(ids) <= SPECIFIC_MAX_GENES}


def _ngram_genes(descriptions: dict[str, list[str]], max_chars: int) -> dict[str, set[str]]:
    """Key of every run of 2+ consecutive words (hyphen and slash parts split) in any description -> gene IDs."""
    out: dict[str, set[str]] = collections.defaultdict(set)
    for g, ds in descriptions.items():
        for d in ds:
            toks = [t for t in re.split(r"[\s,;()|/\-]+", d) if t]
            for i in range(len(toks)):
                k = key(toks[i])
                for j in range(i + 1, len(toks)):
                    k += key(toks[j])
                    if len(k) > max_chars:
                        break
                    out[k].add(g)
    return out


def read_dictionary(rows: Iterable[dict], taxon: str, gl: GeneList | None = None) -> GeneList:
    """Rows of a gene_dictionary.tsv into a GeneList. The gene ID is a name of its gene; a symbol and an old ID are
    names; a product description and an alias are full names (they decide which lower-case words count)."""
    gl = gl or GeneList()
    by_gene: dict[str, list[dict]] = collections.defaultdict(list)
    for r in rows:
        by_gene[r["gene_id"]].append(r)
    for gid, rs in by_gene.items():
        symbols = [r["name"] for r in rs if r["name_type"] == "symbol"]
        names = [gid] + [r["name"] for r in rs if r["name_type"] in ("symbol", "old ID")]
        full = [r["name"] for r in rs if r["name_type"] in FULL]
        gl.add(gid, symbols[0] if symbols else gid, taxon, names, full)
        for r in rs:
            if r["name_type"] == "subphrase":
                gl.add_subphrase(gid, key(r["name"]))
    return gl


def load(name: str) -> GeneList:
    cfg = LISTS[name]
    gl = GeneList(prefixes=cfg["prefixes"], lowercase_symbols=cfg["lowercase_symbols"])
    with cfg["path"].open(newline="") as f:
        read_dictionary(csv.DictReader(f, delimiter="\t"), cfg["taxon"], gl)
    return gl


def mark_ambiguous(rows: list[dict]) -> list[dict]:
    """Set `ambiguous`, and drop a subphrase row whose key is a whole name of any gene (a whole name wins). Whole names
    and subphrases are counted apart. Returns the rows kept, sorted by gene, name type and name."""
    def genes_by_key(rs: Iterable[dict]) -> dict[str, set[str]]:
        out: dict[str, set[str]] = collections.defaultdict(set)
        for r in rs:
            out[key(r["name"])].add(r["gene_id"])
        return out

    whole = genes_by_key(r for r in rows if r["name_type"] in WHOLE)
    kept = [r for r in rows if r["name_type"] in WHOLE or key(r["name"]) not in whole]
    sub = genes_by_key(r for r in kept if r["name_type"] == "subphrase")
    for r in kept:
        ids = (whole if r["name_type"] in WHOLE else sub)[key(r["name"])]
        r["ambiguous"] = "yes" if len(ids) > 1 else "no"
    order = {t: i for i, t in enumerate(NAME_TYPES)}
    return sorted(kept, key=lambda r: (r["gene_id"], order[r["name_type"]], r["name"].lower()))


def write_dictionary(rows: list[dict], path: Path) -> None:
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows({c: r[c] for c in COLUMNS} for r in rows)


def refresh(path: Path) -> int:
    """Re-read a dictionary, recompute `ambiguous` and write it back. Run after adding rows by hand."""
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    bad = {r["name_type"] for r in rows} - set(NAME_TYPES)
    assert not bad, f"unknown name_type {bad}"
    rows = mark_ambiguous(rows)
    write_dictionary(rows, path)
    return len(rows)


def main(argv: list[str] | None = None) -> None:
    names = (argv if argv is not None else sys.argv[1:]) or list(LISTS)
    for name in names:
        print(name, refresh(LISTS[name]["path"]), "rows")


if __name__ == "__main__":
    main()
