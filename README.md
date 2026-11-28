# kyrtext_apertium_oov_gemma

Pipeline: KyrText -> Apertium analyser -> out-of-vocabulary (OOV) words -> Gemma 4 26B A4B,
sampled N times with unbiased sampling -> agreement-based confidence
(idea from Faithful Uncertainty Tuning, arXiv:2510.12587) -> high confidence: lexicon
candidate, low confidence: human review.

## Setup

```bash
uv sync
cp .env.example .env   # then put your GEMINI_API_KEY in .env
docker pull ghcr.io/kyrgyz-nlp/apertium-kir@sha256:f79ff191e65caff6a9fd0e598c7f65e0b95cbfa390277c006d0dfd7a46278402
```

The analyser is apertium-kir at commit `c5d15a1`, run from the Docker image above
(`kir-morph` = `hfst-proc -w kir.automorf.hfst`, `--network none`). See
`src/kyrtext_oov/apertium.py` for why the input is escaped and run with `-f none`.

```bash
echo "Аттардан жетки чекити." | uv run kyrtext-oov-analyse   # unknown words show *
```

## KyrText coverage

KyrText is `tchubakov/kyrtext` on Hugging Face (2,334,281 rows, no licence stated),
pinned to revision `60a136c` in `src/kyrtext_oov/corpus.py`.

```bash
uv run python -c "from kyrtext_oov.corpus import download; download()"  # 4.1 GB -> data/raw/
uv run kyrtext-oov-draw -n 100 --seed 1          # random rows -> data/processed/
uv run kyrtext-oov-coverage data/processed/kyrtext_n100_seed1.jsonl
```

The coverage report checks that the text rebuilt from Apertium's output equals each row,
gives raw and repaired coverage (look-alike letters, number prefixes, Roman numerals,
letter-spaced words: `src/kyrtext_oov/normalize.py`), and labels every unknown word.
Only the `candidate` label is the lexicon list; `<stem>.oov.tsv` ranks it by rows.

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
