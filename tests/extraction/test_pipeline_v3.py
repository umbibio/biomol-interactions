"""Tests for the v3 prompt, cross-field QA flags, Structured Outputs schema, Chat Completions adapter,
<ref-list> PMID resolution, evidence-tier routing, post-extraction gene linking and the Bayesian KB export.
Offline; no API calls."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from biomol.extraction import config
from biomol.extraction.export_kb import export_bayesian_kb, relation_family, sign_of
from biomol.extraction.extract import (
    add_checks,
    chat_completions_complete,
    extract,
    extraction_json_schema,
    sent_part,
)
from biomol.extraction.fulltext import numbered_paper, resolve_cited_ref
from biomol.extraction.link import link_relationships
from biomol.extraction.schema import Extraction, Relationship, qa_flags
from biomol.extraction.sentences import number_sentences, split_sentences
from biomol.extraction.tier import classify_tier


def _rel(**over) -> dict:
    r = {
        "molecule_a": "PfGCN5", "molecule_b": "histone H3",
        "type_a": "protein", "type_b": "protein state",
        "state_a": "", "state_b": "H3K9ac",
        "part_of_a": "", "part_of_b": "", "tag_a": "", "tag_b": "",
        "organism_a": "P. falciparum", "organism_b": "P. falciparum",
        "source": "this paper", "cited_ref": "",
        "effect": "acetylates", "effect_note": "",
        "complex_members": [], "regulation_level": "",
        "site": "K9", "site_resolved": "yes",
        "what_changed": "modification", "modification_type": "acetylation",
        "readout": "PfGCN5 acetylated H3K9 in vitro",
        "authors_conclusion": "PfGCN5 directly acetylates H3K9",
        "author_interpretation": "supports",
        "experiment": "in vitro HAT assay",
        "evidence_type": ["purified proteins or in vitro assay"],
        "direction": "increase", "direct": "yes", "used_to_measure": "",
        "screen_hit": "no", "followed_up": "no", "followup_experiment": "",
        "disagrees_with_earlier": "no", "context": "purified proteins",
        "hedged": "no", "hedge_words": "", "sentence_numbers": [1], "note": "in vitro",
    }
    r.update(over)
    return r


def _extraction(rels: list[dict], **over) -> dict:
    return {"summary": "Test paper summary.", "assay_notes": [], "relationships": rels, **over}


# --- Prompt v3 & Schema ---

def test_prompt_v3_full_output_example_and_curation_note():
    raw = (config.PROMPT_PATH.parent / "extract_v3.txt").read_text()
    assert "\n---\nCURATION NOTE" in raw
    body = sent_part(raw)
    assert "CURATION NOTE" not in body
    example = body[body.index('{"summary"', body.index("FULL OUTPUT EXAMPLE")):body.rindex("}") + 1]
    e = Extraction.model_validate_json(example, context={"n_sentences": 2})
    assert len(e.relationships) == 1
    assert e.relationships[0].author_interpretation == "supports"
    assert qa_flags(e.relationships[0]) == []


def test_v3_new_verbs_and_qa_flags():
    for verb in ("recruits", "localizes", "stabilizes", "destabilizes"):
        r = Relationship.model_validate(_rel(effect=verb, what_changed="location", modification_type="",
                                             type_b="protein", state_b="", site="", site_resolved="no"))
        assert r.effect == verb

    bad_state = Relationship.model_validate(_rel(type_b="protein", state_b="H3K9ac"))
    assert any("protein state" in f for f in qa_flags(bad_state))

    bad_earlier = Relationship.model_validate(_rel(source="earlier work", cited_ref="", experiment="ChIP"))
    eflags = qa_flags(bad_earlier)
    assert len(eflags) == 3

    bad_dir = Relationship.model_validate(_rel(effect="binds", direction="increase", what_changed="binding",
                                               modification_type="", type_b="protein", state_b="",
                                               site="", site_resolved="no"))
    assert any("non-directional" in f for f in qa_flags(bad_dir))

    bad_site = Relationship.model_validate(_rel(site="", site_resolved="yes"))
    assert any("site_resolved" in f for f in qa_flags(bad_site))

    bad_screen = Relationship.model_validate(_rel(screen_hit="no", followed_up="yes"))
    assert any("screen_hit" in f for f in qa_flags(bad_screen))


def test_strict_json_schema_has_additional_properties_false():
    s = extraction_json_schema()
    assert s["additionalProperties"] is False
    assert set(s["required"]) == {"summary", "assay_notes", "relationships"}
    rel_def = s["$defs"]["Relationship"]
    assert rel_def["additionalProperties"] is False
    assert "author_interpretation" in rel_def["required"]


# --- Grounding fallback & Chat Completions adapter ---

def test_local_grounding_fallback_suggests_neighbor_sentence():
    sents = {
        1: "PfGCN5 was knocked down in blood-stage parasites.",
        2: "This treatment markedly reduced H3K9ac levels.",
    }
    e = Extraction.model_validate(_extraction([_rel(sentence_numbers=[2])]))
    rows = add_checks(e, sents)
    assert rows[0].citation == "citation unclear"
    assert "possible match in sentence(s) [1]" in rows[0].citation_note


def test_chat_completions_adapter_and_cache(monkeypatch, tmp_path):
    from biomol.extraction import extract as ex

    class FakeChatCompletions:
        def __init__(self):
            self.calls = 0

        def create(self, **payload):
            self.calls += 1
            assert "messages" in payload and payload["messages"][0]["role"] == "system"
            out = {
                "model": payload["model"],
                "choices": [{"message": {"role": "assistant", "content": json.dumps(_extraction([]))}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 5},
            }
            return type("R", (), {"model_dump": lambda self, **kw: out})()

    fake_chat = FakeChatCompletions()
    fake_client = type("C", (), {"chat": type("Ch", (), {"completions": fake_chat})()})()
    monkeypatch.setattr(config, "CACHE", tmp_path)
    monkeypatch.setattr(ex, "_client", lambda: fake_client)

    numbered = number_sentences(split_sentences("PfGCN5 acetylates H3K9ac."))
    run1 = extract("p1", numbered, complete=chat_completions_complete, tool_log=None)
    run2 = extract("p1", numbered, complete=chat_completions_complete, tool_log=None)
    assert run1.status == "passed first time" and run2.status == "passed first time"
    assert fake_chat.calls == 1
    assert run1.calls[0]["cache_hit"] is False and run2.calls[0]["cache_hit"] is True


# --- <ref-list> PMID resolution & optional compact tables ---

XML_WITH_REFS_AND_TABLE = b"""<article><front><article-meta>
<title-group><article-title>PfGCN5 regulates H3K9ac</article-title></title-group>
<abstract><p>PfGCN5 acetylates H3K9ac [1].</p></abstract>
</article-meta></front>
<body>
<sec><title>Results</title>
  <p>PfGCN5 acetylated H3K9ac in vitro.</p>
  <table-wrap><label>Table 1</label><caption><p>Validated substrates.</p></caption>
    <table><tr><th>Enzyme</th><th>Substrate</th></tr><tr><td>PfGCN5</td><td>H3K9ac</td></tr></table>
  </table-wrap>
