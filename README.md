# kyrtext_apertium_oov_gemma

Pipeline: KyrText -> Apertium analyser -> out-of-vocabulary (OOV) words -> Gemma 4 26B A4B,
sampled N times with unbiased sampling -> agreement-based confidence
(idea from Faithful Uncertainty Tuning, arXiv:2510.12587) -> high confidence: lexicon
candidate, low confidence: human review.

## Setup

```bash
uv sync
cp .env.example .env   # then put your GEMINI_API_KEY in .env
```

## Run

```bash
uv run kyrtext-oov-sample --term "access point" \
  --context "Connect your laptop to the nearest wireless access point." -n 10
uv run pytest
uv run ruff check .
```

Every run is appended to `runs/runs.jsonl` with model, sampling parameters and prompt (provenance).

## Notes

- Gemma in the AI Studio UI always uses Google Search grounding; call the API directly (this code does).
- Sampling: temperature 1.0, top_p 1.0, top_k = vocab size (no truncation), no tools, no thinking.
  The model card's defaults (top_p 0.95, top_k 64) are not unbiased.
- Do not send unpublished test data to the free tier.
