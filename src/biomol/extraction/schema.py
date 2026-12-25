"""The answer format of extraction prompt v2 (the FIELDS section of `prompts/extract_v2.txt`), as Pydantic models.

The check is strict: every field must be present, no other field is allowed, fixed-value fields accept only the
listed values written exactly, and nothing is converted ("2" is not a sentence number, "Yes" is not "yes"). A
failed check is sent back to the model once (`extract.py`); it is never fixed in code.

This replaced the v1 format (prompts v1 and v1b): answers cached from those runs no longer pass this check, so the
trial and stage-2 runs can no longer be revalidated (they reproduce only at commit 8dd5a28, where their code and
prompts still exist; both modules were deleted once their prompts went).

The prompt's December edit (v2.1) changes this format again: `state_a`/`state_b` (a mark or other modified form is
a state of its molecule, not a molecule of its own), `direction`, and a top-level `assay_notes` list are new, and
"histone mark" and "lab tool" are gone from the molecule types (a lab tool is never a relationship). Answers cached
from stage 3 runs 1 and 2 therefore no longer pass this check either (they reproduce at commits a15f989 and 9ad029e).

The 2026-12-22 edit (v2.4) changes it once more: `authors_conclusion` (what the authors say the result means, kept
apart from `readout`, which holds what was measured) is a new required field, and `no effect` is a new effect, for
a measured non-effect. The v2.2 and v2.3 runs therefore no longer replay either (they reproduce at commits d663cc1
and e9208df).
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

MoleculeType = Literal["protein", "protein state", "gene or DNA", "RNA", "small molecule", "complex"]
Source = Literal["this paper", "earlier work"]
Effect = Literal["increase", "decrease", "binds", "member of", "same complex", "proximity", "co-purification",
                 "reads", "occupies", "depends on", "phosphorylates", "dephosphorylates", "acetylates",
                 "deacetylates", "methylates", "demethylates", "ubiquitinates", "deubiquitinates", "cleaves",
                 "activates", "inhibits", "no effect", "other"]
RegulationLevel = Literal["regulates", "candidate direct target", "direct regulation", ""]
WhatChanged = Literal["mRNA level", "protein level", "activity", "modification", "binding", "location",
                      "cell share", "parasite growth or number", "other"]
EvidenceType = Literal["purified proteins or in vitro assay", "structure", "pulled down together from cells",
                       "one-on-one test", "large screen", "removed or added A, then measured B",
                       "drug or inhibitor only", "not clear"]
ModificationType = Literal["phosphorylation", "dephosphorylation", "acetylation", "deacetylation", "methylation",
                           "demethylation", "ubiquitination", "deubiquitination", "cleavage", "other", ""]
Direct = Literal["yes", "no", "unknown"]
Direction = Literal["increase", "decrease", "not measured"]
YesNo = Literal["yes", "no"]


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


class Extraction(BaseModel):
    """The model's whole answer."""
    model_config = ConfigDict(extra="forbid", strict=True)

    summary: str = Field(min_length=1)
    assay_notes: list[AssayNote]
    relationships: list[Relationship]


class CheckedRelationship(Relationship):
    """A relationship after the code checks: the cited sentences copied in, and whether both names are in them.
    The checks only add fields; they never remove a row."""
    quote: str
    citation: Literal["ok", "citation unclear"]
    citation_note: str
