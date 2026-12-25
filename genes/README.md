# genes/

One gene dictionary per organism:

| file | genes | rows |
|---|---|---|
| `plasmodium/gene_dictionary.tsv` | 5,720 *P. falciparum* 3D7 genes (`PF3D7_` IDs) | 35,140 |
| `toxoplasma/gene_dictionary.tsv` | 8,778 *T. gondii* ME49 genes (`TGME49_` IDs) | 65,753 |

## What is in the file

One row per name, with five columns:
- `gene_id`: the gene the name belongs to. The ID itself always counts as a name and has no row of its own.
- `name`: the name, spelled as the source spells it. Spellings that differ only in case or spacing get a row
  each ("PMX" and "PM X"), because the recogniser uses the spelling.
- `name_type`:
  - `symbol`: the gene symbol;
  - `alias`: any other name;
  - `old ID`: a previous ID (`PFxxxx`, `MAL…`, `TGME49_0…`), and for *Toxoplasma* the same gene's ID in other
    strains (`TGGT1_…`, `TGVEG_…`);
  - `product description`: the database's description of the gene product;
  - `subphrase`: a phrase from inside a product description (below).
- `ambiguous`: `yes` when another gene has a name with the same normalised key. Case, spaces, hyphens and Greek
  letters are ignored for this. Whole names and subphrases are counted separately.
- `source`: where the name came from. More than one source is separated by `; `.

Every name is kept, even one that many genes share; the recogniser marks such a name ambiguous. The code that
reads the file is `src/biomol/gene_recognition/gene_list.py`.

## Where the names come from

- **The databases:** PlasmoDB / ToxoDB (symbol, product description, previous IDs), NCBI Gene and UniProt,
  downloaded 2026-11-08. A UniProt source names the accession.
- **Other *P. falciparum* strains:** reviewed UniProt entries (K1, 7G8, NF54, …), mapped to the 3D7 gene that
  already had one of their names.
- **Pf Target Browser** (*Plasmodium* only): the symbol and product description from
  [figshare record 27190545](https://figshare.com/articles/dataset/Pf3D7_gene_annotation_tables/27190545/1),
  version 1 (PlasmoDB release 66, CC BY 4.0, md5 `fe17462a3c4415fa44b9356eabff08f6`).
- **Rules** (`source` starts with `rule:`): names written the way the literature writes them. Some examples:
  - `no_qualifier` drops ", putative";
  - `organism_prefix` adds Pf / Tg;
  - `symbol_in_product` and `veupathdb_product` take a symbol-like word out of a product description ("kelch
    protein K13" gives K13);
  - `symbol_stem` turns ABCG2 into ABCG;
  - `stage_prefix` turns P25 into Pfs25.

  Rules can be wrong. One such name was removed by hand: `VAR2CSA` and `PfVAR2CSA` on PF3D7_1200610, the
  "VAR2CSA uORF". A rule had read them out of that gene's product description, but PlasmoDB and NCBI give the
  symbol VAR2CSA to PF3D7_1200600 only.
- **Subphrases** (*Toxoplasma* subphrases have not been tested): cut from the product descriptions of
  protein-coding genes by the rule in
  `description_subphrases` (`gene_list.py`):
  - only the name part is used (before ", " or " (");
  - no generic word ("protein", "putative", "domain") may stand at either end;
  - the phrase must end on the head noun;
  - it must contain a word found in at most 5 genes.

  A subphrase found in several descriptions goes to all of those genes. A subphrase whose key is a whole name of
  any gene is not kept.
- **Added by hand:**
  - `PfYdj1` and `Ydj1` → PF3D7_1437900 (HSP40 subfamily A), at the user's request.
  - `PfBLM` → PF3D7_0918600. UniProt Q8I2W7 puts this gene, and no other 3D7 protein, in PANTHER subfamily
    PTHR13710:SF153, "RecQ-like DNA helicase BLM". The other RecQ, PF3D7_1429900, is in the WRN subfamily.

Left out: UniProt accessions and NCBI gene IDs (cross-references, not names), transcript IDs, and the old
per-name flags (`search_ok`, `too_short`, …). They are in the files this dictionary replaced, at commit `aee6f27`.

## How to rebuild it

**After adding a name**, add a row by hand, then run:

```
uv run python -m biomol.gene_recognition.gene_list
```

This recomputes `ambiguous` and sorts both files. It does not cut new subphrases, because that step needs the gene
type, which the dictionary does not carry.

**From scratch**, you need the downloads (PlasmoDB, ToxoDB, NCBI Gene, UniProt, the Target Browser file) and the
one-off merge code. That code is not kept, because one-off code lives in the git-ignored `tmp/`. The per-gene
tables it merged are in git history at commit `aee6f27`:
- `genes/plasmodium/pf3d7_gene_names.tsv`;
- `gene_vocabulary.tsv` and `genes.tsv`, for both organisms.

The merge:
1. takes the names from these tables;
2. adds the hand-added names;
3. removes the two VAR2CSA rule names from PF3D7_1200610;
4. cuts the subphrases;
5. sets `ambiguous`.
