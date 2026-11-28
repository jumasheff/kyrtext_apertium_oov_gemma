"""Sample N answers from Gemma for one term and report the agreement-based confidence.

Usage:
    uv run kyrtext-oov-sample --term "access point" \
        --context "Connect your laptop to the nearest wireless access point." -n 10
"""

import argparse
import json
import time
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from google import genai
from google.genai import errors, types

from kyrtext_oov.config import MODEL, SamplingConfig, api_key

PROMPT_TEMPLATE = """Translate the English term into Kyrgyz.
Context sentence: {context}
Term: {term}
Answer with the Kyrgyz term only, on one line, no explanation."""

RUNS_FILE = Path("runs/runs.jsonl")


def normalize(text: str) -> str:
    return text.lower().strip().strip(" .\"'«»")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def gen_config(cfg: SamplingConfig) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        temperature=cfg.temperature,
        top_p=cfg.top_p,
        top_k=cfg.top_k,
        max_output_tokens=cfg.max_output_tokens,
        thinking_config=types.ThinkingConfig(thinking_level=cfg.thinking_level)
        if cfg.thinking_level
        else None,
        # No tools: Google Search grounding stays off.
    )


# Retries cover 429/5xx (e.g. 503 "high demand"). A failed request returns no text,
# so retrying does not bias the sample.
RETRY = types.HttpRetryOptions(attempts=8, initial_delay=2.0, max_delay=60.0)


def thought_tokens(call: dict) -> int:
    return (call["usage"] or {}).get("thoughts_token_count") or 0


def rejects_top_k(e: errors.ClientError) -> bool:
    msg = (e.message or "").lower()
    return e.code == 400 and ("top_k" in msg or "topk" in msg)


def call_meta(r: types.GenerateContentResponse) -> dict:
    """What the server says it did. thoughts_token_count > 0 would mean the model thought."""
    cand = r.candidates[0] if r.candidates else None
    reason = cand.finish_reason if cand else None
    return {
        "response_id": r.response_id,
        "model_version": r.model_version,
        "finish_reason": getattr(reason, "value", reason),
        "usage": r.usage_metadata.model_dump(mode="json", exclude_none=True)
        if r.usage_metadata
        else None,
    }


def sample(client, prompt: str, cfg: SamplingConfig, n: int, record: dict) -> None:
    """Fill record["calls"] one call at a time, so a failure keeps the calls already made.

    If the API rejects top_k on the first call, retry with top_k=None and note it in the
    record ("server default").
    """
    record["sampling"] = cfg.as_dict()
    for i in range(n):
        try:
            r = client.models.generate_content(model=MODEL, contents=prompt, config=gen_config(cfg))
        except errors.ClientError as e:
            if i > 0 or cfg.top_k is None or not rejects_top_k(e):
                raise
            print(f"API rejected top_k={cfg.top_k}: {e.message}")
            print("Retrying with top_k=None (server default).")
            record["sampling_note"] = (
                f"top_k={cfg.top_k} rejected by API ({e.message}); top_k=None, server default"
            )
            cfg = replace(cfg, top_k=None)
            record["sampling"] = cfg.as_dict()
            r = client.models.generate_content(model=MODEL, contents=prompt, config=gen_config(cfg))
        text = (r.text or "").strip()
        record["calls"].append({"time": now(), "text": text, **call_meta(r)})
        print(f"{i + 1:2d}. {text}")
        time.sleep(1)  # stay under free-tier rate limits


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--term", required=True)
    ap.add_argument("--context", default="")
    ap.add_argument("-n", type=int, default=10)
    args = ap.parse_args()

    cfg = SamplingConfig()
    prompt = PROMPT_TEMPLATE.format(term=args.term, context=args.context)
    client = genai.Client(api_key=api_key(), http_options=types.HttpOptions(retry_options=RETRY))
    record = {
        "time": now(),
        "model": MODEL,
        "sampling": cfg.as_dict(),
        "sampling_note": None,
        "tools": None,
        "thinking": f"thinking_level={cfg.thinking_level}; see thoughts_token_count per call",
        "retry": RETRY.model_dump(mode="json", exclude_none=True),
        "term": args.term,
        "context": args.context,
        "prompt": prompt,
        "n_requested": args.n,
        "calls": [],
    }
    try:
        sample(client, prompt, cfg, args.n, record)
    except Exception as e:
        record["error"] = repr(e)
        raise
    finally:
        record["answers"] = [c["text"] for c in record["calls"]]
        RUNS_FILE.parent.mkdir(exist_ok=True)
        with RUNS_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    answers = record["answers"]
    counts = Counter(normalize(a) for a in answers)
    print("\nVariants:")
    for v, c in counts.most_common():
        print(f"  {c}/{len(answers)}  {v}")
    top, cnt = counts.most_common(1)[0]
    print(f"\nConfidence (top variant share): {cnt / len(answers):.2f} -> {top}")
    thoughts = [thought_tokens(c) for c in record["calls"]]
    print(f"Thought tokens per call: {thoughts}")
    if any(thoughts):
        print("WARNING: the model used thought tokens; thinking was not off for these calls.")
    print(f"Finish reasons: {Counter(c['finish_reason'] for c in record['calls'])}")
    if record["sampling_note"]:
        print(f"Note: {record['sampling_note']}")


if __name__ == "__main__":
    main()
