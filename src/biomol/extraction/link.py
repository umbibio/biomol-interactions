"""Post-extraction gene/protein entity linking: maps extracted parasite molecule names to canonical gene IDs
(e.g. PF3D7_xxxxxxx or TGME49_xxxxxx) using `biomol.gene_recognition`, with in-paper canonical ID disambiguation.

Linking after LLM extraction (instead of raw-sentence NER) avoids noisy sentence spans, skips host molecules /
small molecules / complexes automatically, and disambiguates multi-gene symbols (like `hsp90`) whenever the paper
prints one of the candidate gene IDs.
"""
from __future__ import annotations

import re

from biomol.gene_recognition.gene_list import GeneList, key, load
from biomol.gene_recognition.recognise import find_genes

from .names import name_key, name_keys
from .schema import CheckedRelationship
from .tier import is_host_organism

CANONICAL_ID_RE = re.compile(r"\b(?:PF3D7_\d{7}|TGME49_\d{6})\b")
LINKABLE_TYPES = frozenset({"protein", "protein state", "gene or DNA", "RNA"})


def extract_paper_gene_ids(paper_text: str) -> set[str]:
    """All canonical PlasmoDB / ToxoDB gene IDs explicitly printed anywhere in the paper text."""
    return set(CANONICAL_ID_RE.findall(paper_text or ""))


def _lookup_name(name: str, gl: GeneList, curated_aliases: dict[str, str] | None = None) -> set[str]:
    """Resolve a clean molecule name against curated aliases, direct dictionary keys, prefixes, and `find_genes`."""
    if not name.strip():
        return set()
    # 1. Explicit canonical ID in the name itself
    explicit = set(CANONICAL_ID_RE.findall(name))
    if explicit:
        return explicit

    # 2. Curated literature aliases (normalized by `name_key`)
    if curated_aliases:
        for k in name_keys(name):
            if k in curated_aliases:
                return {curated_aliases[k]}

    # 3. Direct lookup across whole name and bracketed alternatives
    hits: set[str] = set()
    for form in {name} | name_keys(name):
        k = key(form)
        if not k:
            continue
        ids = gl.lookup(k)
        if ids:
            hits |= ids
            continue
        for p in gl.prefixes:
            if k.startswith(p.lower()) and len(k) - len(p) >= 2:
                ids = gl.lookup(k[len(p):])
                if ids:
                    hits |= ids
                    break
        if not hits:
            sub = gl.lookup_subphrase(k)
            if sub:
                hits |= sub
    if hits:
        return hits

    # 4. Fallback: run the full span recognizer on the extracted name string
    mentions = find_genes(name, gl)
    if mentions:
        # Prefer the longest span mention
        best = max(mentions, key=lambda m: m.end - m.start)
        return set(best.gene_ids)
    return set()


def link_molecule(name: str, mol_type: str, organism_name: str, gl: GeneList,
                  paper_ids: set[str] | None = None,
                  curated_aliases: dict[str, str] | None = None) -> list[str]:
    """Return sorted canonical gene IDs for one side of a relationship, or [] if non-linkable / unresolved.
    If multiple genes share the name and the paper prints a non-empty subset of those IDs, disambiguate to that
    subset (never guessing otherwise)."""
    if mol_type not in LINKABLE_TYPES or is_host_organism(organism_name):
        return []
    ids = _lookup_name(name, gl, curated_aliases=curated_aliases)
    if len(ids) > 1 and paper_ids:
        narrowed = ids & paper_ids
        if narrowed:
            ids = narrowed
    return sorted(ids)


def link_relationships(rels: list[CheckedRelationship], paper_text: str, gl: GeneList | None = None,
                       organism_key: str = "pfalciparum",
                       curated_aliases: dict[str, str] | None = None) -> list[CheckedRelationship]:
    """Return new `CheckedRelationship` objects with `gene_ids_a` and `gene_ids_b` populated.
    Never mutates or removes rows."""
    gl = gl or load(organism_key)
    paper_ids = extract_paper_gene_ids(paper_text)
    norm_aliases = {name_key(k): v for k, v in (curated_aliases or {}).items()} if curated_aliases else None
    out: list[CheckedRelationship] = []
    for r in rels:
        ids_a = link_molecule(r.molecule_a, r.type_a, r.organism_a, gl, paper_ids, norm_aliases)
        ids_b = link_molecule(r.molecule_b, r.type_b, r.organism_b, gl, paper_ids, norm_aliases)
        out.append(r.model_copy(update={"gene_ids_a": ids_a, "gene_ids_b": ids_b}))
    return out
