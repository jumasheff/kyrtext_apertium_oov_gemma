"""Settings loaded from .env and the unbiased-sampling defaults."""

import os
from dataclasses import asdict, dataclass

from dotenv import load_dotenv

load_dotenv()

MODEL = "gemma-4-26b-a4b-it"


@dataclass(frozen=True)
class SamplingConfig:
    """Unbiased (ancestral) sampling: no truncation, no tools, no thinking.

    top_k is set to Gemma's vocabulary size so nothing is cut. If the API rejects it,
    set top_k=None and record that the server default (64) may apply.
    """

    temperature: float = 1.0
    top_p: float = 1.0
    top_k: int | None = 262144
    max_output_tokens: int = 64

    def as_dict(self) -> dict:
        return asdict(self)


def api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY is not set. Copy .env.example to .env and fill it in.")
    return key
