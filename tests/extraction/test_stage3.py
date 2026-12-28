"""Name matching (names.py) and the stage-3 judging arithmetic. Offline; made-up rows only."""
from types import SimpleNamespace

from biomol.extraction.names import candidates, name_keys, same_molecule
from biomol.extraction.stage3 import comparison, model_rows


def test_case_prefix_greek_and_dashes():
    assert same_molecule("PfAP2-HS", "AP2-HS")
    assert same_molecule("PFAP2-HS", "ap2-hs")
    assert same_molecule("P. falciparum CDPK1", "CDPK1")
    assert same_molecule("EBL1", "ebl1")
    assert same_molecule("PfPKα", "PKalpha")
    assert same_molecule("hsp70–1", "hsp70-1")


def test_experiment_tags_come_off_but_real_suffixes_stay():
    assert same_molecule("Protein X-HA", "Protein X")
    assert same_molecule("PfSET2-3xHA-glmS", "SET2")
    assert same_molecule("GFP-PfARO", "ARO")
    assert same_molecule("AP2-G::GFP", "AP2-G")
    assert name_keys("PfAP2-HS") == {"ap2hs"}                    # HS is part of the name, not a tag
    assert name_keys("hsp70-1") == {"hsp701"}
    assert not same_molecule("AP2-HS", "AP2")
    assert not same_molecule("hsp70-1", "hsp70")


def test_a_prime_is_part_of_the_name():
    """CK2α and CK2α' are two subunits. The prime is punctuation, so stripping it made their rows one group."""
    assert not same_molecule("CK2α", "CK2α'")
    assert same_molecule("PfCK2α'", "CK2α\u2019") and same_molecule("CK2α\u2032", "CK2alpha'")
    assert name_keys("CK2α'") == {"ck2alpha'"}
    assert name_keys("CK2α'-HA") == {"ck2alpha'"}            # the tag comes off, the prime stays
    assert not same_molecule("PfSET10", "PfSET10'")
    assert same_molecule("5'-nucleotidase", "5' nucleotidase")   # a prime inside a name is punctuation as before


def test_bracketed_alternatives():
    assert name_keys("plasmepsin X (PMX)") == {"plasmepsinxpmx", "plasmepsinx", "pmx"}
    assert same_molecule("plasmepsin X (PMX)", "PMX")
    assert same_molecule("Plasmepsin X", "plasmepsin X (PMX)")
    assert not same_molecule("PMX", "Plasmepsin X")                # no bracket, no link: left to the reader
    assert not same_molecule("plasmepsin X (PMX)", "PMV")


def test_a_mark_name_matches_a_mark_name():
    assert same_molecule("H3K9ac", "H3K9ac")
    assert same_molecule("H3K64me3", "H3 K64me3")
    assert same_molecule("H3R2me2s", "h3r2me2s")
    assert not same_molecule("H3K9ac", "H3K9me3")
    assert not same_molecule("H3K9ac", "histone H3")                # histone plus a site is not the mark
    assert candidates(checked("PfGCN5", "H3K9ac"), [rel("GCN5", "H3K9ac", effect="acetylates"),
                                                    rel("GCN5", "histone H3", effect="acetylates")]) \
        == [(0, "same order")]


def test_a_mark_in_the_state_field_matches_a_checked_mark():
    """Prompt v2.1 puts the mark in state_b and the histone in molecule_b, so the checked mark must still match."""
    rows = [rel("GCN5", "histone H3", effect="acetylates", state_b="H3K9ac"),
            rel("GCN5", "histone H3", effect="acetylates"),
            rel("GCN5", "histone H3", effect="acetylates", state_b="H3K14ac")]
    assert candidates(checked("PfGCN5", "H3K9ac"), rows) == [(0, "same order")]
    assert candidates(checked("PfGCN5", "PfH2B.Zac"), [rel("GCN5", "H2B.Z", state_b="H2B.Zac")]) \
        == [(0, "same order")]


