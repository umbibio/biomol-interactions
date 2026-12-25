# papers/

**Cleared on 2026-11-13 for a fresh start.** The downloaded full text and the hand-fetched PDFs and
supplements that were here (274 files) are in the backup zip
`Bio-Molecular-Interactions_backup_2026-11-13.zip`, outside the repository. The fetching code went
with the pipeline (git tag `workflow-v2.2`), so open-access papers are fetched by whatever code
needs them, into `.cache/`; a paywalled paper's PDF has to be put back by hand. What follows
describes the folder as it was.

One folder per organism, and **nothing here is tracked any more** except this file.

The old *Toxoplasma* corpus's metadata — `toxoplasma/index.tsv` (the 52 verified seed papers with
identifiers, access class and licence), `toxoplasma/fulltext_status.tsv` and
`toxoplasma/seed_verification.jsonl` — was removed on 2026-11-10, because it described a fixed
corpus the pipeline had stopped working from.

**Where the 52 seed PMIDs went.** 31 of them were named in
`docs/literature/Toxoplasma interaction papers seed set.md`, which is itself gone from the working
tree now and readable at tag `workflow-v2.2`. The other **21 are only in git history**:

```
git show e1914a9:papers/toxoplasma/index.tsv
```

That is the whole list, with each paper's access class, licence, DOI and PMCID.

**Nothing is on disk here now** (checked 2026-12-22): the git-ignored `papers/<organism>/<PMID>/`
folders went with the pipeline's fetching code. Full text is fetched into `.cache/` by whatever code
needs it, and only from the open-access subset. A paywalled paper's PDF has to be put back by hand.
