"""Deterministic evidence-tier routing for extracted relationships.

Implements the lab's separation of evidence tiers (PI guidelines):
- `earlier_work_lead`: cited from an earlier publication (queued for original-paper verification)
- `chip_occupancy`: promoter/DNA occupancy alone (`effect == "occupies"`), kept for the separate ChIP project
- `parasite_host`: one or both sides are host/vector molecules (kept on a separate sheet, never discarded)
- `non_effect_or_rejected`: measured non-effect (`effect == "no effect"`) or a measured change the authors reject
- `high_throughput_or_indirect`: unfollowed screen hits (BioID/IP-MS), inhibitor-only evidence, or unresolved
  cell-only `depends on` without targeted biochemical follow-up
- `targeted_gold_standard`: targeted, parasite-specific, experimentally supported findings
"""
from __future__ import annotations

from typing import Literal

from .names import organism
from .schema import Relationship

Tier = Literal[
    "targeted_gold_standard",
    "high_throughput_or_indirect",
    "parasite_host",
    "earlier_work_lead",
    "chip_occupancy",
    "non_effect_or_rejected",
]

PARASITE_ORGANISMS = frozenset({
    "pfalciparum", "pberghei", "pvivax", "pyoegii", "pyoelii", "pknowlesi", "pchabaudi",
    "tgondii", "plasmodium", "toxoplasma",
})
HOST_ORGANISMS = frozenset({
    "hsapiens", "mmusculus", "rnorvegicus", "ocuniculus", "chircus", "btaurus",
    "agambiae", "astephensi", "anopheles", "mosquito", "vector", "host",
})
TARGETED_EVIDENCE = frozenset({
    "purified proteins or in vitro assay",
    "structure",
    "pulled down together from cells",
    "one-on-one test",
})


def is_host_organism(org_name: str) -> bool:
    norm = organism(org_name)
    if norm is None:
        return False
    if norm in HOST_ORGANISMS:
        return True
    return norm not in PARASITE_ORGANISMS and not norm.startswith(("plasmodium", "toxoplasma"))


def classify_tier(r: Relationship) -> Tier:
    """Assign a relationship to its evidence tier using deterministic rules (never drops a row)."""
    if r.source == "earlier work":
        return "earlier_work_lead"
    if r.effect == "occupies":
        return "chip_occupancy"
    if is_host_organism(r.organism_a) or is_host_organism(r.organism_b) or r.used_to_measure.strip():
        return "parasite_host"
    if r.effect == "no effect" or r.author_interpretation == "rejects":
        return "non_effect_or_rejected"

    ev = set(r.evidence_type)
    unfollowed_screen = r.screen_hit == "yes" and r.followed_up == "no"
    screen_only = ev <= {"large screen", "not clear"}
    inhibitor_only = ev <= {"drug or inhibitor only", "not clear"}
    unresolved_cell_only = (
        r.effect == "depends on"
        and r.direct != "yes"
        and not (ev & TARGETED_EVIDENCE)
    )
    if unfollowed_screen or screen_only or inhibitor_only or unresolved_cell_only:
        return "high_throughput_or_indirect"

    # Unresolved species on both sides stays out of targeted gold standard until species-pinned.
    if organism(r.organism_a) is None and organism(r.organism_b) is None:
        return "high_throughput_or_indirect"

    return "targeted_gold_standard"
