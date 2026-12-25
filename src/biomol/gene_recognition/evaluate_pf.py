"""Score gene name recognition for P. falciparum on NCBI GeneRIFs: practice rows only. Prints; writes nothing.

    uv run python -m biomol.gene_recognition.evaluate_pf            # summary
    uv run python -m biomol.gene_recognition.evaluate_pf --misses   # and the rows not found

A GeneRIF is a short text an NCBI curator attached to one gene and one paper. Here the gene is the answer: does the
recogniser, reading only the text with the gene dictionary, find that gene? Each GeneRIF gets one outcome:
- correct    a name in the text means only that gene;
- ambiguous  a name in the text includes that gene, but also others;
- not found  no name in the text includes that gene (the text may not name it, or name it in a way the dictionary
             lacks; with no position given, a name read as the wrong gene also lands here).

Reads Benchmark/pf_generif/generifs_practice.tsv only. The held-out file was the final test, run once at commit
d8aef7a; it is spent and no code reads it.
"""
from __future__ import annotations

import collections
import csv
import json
import sys
from pathlib import Path

from .gene_list import GeneList, load
from .recognise import find_genes

ROOT = Path(__file__).resolve().parents[3]
PRACTICE = ROOT / "Benchmark" / "pf_generif" / "generifs_practice.tsv"


def practice_rows(path: Path = PRACTICE) -> list[dict]:
    assert path.name == "generifs_practice.tsv"
    with path.open(newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def score_row(row: dict, gl: GeneList) -> dict:
    gold = row["gene_id"]
    mentions = find_genes(row["text"], gl)
    with_gold = [m for m in mentions if gold in m.gene_ids]
    exact = [m for m in with_gold if m.gene_ids == (gold,)]
    m = (exact or with_gold or [None])[0]
    outcome = "correct" if exact else "ambiguous" if with_gold else "not found"
    return {"pmid": row["pmid"], "gene_id": gold, "symbol": row["symbol"], "outcome": outcome,
            "found_text": m.text if m else "", "n_ids": len(m.gene_ids) if m else "",
            "other_names_found": " | ".join(x.text for x in mentions if gold not in x.gene_ids)}


def evaluate(rows: list[dict], gl: GeneList) -> tuple[list[dict], dict]:
    results = [score_row(r, gl) for r in rows]
    n = len(results)
    count = collections.Counter(r["outcome"] for r in results)

    def pct(x: int) -> float:
        return round(100 * x / n, 1) if n else 0.0

    summary = {
        "generifs": n, "papers": len({r["pmid"] for r in rows}), "genes": len({r["gene_id"] for r in rows}),
        "found": count["correct"] + count["ambiguous"], "found_pct": pct(count["correct"] + count["ambiguous"]),
        "correct": count["correct"], "correct_pct": pct(count["correct"]),
        "ambiguous": count["ambiguous"], "ambiguous_pct": pct(count["ambiguous"]),
        "not_found": count["not found"], "not_found_pct": pct(count["not found"]),
        "gene_list": {"genes": len(gl.symbol), "keys": len(gl.index), "subphrases": len(gl.sub_index),
                      "genes_with_subphrases": len({g for v in gl.sub_index.values() for g in v})},
    }
    return results, summary


def main(argv: list[str] | None = None) -> None:
    args = argv if argv is not None else sys.argv[1:]
    results, summary = evaluate(practice_rows(), load("pfalciparum"))
    print(json.dumps(summary, indent=2))
    if "--misses" in args:
        for r in results:
            if r["outcome"] == "not found":
                print(r["pmid"], r["gene_id"], r["symbol"] or "-", "| other names:", r["other_names_found"] or "-")


if __name__ == "__main__":
    main()
