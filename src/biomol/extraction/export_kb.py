"""Export validated/checked relationships to normalized TSV tables ready for Bayesian causal inference
(Zarringhalam et al., 2013, Bioinformatics):

- `edges.tsv`: signed causal edges (`+1`, `-1`, `unknown`) with canonical gene IDs, evidence tier, directness,
  author interpretation, site, experiment, cited PMID, and exact supporting quote. A row the authors argue against
  (`author_interpretation == "rejects"`) never carries a sign, and a row cited from an earlier paper rather than
  measured in this one is marked `earlier_work_lead`, so neither reaches inference as a measured, signed claim.
- `complex_nodes.tsv`: latent complex nodes (`member of` rows) connecting member proteins to their complex node
  rather than creating pairwise edges between complex members.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Literal

from .schema import CheckedRelationship, Relationship
from .tier import classify_tier

Sign = Literal["+1", "-1", "unknown"]

POSITIVE_EFFECTS = frozenset({
    "increase", "activates", "stabilizes",
    "phosphorylates", "acetylates", "methylates", "ubiquitinates",
})
NEGATIVE_EFFECTS = frozenset({
    "decrease", "inhibits", "destabilizes",
    "dephosphorylates", "deacetylates", "demethylates", "deubiquitinates",
})
UNSIGNED_EFFECTS = frozenset({
    "binds", "member of", "same complex", "proximity", "co-purification",
    "reads", "occupies", "no effect",
})

EDGE_COLUMNS = [
    "paper_id", "source_id", "source_name", "source_type", "source_state",
    "target_id", "target_name", "target_type", "target_state",
    "relation_family", "effect", "sign", "earlier_work_lead", "directness", "evidence_tier",
    "author_interpretation", "site", "experiment", "cited_pmid", "cited_doi",
    "citation", "qa_flags", "quote",
]
COMPLEX_COLUMNS = [
    "paper_id", "complex_name", "member_name", "member_gene_id",
    "complex_members", "evidence_tier", "citation", "quote",
]


def sign_of(r: Relationship) -> Sign:
    """Strict causal sign arithmetic (`+1`, `-1`, `unknown`). Binding/occupancy/no-effect is always `unknown`, and
    so is a row whose `author_interpretation` is "rejects": there the authors argue the relationship does not hold,
    whatever the measurement showed, and a sign would assert the opposite of what the paper says."""
    if r.author_interpretation == "rejects":
        return "unknown"
    if r.effect in UNSIGNED_EFFECTS:
        return "unknown"
    if r.effect in POSITIVE_EFFECTS:
        return "+1"
    if r.effect in NEGATIVE_EFFECTS:
        return "-1"
    if r.direction == "increase":
        return "+1"
    if r.direction == "decrease":
        return "-1"
    return "unknown"


def relation_family(r: Relationship) -> str:
    """Coarse biological relation family for grouping, evaluation, and Bayesian prior weighting."""
    if r.regulation_level or r.what_changed == "mRNA level":
        return "transcriptional_regulation"
    if r.effect == "occupies":
        return "occupancy"
    if r.effect == "no effect":
        return "non_effect"
    if r.effect in ("binds", "member of", "same complex", "proximity", "co-purification", "reads"):
        return "binding_or_complex"
    if r.effect in ("recruits", "localizes") or r.what_changed == "location":
        return "recruitment_or_localization"
    if r.effect in ("stabilizes", "destabilizes"):
        return "stability"
    if r.modification_type or r.what_changed == "modification":
        return "ptm"
    if r.effect in ("activates", "inhibits"):
        return "activity_regulation"
    return "other"


def _canonical_id(ids: list[str]) -> str:
    """Single canonical ID if unambiguous, semicolon-joined if ambiguous, empty if unlinked."""
    return ";".join(ids)


def export_bayesian_kb(rows_by_paper: dict[str, list[CheckedRelationship]], out_dir: Path,
                       tiers: set[str] | None = None) -> tuple[Path, Path]:
    """Write `edges.tsv` and `complex_nodes.tsv` to `out_dir`. If `tiers` is given, export only rows in those tiers."""
    out_dir.mkdir(parents=True, exist_ok=True)
    edges_path = out_dir / "edges.tsv"
    complex_path = out_dir / "complex_nodes.tsv"

    edge_rows: list[dict[str, str]] = []
    complex_rows: list[dict[str, str]] = []

    for paper_id, rels in rows_by_paper.items():
        for r in rels:
            tier = r.tier or classify_tier(r)
            if tiers is not None and tier not in tiers:
                continue
            if r.effect == "member of":
                complex_rows.append({
                    "paper_id": paper_id,
                    "complex_name": r.molecule_b,
                    "member_name": r.molecule_a,
                    "member_gene_id": _canonical_id(r.gene_ids_a),
                    "complex_members": "; ".join(r.complex_members),
                    "evidence_tier": tier,
                    "citation": r.citation,
                    "quote": r.quote,
                })
                continue
            edge_rows.append({
                "paper_id": paper_id,
                "source_id": _canonical_id(r.gene_ids_a),
                "source_name": r.molecule_a,
                "source_type": r.type_a,
                "source_state": r.state_a,
                "target_id": _canonical_id(r.gene_ids_b),
                "target_name": r.molecule_b,
                "target_type": r.type_b,
                "target_state": r.state_b,
                "relation_family": relation_family(r),
                "effect": r.effect,
                "sign": sign_of(r),
                "earlier_work_lead": "yes" if tier == "earlier_work_lead" else "",
                "directness": r.direct,
                "evidence_tier": tier,
                "author_interpretation": r.author_interpretation,
                "site": r.site,
                "experiment": r.experiment,
                "cited_pmid": r.cited_pmid,
                "cited_doi": r.cited_doi,
                "citation": r.citation,
                "qa_flags": "; ".join(r.qa_flags),
                "quote": r.quote,
            })

    with edges_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=EDGE_COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(edge_rows)

    with complex_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COMPLEX_COLUMNS, delimiter="\t", lineterminator="\n")
        w.writeheader()
        w.writerows(complex_rows)

    return edges_path, complex_path