def rel(a, b, effect="increase", state_a="", state_b="", **kw):
    return SimpleNamespace(molecule_a=a, molecule_b=b, state_a=state_a, state_b=state_b,
                           organism_a="not stated", organism_b="not stated", direction="not measured",
                           effect=effect, site="", effect_note="", regulation_level="",
                           what_changed="mRNA level", direct="unknown", source="this paper",
                           evidence_type=["removed or added A, then measured B"], sentence_numbers=[3],
                           quote="q", **kw)


def checked(a, b, row=2):
    return {"gene_a/molecule": a, "gene_b": b, "effect_of_a_on_b": "increase", "csv_row": row, "sentence": "s",
            "what_changed": ""}


def test_candidates_either_order_and_effect_is_not_judged():
    rows = [rel("AP2-HS", "hsp70-1", effect="decrease"), rel("hsp70-1", "PfAP2-HS"), rel("AP2-HS", "hsp90")]
    assert candidates(checked("PfAP2-HS", "hsp70-1"), rows) == [(0, "same order"), (1, "reversed")]
    assert candidates(checked("PfAP2-HS", "hsp101"), rows) == []


def paper(pid, rows):
    return {"paper_id": pid, "checked": rows, "full": SimpleNamespace(section_of={3: "Results"})}


def test_comparison_keeps_every_checked_row_and_never_says_wrong():
    p1 = paper("1", [checked("PfAP2-HS", "hsp70-1", 2), checked("PfAP2-HS", "hsp70-1", 3),
                     checked("PfAP2-HS", "hsp101", 4)])
    p2 = paper("2", [checked("A", "B", 5)])
    runs = {"1": SimpleNamespace(status="passed first time", relationships=[rel("AP2-HS", "hsp70-1")]),
            "2": SimpleNamespace(status="failed", relationships=[])}
    m = model_rows([p1, p2], runs)
    assert [x["id"] for x in m] == ["m001"] and m[0]["candidate_for_csv_rows"] == "2, 3"
    out = comparison([p1, p2], runs, m)
    assert [x["csv_row"] for x in out] == [2, 3, 4, 5]               # duplicates are not merged
    assert [x["status"] for x in out] == ["1 candidate(s)", "1 candidate(s)", "no candidate found", "paper failed"]
    assert out[0]["candidates"].startswith("m001 | AP2-HS -> hsp70-1")
    assert all(x["found"] == "" and x["effect_matches"] == "" for x in out)


# --- organism prefixes, longest first (the "human CK2α" miss) ---

def test_organism_prefixes_are_tried_longest_first():
    assert name_keys("human CK2α") == {"ck2alpha"}                # "human" before "hu": never "manck2alpha"
    assert same_molecule("human CK2α", "HuCK2α")
    assert same_molecule("HuCK2α", "CK2α")
    assert same_molecule("Homo sapiens CK2α", "CK2α")
    assert same_molecule("Plasmodium falciparum CDPK1", "PfCDPK1")  # "p. falciparum" before "pf"
    assert name_keys("HuR") == {"hur"}                              # a prefix goes only if 2+ characters are left
    assert name_keys("H3K9ac") == {"h3k9ac"} and name_keys("hsp70-1") == {"hsp701"}


def test_a_long_form_with_its_abbreviation_in_brackets_matches_either_form():
    assert same_molecule("casein kinase 2α (CK2α)", "CK2α")
    assert same_molecule("casein kinase 2α (CK2α)", "casein kinase 2 alpha")
    assert same_molecule("human casein kinase 2α (HuCK2α)", "human CK2α")
    rows = [rel("HuCK2α", "VAR2CSA", effect="phosphorylates"), rel("VAR2CSA", "casein kinase 2α (CK2α)")]
    assert candidates(checked("human CK2α", "VAR2CSA"), rows) == [(0, "same order"), (1, "reversed")]


# --- duplicates and counts ---

