"""Run apertium-kir over a sample of KyrText rows, check the run, and measure coverage.

    uv run kyrtext-oov-coverage data/processed/kyrtext_n100_seed1.jsonl

Coverage is given twice: raw (what apertium-kir says) and repaired (also counting
unknown words whose repaired form is known, see normalize.py). Words that stay unknown
get a bucket; "candidate" is the lexicon list. Writes next to the sample:
  <stem>.coverage.json  summary and provenance
  <stem>.oov.tsv        unknown word types: label, rows, tokens, sources, context
"""

import argparse
import json
import re
import statistics
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from kyrtext_oov import apertium as ap
from kyrtext_oov import normalize as nz

APOSTROPHES = ("'", "’", "ʼ", "`")
CANDIDATE_LABELS = ("candidate", "candidate_substitute_letter")  # the lexicon list


@dataclass
class Occ:
    """One word token in the sample."""

    row: int
    surface: str
    known: bool
    start: int
    end: int
    label: str = ""  # known | repaired:<how> | <bucket>
    repaired_as: str = ""
    glued: bool = False  # right after a unit ending in "." or an apostrophe, no blank
    raw: str = ""  # the analyses of a known word, escaped, as in the stream ("/a1/a2")

    @property
    def covered(self) -> bool:
        return self.known or self.label.startswith("repaired:")


def kind(surface: str) -> str:
    if any(c.isalpha() for c in surface):
        return "word"
    if any(c.isdigit() for c in surface):
        return "number"
    return "other"


_ODD = (chr(i) for i in range(0x110000) if unicodedata.category(chr(i)) in ("Cc", "Cf"))
ODD_CHARS_RE = re.compile("[" + re.escape("".join(c for c in _ODD if c not in "\n\t")) + "]")


def odd_chars(text: str) -> Counter:
    """Control and format characters other than newline and tab (e.g. \\r, U+00AD, U+200B)."""
    return Counter(
        f"U+{ord(c):04X} {unicodedata.name(c, unicodedata.category(c))}"
        for c in ODD_CHARS_RE.findall(text)
    )


def context(text: str, start: int, end: int, width: int = 50) -> str:
    left = text[max(0, start - width) : start]
    right = text[end : end + width]
    return " ".join(f"{left}[[{text[start:end]}]]{right}".split())


def collect(rows: list[dict], results: list[ap.RowAnalysis]):
    """Word tokens, runs of letter-spaced capitals ("Т А П Т Ы"), and text mismatches."""
    occs: list[Occ] = []
    runs: list[list[int]] = []
    mismatches = []
    for ri, (row, res) in enumerate(zip(rows, results, strict=True)):
        text = row["text"]
        restored = ap.restore_text(res.stream)
        if restored != text:
            pairs = zip(restored, text, strict=False)  # lengths may differ
            i = next((k for k, (a, b) in enumerate(pairs) if a != b), None)
            i = min(len(restored), len(text)) if i is None else i
            mismatches.append(
                {"index": ri, "id": row["id"], "at": i,
                 "input": text[i : i + 40], "got": restored[i : i + 40]}
            )  # fmt: skip
        pos, run, prev = 0, [], None
        for t in [*ap.lex(res.stream), "\n"]:  # the final blank closes the last run
            glued = isinstance(prev, ap.Unit) and prev.surface.endswith((".", *APOSTROPHES))
            prev = t
            if isinstance(t, ap.Unit) and kind(t.surface) == "word":
                start, pos = pos, pos + len(t.surface)
                label = "known" if t.known else ""
                raw = t.raw if t.known else ""
                occs.append(Occ(ri, t.surface, t.known, start, pos, label, glued=glued, raw=raw))
                if len(t.surface) == 1 and t.surface.isupper():
                    run.append(len(occs) - 1)
                    continue
            else:
                pos += len(t) if isinstance(t, str) else len(t.surface)
                if t == " ":
                    continue
            if len(run) >= 3:
                runs.append(run)
            run = []
    return occs, runs, mismatches


def label_unknown(occs: list[Occ], runs: list[list[int]], image: str = ap.IMAGE) -> None:
    """Try repairs on unknown words in one analyser call, then bucket the rest."""
    tries = {i: nz.repairs(o.surface) for i, o in enumerate(occs) if not o.known}
    tries = {i: r for i, r in tries.items() if r}
    spaced = [(run, "".join(occs[i].surface for i in run)) for run in runs]
    forms = sorted({f for r in tries.values() for _, fs in r for f in fs} | {f for _, f in spaced})
    known = {}
    for f, res in zip(forms, ap.analyse_rows(forms, image) if forms else [], strict=True):
        words = [u for u in res.units if kind(u.surface) == "word"]
        known[f] = bool(words) and all(u.known for u in words)
    for run, form in spaced:
        if known[form]:
            for i in run:
                if not occs[i].known:
                    occs[i].label, occs[i].repaired_as = "repaired:spaced_letters", form
    for i, r in tries.items():
        if occs[i].label:
            continue
        for how, fs in r:
            ok = [f for f in fs if known[f]]
            if len(ok) == 1:
                occs[i].label, occs[i].repaired_as = f"repaired:{how}", ok[0]
                break
            if ok:  # an ambiguous letter with two known readings: no repair
                occs[i].repaired_as = "|".join(ok)
                break
    for o in occs:
        if o.label:
            continue
        if nz.looks_like_mojibake(o.surface):  # before bucketing the re-decoded form
            o.label, o.repaired_as = "mojibake", nz.fix_mojibake(o.surface)
            continue
        o.label = nz.bucket(nz.normal_form(o.surface))
        # "С.И.У.тин", "АКИpress'тин": a case suffix cut off from initials or a name.
        # Suffixes are short; a longer glued word ("К.Р.Ж.-процесстик") stays a candidate.
        if o.label == "candidate" and o.glued and o.surface.islower() and len(o.surface) <= 5:
            o.label = "glued_suffix"
    language_labels(occs)


