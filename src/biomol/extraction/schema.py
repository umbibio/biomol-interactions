"""The answer format of extraction prompts v2 and v3 (`prompts/extract_v2.txt`, `extract_v3.txt`), as Pydantic models.

The check is strict: every field must be present (except `author_interpretation`, which defaults to `"not stated"` so
v2.4 answers continue to validate), no other field is allowed, fixed-value fields accept only the listed values written
exactly, and nothing is converted ("2" is not a sentence number, "Yes" is not "yes"). A failed check is sent back to
the model once (`extract.py`); it is never fixed in code.

Cross-field consistency issues (e.g. a filled `state` without `type == "protein state"`, or an earlier-work row carrying
this paper's experiment) are recorded non-destructively by `qa_flags()` on `CheckedRelationship`: code flags facts and
never drops or alters a row.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

MoleculeType = Literal["protein", "protein state", "gene or DNA", "RNA", "small molecule", "complex"]
Source = Literal["this paper", "earlier work"]
Effect = Literal["increase", "decrease", "binds", "member of", "same complex", "proximity", "co-purification",
                 "reads", "occupies", "depends on", "phosphorylates", "dephosphorylates", "acetylates",
                 "deacetylates", "methylates", "demethylates", "ubiquitinates", "deubiquitinates", "cleaves",
                 "activates", "inhibits", "recruits", "localizes", "stabilizes", "destabilizes",
                 "no effect", "other"]
RegulationLevel = Literal["regulates", "candidate direct target", "direct regulation", ""]
WhatChanged = Literal["mRNA level", "protein level", "activity", "modification", "binding", "location",
                      "cell share", "parasite growth or number", "other"]
EvidenceType = Literal["purified proteins or in vitro assay", "structure", "pulled down together from cells",
                       "one-on-one test", "large screen", "removed or added A, then measured B",
                       "drug or inhibitor only", "not clear"]
ModificationType = Literal["phosphorylation", "dephosphorylation", "acetylation", "deacetylation", "methylation",
                           "demethylation", "ubiquitination", "deubiquitination", "cleavage", "other", ""]
AuthorInterpretation = Literal["supports", "rejects", "ambiguous", "not stated"]
Direct = Literal["yes", "no", "unknown"]
Direction = Literal["increase", "decrease", "not measured"]
YesNo = Literal["yes", "no"]

MODIFICATION_EFFECTS = frozenset({
    "phosphorylates", "dephosphorylates", "acetylates", "deacetylates",
    "methylates", "demethylates", "ubiquitinates", "deubiquitinates", "cleaves",
})
NON_DIRECTIONAL_EFFECTS = frozenset({
    "binds", "member of", "same complex", "proximity", "co-purification", "occupies", "reads",
})


class AssayNote(BaseModel):
    """A lab tool that measured a relationship. A lab tool is never a relationship, so it is never a row."""
    model_config = ConfigDict(extra="forbid", strict=True)

    tool: str = Field(min_length=1)
    measured: str
    experiment: str


class Relationship(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    molecule_a: str = Field(min_length=1)
    molecule_b: str = Field(min_length=1)
    type_a: MoleculeType
    type_b: MoleculeType
    state_a: str
    state_b: str
    part_of_a: str
    part_of_b: str
    tag_a: str
    tag_b: str
    organism_a: str = Field(min_length=1)
    organism_b: str = Field(min_length=1)
    source: Source
    cited_ref: str
    effect: Effect
    effect_note: str
    complex_members: list[str]
    regulation_level: RegulationLevel
    site: str
    site_resolved: YesNo
    what_changed: WhatChanged
    modification_type: ModificationType
    readout: str
    authors_conclusion: str
    author_interpretation: AuthorInterpretation = "not stated"
    experiment: str
    evidence_type: list[EvidenceType] = Field(min_length=1)
    direction: Direction
    direct: Direct
    used_to_measure: str
    screen_hit: YesNo
    followed_up: YesNo
    followup_experiment: str
    disagrees_with_earlier: YesNo
    context: str
    hedged: YesNo
    hedge_words: str
    sentence_numbers: list[int] = Field(min_length=1)
    note: str

    @field_validator("sentence_numbers")
    @classmethod
    def _numbers_exist(cls, v: list[int], info: ValidationInfo) -> list[int]:
        """When the text is known (validation context `n_sentences`), every number must be one of its sentences."""
        n = (info.context or {}).get("n_sentences")
        bad = [x for x in v if n is not None and not 1 <= x <= n]
        if bad:
            raise ValueError(f"sentence numbers {bad} are not in the text, which has sentences 1 to {n}")
        return v

    @model_validator(mode="after")
    def _other_needs_note(self) -> Relationship:
        if self.effect == "other" and not self.effect_note.strip():
            raise ValueError('effect is "other", so effect_note must say what it is')
        return self


def qa_flags(r: Relationship) -> list[str]:
    """Deterministic cross-field consistency checks. Returns human-readable flags without altering the row."""
    flags: list[str] = []
    if (r.state_a or r.part_of_a) and r.type_a != "protein state":
        flags.append('state_a/part_of_a set but type_a is not "protein state"')
    if (r.state_b or r.part_of_b) and r.type_b != "protein state":
        flags.append('state_b/part_of_b set but type_b is not "protein state"')
    if r.source == "earlier work":
        if r.evidence_type != ["not clear"]:
            flags.append('earlier work should have evidence_type ["not clear"]')
        if r.experiment.strip() or r.readout.strip():
            flags.append("earlier work should leave experiment and readout empty")
        if not r.cited_ref.strip():
            flags.append("earlier work missing cited_ref")
    if r.effect in MODIFICATION_EFFECTS:
        if not r.modification_type:
            flags.append(f'effect "{r.effect}" missing modification_type')
        if r.what_changed != "modification":
            flags.append(f'effect "{r.effect}" has what_changed="{r.what_changed}" instead of "modification"')
    if r.effect in NON_DIRECTIONAL_EFFECTS and r.direction != "not measured":
        flags.append(f'non-directional effect "{r.effect}" has direction="{r.direction}"')
    if r.site_resolved == "yes" and not r.site.strip():
        flags.append('site_resolved is "yes" but site is empty')
    if r.screen_hit == "no" and (r.followed_up == "yes" or r.followup_experiment.strip()):
        flags.append('screen_hit is "no" but followed_up/followup_experiment is set')
    return flags


class Extraction(BaseModel):
    """The model's whole answer."""
    model_config = ConfigDict(extra="forbid", strict=True)

    summary: str = Field(min_length=1)
    assay_notes: list[AssayNote]
    relationships: list[Relationship]


class CheckedRelationship(Relationship):
    """A relationship after the code checks: the cited sentences copied in, citation check, cross-field QA flags,
    optional reference resolution, evidence tier, and linked gene IDs. Checks only add fields; never remove a row."""
    quote: str
    citation: Literal["ok", "citation unclear"]
    citation_note: str
    qa_flags: list[str] = Field(default_factory=list)
    cited_pmid: str = ""
    cited_doi: str = ""
    tier: str = ""
    gene_ids_a: list[str] = Field(default_factory=list)
    gene_ids_b: list[str] = Field(default_factory=list)
