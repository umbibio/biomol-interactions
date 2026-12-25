"""Relationship extraction: does the model answer in our format, and do the answers look right?

    extract.extract(paper_id, numbered_text)     # the prompt + find_sentence tool + format check + quote copy
    uv run python -m biomol.extraction.stage3    # the batch-3 run against the checked rows (see stage3.py)

Not in this step: confidence, sign-contradiction check, gene lookup, LangGraph.
"""
