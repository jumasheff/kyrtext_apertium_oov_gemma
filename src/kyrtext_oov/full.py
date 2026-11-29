"""Run apertium-kir over all of KyrText: in parallel, resumable, then merged.

    uv run kyrtext-oov-full all --workers 3    # run, then merge
    uv run kyrtext-oov-full run --workers 3    # one result per parquet row group (97)
    uv run kyrtext-oov-full merge              # combine the results into the report

Each row group is one task. Its results are written to parts/: a sorted .types.tsv.gz
(one line per word type and label), a .rows.parquet, a .row_words.parquet, and then a
.json with its totals. The .json is written last, so a row group with a .json is done
and is skipped on a rerun. An interrupted run can simply be started again.

Memory: the machine has ~5 GB free, so nothing corpus-wide is held in memory. Workers
stream their row group in small batches, and merge reads the parts as sorted streams.

The run stores facts (counts, labels, analyses), not cleaning decisions: those are
rules over parts/*.rows.parquet and can change without running the analyser again.

Outputs in data/processed/full_v2/ (the first run, without per-row facts, is in full/):
  kyrtext_full.coverage.json   totals, coverage raw/repaired, labels, by source
  kyrtext_full.types.tsv.gz    every (lowercased type, label): counts, sources, the exact
                               forms seen, all analyses of known forms, up to 5 random
                               contexts of unknown ones; sorted by type
  kyrtext_full.candidates.tsv  candidate labels seen in 2+ rows, ranked by rows
  parts/*.rows.parquet         one line per KyrText row: counts, labels, odd characters
  parts/*.row_words.parquet    one line per unknown (row, form, label): count, offset
  run.log                      progress

Rows are identified by (file, row): the row number in its parquet file. KyrText ids are
not unique (2,307,363 ids for 2,334,281 rows).
"""

import argparse
import gzip
import heapq
import itertools
import json
import os
import random
import re
import subprocess
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from kyrtext_oov import apertium as ap
from kyrtext_oov import corpus
from kyrtext_oov import coverage as cv
from kyrtext_oov import normalize as nz

OUT = Path("data/processed/full_v2")
COLUMNS = ["type", "label", "tokens", "rows", "sources", "repaired_as", "forms", "analyses",
           "contexts"]  # fmt: skip
HEADER = "\t".join(COLUMNS) + "\n"
CANDIDATE_COLUMNS = ["type", "label", "form", "tokens", "rows", "sources", "context",
                     "contexts"]  # fmt: skip
CONTEXTS = 5  # random contexts kept per unknown (type, label)

# Odd characters per row, by kind (see coverage.odd_chars).
_ODD_KINDS = {
    "formfeed": {0x0C},
    "soft_hyphen": {0xAD},
    "zero_width": {0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF},
    "bidi": {0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A)},
}
ROWS_SCHEMA = pa.schema(
    [
        ("file", pa.string()),
        ("row", pa.int64()),
        ("id", pa.string()),
        ("source", pa.string()),
        ("chars", pa.int64()),
        ("words", pa.int32()),
        ("known", pa.int32()),
        ("covered", pa.int32()),
        ("mismatch", pa.bool_()),
        ("labels", pa.map_(pa.string(), pa.int32())),
        *[(k, pa.int32()) for k in [*_ODD_KINDS, "other_control"]],
        ("cyrillic_letters", pa.int64()),
        ("kyrgyz_letters", pa.int64()),  # ө ү ң: none in a long row = typed without them
    ]
)
ROW_WORDS_SCHEMA = pa.schema(
    [
        ("file", pa.string()),
        ("row", pa.int64()),
        ("form", pa.string()),
        ("label", pa.string()),
        ("count", pa.int32()),
        ("start", pa.int64()),
    ]
)


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def code_version() -> str:
    """The git commit of this code, with "+dirty" if tracked files have changes."""
    here = Path(__file__).parent
    try:
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=here, capture_output=True,
                              text=True, check=True).stdout.strip()  # fmt: skip
        dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                               cwd=here, capture_output=True, text=True).stdout.strip()  # fmt: skip
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return head + ("+dirty" if dirty else "")


