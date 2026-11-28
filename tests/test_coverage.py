from kyrtext_oov import apertium as ap
from kyrtext_oov import coverage as cv


def _row(text: str, stream: str) -> tuple[list[dict], list[ap.RowAnalysis]]:
    rows = [{"id": "r0", "text": text, "source": "courts"}]
    return rows, [ap.RowAnalysis(stream, tuple(ap.parse_stream(stream)))]


TEXT = "сот Т А П Т Ы: К.У. тѳмѳнкү доогер С.И.тин barakelde.org"
STREAM = (
    "^сот/сот<n>$ ^Т/*Т$ ^А/а<cnjcoo>$ ^П/*П$ ^Т/*Т$ ^Ы/*Ы$^:/:<sent>$ "
    "^К/*К$^./.<sent>$^У./*У.$ ^тѳмѳнкү/*тѳмѳнкү$ ^доогер/*доогер$ "
    "^С/*С$^./.<sent>$^И./*И.$^тин/*тин$ ^barakelde/*barakelde$^./.<sent>$^org/*org$"
)


def test_collect_finds_spaced_letters_and_offsets():
    rows, res = _row(TEXT, STREAM)
    occs, runs, mismatches = cv.collect(rows, res)
    assert mismatches == []
    assert [o.surface for o in occs] == [
        "сот", "Т", "А", "П", "Т", "Ы", "К", "У.", "тѳмѳнкү", "доогер", "С", "И.", "тин",
        "barakelde", "org",
    ]  # fmt: skip
    assert [[occs[i].surface for i in r] for r in runs] == [["Т", "А", "П", "Т", "Ы"]]
    assert all(TEXT[o.start : o.end] == o.surface for o in occs)


def test_collect_reports_text_mismatch():
    rows, res = _row("бала окуду", "^бала/бала<n>$")
    assert cv.collect(rows, res)[2][0]["got"] == ""


def test_label_unknown(monkeypatch):
    known_forms = {"ТАПТЫ", "төмөнкү"}

    def fake_analyse_rows(texts, image=None):
        out = []
        for t in texts:
            s = f"^{t}/{t}<x>$" if t in known_forms else f"^{t}/*{t}$"
            out.append(ap.RowAnalysis(s, tuple(ap.parse_stream(s))))
        return out

    monkeypatch.setattr(cv.ap, "analyse_rows", fake_analyse_rows)
    rows, res = _row(TEXT, STREAM)
    occs, runs, _ = cv.collect(rows, res)
    cv.label_unknown(occs, runs)
    labels = {(o.surface, o.label) for o in occs}
    assert ("сот", "known") in labels
    assert ("А", "known") in labels  # known on its own, stays known
    assert ("П", "repaired:spaced_letters") in labels
    assert ("К", "single_letter_or_initials") in labels
    assert ("тѳмѳнкү", "repaired:lookalike") in labels
    assert ("доогер", "candidate") in labels
    assert ("тин", "glued_suffix") in labels
    assert ("org", "latin") in labels  # glued, but Latin wins


def test_long_glued_word_stays_candidate(monkeypatch):
    monkeypatch.setattr(cv.ap, "analyse_rows", lambda texts, image=None: [])
    rows, res = _row("Ж.процесстик", "^Ж./*Ж.$^процесстик/*процесстик$")
    occs, runs, _ = cv.collect(rows, res)
    cv.label_unknown(occs, runs)
    assert [o.label for o in occs] == ["single_letter_or_initials", "candidate"]