BASE = {"molecule_a": "Kinase X", "molecule_b": "Protein Y", "type_a": "protein", "type_b": "protein",
        "state_a": "", "state_b": "", "direction": "not measured", "part_of_a": "", "part_of_b": "", "tag_a": "", "tag_b": "", "organism_a": "P. falciparum",
        "organism_b": "P. falciparum", "source": "this paper", "cited_ref": "", "effect": "phosphorylates",
        "effect_note": "", "complex_members": [], "regulation_level": "", "site": "Ser50", "site_resolved": "yes",
        "what_changed": "modification", "modification_type": "phosphorylation", "readout": "r",
        "authors_conclusion": "", "experiment": "e",
        "evidence_type": ["purified proteins or in vitro assay"], "direct": "yes", "used_to_measure": "",
        "screen_hit": "no", "followed_up": "no", "followup_experiment": "", "disagrees_with_earlier": "no",
        "context": "c", "hedged": "no", "hedge_words": "", "sentence_numbers": [1], "note": "n"}


def _checked_rel(rel, tier: str):
    from biomol.extraction.schema import CheckedRelationship
    return CheckedRelationship(**rel.model_dump(), quote="q", citation="ok", citation_note="", tier=tier)


def full(**over):
    from biomol.extraction.schema import Relationship
    return Relationship.model_validate({**BASE, **over})


def test_duplicate_groups_match_names_in_either_order_and_keep_sources_and_effects_apart():
    from biomol.extraction.stage3 import differing_fields, duplicate_groups
    rows = [full(molecule_a="PfCK2α", molecule_b="VAR2CSA", site="S433"),
            full(molecule_a="VAR2CSA", molecule_b="CK2α", site="", sentence_numbers=[2]),   # names reversed
            full(molecule_a="PfCK2α", molecule_b="VAR2CSA", source="earlier work", cited_ref="[3]"),
            full(molecule_a="PfCK2α", molecule_b="AP2-G"),
            full(molecule_a="PfCK2α-HA", molecule_b="VAR2CSA", site="", site_resolved="no"),
            full(molecule_a="PfCK2α", molecule_b="VAR2CSA", effect="binds", site="", what_changed="binding",
                 modification_type="")]
    assert duplicate_groups(rows) == [[1, 4]]         # 0: names a site, the other two do not (2026-12-27);
    #                                   2: other source; 3: other pair; 5: another claim, not a copy
    diff = differing_fields([rows[i] for i in (1, 4)])
    assert {"molecule_a", "molecule_b", "site_resolved", "sentence_numbers"} <= set(diff)
    assert "source" not in diff and "effect" not in diff and "readout" not in diff
    assert duplicate_groups(rows[2:4]) == []


def test_two_organisms_for_one_molecule_are_not_duplicates_but_not_stated_matches_any():
    from biomol.extraction.stage3 import duplicate_groups
    pf = dict(molecule_a="PfCK2α", molecule_b="VAR2CSA", site="")
    hu = dict(molecule_a="HuCK2α", molecule_b="VAR2CSA", organism_a="human", site="")
    rows = [full(**pf), full(**hu), full(**pf, sentence_numbers=[2]), full(**hu, sentence_numbers=[2])]
    assert duplicate_groups(rows) == [[0, 2], [1, 3]]                # a parasite and a human kinase: two groups
    same = [full(**hu), full(molecule_a="VAR2CSA", molecule_b="CK2α", organism_a="not stated", site="",
                                organism_b="H. sapiens"),           # reversed; "not stated" matches P. falciparum
            full(**{**hu, "organism_a": "Homo sapiens"})]           # human, H. sapiens, Homo sapiens: one organism
    assert duplicate_groups(same) == [[0, 1, 2]]
    clash = [full(**hu, organism_b="not stated"), full(**pf, organism_b="not stated"),
             full(molecule_a="CK2α", molecule_b="VAR2CSA", organism_a="not stated", site="")]
    assert duplicate_groups(clash) == [[0, 2]]                      # "not stated" joins the first group only
    calf = full(molecule_a="PfGCN5", molecule_b="histone H3", organism_b="calf")
    assert duplicate_groups([calf, full(molecule_a="PfGCN5", molecule_b="histone H3")]) == []
    assert duplicate_groups([calf, full(molecule_a="PfGCN5", molecule_b="histone H3",
                                        organism_b="calf", sentence_numbers=[2])]) == [[0, 1]]


