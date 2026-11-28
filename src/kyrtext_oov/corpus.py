"""KyrText: the pinned local copy, and seeded random row samples drawn from it.

Download (4.1 GB, 20 parquet files):
    uv run python -c "from kyrtext_oov.corpus import download; download()"

Draw a sample:
    uv run kyrtext-oov-draw -n 100 --seed 1
"""

import argparse
import json
import random
from datetime import UTC, datetime
from pathlib import Path

import pyarrow.parquet as pq

DATASET = "tchubakov/kyrtext"
REVISION = "60a136cf1aaaccb1fba757f924858df4624f910c"  # 2026-02-04, no licence stated
LOCAL_DIR = Path("data/raw/kyrtext")
OUT_DIR = Path("data/processed")


def download(local_dir: Path = LOCAL_DIR) -> None:
    from huggingface_hub import snapshot_download

    snapshot_download(
        repo_id=DATASET,
        repo_type="dataset",
        revision=REVISION,
        allow_patterns=["data/*.parquet", "README.md"],
        local_dir=local_dir,
    )


def parquet_files(local_dir: Path = LOCAL_DIR) -> list[Path]:
    files = sorted((local_dir / "data").glob("*.parquet"))
    if not files:
        raise SystemExit(f"No parquet files in {local_dir / 'data'}. Run download() first.")
    return files


def sample_rows(files: list[Path], n: int, seed: int) -> list[dict]:
    """n rows drawn uniformly without replacement over all rows of all files.

    Reads only the row groups that contain a drawn row.
    """
    counts = [pq.ParquetFile(f).metadata.num_rows for f in files]
    picks = sorted(random.Random(seed).sample(range(sum(counts)), n))
    rows, file_start = [], 0
    for f, count in zip(files, counts, strict=True):
        local = [g - file_start for g in picks if file_start <= g < file_start + count]
        pf = pq.ParquetFile(f)
        rg_start = 0
        for rg in range(pf.num_row_groups if local else 0):
            size = pf.metadata.row_group(rg).num_rows
            want = [r - rg_start for r in local if rg_start <= r < rg_start + size]
            if want:
                table = pf.read_row_group(rg, columns=["id", "text", "source"]).take(want)
                for r, rec in zip(want, table.to_pylist(), strict=True):
                    rows.append(
                        {
                            "global_index": file_start + rg_start + r,
                            "file": f.name,
                            "row": rg_start + r,
                            "split": f.name.split("-")[0],
                            **rec,
                        }
                    )
            rg_start += size
        file_start += count
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description="Draw a seeded random sample of KyrText rows.")
    ap.add_argument("-n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    files = parquet_files()
    rows = sample_rows(files, args.n, args.seed)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"kyrtext_n{args.n}_seed{args.seed}.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    meta = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": DATASET,
        "revision": REVISION,
        "files": {p.name: pq.ParquetFile(p).metadata.num_rows for p in files},
        "n": args.n,
        "seed": args.seed,
        "method": "random.Random(seed).sample over all rows of all files, sorted",
    }
    out.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"{len(rows)} rows -> {out}")


if __name__ == "__main__":
    main()
