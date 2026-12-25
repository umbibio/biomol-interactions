"""Score P. falciparum gene name recognition on the hand-checked rows in review/pf_checked_all.csv. Prints only.

    uv run python -m biomol.gene_recognition.evaluate_pf_checked [--slots]

Each row names two partners (`gene_a/molecule`, `gene_b`) and quotes the sentence they are in. A slot is one partner
name in one sentence; the same name in the same sentence on two rows is scored once.

**Which gene a partner name is** comes from the Pf gene dictionary itself (`resolve`): if the name is in it, that
gene is accepted; if several genes have it, the gene whose ID the paper prints is used (`PRINTED_IN_PAPER`), and
otherwise the name stays ambiguous. So there is no answer key here that is
independent of the dictionary: the test checks whether the recogniser, reading the whole sentence, finds the name
where it is written and gives the same gene(s) that the name gives on its own. Outcomes of a resolved slot:
- right      the mention(s) there give exactly the gene(s) of the name;
- ambiguous  they include them and other genes too;
- partial    they include some of them;
- wrong      they give other genes only;
- missed     no mention overlaps the name.
A name the dictionary does not know (`not in dictionary`) is reported with whatever the recogniser returned there.
"""
from __future__ import annotations

import collections
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

from .gene_list import GeneList, key, load
from .recognise import find_genes
from .text import normalize_cased

ROOT = Path(__file__).resolve().parents[3]
ROWS = ROOT / "review" / "pf_checked_all.csv"
# For a name several genes share: the gene whose ID the paper prints, when it prints only one of them (found by code in
# the open-access full text, 2026-11-23). PMC8390444 prints PF3D7_0708400 and not PF3D7_1443900, the other HSP90.
# 36121150 prints both, 42812541 neither, and 34097485 is not open access, so those stay ambiguous.
PRINTED_IN_PAPER = {("34400833", "hsp90"): "PF3D7_0708400"}
_ORGANISM = re.compile(r"^(?:Plasmodium falciparum|P\.\s*falciparum)\s+", re.I)


def resolve(name: str, gl: GeneList) -> tuple[set[str], str]:
    """The gene(s) a partner name stands for in the dictionary, and the angle that found them. Angles, in order,
    stopping at the first that finds a gene: the name as written; without an organism word or prefix ('P. falciparum
    alpha-tubulin-1', 'PfAMA1'); the name cut before a variant suffix after a dot ('AP2-G.V_{2163}'); a phrase inside a
    description (subphrase); and, for two names joined by a hyphen ('PfCSS-PfPTRAMP'), each part on its own."""
    def whole(n: str) -> set[str]:
        ids = gl.lookup(key(n))
        for p in gl.prefixes:
            if not ids and n[:len(p)].lower() == p.lower() and len(key(n[len(p):])) >= 2:
                ids = gl.lookup(key(n[len(p):].lstrip(" -")))
        return set(ids)

    name = normalize_cased(name)
    bare = _ORGANISM.sub("", name)
    for angle, n in (("as written", name), ("without the organism", bare),
                     ("before the variant suffix", re.split(r"\.(?=[A-Za-z_{])", bare)[0])):
        if whole(n):
            return whole(n), angle
    if gl.lookup_subphrase(key(bare)):
        return set(gl.lookup_subphrase(key(bare))), "subphrase"
    parts = re.split(r"-(?=Pf)", bare)
    if len(parts) > 1:
        ids = set().union(*(whole(p) for p in parts))
        if ids:
            unknown = [p for p in parts if not whole(p)]
            return ids, "each part" + (f" ({', '.join(unknown)} not in dictionary)" if unknown else "")
    return set(), "not in dictionary"