def test_two_directions_for_one_pair_are_not_duplicates_but_one_write_up_twice_is():
    """v2.5: direction is part of the duplicate key. Genome-wide down and promoter up is two findings about one
    pair, so two rows; the same finding written up twice (another readout, another experiment) is one claim, and
    stays a duplicate so the fault is still counted."""
    from biomol.extraction.stage3 import duplicate_groups, duplicate_summary
    opposite = [full(effect="decrease", direction="decrease", readout="genome-wide"),
                full(effect="decrease", direction="increase", readout="at the promoter")]
    assert duplicate_groups(opposite) == []
    twice = [full(effect="decrease", direction="decrease", readout="by ChIP", experiment="ChIP"),
             full(effect="decrease", direction="decrease", readout="by immunoblot", experiment="immunoblot")]
    assert duplicate_groups(twice) == [[0, 1]]
    runs = {"a": SimpleNamespace(relationships=twice + opposite)}
    s = duplicate_summary([{"paper_id": "a"}], runs)
    assert s["groups"] == 1 and s["write_up_only"] == 1 and s["identical"] == 0 and s["claim_differs"] == 0


def test_counts_are_plain_tallies():
    from biomol.extraction.stage3 import other_notes, paper_tallies, tallies
    rels = [full(molecule_b="P1", effect="binds", evidence_type=["one-on-one test"]),
            full(molecule_b="P4", site="", site_resolved="no"),
            full(molecule_b="P4", site="", site_resolved="no", readout="r2"),                        # duplicate of P4
            full(molecule_b="histone H3", type_b="protein state", state_b="H3K9ac", site="K9",
                 effect="acetylates", modification_type="acetylation"),
            full(molecule_a="PfH2B.Z", type_a="protein state", state_a="PfH2B.Zac", molecule_b="P8"),
            full(molecule_b="P9", source="earlier work", cited_ref="[9]"),
            full(molecule_b="P10", effect="other", effect_note="Localises to"),
            full(molecule_b="P11", effect="other", effect_note=" localises  to."),
            full(molecule_b="P12", effect="no effect", direction="not measured",
                 authors_conclusion="the authors read it as no role in invasion")]
    assert tallies(rels) == {"rows": 9, "dup_groups": 1, "largest_group": 2, "state_rows": 2, "earlier_work": 1,
                             "other": 2, "no_effect": 1, "conclusion_rows": 1}
    assert other_notes(rels) == [("localises to", 2)]
    runs = {"a": SimpleNamespace(relationships=rels), "b": SimpleNamespace(relationships=rels[:3])}
    totals = paper_tallies([{"paper_id": "a"}, {"paper_id": "b"}], runs)["all"]
    assert totals["rows"] == 12 and totals["dup_groups"] == 2 and totals["largest_group"] == 2
    assert totals["no_effect"] == 1 and totals["conclusion_rows"] == 1


def test_named_sites_and_consequence_rows_are_not_duplicates_and_nor_is_a_siteless_row():
    from biomol.extraction.stage3 import duplicate_groups
    pair = dict(molecule_a="PfCK2α", molecule_b="VAR2CSA")
    sited = [full(**pair, site=s) for s in ("S433", "S453", "T821", "S980", "S1068")]
    assert duplicate_groups(sited) == []                             # one row per named site is allowed
    siteless = full(**pair, site="", site_resolved="no")
    binds = full(**pair, effect="binds", site="", site_resolved="no", what_changed="binding", modification_type="")
    assert duplicate_groups(sited + [siteless, binds]) == []           # since 2026-12-27 a siteless row beside
    #                                       sited rows is its own row; the binds row is another claim, as before
    assert duplicate_groups([siteless, full(**pair, site="", site_resolved="no")]) == [[0, 1]]   # both siteless
    act = dict(**pair, effect="activates", site="", what_changed="activity", modification_type="")
    assert duplicate_groups(sited + [full(**act)]) == []             # a measured consequence is its own row
    assert duplicate_groups([full(**act), full(**act)]) == [[0, 1]]
    assert duplicate_groups([full(**pair, site="Ser433"), full(**pair, site="S433, S453")]) == [[0, 1]]
    h3 = dict(molecule_a="PfPRMT5", molecule_b="histone H3")
    assert duplicate_groups([full(**h3, site="H3 Arg2"), full(**h3, site="R2"), full(**h3, site="R8")]) == [[0, 1]]


