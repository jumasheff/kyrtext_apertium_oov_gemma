"""Lexicon candidates that may be typed without ө, ү or ң (after a full run).

    uv run kyrtext-oov-suggest                       # data/processed/full_v2
    uv run kyrtext-oov-suggest --dir data/processed/full_v2 --min-rows 2

Many unknown words are known words typed with о, у, н for ө, ү, ң ("кенешинин"). For
each candidate in 2+ rows, every reading of its о/у/н is analysed; the known ones are
suggestions. This is a review list, not a repair: the original can be a real word that
the lexicon lacks ("тынымсыз" is a word, "тыңымсыз" too). A word typed without ө/ү/ң
often comes from a row with none of them (rows().kyrgyz_letters = 0), which a reviewer
can check with the row facts.

Writes <dir>/kyrtext_full.missing_letters.tsv:
  type, label, form (the form analysed), tokens, rows,
  status       one: one known reading; fewest: several, one with the fewest changes;
               tie: several with the same fewest changes
  suggestion   the known reading with the fewest changes (the first of a tie)
  changes      letters changed in the suggestion
  others       the other known readings, "|"-joined
  context      one context of the type
"""

import argparse
import gzip
import itertools
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from kyrtext_oov import apertium as ap
from kyrtext_oov import coverage as cv
from kyrtext_oov import full

PAIRS = {"о": "ө", "у": "ү", "н": "ң", "О": "Ө", "У": "Ү", "Н": "Ң"}
MAX_POSITIONS = 7  # at most 2**7 - 1 readings per word
CHUNK = 20_000  # types per analyser task
OUT_COLUMNS = ["type", "label", "form", "tokens", "rows", "status", "suggestion", "changes",
               "others", "context"]  # fmt: skip


def readings(form: str, max_positions: int = MAX_POSITIONS) -> list[tuple[int, str]]:
    """(letters changed, reading) for every reading with at least one о/у/н changed."""
    pos = [i for i, c in enumerate(form) if c in PAIRS]
    if not pos or len(pos) > max_positions:
        return []
    out = []
    for mask in itertools.product((0, 1), repeat=len(pos)):
        if any(mask):
            s = list(form)
            for i, m in zip(pos, mask, strict=True):
                if m:
                    s[i] = PAIRS[s[i]]
            out.append((sum(mask), "".join(s)))
    return out


def candidates(types_path: Path, min_rows: int):
    """(type, label, form, tokens, rows, context) for the lexicon candidates."""
    with gzip.open(types_path, "rt", encoding="utf-8") as f:
        next(f)
        for line in f:
            r = dict(zip(full.COLUMNS, line.rstrip("\n").split("\t"), strict=True))
            if r["label"] not in cv.CANDIDATE_LABELS or int(r["rows"]) < min_rows:
                continue
            if r["label"] == "candidate_substitute_letter":
                if "|" in r["repaired_as"]:
                    continue  # two readings already: not a single form to check
                form = r["repaired_as"]
            else:  # the most frequent exact form: case matters for names
                form = next(iter(json.loads(r["forms"]))) if r["forms"] else r["type"]
            ctx = json.loads(r["contexts"]) if r["contexts"] else []
            yield (r["type"], r["label"], form, r["tokens"], r["rows"], ctx[0][1] if ctx else "")


def check(chunk: list[tuple], max_positions: int = MAX_POSITIONS) -> list[list[str]]:
    """Analyse the readings of a chunk of candidates; one output line per candidate with
    a known reading."""
    reads = {c[2]: readings(c[2], max_positions) for c in chunk}
    forms = sorted({r for rs in reads.values() for _, r in rs})
    known = set()
    for f, res in zip(forms, ap.analyse_rows(forms) if forms else [], strict=True):
        words = [u for u in res.units if cv.kind(u.surface) == "word"]
        if words and all(u.known for u in words):
            known.add(f)
    out = []
    for typ, label, form, tok, rows, ctx in chunk:
        ok = sorted((n, r) for n, r in reads[form] if r in known)
        if not ok:
            continue
        best = [r for n, r in ok if n == ok[0][0]]
        status = "one" if len(ok) == 1 else "fewest" if len(best) == 1 else "tie"
        others = "|".join(r for _, r in ok[1:])
        out.append([typ, label, form, tok, rows, status, ok[0][1], str(ok[0][0]), others,
                    full._clean(ctx)])  # fmt: skip
    return out


def suggest(
    run_dir: Path, min_rows: int = 2, workers: int = 3, max_positions: int = MAX_POSITIONS
) -> dict:
    t0 = time.time()
    cands = list(candidates(run_dir / "kyrtext_full.types.tsv.gz", min_rows))
    chunks = [cands[i : i + CHUNK] for i in range(0, len(cands), CHUNK)]
    if workers > 1:
        with ProcessPoolExecutor(workers) as ex:
            results = list(ex.map(check, chunks, itertools.repeat(max_positions)))
    else:
        results = [check(c, max_positions) for c in chunks]
    lines = sorted((x for r in results for x in r), key=lambda x: (-int(x[4]), -int(x[3]), x[0]))
    out = run_dir / "kyrtext_full.missing_letters.tsv"
    with out.open("w", encoding="utf-8") as f:
        f.write("\t".join(OUT_COLUMNS) + "\n")
        for x in lines:
            f.write("\t".join(x) + "\n")
    status = {s: sum(1 for x in lines if x[5] == s) for s in ("one", "fewest", "tie")}
    summary = {
        "time": full.now(),
        "candidates_checked": len(cands),
        "too_many_positions": sum(
            1 for c in cands if sum(ch in PAIRS for ch in c[2]) > max_positions
        ),
        "with_known_reading": len(lines),
        "status": status,
        "tokens_with_known_reading": sum(int(x[3]) for x in lines),
        "min_rows": min_rows,
        "max_positions": max_positions,
        "apertium": ap.provenance(),
        "code": full.code_version(),
        "seconds": round(time.time() - t0),
    }
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--dir", type=Path, default=full.OUT)
    p.add_argument("--min-rows", type=int, default=2)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--max-positions", type=int, default=MAX_POSITIONS)
    a = p.parse_args()
    print(json.dumps(suggest(a.dir, a.min_rows, a.workers, a.max_positions), indent=2))


if __name__ == "__main__":
    main()