# A row with this many substitute-letter repairs is typed (at least in part) with
# substitute letters, for example in an old Kyrgyz font.
SUBSTITUTE_ROW_MIN = 2
_STRONG = ("kazakh", "uzbek_tajik", "ukrainian", "other_cyrillic")


def language_labels(occs: list[Occ]) -> None:
    """Candidates with letters from other alphabets: substitute letters or another language.

    Strong letter evidence labels the word directly (nz.letter_evidence). Weak evidence
    is decided by the word's row: ї є ў җ are substitute letters in a row with
    SUBSTITUTE_ROW_MIN substitute-letter repairs, else Ukrainian / Uzbek / other Cyrillic;
    қ ғ and і go to the language with more strong words in the row, or keep a
    "may_be_x_or_y" label.
    """
    ev = {i: e for i, o in enumerate(occs) if o.label == "candidate"
          for e in [nz.letter_evidence(o.surface)] if e}  # fmt: skip
    if not ev:
        return
    rows: dict[int, Counter] = defaultdict(Counter)
    for o in occs:
        if o.label.startswith("repaired:") and "substitute_letter" in o.label:
            rows[o.row]["substitute_letter"] += 1
    for i, e in ev.items():
        if e in _STRONG:
            rows[occs[i].row][e] += 1
    for i, e in ev.items():  # ї є ў җ: decided by the substitute-letter repairs in the row
        if e.startswith("substitute_letter_or_"):
            row = rows[occs[i].row]
            if row["substitute_letter"] >= SUBSTITUTE_ROW_MIN:
                ev[i] = "substitute_letter"
            else:
                ev[i] = e.removeprefix("substitute_letter_or_")
                row[ev[i]] += 1
    for i, e in ev.items():  # қ ғ, і: decided by the strong evidence in the row
        if "_or_" in e:
            a, b = e.split("_or_")
            row = rows[occs[i].row]
            if row[a] != row[b]:
                ev[i] = a if row[a] > row[b] else b
    for i, e in ev.items():
        o = occs[i]
        if e == "substitute_letter":
            o.label = "candidate_substitute_letter"
            o.repaired_as = "|".join(nz.normal_forms(o.surface))
        else:
            o.label = f"may_be_{e}"


def summarise(rows: list[dict], occs: list[Occ], mismatches: list, seconds: float) -> dict:
    n = len(occs)
    by_type: dict[str, list[Occ]] = defaultdict(list)
    for o in occs:
        by_type[o.surface.lower()].append(o)

    labels = defaultdict(lambda: {"tokens": 0, "types": set(), "rows": set()})
    for o in occs:
        e = labels[o.label]
        e["tokens"] += 1
        e["types"].add(o.surface.lower())
        e["rows"].add(o.row)
    label_table = {}
    for lab, e in sorted(labels.items(), key=lambda kv: -kv[1]["tokens"]):
        examples = Counter(o.surface.lower() for o in occs if o.label == lab).most_common(6)
        label_table[lab] = {
            "tokens": e["tokens"],
            "token_share": round(e["tokens"] / n, 4),
            "types": len(e["types"]),
            "rows": len(e["rows"]),
            "examples": examples if lab != "known" else [],
        }

    by_source = defaultdict(lambda: [0, 0, 0])  # tokens, known, covered
    for o in occs:
        s = by_source[rows[o.row]["source"]]
        s[0] += 1
        s[1] += o.known
        s[2] += o.covered

    repairs = defaultdict(Counter)
    for o in occs:
        if o.label.startswith("repaired:"):
            repairs[o.label.removeprefix("repaired:")][f"{o.surface} -> {o.repaired_as}"] += 1

    foreign = defaultdict(Counter)
    for o in occs:
        for c in nz.foreign_letters(o.surface):
            foreign[f"{c} U+{ord(c):04X} {unicodedata.name(c, '?')}"][o.surface] += 1

    odd = Counter()
    for r in rows:
        odd.update(odd_chars(r["text"]))

    return {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "apertium": ap.provenance(),
        "seconds": round(seconds, 2),
        "rows": len(rows),
        "rows_by_source": Counter(r["source"] for r in rows),
        "row_chars": {
            "min": min(len(r["text"]) for r in rows),
            "median": statistics.median(len(r["text"]) for r in rows),
            "max": max(len(r["text"]) for r in rows),
        },
        "integrity_mismatches": mismatches,
        "word_tokens": n,
        "word_types": len(by_type),
        "coverage": {
            "tokens_raw": round(sum(o.known for o in occs) / n, 4),
            "tokens_repaired": round(sum(o.covered for o in occs) / n, 4),
            "types_raw": round(
                sum(any(o.known for o in v) for v in by_type.values()) / len(by_type), 4
            ),
            "types_repaired": round(
                sum(any(o.covered for o in v) for v in by_type.values()) / len(by_type), 4
            ),
            "tokens_in_noise_buckets": round(
                sum(o.label in nz.NOISE_BUCKETS for o in occs) / n, 4
            ),
            "tokens_in_foreign_labels": round(
                sum(o.label in nz.FOREIGN_LABELS for o in occs) / n, 4
            ),
        },
        "labels": label_table,
        "coverage_by_source": {
            s: {"tokens": t, "raw": round(k / t, 4), "repaired": round(c / t, 4)}
            for s, (t, k, c) in sorted(by_source.items())
        },
        "repairs": {how: dict(c.most_common(8)) for how, c in repairs.items()},
        "foreign_letters": {k: dict(v.most_common(4)) for k, v in foreign.items()},
        "odd_chars": odd,
    }  # fmt: skip