def test_two_claims_about_one_pair_are_not_duplicates_but_are_counted():
    """ONE ROW PER RELATIONSHIP: "A binds B" and "A phosphorylates B" can both be true, so they are two rows and
    not a duplicate group. The pair is still counted, so the signal is not lost."""
    from biomol.extraction.stage3 import duplicate_groups, pairs_with_several_effects
    pair = dict(molecule_a="PfCK2α", molecule_b="VAR2CSA", site="")
    reversed_pair = dict(molecule_a="VAR2CSA", molecule_b="CK2α", site="")
    binds = dict(effect="binds", what_changed="binding", modification_type="")
    rows = [full(**pair), full(**pair, **binds), full(**reversed_pair, **binds)]
    assert duplicate_groups(rows) == [[1, 2]]                        # the two binds rows are the same claim
    assert pairs_with_several_effects(rows) == [("PfCK2α", "VAR2CSA", ["phosphorylates", "binds"])]
    assert pairs_with_several_effects(rows[1:]) == []                # one effect: nothing to report
    earlier = [full(**pair), full(**pair, **binds, source="earlier work", cited_ref="[3]")]
    assert pairs_with_several_effects(earlier) == []                 # this paper and earlier work are kept apart


def test_a_named_state_and_an_empty_one_are_two_rows():
    """Since 2026-12-27 the state must match exactly. The papers behind five groups on the 2026-12-26 sol sheet
    show why: a row naming a mark and a row leaving the state empty were two different measurements in every case
    read (the mark blot against the free-histone assay; total Pf H2B.Z against the acetylated form)."""
    from biomol.extraction.stage3 import duplicate_groups
    h3 = dict(molecule_a="PfGCN5", molecule_b="histone H3", type_b="protein state", effect="acetylates",
              modification_type="acetylation", site="")
    rows = [full(**h3, state_b="H3K9ac"), full(**h3, state_b="H3K14ac"), full(**h3, state_b="")]
    assert duplicate_groups(rows) == []                              # three claims, no copy among them
    assert duplicate_groups([rows[2], full(**h3, state_b="")]) == [[0, 1]]        # two state-less rows still group
    assert duplicate_groups([rows[0], full(**h3, state_b="H3K9ac")]) == [[0, 1]]  # and two of one mark
    mark_as_molecule = full(**{**h3, "molecule_b": "H3K9ac"})        # the claim written the v2.0 way, before the
    assert duplicate_groups([mark_as_molecule, rows[0]]) == []       # mark moved into state: now its own row


def test_one_cited_finding_written_twice_is_a_duplicate_whatever_its_state():
    """40156869 states a result cited from [14] in the Introduction and again in the Discussion, and the model
    wrote a row for each, one naming the acetylated form and one not. Neither measured anything here, which is
    what separates it from two measurements of one pair."""
    from biomol.extraction.stage3 import duplicate_groups
    cited = dict(molecule_a="PfSir2A", molecule_b="Pf H2B.Z", type_b="protein", effect="decrease",
                 direction="decrease", what_changed="protein level", modification_type="", site="",
                 site_resolved="no", source="earlier work", cited_ref="[14]", evidence_type=["not clear"],
                 experiment="", readout="", direct="unknown")
    rows = [full(**cited, state_b="", sentence_numbers=[28]),
            full(**{**cited, "type_b": "protein state"}, state_b="acetylated Pf H2B.Z", sentence_numbers=[390])]
    assert duplicate_groups(rows) == [[0, 1]]
    other_ref = [rows[0], full(**{**cited, "cited_ref": "[31]"}, state_b="acetylated Pf H2B.Z")]
    assert duplicate_groups(other_ref) == []                         # a different paper cited: a different finding
    measured = [rows[0], full(**{**cited, "type_b": "protein state", "experiment": "ChIP-seq",
                                "readout": "the acetylated form rose"}, state_b="acetylated Pf H2B.Z")]
    assert duplicate_groups(measured) == []                          # a row that measured something is not this
    marks = dict(cited, molecule_a="PfGCN5", molecule_b="histone H3", type_b="protein state",
                 effect="acetylates", direction="increase", modification_type="acetylation", cited_ref="[55]")
    two_marks = [full(**marks, state_b="H3K9ac"), full(**marks, state_b="H3K14ac")]
    assert duplicate_groups(two_marks) == []                         # two named marks from one reference are two
    assert duplicate_groups([full(**marks, state_b="H3K9ac"), full(**marks, state_b="")]) == [[0, 1]]


