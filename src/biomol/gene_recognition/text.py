"""Text normalisation for name lookup: Greek letters to names, dashes and quotes unified, whitespace collapsed."""
from __future__ import annotations

import re
import unicodedata

GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "ζ": "zeta", "η": "eta",
    "θ": "theta", "ι": "iota", "κ": "kappa", "λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi",
    "ο": "omicron", "π": "pi", "ρ": "rho", "σ": "sigma", "ς": "sigma", "τ": "tau", "υ": "upsilon",
    "φ": "phi", "χ": "chi", "ψ": "psi", "ω": "omega",
}
_DASHES = re.compile(r"[‐‑‒–—―−­]")
_QUOTES = {"‘": "'", "’": "'", "“": '"', "”": '"', "′": "'"}


def normalize_cased(text: str) -> str:
    """NFKC, Greek letters to names, dashes and quotes unified, whitespace collapsed. Case is kept."""
    t = unicodedata.normalize("NFKC", text)
    t = "".join(GREEK.get(ch.lower(), ch) if ch.lower() in GREEK else ch for ch in t)
    t = _DASHES.sub("-", t)
    t = "".join(_QUOTES.get(ch, ch) for ch in t)
    return re.sub(r"\s+", " ", t).strip()
