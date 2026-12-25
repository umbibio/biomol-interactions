# *P. falciparum* gene recognition on NCBI GeneRIFs

**The test.** A GeneRIF is a short note that an NCBI curator attaches to one gene and one paper. For each
*P. falciparum* 3D7 GeneRIF we know the gene. The question is: reading only the note, with the gene dictionary
(`genes/plasmodium/gene_dictionary.tsv`), does the recogniser find that gene?

**The data.**
- `generifs_basic.gz` was downloaded from NCBI on 2026-11-22 and filtered to taxon 36329, which gives 1,188
  GeneRIFs.
- 119 of them were dropped because their NCBI gene ID has no PF3D7 gene: 110 are on placeholder entry 2829310,
  and 9 are on retired IDs.
- 9 notes ended with the gene's name in brackets, which gives the answer away; the brackets were removed.
- The 1,069 left are on 391 genes. They were split by paper (seed 20261122) into two files:
  - `generifs_practice.tsv`: 713 GeneRIFs, 608 papers. These are the tuning rows.
  - `generifs_heldout.tsv`: 356 GeneRIFs, 304 papers. This was the final test, run once. It is spent, and no
    code reads it.
- Columns: `pmid`, `ncbi_gene_id`, `gene_id`, `symbol`, `generif_updated`, `text`.

**Scoring.**

```
uv run python -m biomol.gene_recognition.evaluate_pf [--misses]
```

It prints and writes nothing. Each GeneRIF gets one outcome:
- **correct**: a name in the note means only that gene;
- **ambiguous**: a name means that gene and others;
- **not found**: anything else.

The pass bar was set before the first run: at least 85% found (correct + ambiguous) and at least 75% correct.

## Results

| run | split | found | correct | ambiguous | not found | commit |
|---|---|---|---|---|---|---|
| 1, first rules | practice | 64.0% | 55.0% | 9.0% | 36.0% | `32a4e74` (message) |
| 2, recogniser fixes | practice | 70.4% | 59.5% | 10.9% | 29.6% | `32a4e74` |
| 3, gene list enriched | practice | 76.3% | 64.2% | 12.1% | 23.7% | `0161d11` |
| 3, final test, run once | **held out** | **80.1%** | **68.8%** | 11.2% | 19.9% | `d8aef7a` |
| 4, Target Browser names + subphrases | practice | 77.0% | 64.8% | 12.2% | 23.0% | `aee6f27` |
| 5, one dictionary (2026-11-23) | practice | 77.0% | 64.8% | 12.2% | 23.0% | `46f0a6c` |

**Verdict: fail.** The held-out number is the one to quote. Runs 2 to 5 were tuned on the practice rows, and no
held-out set is left to check them on.

Run 5 has the same counts as run 4: 549 found, 462 correct, 87 ambiguous, 164 not found. That is a net result of
two changes:
- merging the old vocabulary added 5 finds, all through `VAR2CSA`, and each ambiguous between 2 genes;
- removing the rule-made `VAR2CSA` from the "VAR2CSA uORF" gene (`genes/README.md`) took those 5 back.

The 5 notes are filed under the uORF gene, PF3D7_1200610.

**Why the rest is missed.** Claude read two random samples of 30 misses. In each, half to 60% of the notes do not
name their gene as written: the note names a neighbouring gene, a family, or no gene at all. So even a perfect recogniser
would find the gene in only about 85% of GeneRIFs.
