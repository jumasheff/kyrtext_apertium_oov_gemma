"""The full-corpus runner: parts per row group, then merge. Uses a fake analyser."""

import gzip
import json
import re

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from kyrtext_oov import apertium as ap
from kyrtext_oov import full

KNOWN = {"бала", "окуду", "китеп", "сот", "ТАПТЫ", "төмөнкү"}


def fake_analyse_rows(texts, image=None):
    """Every non-space run is one unit; known if in KNOWN."""

    def unit(m):
        w = m.group(0)
        return f"^{ap.escape(w)}/" + (f"{ap.escape(w)}<x>$" if w in KNOWN else f"*{ap.escape(w)}$")

    out = []
    for t in texts:
        parts = re.split(r"(\S+)", t)
        s = "".join(
            unit(re.match(r".+", p)) if i % 2 else ap.escape(p) for i, p in enumerate(parts)
        )
        out.append(ap.RowAnalysis(s, tuple(ap.parse_stream(s))))
    return out


@pytest.fixture
def corpus_dir(tmp_path):
    (tmp_path / "in" / "data").mkdir(parents=True)
    rows = [
        ("1", "бала окуду доогер", "web"),
        ("2", "доогер сот Т А П Т Ы", "courts"),
        ("3", "китеп тѳмѳнкү доогер к", "courts"),
        ("4", "бала жазык", "web"),
    ]
    t = pa.table({k: [r[i] for r in rows] for i, k in enumerate(["id", "text", "source"])})
    pq.write_table(t, tmp_path / "in" / "data" / "train-0.parquet", row_group_size=2)
    return tmp_path


def test_parts_then_merge(corpus_dir, monkeypatch):
    monkeypatch.setattr(ap, "analyse_rows", fake_analyse_rows)
    data, out = corpus_dir / "in", corpus_dir / "out"
    (out / "parts").mkdir(parents=True)
    for f, rg, _ in full.tasks(data, "*.parquet"):
        full.process(str(data), str(out), f, rg, batch_chars=10)
    for suffix in (".json", ".types.tsv.gz", ".rows.parquet", ".row_words.parquet"):
        assert len(list((out / "parts").glob(f"*{suffix}"))) == 2, suffix

    s = full.merge(data, out, "*.parquet")
    assert (s["rows"], s["word_tokens"], s["mismatches"], s["missing_parts"]) == (4, 16, 0, [])
    labels = {k: (v["tokens"], v["types"], v["rows"]) for k, v in s["labels"].items()}
    assert labels["known"] == (5, 4, 4)  # бала x2, окуду, сот, китеп ("А" is not known here)
    assert labels["candidate"] == (4, 2, 4)  # доогер x3, жазык
    assert labels["repaired:spaced_letters"][0] == 5  # Т А П Т Ы -> ТАПТЫ
    assert labels["repaired:substitute_letter"] == (1, 1, 1)
    assert labels["single_letter_or_initials"] == (1, 1, 1)
    assert s["coverage"]["tokens_raw"] == round(5 / 16, 4)
    assert s["coverage"]["tokens_repaired"] == round(11 / 16, 4)  # + 5 spaced + 1 substitute

    lines = (out / "kyrtext_full.candidates.tsv").read_text(encoding="utf-8").splitlines()
    assert lines[0].split("\t") == full.CANDIDATE_COLUMNS
    assert lines[1].split("\t")[:6] == ["доогер", "candidate", "доогер", "3", "3", "courts:2,web:1"]
    assert len(json.loads(lines[1].split("\t")[7])) == 3  # all three contexts
    assert len(lines) == 2  # жазык is in one row only

    with gzip.open(out / "kyrtext_full.types.tsv.gz", "rt", encoding="utf-8") as f:
        rows = [dict(zip(full.COLUMNS, line.rstrip("\n").split("\t"), strict=True))
                for line in list(f)[1:]]  # fmt: skip
    by_key = {(r["type"], r["label"]): r for r in rows}
    # 4 known types; доогер, жазык, тѳмѳнкү, к, and the spaced letters т, а, п, ы
    assert len(rows) == 12
    assert json.loads(by_key[("бала", "known")]["analyses"]) == {"бала": "бала<x>"}
    assert json.loads(by_key[("т", "repaired:spaced_letters")]["forms"]) == {"Т": 2}
    assert by_key[("тѳмѳнкү", "repaired:substitute_letter")]["repaired_as"] == "төмөнкү"

    row_facts = (
        pa.concat_tables([pq.read_table(p) for p in sorted((out / "parts").glob("*.rows.parquet"))])
        .sort_by("row")
        .to_pylist()
    )
    assert [(r["file"], r["row"], r["words"], r["known"]) for r in row_facts] == [
        ("train-0.parquet", 0, 3, 2),
        ("train-0.parquet", 1, 7, 1),
        ("train-0.parquet", 2, 4, 1),
        ("train-0.parquet", 3, 2, 1),
    ]
    # row 2 "китеп тѳмѳнкү доогер к": 19 Cyrillic letters, one ү (ѳ is not counted)
    assert (row_facts[2]["cyrillic_letters"], row_facts[2]["kyrgyz_letters"]) == (19, 1)
    assert dict(row_facts[1]["labels"]) == {
        "candidate": 1, "known": 1, "repaired:spaced_letters": 5,
    }  # fmt: skip
    words = pa.concat_tables(
        [pq.read_table(p) for p in sorted((out / "parts").glob("*.row_words.parquet"))]
    ).to_pylist()
    assert len(words) == 10
    assert {(w["row"], w["form"], w["count"]) for w in words} >= {(1, "Т", 2), (2, "к", 1)}


def test_done_parts_are_skipped(corpus_dir, monkeypatch):
    monkeypatch.setattr(ap, "analyse_rows", fake_analyse_rows)
    data, out = corpus_dir / "in", corpus_dir / "out"
    (out / "parts").mkdir(parents=True)
    f, rg, _ = full.tasks(data, "*.parquet")[0]
    full.process(str(data), str(out), f, rg, batch_chars=10)
    done = json.loads(full.part_stem(out / "parts", f, rg).with_suffix(".json").read_text())
    assert done["rows"] == 2
    todo = [
        t
        for t in full.tasks(data, "*.parquet")
        if not full.part_stem(out / "parts", t[0], t[1]).with_suffix(".json").exists()
    ]
    assert len(todo) == 1
