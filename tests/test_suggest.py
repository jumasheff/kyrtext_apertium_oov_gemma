"""Missing ө/ү/ң suggestions over a types table. Uses a fake analyser."""

import gzip
import json

from kyrtext_oov import apertium as ap
from kyrtext_oov import full, suggest

KNOWN = {"кеңешинин", "жөнүндө", "жөнүңдө", "тыңымсыз"}


def fake_analyse_rows(texts, image=None):
    out = []
    for t in texts:
        s = f"^{t}/{t}<x>$" if t in KNOWN else f"^{t}/*{t}$"
        out.append(ap.RowAnalysis(s, tuple(ap.parse_stream(s))))
    return out


def line(typ, label, rows, forms=None, rep=""):
    ctx = [["f:1", f"a [[{typ}]] b"]]
    return "\t".join([typ, label, "5", str(rows), "web:5", rep,
                      json.dumps(forms or {typ: 5}, ensure_ascii=False), "",
                      json.dumps(ctx, ensure_ascii=False)])  # fmt: skip


def test_suggest(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, "analyse_rows", fake_analyse_rows)
    lines = [
        line("бала", "known", 9),
        line("доогер", "candidate", 9),  # no known reading
        line("жонундо", "candidate", 8),  # two readings, one with fewer changes
        line("кенешинин", "candidate", 7, {"Кенешинин": 3, "кенешинин": 2}),  # case kept
        line("тынымсыз", "candidate", 6),  # a real word: still only a suggestion
        line("кенешинин2", "candidate", 1),  # in one row: not checked
    ]
    with gzip.open(tmp_path / "kyrtext_full.types.tsv.gz", "wt", encoding="utf-8") as f:
        f.write(full.HEADER + "\n".join(lines) + "\n")
    KNOWN.add("Кеңешинин")
    s = suggest.suggest(tmp_path, min_rows=2, workers=1)
    assert s["candidates_checked"] == 4
    assert s["status"] == {"one": 2, "fewest": 1, "tie": 0}
    rows = (tmp_path / "kyrtext_full.missing_letters.tsv").read_text(encoding="utf-8").splitlines()
    got = [r.split("\t")[:9] for r in rows[1:]]
    assert got == [
        ["жонундо", "candidate", "жонундо", "5", "8", "fewest", "жөнүндө", "3", "жөнүңдө"],
        ["кенешинин", "candidate", "Кенешинин", "5", "7", "one", "Кеңешинин", "1", ""],
        ["тынымсыз", "candidate", "тынымсыз", "5", "6", "one", "тыңымсыз", "1", ""],
    ]


def test_readings():
    assert suggest.readings("он") == [(1, "оң"), (1, "өн"), (2, "өң")]
    assert suggest.readings("кат") == []
    assert suggest.readings("оооооооо") == []  # more than MAX_POSITIONS
