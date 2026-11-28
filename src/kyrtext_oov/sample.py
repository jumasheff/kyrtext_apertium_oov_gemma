"""Sample N answers from Gemma for one term and report the agreement-based confidence.

Usage:
    uv run kyrtext-oov-sample --term "access point" \
        --context "Connect your laptop to the nearest wireless access point." -n 10
"""

import argparse
import json
import time
from collections import Counter
from pathlib import Path

from google import genai
from google.genai import types

from kyrtext_oov.config import MODEL, SamplingConfig, api_key

PROMPT_TEMPLATE = """Translate the English term into Kyrgyz.
Context sentence: {context}
Term: {term}
Answer with the Kyrgyz term only, on one line, no explanation."""

RUNS_FILE = Path("runs/runs.jsonl")


def normalize(text: str) -> str:
    return text.lower().strip().strip(" .\"'«»")


def sample(client: genai.Client, prompt: str, cfg: SamplingConfig, n: int) -> list[str]:
    config = types.GenerateContentConfig(
        temperature=cfg.temperature,
        top_p=cfg.top_p,
        top_k=cfg.top_k,
        max_output_tokens=cfg.max_output_tokens,
        # No tools (Google Search off) and no thinking_config on purpose.
    )
    answers = []
    for i in range(n):
        r = client.models.generate_content(model=MODEL, contents=prompt, config=config)
        text = (r.text or "").strip()
        answers.append(text)
        print(f"{i + 1:2d}. {text}")
        time.sleep(1)  # stay under free-tier rate limits
    return answers


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--term", required=True)
    ap.add_argument("--context", default="")
    ap.add_argument("-n", type=int, default=10)
    args = ap.parse_args()

    cfg = SamplingConfig()
    prompt = PROMPT_TEMPLATE.format(term=args.term, context=args.context)
    client = genai.Client(api_key=api_key())
    answers = sample(client, prompt, cfg, args.n)

    counts = Counter(normalize(a) for a in answers)
    print("\nVariants:")
    for v, c in counts.most_common():
        print(f"  {c}/{args.n}  {v}")
    top, cnt = counts.most_common(1)[0]
    print(f"\nConfidence (top variant share): {cnt / args.n:.2f} -> {top}")

    RUNS_FILE.parent.mkdir(exist_ok=True)
    with RUNS_FILE.open("a", encoding="utf-8") as f:
        record = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "model": MODEL,
            "sampling": cfg.as_dict(),
            "tools": None,
            "thinking": None,
            "term": args.term,
            "context": args.context,
            "prompt": prompt,
            "answers": answers,
        }
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