def test_the_summary_tab_totals_the_run_and_keeps_the_provenance():
    """File names are <date>_batch3_<model>.xlsx, so the summary tab carries what the name drops: the model, the
    exact prompt and the commit. Every figure on it is a total of numbers the papers tab already holds."""
    from biomol.extraction import config, judging
    from biomol.extraction.extract import prompt_sha256
    from biomol.extraction.stage3 import sheet_path, summary_facts
    papers = [{"paper_id": "42424253"}, {"paper_id": "41305314"}]
    call = {"cost_usd": 0.5, "cache_hit": True, "prompt_tokens": 100, "completion_tokens": 20}
    runs = {"42424253": SimpleNamespace(relationships=[1, 2], calls=[call], result=None, tool_calls=[1, 2, 3]),
            "41305314": SimpleNamespace(relationships=[], calls=[{**call, "cost_usd": 0.25, "cache_hit": False}],
                                        result=None, tool_calls=[])}
    facts = summary_facts(papers, runs, elapsed_s=185.4)
    assert facts["model"] == config.MODEL and facts["prompt_sha256"] == prompt_sha256()
    assert facts["rows"] == 2 and facts["cost"] == "$0.750" and facts["assay_notes"] == 0
    assert facts["papers"] == 2 and facts["tool_calls"] == 3 and facts["model_calls"] == 2
    assert facts["new_calls"] == 1 and facts["input_tokens"] == 200 and facts["output_tokens"] == 40
    assert sheet_path().name == f"{facts['date']}_batch3_{config.MODEL.rsplit('-', 1)[-1]}.xlsx"

    said = dict(judging.summary_rows(facts))
    assert said["How long it took"] == "3 minutes 5 seconds"          # plain words, not 185.4
    assert said["Cost"] == "$0.750" and said["Papers read"] == "2"      # one call was new: no cache clause
    assert said["Commit"] == facts["commit"] and said["Prompt hash"] == facts["prompt_sha256"]
    assert "ignore this block" in said["For our records"]
    cached = judging.summary_rows({**facts, "new_calls": 0})
    assert "came from our own saved copies" in dict(cached)["How long it took"]


