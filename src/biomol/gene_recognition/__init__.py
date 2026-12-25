"""Gene name recognition (component 2): find gene/protein names in a sentence and give their IDs. No AI.

    gl = gene_list.load("pfalciparum")
    recognise.find_genes(sentence, gl)              # -> [Mention(text, gene_ids, ambiguous, ...)]
    uv run python -m biomol.gene_recognition.evaluate_pf    # score on the P. falciparum GeneRIF practice rows
"""
