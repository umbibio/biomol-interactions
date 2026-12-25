"""Gene name recognition (biomol.gene_recognition). Offline: small inline gene dictionaries, one row per name."""
import pytest

from biomol.gene_recognition import evaluate_pf as pf
from biomol.gene_recognition.gene_list import GeneList, key, read_dictionary
from biomol.gene_recognition.recognise import find_genes


def gene(gid, symbol="", product="", aliases="", previous=""):
    """Dictionary rows of one gene; aliases and old IDs ' | '-separated."""
    rows = [(symbol, "symbol"), (product, "product description")]
    rows += [(a, "alias") for a in aliases.split(" | ")] + [(p, "old ID") for p in previous.split(" | ")]
    return [{"gene_id": gid, "name": n, "name_type": t, "ambiguous": "", "source": "test"} for n, t in rows if n]


PF = [
    gene("PF3D7_0709000", "CRT", "chloroquine resistance transporter", "PfCRT", "MAL7P1.27"),
    gene("PF3D7_0831800", "HRP2", "histidine-rich protein II", "", "PF08_0141"),
    gene("PF3D7_0632500", "VAR", "erythrocyte membrane protein 1, PfEMP1", "PfEMP1"),
    gene("PF3D7_0100100", "VAR", "erythrocyte membrane protein 1, PfEMP1", "PfEMP1"),
    gene("PF3D7_0217500", "CDPK1", "calcium-dependent protein kinase 1", "CPK1 | PfCDPK1", "PFB0815w"),
    gene("PF3D7_1222600", "AP2-G", "AP2 domain transcription factor AP2-G", ""),
    gene("PF3D7_1115700", "FP2A", "cysteine proteinase falcipain 2a", "falcipain-2 | FP-2"),
    gene("PF3D7_0930300", "MSP1", "merozoite surface protein 1", "MSP-1"),
    gene("PF3D7_1408000", "PM2", "plasmepsin II", ""),
    gene("PF3D7_0000001", "TGFB", "made-up beta factor", "TGF-beta"),
    gene("PF3D7_0000002", "HNRNPL", "made-up", "hnRNP L"),
    gene("PF3D7_0000003", "OFC", "made-up"),
    gene("PF3D7_0000004", "KU", "made-up", "Ku86"),
    gene("PF3D7_0000005", "WE", "made-up", "maspin"),
    gene("PF3D7_0000006", "AS", "made-up"),
    gene("PF3D7_0000007", "SET", "made-up", "insulin-like protein"),
]


def pf_list(lowercase_symbols=True):
    gl = read_dictionary([r for g in PF for r in g], "36329")
    gl.prefixes, gl.lowercase_symbols = ("Pf",), lowercase_symbols
    return gl


GL = pf_list()
STRICT = pf_list(lowercase_symbols=False)   # the rule for organisms that do not write genes in lower case


def found(sentence, gl=GL):
    return {m.text: m for m in find_genes(sentence, gl)}


def test_key_ignores_case_hyphens_spaces_underscores_and_greek():
    assert key("MSP-1") == key("msp1") == key("MSP 1") == "msp1"
    assert key("TGF-β") == key("TGF-beta") == key("tgf beta")
    assert key("PF08_0141") == key("PF080141")


def test_variants_found():
    f = found("MSP-1, TGF-β, PfCRT and falcipain-2 were seen.")
    assert f["MSP-1"].gene_ids == ("PF3D7_0930300",)
    assert f["TGF-beta"].gene_ids == ("PF3D7_0000001",)    # mention text is the normalised sentence: β -> beta
    assert f["PfCRT"].gene_ids == ("PF3D7_0709000",)
    assert f["falcipain-2"].gene_ids == ("PF3D7_1115700",)