def name_span(name: str, text: str) -> tuple[int, int] | None:
    """Where the name is written in the (normalised) sentence: letters and digits in order, with spaces, hyphens,
    dots, underscores or braces allowed between them ('PMX' is written 'PM X'), and not inside a longer word."""
    chars = [c for c in normalize_cased(name) if c.isalnum()]
    if not chars:
        return None
    body = r"[\s\-_.{}]*".join(re.escape(c) for c in chars)
    m = re.search(rf"(?<![A-Za-z0-9]){body}(?![A-Za-z0-9])", text, re.I)   # 'pfap2-g' is not the start of 'pfap2-g5'
    return (m.start(), m.end()) if m else None


def outcome(expected: set[str], returned: set[str]) -> str:
    if not returned:
        return "missed"
    if returned == expected:
        return "right"
    if expected <= returned:
        return "ambiguous"
    return "partial" if returned & expected else "wrong"


def slots(rows: list[dict]) -> list[tuple[str, str, str]]:
    """(paper_id, sentence, name), each once, in file order."""
    seen, out = set(), []
    for r in rows:
        for col in ("gene_a/molecule", "gene_b"):
            s = (r["paper_id"], r["sentence"], r[col])
            if r[col] and s not in seen:
                seen.add(s)
                out.append(s)
    return out


def score(rows: list[dict], gl: GeneList) -> list[dict]:
    """One result per slot. No sentence text in it."""
    results = []
    for pmid, sentence, name in slots(rows):
        expected, angle = resolve(name, gl)
        printed = PRINTED_IN_PAPER.get((pmid, name))
        if len(expected) > 1 and printed in expected:
            expected, angle = {printed}, "gene ID printed in the paper"
        span = name_span(name, normalize_cased(sentence))
        hits = [m for m in find_genes(sentence, gl) if span and m.start < span[1] and m.end > span[0]]
        returned = {g for m in hits for g in m.gene_ids}
        if not expected:
            out = "not in dictionary"
        elif span is None:
            out = "name not in sentence"
        else:
            out = outcome(expected, returned)
        results.append({"paper_id": pmid, "name": name, "angle": angle, "expected": sorted(expected),
                        "name_ambiguous": len(expected) > 1, "outcome": out, "found_text": [m.text for m in hits],
                        "returned": sorted(returned), "via_subphrase": any(m.via_subphrase for m in hits)})
    return results


def summarise(results: list[dict]) -> dict:
    def block(rs: list[dict]) -> dict:
        c = collections.Counter(r["outcome"] for r in rs)
        n = len(rs)

        def pct(x: int) -> float:
            return round(100 * x / n, 1) if n else 0.0

        found = c["right"] + c["ambiguous"] + c["partial"]
        return {"slots": n, "found": found, "found_pct": pct(found), "right": c["right"], "right_pct": pct(c["right"]),
                "ambiguous": c["ambiguous"], "partial": c["partial"], "wrong": c["wrong"], "missed": c["missed"]}

    resolved = [r for r in results if r["expected"]]
    return {
        "slots": len(results),
        "name_gives_one_gene": block([r for r in resolved if not r["name_ambiguous"]]),
        "name_gives_several_genes": block([r for r in resolved if r["name_ambiguous"]]),
        "ambiguous_names": sorted({r["name"] for r in resolved if r["name_ambiguous"]}),
        "not_in_dictionary": sorted({r["name"] for r in results if not r["expected"]}),
    }


def main(argv: list[str] | None = None) -> None:
    args = argv if argv is not None else sys.argv[1:]
    raw = ROWS.read_bytes()
    with ROWS.open(newline="") as f:
        rows = list(csv.DictReader(f))
    results = score(rows, load("pfalciparum"))
    summary = {"input": {"rows": len(rows), "sha256": hashlib.sha256(raw).hexdigest()[:16]}, **summarise(results)}
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    if "--slots" in args:
        for r in results:
            print(r["paper_id"], r["name"], r["angle"], ",".join(r["expected"]) or "-", r["outcome"],
                  ",".join(r["returned"]) or "-", "subphrase" if r["via_subphrase"] else "", sep="\t")


if __name__ == "__main__":
    main()
