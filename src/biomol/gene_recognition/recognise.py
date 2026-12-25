"""Find every gene/protein name in a sentence and give its gene ID(s), by looking words up in a gene list. No AI.

How a sentence is read:
- it is cut into runs of letters and digits ('IL', '6', 'TGF', 'beta');
- runs joined only by a space, hyphen, slash or dot are tried together, longest first, so 'NF-kappaB',
  'TGF-β', 'tumor necrosis factor' and 'hnRNP K' are found as one name;
- each try is looked up by its key (`gene_list.key`): case, hyphens, spaces and Greek letters do not matter;
- an organism prefix from the list's settings ('Pf' in 'PfCDPK1', 'pfcrt') may stand before a name;
- a name made of letters only, with no hyphen, written in lower case ('was', 'set', 'large', or 'Was' at the
  start of a sentence) counts only if a gene writes it in lower case ('insulin', 'maspin'; see `gene_list`).
  Otherwise every English word that is also a gene symbol would be found. 'c-fos' (hyphen) and 'MyoD' (capitals)
  always count. A list can switch this rule off (`lowercase_symbols`): Plasmodium genes are written in lower case
  ('var', 'msp1');
- words joined by a space ('hnRNP K', 'as a') count only if the name itself is written as several words, so
  'of C' is not read as the symbol OFC. A space between letters and a number ('Ku 86', 'IL 6') is always fine.

- if the list has description subphrases ('dihydrofolate reductase' inside 'bifunctional dihydrofolate
  reductase-thymidylate synthase'; see `gene_list.description_subphrases`), they are tried in a second pass. A
  subphrase is kept where it overlaps no whole name, or where it fully contains every whole name it overlaps and is
  longer ('pantothenate kinase' over the generic alias 'kinase'); then it replaces them. It never cuts a whole name
  in part. Such mentions have `via_subphrase`.

A name shared by more than one gene of the same species is marked ambiguous, never resolved by guessing; so is a
subphrase shared by several genes.
When a list holds several species, the same name in each is one gene per species, so not ambiguous.
"""
from __future__ import annotations

import collections
import re
from dataclasses import dataclass

from .gene_list import GeneList, key
from .text import normalize_cased

MAX_RUNS = 8                          # longest name tried, in letter/digit runs ('tumor necrosis factor alpha' is 4)
_RUN = re.compile(r"[A-Za-z0-9]+")
_JOIN = re.compile(r"[\s\-/._]{1,2}")  # what may stand between two runs of one name (PF11_0394)
_SENTENCE_START = re.compile(r"(?:^|[.!?:;]\s*)$")


@dataclass(frozen=True)
class Mention:
    start: int                 # character offsets in normalize_cased(sentence)
    end: int
    text: str
    gene_ids: tuple[str, ...]
    by_taxon: tuple[tuple[str, tuple[str, ...]], ...]   # (taxon, gene IDs) per species
    via_prefix: str = ""
    via_subphrase: bool = False   # found as a phrase inside a product description, not as a whole name

    @property
    def ambiguous(self) -> bool:
        """More than one gene of one species has this name."""
        return any(len(ids) > 1 for _, ids in self.by_taxon)

    def ids_in(self, taxon: str) -> tuple[str, ...]:
        return dict(self.by_taxon).get(taxon, ())


def _lower_written(text: str, start: int, full: str) -> bool:
    """Written in lower case: no capitals, or only a first capital at the start of a sentence."""
    if not any(c.isupper() for c in text):
        return True
    return (text[0].isupper() and not any(c.isupper() for c in text[1:])
            and bool(_SENTENCE_START.search(full[:start])))


def rejected(gl: GeneList, text: str, start: int, full: str) -> str:
    """Why a span whose key is in the list does not count: '' if it counts."""
    k = key(text)
    if " " in re.sub(r"(?<=[A-Za-z]) (?=[0-9])", "", text) and k not in gl.spaced:
        return "words joined by a space, but no name is written as several words"
    lower_ok = gl.lowercase_symbols and len(k) >= 3   # even then, not 2-letter words ('as', 'in')
    if (k.isalpha() and "-" not in text and not lower_ok and _lower_written(text, start, full)
            and k not in gl.lowercase_ok):
        return "a lower-case word, and no gene writes this name in lower case"
    return ""


def _hit(gl: GeneList, text: str, start: int, full: str) -> tuple[set[str], str]:
    ids = gl.lookup(key(text))
    if ids and not rejected(gl, text, start, full):
        return ids, ""
    for p in gl.prefixes:
        rest = text[len(p):].lstrip(" -")
        # 'PfCRT', 'pfcrt', 'Pf-CRT': the prefix marks a gene, so the rest may be written in any case
        if text[:len(p)].lower() == p.lower() and len(key(rest)) >= 2 and " " not in rest:
            ids = gl.lookup(key(rest))
            if ids:
                return ids, p
    return set(), ""


def _scan(gl: GeneList, text: str, runs: list[tuple[int, int]], hit, taken: set[int], subphrase: bool) -> list[Mention]:
    """Longest-first lookup over the runs not in `taken` (indexes of runs already inside a mention)."""
    out, i = [], 0
    while i < len(runs):
        if i in taken:
            i += 1
            continue
        last = i
        while (last + 1 < len(runs) and last + 1 - i < MAX_RUNS and last + 1 not in taken
               and _JOIN.fullmatch(text[runs[last][1]:runs[last + 1][0]])):
            last += 1
        for j in range(last, i - 1, -1):
            s, e = runs[i][0], runs[j][1]
            ids, prefix = hit(gl, text[s:e], s, text)
            if ids:
                by_taxon = collections.defaultdict(list)
                for g in sorted(ids):
                    by_taxon[gl.taxon[g]].append(g)
                out.append(Mention(s, e, text[s:e], tuple(sorted(ids)),
                                   tuple(sorted((t, tuple(v)) for t, v in by_taxon.items())), prefix, subphrase))
                i = j + 1
                break
        else:
            i += 1
    return out


def _subphrase_hit(gl: GeneList, text: str, start: int, full: str) -> tuple[set[str], str]:
    ids = gl.lookup_subphrase(key(text))
    return (ids, "") if ids and not rejected(gl, text, start, full) else (set(), "")


def find_genes(sentence: str, gl: GeneList) -> list[Mention]:
    text = normalize_cased(sentence)
    runs = [(m.start(), m.end()) for m in _RUN.finditer(text)]
    out = _scan(gl, text, runs, _hit, set(), False)
    if gl.sub_index:
        subs = _scan(gl, text, runs, _subphrase_hit, set(), True)
        keep = []
        for sp in subs:
            inside = [m for m in out if m.start < sp.end and m.end > sp.start]
            if all(sp.start <= m.start and m.end <= sp.end and (m.end - m.start) < (sp.end - sp.start) for m in inside):
                out = [m for m in out if m not in inside]
                keep.append(sp)
        out = sorted(out + keep, key=lambda m: m.start)
    return out