def log(out: Path, msg: str) -> None:
    line = f"{now()} {msg}"
    print(line, flush=True)
    with (out / "run.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def tasks(data_dir: Path, pattern: str) -> list[tuple[str, int, int]]:
    """(file, row group, uncompressed bytes), largest first so no big group runs last."""
    out = []
    for f in sorted((data_dir / "data").glob(pattern)):
        m = pq.ParquetFile(f).metadata
        for rg in range(m.num_row_groups):
            out.append((f.name, rg, m.row_group(rg).total_byte_size))
    return sorted(out, key=lambda t: -t[2])


def part_stem(parts: Path, file: str, rg: int) -> Path:
    return parts / f"{Path(file).stem}__rg{rg:02d}"


def _clean(s: str) -> str:
    return s.replace("\t", " ").replace("\n", " ")


_CYRILLIC_RE = re.compile("[\u0400-\u04ff]")
_KYRGYZ_SPECIAL = "өүңӨҮҢ"


def letter_counts(text: str) -> dict[str, int]:
    """Cyrillic letters, and the Kyrgyz-only letters ө ү ң among them."""
    return {
        "cyrillic_letters": len(_CYRILLIC_RE.findall(text)),
        "kyrgyz_letters": sum(text.count(c) for c in _KYRGYZ_SPECIAL),
    }


def odd_kinds(text: str) -> dict[str, int]:
    out = dict.fromkeys([*_ODD_KINDS, "other_control"], 0)
    for c in cv.ODD_CHARS_RE.findall(text):
        cp = ord(c)
        kind = next((k for k, cps in _ODD_KINDS.items() if cp in cps), "other_control")
        out[kind] += 1
    return out


class Entry:
    """Stats of one (lowercased type, label) in one row group."""

    __slots__ = ("tokens", "rows", "sources", "repaired_as", "forms", "analyses", "contexts")

    def __init__(self, unknown: bool, repaired_as: str) -> None:
        self.tokens = 0
        self.rows = 0
        self.sources: Counter | None = Counter() if unknown else None
        self.repaired_as = repaired_as
        self.forms: Counter = Counter()  # exact surface -> tokens
        self.analyses: dict[str, str] = {}  # exact surface -> escaped "a1/a2" (known only)
        self.contexts: list[list[str]] = []  # [file:row, context], a reservoir sample


class Part:
    """What one row group contributes: totals, per-row facts, and stats per type."""

    def __init__(self, file: str, rg: int, row_words_path: Path | None = None) -> None:
        self.file = file
        self.rng = random.Random(f"{file}:{rg}")  # reservoir sampling, reproducible
        self.entries: dict[tuple[str, str], Entry] = {}
        self.rows: dict[str, list] = {name: [] for name in ROWS_SCHEMA.names}
        self.row_words = (
            pq.ParquetWriter(row_words_path, ROW_WORDS_SCHEMA, compression="zstd")
            if row_words_path
            else None
        )
        self.t = {
            "rows": 0,
            "chars": 0,
            "word_tokens": 0,
            "known": 0,
            "covered": 0,
            "by_source": defaultdict(lambda: [0, 0, 0, 0, 0]),  # rows chars tokens known covered
            "labels": defaultdict(lambda: [0, 0]),  # tokens, rows
            "mismatches": 0,
            "mismatch_examples": [],
            "odd_chars": Counter(),
            "foreign_letters": defaultdict(lambda: [0, []]),  # tokens, first examples
        }

    def _sample(self, e: Entry, key: str, row: dict, o: cv.Occ) -> None:
        """Reservoir sampling (algorithm R) over the occurrences in this row group."""
        if len(e.contexts) < CONTEXTS:
            e.contexts.append([key, cv.context(row["text"], o.start, o.end)])
            return
        j = self.rng.randrange(e.tokens)
        if j < CONTEXTS:
            e.contexts[j] = [key, cv.context(row["text"], o.start, o.end)]

    def add_batch(self, batch: list[dict]) -> None:
        """batch: records with id, text, source and row (the row number in the file)."""
        t = self.t
        results = ap.analyse_rows([r["text"] for r in batch])
        occs, runs, mismatches = cv.collect(batch, results)
        cv.label_unknown(occs, runs)

        t["rows"] += len(batch)
        t["mismatches"] += len(mismatches)
        t["mismatch_examples"].extend(mismatches[: max(0, 5 - len(t["mismatch_examples"]))])
        bad = {m["index"] for m in mismatches}
        for r in batch:
            s = t["by_source"][r["source"]]
            s[0] += 1
            s[1] += len(r["text"])
            t["chars"] += len(r["text"])
            t["odd_chars"].update(cv.odd_chars(r["text"]))

        per_row = [[0, 0, 0, Counter()] for _ in batch]  # words, known, covered, labels
        row_keys: dict[int, set] = defaultdict(set)
        words: dict[tuple[int, str, str], list[int]] = {}  # unknown (row, form, label)
        for o in occs:
            row = batch[o.row]
            key = (_clean(o.surface.lower()), o.label)
            e = self.entries.get(key)
            if e is None:
                e = self.entries[key] = Entry(not o.known, o.repaired_as)
            e.tokens += 1
            e.forms[o.surface] += 1
            if o.known:
                e.analyses.setdefault(o.surface, o.raw[1:])
            else:
                e.sources[row["source"]] += 1
                self._sample(e, f"{self.file}:{row['row']}", row, o)
                w = words.get((o.row, o.surface, o.label))
                if w is None:
                    words[(o.row, o.surface, o.label)] = [1, o.start]
                else:
                    w[0] += 1
            row_keys[o.row].add(key)
            pr = per_row[o.row]
            pr[0] += 1
            pr[1] += o.known
            pr[2] += o.covered
            pr[3][o.label] += 1
            s = t["by_source"][row["source"]]
            s[2] += 1
            s[3] += o.known
            s[4] += o.covered
            t["word_tokens"] += 1
            t["known"] += o.known
            t["covered"] += o.covered
            t["labels"][o.label][0] += 1
            for c in nz.foreign_letters(o.surface):
                fl = t["foreign_letters"][c]
                fl[0] += 1
                if len(fl[1]) < 5 and o.surface not in fl[1]:
                    fl[1].append(o.surface)
        for keys in row_keys.values():
            for k in keys:
                self.entries[k].rows += 1
            for label in {k[1] for k in keys}:
                t["labels"][label][1] += 1

        cols = self.rows
        for i, (r, (nw, nk, nc, labels)) in enumerate(zip(batch, per_row, strict=True)):
            for name, v in (("file", self.file), ("row", r["row"]), ("id", r["id"]),
                            ("source", r["source"]), ("chars", len(r["text"])), ("words", nw),
                            ("known", nk), ("covered", nc), ("mismatch", i in bad),
                            ("labels", sorted(labels.items()))):  # fmt: skip
                cols[name].append(v)
            for k, v in (odd_kinds(r["text"]) | letter_counts(r["text"])).items():
                cols[k].append(v)
        if self.row_words is not None and words:
            items = sorted(words.items())
            self.row_words.write_table(
                pa.table(
                    {
                        "file": [self.file] * len(items),
                        "row": [batch[i]["row"] for (i, _, _), _ in items],
                        "form": [f for (_, f, _), _ in items],
                        "label": [lab for (_, _, lab), _ in items],
                        "count": [c for _, (c, _) in items],
                        "start": [s for _, (_, s) in items],
                    },
                    schema=ROW_WORDS_SCHEMA,
                )
            )

    def write(self, stem: Path, meta: dict) -> None:
        tmp = stem.with_suffix(".types.tsv.gz.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=3) as f:
            f.write(HEADER)
            for (word, label), e in sorted(self.entries.items()):
                f.write(entry_line(word, label, e) + "\n")
        tmp.replace(stem.with_suffix(".types.tsv.gz"))
        rows_tmp = stem.with_suffix(".rows.parquet.tmp")
        pq.write_table(pa.table(self.rows, schema=ROWS_SCHEMA), rows_tmp, compression="zstd")
        rows_tmp.replace(stem.with_suffix(".rows.parquet"))
        if self.row_words is not None:
            self.row_words.close()
            stem.with_suffix(".row_words.parquet.tmp").replace(
                stem.with_suffix(".row_words.parquet")
            )
        js = stem.with_suffix(".json.tmp")
        js.write_text(json.dumps({**meta, **self.t}, ensure_ascii=False), encoding="utf-8")
        js.replace(stem.with_suffix(".json"))  # written last: marks the part as done


def _dumps(x) -> str:
    return json.dumps(x, ensure_ascii=False, separators=(",", ":")) if x else ""


def entry_line(word: str, label: str, e: Entry) -> str:
    src = ",".join(f"{s}:{c}" for s, c in e.sources.most_common()) if e.sources else ""
    return "\t".join(
        [word, label, str(e.tokens), str(e.rows), src, e.repaired_as,
         _dumps(dict(e.forms.most_common())), _dumps(e.analyses), _dumps(e.contexts)]
    )  # fmt: skip


MIN_FREE_MB = 1000  # a worker pauses before its next batch while less is available


def available_mb() -> int:
    with open("/proc/meminfo") as f:
        for line in f:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    return 1 << 30


def wait_for_memory(out: Path) -> None:
    """Do not start a batch while the machine is short of memory (other apps run too)."""
    waited = 0
    while available_mb() < MIN_FREE_MB:
        if waited % 300 == 0:
            log(out, f"pid {os.getpid()}: only {available_mb()} MB available, waiting")
        time.sleep(10)
        waited += 10


def process(data_dir: str, out: str, file: str, rg: int, batch_chars: int) -> dict:
    parts = Path(out) / "parts"
    stem = part_stem(parts, file, rg)
    t0 = time.time()
    part = Part(file, rg, stem.with_suffix(".row_words.parquet.tmp"))
    pf = pq.ParquetFile(Path(data_dir) / "data" / file)
    row = sum(pf.metadata.row_group(i).num_rows for i in range(rg))  # first row number
    batch, size = [], 0
    for rb in pf.iter_batches(batch_size=256, row_groups=[rg], columns=["id", "text", "source"]):
        for rec in rb.to_pylist():
            rec["text"] = rec["text"] or ""
            rec["row"] = row
            row += 1
            batch.append(rec)
            size += len(rec["text"])
            if size >= batch_chars:
                wait_for_memory(Path(out))
                part.add_batch(batch)
                batch, size = [], 0
    if batch:
        wait_for_memory(Path(out))
        part.add_batch(batch)
    meta = {
        "file": file,
        "row_group": rg,
        "batch_chars": batch_chars,
        "code": code_version(),
        "seconds": round(time.time() - t0, 1),
        "time": now(),
    }
    part.write(stem, meta)
    return {**meta, "rows": part.t["rows"], "word_tokens": part.t["word_tokens"]}


def run(data_dir: Path, out: Path, pattern: str, workers: int, batch_chars: int) -> int:
    parts = out / "parts"
    parts.mkdir(parents=True, exist_ok=True)
    todo_all = tasks(data_dir, pattern)
    todo = [t for t in todo_all if not part_stem(parts, t[0], t[1]).with_suffix(".json").exists()]
    log(out, f"run: {len(todo_all)} row groups, {len(todo_all) - len(todo)} done, "
             f"{len(todo)} to do, {workers} workers, batch {batch_chars:,} chars")  # fmt: skip
    t0, done_bytes, failed = time.time(), 0, 0
    total_bytes = sum(t[2] for t in todo) or 1
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {
            ex.submit(process, str(data_dir), str(out), f, rg, batch_chars): (f, rg, b)
            for f, rg, b in todo
        }
        for i, fut in enumerate(as_completed(futs), 1):
            f, rg, b = futs[fut]
            try:
                r = fut.result()
            except Exception as e:  # keep going; a rerun retries this group
                failed += 1
                log(out, f"FAILED {f} rg{rg}: {e!r}")
                continue
            done_bytes += b
            el = time.time() - t0
            eta = el / done_bytes * (total_bytes - done_bytes)
            log(out, f"[{i}/{len(todo)}] {f} rg{rg}: {r['rows']} rows, {r['word_tokens']:,} "
                     f"words, {r['seconds']} s | elapsed {el / 60:.0f} min, "
                     f"eta {eta / 60:.0f} min")  # fmt: skip
    log(out, f"run finished: {failed} failed")
    return failed


def read_part(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        next(f)
        for line in f:
            yield line.rstrip("\n").split("\t")


def sample_contexts(word: str, label: str, rs: list[list[str]]) -> list:
    """Up to CONTEXTS contexts from the parts' samples, each weighted by the occurrences
    it stands for (Efraimidis-Spirakis), so the result is a random sample of all of them."""
    pool = []
    for r in rs:
        ctx = json.loads(r[8]) if r[8] else []
        pool += [(c, int(r[2]) / len(ctx)) for c in ctx]
    rng = random.Random(f"{word}\t{label}")
    keyed = sorted(((rng.random() ** (1 / w), i) for i, (_, w) in enumerate(pool)), reverse=True)
    return [pool[i][0] for _, i in keyed[:CONTEXTS]]


def merge(data_dir: Path, out: Path, pattern: str) -> dict:
    parts = out / "parts"
    expected = tasks(data_dir, pattern)
    stems = [part_stem(parts, f, rg) for f, rg, _ in sorted(expected)]
    missing = [s.name for s in stems if not s.with_suffix(".json").exists()]
    stems = [s for s in stems if s.with_suffix(".json").exists()]
    log(out, f"merge: {len(stems)} parts, {len(missing)} missing")

    tot = {"rows": 0, "chars": 0, "word_tokens": 0, "known": 0, "covered": 0, "mismatches": 0}
    by_source = defaultdict(lambda: [0, 0, 0, 0, 0])
    labels = defaultdict(lambda: [0, 0])
    odd, foreign = Counter(), defaultdict(lambda: [0, []])
    mismatch_examples, worker_seconds, batch_chars, code = [], 0.0, set(), set()
    for s in stems:
        p = json.loads(s.with_suffix(".json").read_text(encoding="utf-8"))
        batch_chars.add(p.get("batch_chars"))
        code.add(p.get("code", "unknown"))
        for k in tot:
            tot[k] += p[k]
        worker_seconds += p["seconds"]
        for src, v in p["by_source"].items():
            by_source[src] = [a + b for a, b in zip(by_source[src], v, strict=True)]
        for lab, (tok, rows) in p["labels"].items():
            labels[lab][0] += tok
            labels[lab][1] += rows
        odd.update(p["odd_chars"])
        for c, (n, ex) in p["foreign_letters"].items():
            foreign[c][0] += n
            foreign[c][1] += [e for e in ex if e not in foreign[c][1]][: 5 - len(foreign[c][1])]
        mismatch_examples += p["mismatch_examples"][: max(0, 5 - len(mismatch_examples))]

    streams = [read_part(s.with_suffix(".types.tsv.gz")) for s in stems]
    merged = heapq.merge(*streams, key=lambda r: (r[0], r[1]))
    types = {"all": 0, "known": 0, "covered": 0}
    label_types, top = Counter(), defaultdict(list)  # top: heap of (tokens, type) per label
    n_candidates = 0
    cand_tmp = out / "kyrtext_full.candidates.unsorted.tmp"
    with (
        gzip.open(out / "kyrtext_full.types.tsv.gz.tmp", "wt", encoding="utf-8") as f_all,
        cand_tmp.open("w", encoding="utf-8") as f_cand,
    ):
        f_all.write(HEADER)
        for word, group in itertools.groupby(merged, key=lambda r: r[0]):
            known = covered = False
            for label, rs in itertools.groupby(group, key=lambda r: r[1]):
                rs = list(rs)
                tok, rows = sum(int(r[2]) for r in rs), sum(int(r[3]) for r in rs)
                label_types[label] += 1
                heapq.heappush(top[label], (tok, word))
                if len(top[label]) > 8:
                    heapq.heappop(top[label])
                known |= label == "known"
                covered |= label == "known" or label.startswith("repaired:")
                srcs, forms, analyses = Counter(), Counter(), {}
                for r in rs:
                    for item in filter(None, r[4].split(",")):
                        s, c = item.rsplit(":", 1)
                        srcs[s] += int(c)
                    forms.update(json.loads(r[6]) if r[6] else {})
                    for k, v in (json.loads(r[7]) if r[7] else {}).items():
                        analyses.setdefault(k, v)
                rep = next((r[5] for r in rs if r[5]), "")
                ctx = sample_contexts(word, label, rs) if label != "known" else []
                src = ",".join(f"{s}:{c}" for s, c in srcs.most_common())
                f_forms, f_an, f_ctx = (
                    _dumps(dict(forms.most_common())),
                    _dumps(analyses),
                    _dumps(ctx),
                )
                line = [word, label, str(tok), str(rows), src, rep, f_forms, f_an, f_ctx]
                f_all.write("\t".join(line) + "\n")
                if label in cv.CANDIDATE_LABELS and rows >= 2:
                    n_candidates += 1
                    form = rep.lower() if rep else word
                    first = _clean(ctx[0][1]) if ctx else ""
                    f_cand.write("\t".join([word, label, form, str(tok), str(rows), src, first,
                                            _dumps(ctx)]) + "\n")  # fmt: skip
            types["all"] += 1
            types["known"] += known
            types["covered"] += covered
    (out / "kyrtext_full.types.tsv.gz.tmp").replace(out / "kyrtext_full.types.tsv.gz")

    # Rank candidates by rows, then tokens, then type; an external sort keeps memory low.
    with (out / "kyrtext_full.candidates.tsv").open("w", encoding="utf-8") as f:
        f.write("\t".join(CANDIDATE_COLUMNS) + "\n")
        f.flush()
        subprocess.run(
            ["sort", "-t", "\t", "-k5,5nr", "-k4,4nr", "-k1,1", "-S", "500M", str(cand_tmp)],
            stdout=f, check=True, env={**os.environ, "LC_ALL": "C"},
        )  # fmt: skip
    cand_tmp.unlink()

    n = tot["word_tokens"] or 1
    summary = {
        "time": now(),
        "dataset": corpus.DATASET,
        "revision": corpus.REVISION,
        "apertium": ap.provenance(),
        "parts": len(stems),
        "missing_parts": missing,
        "worker_seconds": round(worker_seconds),
        # hfst-proc splits a few unknown words differently depending on where they are in
        # the input stream (about 1 word in 10^6), so the batches are part of provenance:
        # rows in file order, a batch closes when its text reaches batch_chars.
        "batch_chars": sorted(batch_chars, key=str),
        "code": sorted(code),  # git commit of full.py when each part ran
        **tot,
        "mismatch_examples": mismatch_examples,
        "word_types": types["all"],
        "coverage": {
            "tokens_raw": round(tot["known"] / n, 4),
            "tokens_repaired": round(tot["covered"] / n, 4),
            "types_raw": round(types["known"] / max(types["all"], 1), 4),
            "types_repaired": round(types["covered"] / max(types["all"], 1), 4),
            "tokens_in_noise_buckets": round(
                sum(v[0] for k, v in labels.items() if k in nz.NOISE_BUCKETS) / n, 4
            ),
            "tokens_in_foreign_labels": round(
                sum(v[0] for k, v in labels.items() if k in nz.FOREIGN_LABELS) / n, 4
            ),
        },
        "labels": {
            lab: {
                "tokens": tok,
                "token_share": round(tok / n, 4),
                "types": label_types[lab],
                "rows": rows,
                "top": [(w, t) for t, w in sorted(top[lab], reverse=True)],
            }
            for lab, (tok, rows) in sorted(labels.items(), key=lambda kv: -kv[1][0])
        },
        "candidate_types_in_2plus_rows": n_candidates,
        "by_source": {
            s: {
                "rows": r,
                "chars": c,
                "tokens": t,
                "raw": round(k / max(t, 1), 4),
                "repaired": round(v / max(t, 1), 4),
            }
            for s, (r, c, t, k, v) in sorted(by_source.items())
        },
        "foreign_letters": {
            f"{c} U+{ord(c):04X}": {"tokens": v[0], "examples": v[1]}
            for c, v in sorted(foreign.items(), key=lambda kv: -kv[1][0])
        },
        "odd_chars": dict(odd.most_common()),
    }
    (out / "kyrtext_full.coverage.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    log(out, f"merge done: {tot['rows']:,} rows, {tot['word_tokens']:,} word tokens, "
             f"{types['all']:,} types, {n_candidates:,} candidates in 2+ rows")  # fmt: skip
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("command", choices=["run", "merge", "all"])
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--batch-chars", type=int, default=1_000_000)
    p.add_argument("--data-dir", type=Path, default=corpus.LOCAL_DIR)
    p.add_argument("--files", default="*.parquet", help="glob inside <data-dir>/data")
    p.add_argument("--out", type=Path, default=OUT)
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    if a.command in ("run", "all"):
        run(a.data_dir, a.out, a.files, a.workers, a.batch_chars)
    if a.command in ("merge", "all"):
        merge(a.data_dir, a.out, a.files)


if __name__ == "__main__":
    main()
