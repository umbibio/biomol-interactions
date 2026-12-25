"""The one place the extraction model is set. Change `MODEL` (or set LLM_EXTRACT_MODEL in .env) to swap it.

The call uses OpenAI's Responses API (`extract.openai_complete`), with nothing stored at OpenAI and the
encrypted reasoning sent back each turn. A local server (LLM_BASE_URL) must support that API and that
option; this has not been tried. Set LLM_EXTRACT_REASONING_EFFORT to empty for a model that takes no
reasoning effort.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")

MODEL = os.environ.get("LLM_EXTRACT_MODEL") or "gpt-6.1-terra"
REASONING_EFFORT = os.environ.get("LLM_EXTRACT_REASONING_EFFORT", "low") or None
BASE_URL = os.environ.get("LLM_BASE_URL") or None

PROMPT_VERSION = "v2"        # v1 and v1b are deleted; a stage sets its own version in `use_settings`
PROMPT_PATH = Path(__file__).with_name("prompts") / f"extract_{PROMPT_VERSION}.txt"
MAX_TOOL_CALLS = 20          # per test; going past it is recorded as a failure

# Raw model answers, tool-call log and fetched paper text. Git-ignored: it holds paper text.
CACHE = ROOT / ".cache" / "extraction"

# USD per 1M tokens, standard tier, short context. gpt-6.1-terra: OpenAI's announcement
# (https://openai.com/index/introducing-gpt-6-1-terra/), read 2026-11-23. gpt-6.2-sol: its model page
# (https://developers.openai.com/api/docs/models/gpt-6.2-sol) and the pricing page, read 2026-11-25; short context is
# up to 272K input tokens (above that the rates rise; not modelled here). The others: from
# https://developers.openai.com/api/docs/pricing, read 2026-11-08. Reasoning tokens are billed as output.
# Cache writes: where a price is listed, tokens written to the prompt cache (usage `cache_write_tokens`, part of
# input_tokens) are charged at it; otherwise they are charged as plain input.
# A model not listed here (a local one) is reported with cost "unknown".
PRICES = {
    "gpt-6.1-terra": {"input": 1.00, "cached_input": 0.05, "output": 5.00},
    "gpt-6.2-sol": {"input": 2.00, "cached_input": 0.10, "output": 10.00, "cache_write_30m": 2.50,
                    "cache_write_12h": 5.00},
    "gpt-5.4": {"input": 2.50, "cached_input": 0.25, "output": 15.00},
    "gpt-5.4-mini": {"input": 0.75, "cached_input": 0.075, "output": 4.50},
}


def cost_usd(model: str, prompt_tokens: int, cached_tokens: int, completion_tokens: int,
             write_30m_tokens: int = 0, write_12h_tokens: int = 0) -> float | None:
    p = PRICES.get(model)
    if p is None:
        return None
    w30 = write_30m_tokens if "cache_write_30m" in p else 0
    w12 = write_12h_tokens if "cache_write_12h" in p else 0
    return ((prompt_tokens - cached_tokens - w30 - w12) * p["input"] + cached_tokens * p["cached_input"]
            + w30 * p.get("cache_write_30m", 0) + w12 * p.get("cache_write_12h", 0)
            + completion_tokens * p["output"]) / 1e6