def test_old_ids_and_roman_numbers():
    assert [m.gene_ids for m in find_genes("PF08_0141 and PFB0815w bind", GL)] == [
        ("PF3D7_0831800",), ("PF3D7_0217500",)]
    assert found("HRPII binds")["HRPII"].gene_ids == ("PF3D7_0831800",)
    assert key("HRPII") == key("HRP II") == key("HRP2")
    assert key("plasmepsin II") == key("plasmepsin 2")


def test_name_shared_by_two_genes_is_ambiguous():
    m = found("PfEMP1 binds CD36")["PfEMP1"]
    assert m.ambiguous and m.ids_in("36329") == ("PF3D7_0100100", "PF3D7_0632500")


def test_same_name_in_two_species_is_not_ambiguous():
    gl = read_dictionary(gene("PF3D7_0217500", "CDPK1"), "36329")
    read_dictionary(gene("TGME49_101440", "CDPK1"), "508771", gl)
    m = found("CDPK1 is active", gl)["CDPK1"]
    assert not m.ambiguous and m.ids_in("36329") == ("PF3D7_0217500",) and m.ids_in("508771") == ("TGME49_101440",)


def test_longest_name_wins():
    f = found("the AP2 domain transcription factor AP2-G binds")
    assert list(f) == ["AP2 domain transcription factor AP2-G"]


def test_organism_prefix_in_any_case():
    for s in ("PfCDPK1 was active.", "Pf-CDPK1 was active.", "pfcdpk1 was active.", "CDPK1 was active."):
        ms = find_genes(s, GL)
        assert [m.gene_ids for m in ms] == [("PF3D7_0217500",)], s
    assert find_genes("PfCDPK1 x", GL)[0].via_prefix == ""          # 'PfCDPK1' is itself an alias
    assert find_genes("pfhrp2 x", GL)[0].via_prefix == "Pf"          # only reached through the prefix
    assert find_genes("pfhrp2 x", GeneList(index=GL.index, taxon=GL.taxon, symbol=GL.symbol)) == []


def test_lower_case_gene_names_when_the_organism_writes_them():
    assert found("var genes are silenced")["var"].ambiguous
    assert "crt" in found("the crt gene")
    assert found("as shown") == {}                                  # 2-letter words never count in lower case


def test_lower_case_english_words_under_the_strict_rule():
    assert found("we saw it", STRICT) == {}
    assert found("Set it aside.", STRICT) == {}                     # a capital only because it starts the sentence
    assert "SET" in found("The SET protein", STRICT)
    assert "maspin" in found("loss of maspin", STRICT)              # a lower-case alias of 5+ letters counts
    assert "var" not in found("var genes", STRICT)


def test_space_joined_words():
    assert "of C" not in found("a lack of C was seen")
    assert found("hnRNP L binds")["hnRNP L"].gene_ids == ("PF3D7_0000002",)
    assert found("Ku 86 binds")["Ku 86"].gene_ids == ("PF3D7_0000004",)


def test_pf_scoring():
    rows = [{"pmid": "1", "gene_id": "PF3D7_0709000", "symbol": "CRT", "text": "pfcrt K76T confers resistance"},
            {"pmid": "2", "gene_id": "PF3D7_0632500", "symbol": "VAR", "text": "PfEMP1 binds CD36"},
            {"pmid": "3", "gene_id": "PF3D7_0831800", "symbol": "HRP2", "text": "This protein is exported"}]
    results, summary = pf.evaluate(rows, GL)
    assert [r["outcome"] for r in results] == ["correct", "ambiguous", "not found"]
    assert summary["found_pct"] == 66.7 and summary["correct"] == 1


def test_only_practice_rows_are_read(tmp_path):
    with pytest.raises(AssertionError):
        pf.practice_rows(tmp_path / "generifs_heldout.tsv")     # the spent final test is never read
    p = tmp_path / "generifs_practice.tsv"
    p.write_text("pmid\tgene_id\tsymbol\ttext\n1\tPF3D7_0709000\tCRT\tpfcrt\n")
    assert [r["pmid"] for r in pf.practice_rows(p)] == ["1"]