def write_oov(path: Path, rows: list[dict], occs: list[Occ]) -> None:
    """One line per (type, label) of the words apertium-kir does not know, by rows."""
    groups: dict[tuple[str, str], list[Occ]] = defaultdict(list)
    for o in occs:
        if not o.known:
            groups[(o.surface.lower(), o.label)].append(o)

    def order(item):
        (_, label), v = item
        return (label not in CANDIDATE_LABELS, -len({o.row for o in v}), -len(v), item[0])

    with path.open("w", encoding="utf-8") as f:
        f.write("label\ttype\trows\ttokens\tsources\trepaired_as\tcontext\n")
        for (word, label), v in sorted(groups.items(), key=order):
            srcs = Counter(rows[o.row]["source"] for o in v)
            first = v[0]
            ctx = context(rows[first.row]["text"], first.start, first.end)
            f.write(
                f"{label}\t{word}\t{len({o.row for o in v})}\t{len(v)}\t"
                + ",".join(f"{s}:{c}" for s, c in srcs.most_common())
                + f"\t{first.repaired_as}\t{ctx}\n"
            )


def report(s: dict) -> str:
    c = s["coverage"]
    lines = [
        f"rows {s['rows']} {dict(s['rows_by_source'])}, {s['word_tokens']} word tokens, "
        f"{s['word_types']} types, {s['seconds']} s",
        f"text check: {len(s['integrity_mismatches'])} mismatches",
        f"coverage tokens: raw {c['tokens_raw']:.1%}  repaired {c['tokens_repaired']:.1%}"
        f"   types: raw {c['types_raw']:.1%}  repaired {c['types_repaired']:.1%}"
        f"   noise buckets {c['tokens_in_noise_buckets']:.1%} of tokens"
        f"   foreign {c['tokens_in_foreign_labels']:.1%}",
        "",
        f"{'label':28}{'tokens':>8}{'share':>8}{'types':>7}{'rows':>6}  examples",
    ]
    for lab, e in s["labels"].items():
        ex = ", ".join(f"{w} {k}" for w, k in e["examples"])
        lines.append(
            f"{lab:28}{e['tokens']:>8}{e['token_share']:>8.1%}{e['types']:>7}{e['rows']:>6}  {ex}"
        )
    lines.append("")
    for src, v in s["coverage_by_source"].items():
        lines.append(
            f"{src:8} tokens {v['tokens']:>6}  raw {v['raw']:.1%}  repaired {v['repaired']:.1%}"
        )
    lines.append("")
    for how, ex in s["repairs"].items():
        lines.append(f"repair {how}: " + "; ".join(f"{k} ({n})" for k, n in list(ex.items())[:5]))
    for letter, ex in s["foreign_letters"].items():
        lines.append(f"foreign letter {letter}: " + ", ".join(ex))
    lines.append(f"odd chars: {dict(s['odd_chars'])}")
    return "\n".join(lines)  # fmt: skip


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sample", type=Path)
    args = p.parse_args()

    rows = [json.loads(line) for line in args.sample.read_text(encoding="utf-8").splitlines()]
    t0 = time.time()
    results = ap.analyse_rows([r["text"] for r in rows])
    occs, runs, mismatches = collect(rows, results)
    label_unknown(occs, runs)
    summary = {"sample": str(args.sample), **summarise(rows, occs, mismatches, time.time() - t0)}

    stem = args.sample.with_suffix("")
    Path(f"{stem}.coverage.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_oov(Path(f"{stem}.oov.tsv"), rows, occs)
    print(report(summary))
    print(f"\n-> {stem}.coverage.json, {stem}.oov.tsv")


if __name__ == "__main__":
    main()