def test_the_working_view_is_a_view_and_explains_every_column():
    """The reader's tabs add nothing: the same rows, the same values, sorted and with two empty columns for the
    answer. Every column of the workbook has a plain-English line in the columns tab."""
    from biomol.extraction import judging
    from biomol.extraction.stage3 import model_rows, view_rows
    rels = [full(molecule_b="P1", effect="binds", evidence_type=["one-on-one test"]),
            full(molecule_b="P2", site="")]
    checked = [_checked_rel(r, tier) for r, tier in zip(rels, ("parasite_host", "targeted_gold_standard"))]
    papers = [{"paper_id": "a", "checked": [], "full": SimpleNamespace(section_of={1: "Results"})}]
    mrows = model_rows(papers, {"a": SimpleNamespace(relationships=checked, status="passed first time")})
    view = view_rows(mrows)
    assert [x["id"] for x in view] == ["m002", "m001"]                # targeted gold standard comes first
    assert set(view[0]) == set(judging.VIEW_COLUMNS)
    assert view[0]["verdict"] == "" and view[0]["curator_note"] == ""
    assert view[0]["molecule_b"] == "P2" and view[1]["tier"] == "parasite_host"
    rows = judging.column_rows(judging.VIEW_COLUMNS, judging.example_values(mrows, {}))
    assert [r[0] for r in rows] == judging.VIEW_COLUMNS
    assert all(r[1] and "No definition" not in r[1] for r in rows)    # every column is explained
    assert dict((r[0], r[3]) for r in rows)["readout"] == "the model"
    assert dict((r[0], r[3]) for r in rows)["tier"] == "the code"
    assert dict((r[0], r[3]) for r in rows)["verdict"] == "you"
    # the model also writes the assay notes and the per-paper summary, which the papers page calls ai_summary
    assert [judging.written_by(c) for c in ("tool", "measured", "ai_summary")] == ["the model"] * 3
    assert "increase" in dict((r[0], r[2]) for r in rows)["direction"]
    assert judging.column_rows(["not_a_column"], {})[0][1].startswith("No definition")


# --- running papers in parallel ---

def test_parallel_run_keeps_paper_order_and_survives_a_crash():
    import threading
    import time

    from biomol.extraction.extract import ExtractionRun
    from biomol.extraction.stage3 import run_papers
    finished, lock = [], threading.Lock()

    def run_one(p):
        i = int(p["paper_id"][1:])
        time.sleep(0.05 * (6 - i))                                   # later papers finish first
        with lock:
            finished.append(p["paper_id"])
        if p["paper_id"] == "p3":
            raise RuntimeError("boom")
        return ExtractionRun(p["paper_id"], status="passed first time")

    papers = [{"paper_id": f"p{i}"} for i in range(1, 6)]
    runs = run_papers(papers, workers=4, run_one=run_one)
    assert finished != sorted(finished)                              # they did finish out of order
    assert list(runs) == ["p1", "p2", "p3", "p4", "p5"]
    assert runs["p3"].status == "failed" and runs["p3"].errors == ["crashed: RuntimeError: boom"]
    assert all(runs[p].status == "passed first time" for p in ("p1", "p2", "p4", "p5"))

    finished.clear()
    run_papers(papers, workers=1, run_one=run_one)
    assert finished == ["p1", "p2", "p3", "p4", "p5"]                # one worker: one after another, as before


def test_budget_counts_the_papers_still_running(monkeypatch):
    import time

    from biomol.extraction import stage3
    from biomol.extraction.extract import ExtractionRun
    monkeypatch.setattr(stage3, "high_cost", lambda p: 1.0)

    def run_one(p):
        time.sleep(0.2)
        return ExtractionRun(p["paper_id"], status="passed first time")

    runs = stage3.run_papers([{"paper_id": f"p{i}"} for i in range(5)], workers=4, budget=2.5, run_one=run_one)
    statuses = [r.status for r in runs.values()]
    assert statuses.count("passed first time") == 2 and statuses.count("not run") == 3


def test_a_failed_paper_shows_as_failed_and_stays_out_of_the_totals():
    from biomol.extraction.extract import ExtractionRun
    from biomol.extraction.stage3 import count_table
    rows = [full(molecule_b="P1"), full(molecule_b="P2", effect="binds", evidence_type=["one-on-one test"])]
    ok = ExtractionRun("p1", status="passed first time", relationships=rows)
    papers = [{"paper_id": "p1"}, {"paper_id": "p2"}]
    now = {"p1": ok, "p2": ExtractionRun("p2", status="failed")}
    before = {"p1": ok, "p2": ExtractionRun("p2", status="passed first time", relationships=rows * 3)}
    table = count_table(papers, now, before)
    assert table[1][1:5] == [6, "failed", 2, "failed"]              # rows and duplicate groups: run 1, this run
    assert table[2][0] == "all (1 papers)" and table[2][1:5] == [2, 2, 0, 0]
    assert count_table(papers, now, None)[2][1:3] == ["", 2]         # no run 1: this run only
