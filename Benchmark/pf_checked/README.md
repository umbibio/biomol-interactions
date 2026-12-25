# *P. falciparum* gene recognition on the hand-checked rows

**The test.** Each of the 39 rows in `review/pf_checked_all.csv` names two partners and quotes the sentence they are
in. One partner name in one sentence is a slot; repeats are counted once, which gives 77 slots. The question is:
reading the whole sentence, does the recogniser find each partner where it is written, and as the gene that name
has in the dictionary?

```
uv run python -m biomol.gene_recognition.evaluate_pf_checked [--slots]
```

It prints and writes nothing. The input file is untracked; the numbers below are for its 39 rows with sha256
starting `46d250f64f7e50b2`.

**Which gene a name is.** The dictionary decides. If the name is in `genes/plasmodium/gene_dictionary.tsv`, that
gene is accepted. If several genes have the name and the paper prints the gene ID of only one of them, that gene
is used; otherwise the name stays ambiguous. To find the name, the scorer tries these angles in order:
1. the name as written;
2. the name without "P. falciparum" or "Pf";
3. the name cut before a variant suffix after a dot;
4. a subphrase of a description;
5. each part of two names joined by a hyphen.

So this test has no answer key that is independent of the dictionary. A full score means the recogniser finds each
name in its sentence as it finds the name alone; it is not an accuracy, and it cannot be compared with the earlier
88.1%, which was scored against gene IDs Claude had proposed.

## Results (2026-11-23)

| slots | found | right gene | ambiguous | wrong | missed |
|---|---|---|---|---|---|
| name gives one gene: 63 | 63 | 62 | 1 | 0 | 0 |
| name gives two genes: 3 (`PfHsp90` ×3) | 3 | 3 (both genes returned) | 0 | 0 | 0 |
| not in the dictionary: 11 | | | | | |

- **Not in the dictionary:**
  - host or vector proteins: Basigin, IgM, FREP1;
  - histone marks and a domain: H3K36me2, H3K36me3, PHD;
  - *P. falciparum* names that no database we hold spells this way: `hsp70-1` and `PfHSP70-1` (the recogniser
    reads `hsp70` there, as HSP70), `MSPDBL2` (the dictionary has DBLMSP2), `histone 4` (it has "histone H4")
    and `PfR2`.
- **Ambiguous (1):** `hsp90` in 34400833 is PF3D7_0708400, because the paper prints that ID. The recogniser
  still returns both HSP90 genes there, since PlasmoDB gives the symbol to both.
- **Part found:** `PfCSS-PfPTRAMP` gives CSS only, because PTRAMP is not in the dictionary.