</sec>
</body>
<back><ref-list>
  <ref id="B1"><label>1</label><element-citation>
    <article-title>Earlier HAT study</article-title><year>2018</year>
    <pub-id pub-id-type="pmid">29999999</pub-id>
    <pub-id pub-id-type="doi">10.1000/hat.2018</pub-id>
  </element-citation></ref>
</ref-list></back>
</article>"""


def test_ref_list_resolution_and_optional_tables():
    paper_no_tables = numbered_paper(XML_WITH_REFS_AND_TABLE, include_tables=False)
    assert "Validated substrates" not in paper_no_tables.text
    assert "Earlier HAT study" not in paper_no_tables.text
    assert resolve_cited_ref("[1]", paper_no_tables.references) == ("29999999", "10.1000/hat.2018")
    assert resolve_cited_ref("B1", paper_no_tables.references) == ("29999999", "10.1000/hat.2018")

    paper_with_tables = numbered_paper(XML_WITH_REFS_AND_TABLE, include_tables=True)
    assert "## Tables" in paper_with_tables.text
    assert "PfGCN5 | H3K9ac" in paper_with_tables.text


# --- Evidence-tier classification ---

def test_classify_tier_routes_all_categories():
    assert classify_tier(Relationship.model_validate(_rel())) == "targeted_gold_standard"
    assert classify_tier(Relationship.model_validate(_rel(source="earlier work", cited_ref="[1]",
                                                          experiment="", readout="",
                                                          evidence_type=["not clear"]))) == "earlier_work_lead"
    assert classify_tier(Relationship.model_validate(_rel(effect="occupies", direction="not measured",
                                                          what_changed="binding", modification_type=""))) == "chip_occupancy"
    assert classify_tier(Relationship.model_validate(_rel(organism_b="human"))) == "parasite_host"
    assert classify_tier(Relationship.model_validate(_rel(effect="no effect", direction="not measured"))) == "non_effect_or_rejected"
    assert classify_tier(Relationship.model_validate(_rel(author_interpretation="rejects"))) == "non_effect_or_rejected"
    assert classify_tier(Relationship.model_validate(_rel(effect="proximity", direction="not measured",
                                                          screen_hit="yes", followed_up="no",
                                                          evidence_type=["large screen"]))) == "high_throughput_or_indirect"
    # Screen hit with targeted follow-up promotes to targeted_gold_standard
    assert classify_tier(Relationship.model_validate(_rel(effect="co-purification", direction="not measured",
                                                          screen_hit="yes", followed_up="yes",
                                                          followup_experiment="co-IP western",
                                                          evidence_type=["large screen", "pulled down together from cells"]))) == "targeted_gold_standard"


# --- Post-extraction gene linking ---

def test_link_relationships_uses_dictionary_and_in_paper_id_disambiguation():
    e = Extraction.model_validate(_extraction([
        _rel(molecule_a="PfAP2-HS", molecule_b="HSP90", type_b="protein", state_b="", site="",
             site_resolved="no", effect="increase", what_changed="mRNA level", modification_type="",
             regulation_level="regulates", sentence_numbers=[1]),
        _rel(molecule_a="MSPDBL2", molecule_b="Basigin", organism_b="human", type_b="protein", state_b="",
             site="", site_resolved="no", effect="binds", direction="not measured", what_changed="binding",
             modification_type="", sentence_numbers=[2]),
    ]))
    sents = {
        1: "PfAP2-HS activates HSP90 (PF3D7_0708400) transcription during heat shock.",
        2: "MSPDBL2 binds human Basigin on erythrocytes.",
    }
    checked = add_checks(e, sents)
    linked = link_relationships(checked, " ".join(sents.values()),
                                curated_aliases={"MSPDBL2": "PF3D7_1036300"})
    assert linked[0].gene_ids_a == ["PF3D7_1342900"]
    assert linked[0].gene_ids_b == ["PF3D7_0708400"]      # disambiguated from 2 HSP90 genes via paper ID
    assert linked[1].gene_ids_a == ["PF3D7_1036300"]      # via curated alias
    assert linked[1].gene_ids_b == []                     # host protein skipped


# --- Bayesian KB Export & Benchmark Evaluation ---

def test_bayesian_kb_export_and_sign_arithmetic(tmp_path: Path):
    e = Extraction.model_validate(_extraction([
        _rel(),
        _rel(molecule_a="PfSir2a", molecule_b="PfAlba3", type_b="protein", state_b="",
             effect="deacetylates", modification_type="deacetylation", direction="decrease",
             site="K23", sentence_numbers=[1]),
        _rel(molecule_a="PfGCN5", molecule_b="SAGA complex", type_b="complex", state_b="",
             effect="member of", complex_members=["PfGCN5", "PfADA2"], direction="not measured",
             what_changed="binding", modification_type="", site="", site_resolved="no",
             sentence_numbers=[1]),
    ]))
    checked = add_checks(e, {1: "PfGCN5 acetylates H3K9ac and is a member of SAGA complex; PfSir2a deacetylates PfAlba3."})
    assert sign_of(checked[0]) == "+1" and relation_family(checked[0]) == "ptm"
    assert sign_of(checked[1]) == "-1"
    assert sign_of(checked[2]) == "unknown"

    edges_p, comp_p = export_bayesian_kb({"12345": checked}, tmp_path)
    with edges_p.open() as f:
        edges = list(csv.DictReader(f, delimiter="\t"))
    with comp_p.open() as f:
        complexes = list(csv.DictReader(f, delimiter="\t"))
    assert len(edges) == 2 and [x["sign"] for x in edges] == ["+1", "-1"]
    assert len(complexes) == 1 and complexes[0]["complex_name"] == "SAGA complex"


def test_a_rejected_row_is_never_signed_and_earlier_work_is_marked(tmp_path: Path):
    """The authors argue the relationship does not hold, so the measured direction must not become a sign; and a
    row cited from an earlier paper is marked, so it cannot reach inference as a measured claim by accident."""
    e = Extraction.model_validate(_extraction([
        _rel(effect="decrease", modification_type="", what_changed="protein level", site="", site_resolved="no",
             state_b="", type_b="protein", molecule_b="PfAlba3", direction="decrease",
             author_interpretation="rejects", readout="the level fell by 7%, within the error of the assay"),
        _rel(source="earlier work", cited_ref="[12]", evidence_type=["not clear"], experiment="", readout="",
             direct="unknown"),
    ]))
    checked = add_checks(e, {1: "PfGCN5 acetylates H3K9ac; PfAlba3 levels were unchanged."})
    assert sign_of(checked[0]) == "unknown"          # not "-1", although direction is decrease
    assert classify_tier(checked[1]) == "earlier_work_lead"

    edges_p, _ = export_bayesian_kb({"12345": checked}, tmp_path)
    with edges_p.open() as f:
        edges = list(csv.DictReader(f, delimiter="\t"))
    rejected = next(x for x in edges if x["author_interpretation"] == "rejects")
    assert rejected["sign"] == "unknown" and rejected["earlier_work_lead"] == ""
    cited = next(x for x in edges if x["evidence_tier"] == "earlier_work_lead")
    assert cited["earlier_work_lead"] == "yes"


def test_the_stage_runs_prompt_v2_and_sends_no_schema_unless_asked():
    """The 2026-12-26 revert: what the model is asked goes back to v2 with no schema in the payload, which is what
    makes every answer cached before 2026-12-26 reachable again. v3 stays in the repo as an archive."""
    assert config.PROMPT_VERSION == "v2" and config.PROMPT_PATH.name == "extract_v2.txt"
    assert config.STRUCTURED_OUTPUTS is False
    assert config.PROMPT_PATH.with_name("extract_v3.txt").exists()
