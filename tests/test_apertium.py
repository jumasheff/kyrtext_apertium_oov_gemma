import shutil
import subprocess
from pathlib import Path

import pytest

from kyrtext_oov import apertium as ap

# Real kir-morph output (-f none) for this input, escaped with ap.escape:
#   a/b ^x$ [y] c\d <тег> @китеп {z} *ж
#   Аттардан жетки чекити, Қазақстан.
#   (blank line)
#   ал эми 2025-жылы
SAMPLE = Path(__file__).parent / "data" / "kir_morph_sample.txt"


def units() -> list[ap.Unit]:
    return list(ap.parse_stream(SAMPLE.read_text(encoding="utf-8")))


def test_escape_reserved_characters():
    assert ap.escape("a/b ^x$ c\\d <т> @к *ж") == "a\\/b \\^x\\$ c\\\\d \\<т\\> \\@к \\*ж"


def test_parse_surfaces_in_order():
    assert [u.surface for u in units()] == [
        "a", "/", "b", "^x$", "[", "y", "]", "c", "\\", "d", "тег", "китеп", "z", "ж",
        "Аттардан", "жетки", "чекити", ",", "Қазақстан", ".",
        "ал эми", "2025-", "жылы",
    ]  # fmt: skip


def test_parse_known_and_unknown():
    by = {u.surface: u for u in units()}
    assert not by["жетки"].known and by["жетки"].analyses == ()
    assert not by["Қазақстан"].known
    assert by["чекити"].known
    assert "чекит<n><px3sp><nom>" in by["чекити"].analyses
    assert "ат<n><pl><abl>" in by["Аттардан"].analyses
    assert by["/"].analyses == ("/<sent>",)
    assert by["ал эми"].analyses == ("ал эми<cnjadv>",)


def test_unterminated_unit_raises():
    with pytest.raises(ValueError):
        list(ap.parse_stream("^китеп/китеп<n>"))


def _image_available() -> bool:
    if not shutil.which("docker"):
        return False
    r = subprocess.run(["docker", "image", "inspect", ap.IMAGE], capture_output=True)
    return r.returncode == 0


@pytest.mark.skipif(not _image_available(), reason="docker or the apertium-kir image is missing")
def test_analyse_with_docker():
    out = ap.analyse("Китептерибизден меймандос a/b.")
    assert [(u.surface, u.known) for u in out] == [
        ("Китептерибизден", True),
        ("меймандос", False),
        ("a", False),
        ("/", True),
        ("b", False),
        (".", True),
    ]
    assert "китеп<n><pl><px1pl><abl>" in out[0].analyses


@pytest.mark.skipif(not _image_available(), reason="docker or the apertium-kir image is missing")
def test_analyse_keeps_last_word_without_final_newline():
    assert [u.surface for u in ap.analyse("бала окуду")] == ["бала", "окуду"]


SAMPLE_INPUT = (
    "a/b ^x$ [y] c\\d <тег> @китеп {z} *ж\nАттардан жетки чекити, Қазақстан.\n\nал эми 2025-жылы\n"
)


def test_restore_text_gives_back_the_input():
    assert ap.restore_text(SAMPLE.read_text(encoding="utf-8")) == SAMPLE_INPUT


def test_split_rows_checks_markers():
    out = "^а/*а$\n[<row 0>]\n^б/*б$\n[<row 1>]\n"
    assert ap.split_rows(out, 2) == ["^а/*а$", "^б/*б$"]
    with pytest.raises(RuntimeError):
        ap.split_rows(out, 3)
    with pytest.raises(RuntimeError):
        ap.split_rows("^а/*а$\n[<row 1>]\n", 1)


@pytest.mark.skipif(not _image_available(), reason="docker or the apertium-kir image is missing")
def test_analyse_rows_keeps_rows_apart_and_text_intact():
    texts = ["бала окуду", "Китеп [жакшы]\n\nэкинчи <сап>\\", "", "a/b ^x$ @к *ж."]
    res = ap.analyse_rows(texts)
    assert [ap.restore_text(r.stream) for r in res] == texts
    assert [u.surface for u in res[0].units] == ["бала", "окуду"]
    assert res[2].units == ()


def test_multiword_unknown_is_analysed_again_word_by_word(monkeypatch):
    def fake_run(stream_in, image):
        rows = ap._MARK_RE.split(stream_in)[0:-1:2]
        known = {"кабыл": "^кабыл/кабыл<n>$", "жана": "^жана/жана<cnjcoo>$"}
        out = []
        for r in rows:
            if r == "кабыл алгыч жана":  # the hfst-proc artefact
                out.append("^кабыл алгыч/*кабыл алгыч$ ^жана/жана<cnjcoo>$")
            else:
                out.append(known.get(r, f"^{r}/*{r}$"))
        return "".join(s + ap._MARK.format(i) for i, s in enumerate(out))

    monkeypatch.setattr(ap, "_run", fake_run)
    [res] = ap.analyse_rows(["кабыл алгыч жана"])
    assert [(u.surface, u.known) for u in res.units] == [
        ("кабыл", True), ("алгыч", False), ("жана", True),
    ]  # fmt: skip
    assert ap.restore_text(res.stream) == "кабыл алгыч жана"
