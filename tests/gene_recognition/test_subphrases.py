"""The gene dictionaries, the subphrase rule (gene_list.description_subphrases) and the curated-row scorer.

The subphrase rule counts words over a whole organism, so its thresholds only mean something on the real files:
most tests here read genes/<organism>/gene_dictionary.tsv (committed)."""
import csv

import pytest

from biomol.gene_recognition import evaluate_pf_checked as checked
from biomol.gene_recognition.gene_list import LISTS, NAME_TYPES, GeneList, _name_parts, load, mark_ambiguous
from biomol.gene_recognition.recognise import find_genes


@pytest.fixture(scope="module")
def pf():
    return load("pfalciparum")


def found(sentence, gl):
    return [(m.text, m.gene_ids, m.via_subphrase) for m in find_genes(sentence, gl)]


def test_the_two_examples_are_found(pf):
    # both were already whole names before subphrases (aliases bifunctional_half and no_ribosome_size)
    assert found("dihydrofolate reductase", pf) == [("dihydrofolate reductase", ("PF3D7_0417200",), False)]
    assert found("ribosomal protein P0", pf) == [("ribosomal protein P0", ("PF3D7_1130200",), False)]
    assert _name_parts("bifunctional dihydrofolate reductase-thymidylate synthase, putative") == [
        ["bifunctional", "dihydrofolate", "reductase"], ["thymidylate", "synthase"]]          # the two enzymes apart
    assert _name_parts("erythrocyte membrane protein 1 (PfEMP1), exon 2 | X") == [
        ["erythrocyte", "membrane", "protein", "1"], ["X"]]                                     # name part only


@pytest.mark.parametrize("phrase", ["protein", "putative", "domain containing", "domain-containing protein",
                                    "conserved Plasmodium protein", "Plasmodium protein", "liver stage",
                                    "amino acid", "16 kDa", "heavy chain", "exon 2"])
def test_generic_fragments_are_not_subphrases(pf, phrase):
    assert not any(m.via_subphrase for m in find_genes(f"We saw {phrase} here.", pf))


def test_a_shared_subphrase_keeps_every_gene(pf):
    [(text, ids, via)] = found("pantothenate kinase", pf)
    assert via and set(ids) == {"PF3D7_1420600", "PF3D7_1437400"}      # PANK1 and PANK2: ambiguous, not forced


def test_a_subphrase_goes_to_every_gene_whose_description_holds_it(pf):
    # cut from LDH2's 'lactate dehydrogenase 2'; LDH's description is 'L-lactate dehydrogenase'
    [(text, ids, via)] = found("lactate dehydrogenase", pf)
    assert via and set(ids) == {"PF3D7_1324900", "PF3D7_1325200"}


def test_subphrase_found_inside_a_longer_name(pf):
    [(text, ids, via)] = found("nicotinic acid mononucleotide adenylyltransferase", pf)
    assert via and ids == ("PF3D7_1327600",)


def gl_with(names, subs):
    gl = GeneList(lowercase_symbols=True)
    for gid, name in names.items():
        gl.add(gid, gid, "1", [name])
    for gid in {g for v in subs.values() for g in v}:
        gl.taxon[gid] = "1"
    gl.sub_index = {k: set(v) for k, v in subs.items()}
    gl.spaced |= set(subs)
    return gl


def test_subphrase_never_cuts_a_whole_name():
    gl = gl_with({"A": "AMA1", "B": "kinase"}, {"amaprotein": {"C"}, "pantothenatekinase": {"P1", "P2"}})
    # 'AMA1' is a whole name; no subphrase overlaps it partly
    assert [m.text for m in find_genes("AMA1 protein", gl)] == ["AMA1"]
    # a longer subphrase may replace a whole name it fully contains ('kinase' inside 'pantothenate kinase')
    [m] = find_genes("pantothenate kinase", gl)
    assert m.via_subphrase and m.gene_ids == ("P1", "P2") and m.ambiguous


@pytest.mark.parametrize("organism,n_genes", [("pfalciparum", 5720), ("tgondii", 8778)])
def test_dictionary_file(organism, n_genes):
    with LISTS[organism]["path"].open(newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    assert list(rows[0]) == ["gene_id", "name", "name_type", "ambiguous", "source"]
    assert {r["name_type"] for r in rows} <= set(NAME_TYPES)
    assert len({r["gene_id"] for r in rows}) == n_genes                       # every gene has a row
    stored = [(r["gene_id"], r["name"], r["name_type"], r["ambiguous"]) for r in rows]
    again = [(r["gene_id"], r["name"], r["name_type"], r["ambiguous"]) for r in mark_ambiguous([dict(r) for r in rows])]
    assert stored == again                                                     # `ambiguous` is up to date


def test_gene_ids_and_added_names(pf):
    assert found("PF3D7_0709000 is CRT", pf)[0][1] == ("PF3D7_0709000",)     # a bare gene ID is a name
    assert found("PfYdj1", pf)[0][1] == found("Ydj1", pf)[0][1] == ("PF3D7_1437900",)
    assert found("PfBlm", pf)[0][1] == found("PfBLM", pf)[0][1] == ("PF3D7_0918600",)
    assert found("VAR2CSA", pf)[0][1] == ("PF3D7_1200600",)   # not also the 'VAR2CSA uORF' (rule name dropped)
    assert load("tgondii").lookup("gra20") == {"TGME49_200010"}


def test_checked_resolve(pf):
    assert checked.resolve("PfAMA1", pf) == ({"PF3D7_1133400"}, "as written")
    assert checked.resolve("AP2-G.V_{2163}", pf) == ({"PF3D7_1222600"}, "before the variant suffix")
    assert checked.resolve("P. falciparum α-tubulin-1", pf)[0] == {"PF3D7_0903700"}
    assert len(checked.resolve("hsp90", pf)[0]) == 2                          # ambiguous stays ambiguous
    ids, angle = checked.resolve("PfCSS-PfPTRAMP", pf)
    assert ids == {"PF3D7_1404700"} and "PfPTRAMP not in dictionary" in angle
    assert checked.resolve("Basigin", pf) == (set(), "not in dictionary")


def test_checked_name_span():
    assert checked.name_span("PMX", "cleaved by PM X today") == (11, 15)
    assert checked.name_span("pfap2-g", "pfap2-g5 and pfap2-g") == (13, 20)   # not inside 'pfap2-g5'


def test_checked_outcome():
    assert checked.outcome({"A"}, {"A"}) == "right"
    assert checked.outcome({"A"}, {"A", "B"}) == "ambiguous"
    assert checked.outcome({"A", "B"}, {"A"}) == "partial"
    assert checked.outcome({"A"}, {"B"}) == "wrong"
    assert checked.outcome({"A"}, set()) == "missed"
