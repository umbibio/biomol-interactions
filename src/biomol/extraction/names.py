"""How two molecule names are compared, and how a site or an organism is written as one form.

Pure functions, no model and no files: given what the paper and the model wrote, decide whether two names could be
the same molecule. Code never decides that a row is right; this only decides what a person is shown next to what.

    same_molecule("PfAP2-HS", "AP2-HS")      # True: one organism prefix, same name
    same_molecule("CK2alpha", "CK2alpha'")   # False: the prime is part of the name
    sites("H3 Arg2")                         # frozenset({"r2"})
"""
from __future__ import annotations

import re

from biomol.gene_recognition.text import normalize_cased

_AA3 = {"ala": "a", "arg": "r", "asn": "n", "asp": "d", "cys": "c", "gln": "q", "glu": "e", "gly": "g", "his": "h",
        "ile": "i", "leu": "l", "lys": "k", "met": "m", "phe": "f", "pro": "p", "ser": "s", "thr": "t", "trp": "w",
        "tyr": "y", "val": "v"}
_RESIDUE = re.compile(r"(?:h1|h2a|h2b|h3|h4)?\s*([a-z]{3}|[a-z])\s*-?\s*(\d+)")
# Common names of organisms the models write, as the "g species" form `organism` makes of a binomial.
COMMON_NAMES = {"human": "hsapiens", "humans": "hsapiens", "mouse": "mmusculus", "rat": "rnorvegicus",
                "rabbit": "ocuniculus", "goat": "chircus", "calf": "btaurus", "bovine": "btaurus", "cow": "btaurus"}


# Experiment tags, as a closed list: a general "-SUFFIX" rule would also cut AP2-HS or hsp70-1.
TAGS = ("ha", "gfp", "egfp", "yfp", "mcherry", "mneongreen", "myc", "cmyc", "flag", "ty", "ty1", "v5", "halo",
        "snap", "turboid", "bioid", "bira", "glms", "dd", "ddd")
_TAG = r"(?:\d+x?)?(?:" + "|".join(TAGS) + r")"
_TAG_END = re.compile(rf"[\s\-:_/]+{_TAG}$")
_TAG_START = re.compile(rf"^{_TAG}[\-:_/]+")
_BRACKET = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]")
# Organism prefixes (spaces and punctuation already gone), tried longest first, so "human" goes before "hu" and
# "p. falciparum" before "pf". One is removed only if at least two characters are left ("HuR" stays "hur").
PREFIXES = tuple(sorted(("plasmodiumfalciparum", "pfalciparum", "homosapiens", "human", "hu", "pf"),
                        key=len, reverse=True))


def name_key(name: str) -> str:
    """The comparison form of one name: case, spacing and punctuation gone, Greek letters written as names, one
    organism prefix and any experiment tags removed. A prime at the end is kept, because it is part of the name:
    CK2α and CK2α' are two subunits, not one (`normalize_cased` already writes ’ and ′ as ')."""
    t = normalize_cased(name).casefold().strip()
    while True:
        u = _TAG_START.sub("", _TAG_END.sub("", t)).strip()
        if u == t:
            break
        t = u
    prime = "'" if t.endswith("'") else ""
    k = re.sub(r"[^a-z0-9]", "", t)
    for p in PREFIXES:
        if k.startswith(p) and len(k) - len(p) >= 2:
            k = k[len(p):]
            break
    return k + prime if k else ""


def name_keys(name: str) -> set[str]:
    """The forms a name is compared under: the whole name, the name without its brackets, and each bracketed
    alternative ("plasmepsin X (PMX)" -> plasmepsinx, pmx), so a long form with its abbreviation in brackets matches
    either form. Each form ignores case, spacing and punctuation, Greek letters (written as names), one organism
    prefix (Pf, P. falciparum, human, Hu, ...; longest first) and experiment tags such as -HA or GFP-."""
    forms = {name, _BRACKET.sub(" ", name)} | {a or b for a, b in _BRACKET.findall(name)}
    return {k for k in (name_key(f) for f in forms) if k}


def same_molecule(a: str, b: str) -> bool:
    return bool(name_keys(a) & name_keys(b))


def side_keys(name: str, state: str) -> set[str]:
    """The forms one side of a model row is matched under: its molecule name and, if the row names a state, that
    state's name too. Prompt v2.1 puts a mark in the state field ("histone H3" + state "H3K9ac"), so a checked row
    that names the mark itself must still match that row."""
    return name_keys(name) | name_keys(state)


def sites(site: str) -> frozenset[str]:
    """The positions a site field names, as a set: empty for "", one per item of a list ("K9, K14", "S429; T934").
    Residues are written one way: "Arg2", "H3 Arg2" and "R2" are all "r2"."""
    out = set()
    for part in re.split(r"[,;/]|\band\b", normalize_cased(site).casefold()):
        part = part.strip()
        m = _RESIDUE.fullmatch(part)
        if m and (len(m.group(1)) == 1 or m.group(1) in _AA3):
            out.add(_AA3.get(m.group(1), m.group(1)) + m.group(2))
        elif part:
            out.add(re.sub(r"\s+", "", part))
    return frozenset(out)


def organism(o: str) -> str | None:
    """None for "not stated" (it matches any organism); otherwise a light normal form, so that "Homo sapiens",
    "H. sapiens" and "human" are one organism, as are "Toxoplasma gondii" and "T. gondii"."""
    t = normalize_cased(o).casefold()
    if "not stated" in t:
        return None
    words = re.findall(r"[a-z0-9]+", t)
    if not words:
        return None
    if len(words) == 2 and len(words[1]) > 2:                       # a binomial: "genus species" or "g. species"
        return words[0][0] + words[1]
    return COMMON_NAMES.get("".join(words), "".join(words))


def row_keys(rels: list) -> list[tuple[set[str], set[str]]]:
    """The two sides of every row, as the sets of forms each side is matched under."""
    return [(side_keys(r.molecule_a, r.state_a), side_keys(r.molecule_b, r.state_b)) for r in rels]


def matching_pairs(keys: list[tuple[set[str], set[str]]]):
    """(i, j, names_reversed) for every pair of rows naming the same two molecules, the same order first. A pair
    whose names match both ways is yielded twice, so a caller that rejects one orientation can try the other."""
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            (a1, b1), (a2, b2) = keys[i], keys[j]
            if a1 & a2 and b1 & b2:
                yield i, j, False
            if a1 & b2 and b1 & a2:
                yield i, j, True


def candidates(checked: dict, rows: list) -> list[tuple[int, str]]:
    """(index in `rows`, "same order" | "reversed") for each model row naming the checked row's two molecules."""
    a, b = (name_keys(checked["gene_a/molecule"]), name_keys(checked["gene_b"]))
    out = []
    for i, r in enumerate(rows):
        ka, kb = side_keys(r.molecule_a, r.state_a), side_keys(r.molecule_b, r.state_b)
        if a & ka and b & kb:
            out.append((i, "same order"))
        elif a & kb and b & ka:
            out.append((i, "reversed"))
    return out
