"""Apertium-kir morphological analysis, run in the pinned Docker image.

Why Docker: it is the real apertium-kir transducer (hfst-proc -w kir.automorf.hfst),
so "OOV" means exactly "apertium-kir has no analysis". The image is pinned by digest
for provenance and runs with --network none, so corpus text never leaves the machine.

We escape the input ourselves and run with -f none. The default text format (-f txt)
un-escapes the output (an input "/" comes back as ^///<sent>$, which cannot be split)
and adds a "." at paragraph ends.

Usage:
    echo "Аттардан жетки чекити." | uv run kyrtext-oov-analyse
"""

import re
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass

IMAGE = (
    "ghcr.io/kyrgyz-nlp/apertium-kir"
    "@sha256:f79ff191e65caff6a9fd0e598c7f65e0b95cbfa390277c006d0dfd7a46278402"
)
KIR_COMMIT = "c5d15a1181eabc0b8dbf96290dafce8bad5b6232"  # image label, apertium-kir upstream
MODE = "kir-morph"  # hfst-proc -w /opt/apertium-kir/kir.automorf.hfst

_RESERVED = frozenset("[]^$/\\@<>{}*#+~")


def provenance() -> dict:
    return {"image": IMAGE, "apertium_kir_commit": KIR_COMMIT, "mode": MODE, "format": "none"}


def escape(text: str) -> str:
    return "".join("\\" + c if c in _RESERVED else c for c in text)


def _unescape(s: str) -> str:
    out = []
    chars = iter(s)
    for c in chars:
        out.append(next(chars, "") if c == "\\" else c)
    return "".join(out)


@dataclass(frozen=True)
class Unit:
    """One lexical unit: a surface form and its analyses (empty when unknown)."""

    surface: str
    analyses: tuple[str, ...]

    @property
    def known(self) -> bool:
        return bool(self.analyses)


def lex(stream: str) -> Iterator[str | Unit]:
    """Split Apertium stream format into blanks (unescaped str) and units.

    A unit is ^surface/analysis1/analysis2$; an unknown word is ^w/*w$.
    Joining blanks and unit surfaces gives back the analysed text (see restore_text).
    """
    i, n = 0, len(stream)
    blank: list[str] = []
    while i < n:
        c = stream[i]
        if c == "\\":
            blank.append(stream[i + 1 : i + 2])
            i += 2
            continue
        if c != "^":
            blank.append(c)
            i += 1
            continue
        if blank:
            yield "".join(blank)
            blank = []
        fields, buf, j = [], [], i + 1
        while j < n and stream[j] != "$":
            c = stream[j]
            if c == "\\":
                buf.append(stream[j : j + 2])
                j += 2
            elif c == "/":
                fields.append("".join(buf))
                buf = []
                j += 1
            else:
                buf.append(c)
                j += 1
        if j >= n:
            raise ValueError(f"unterminated lexical unit at offset {i}")
        fields.append("".join(buf))
        analyses = fields[1:]
        if len(analyses) == 1 and analyses[0].startswith("*"):
            analyses = []
        yield Unit(_unescape(fields[0]), tuple(_unescape(a) for a in analyses))
        i = j + 1
    if blank:
        yield "".join(blank)


def parse_stream(stream: str) -> Iterator[Unit]:
    return (t for t in lex(stream) if isinstance(t, Unit))


def restore_text(stream: str) -> str:
    """The text the analyser saw, rebuilt from its output. Must equal the input row."""
    return "".join(t if isinstance(t, str) else t.surface for t in lex(stream))


def command(image: str = IMAGE) -> list[str]:
    return [
        "docker", "run", "--rm", "-i", "--network", "none",
        image, "apertium", "-f", "none", "-d", ".", MODE,
    ]  # fmt: skip


# Rows are sent in one container call, each followed by a superblank marker that the
# analyser passes through unchanged. User text cannot contain an unescaped "[" or "<",
# so the marker cannot be faked by the text. The newline before the marker also keeps
# the row's last word: hfst-proc drops the last unit when the input has no final newline
# ("бала окуду" -> only "бала").
_MARK = "\n[<row {}>]\n"
_MARK_RE = re.compile(r"\n\[<row (\d+)>\]\n")


@dataclass(frozen=True)
class RowAnalysis:
    stream: str
    units: tuple[Unit, ...]


def _run(stream_in: str, image: str) -> str:
    r = subprocess.run(
        command(image), input=stream_in, capture_output=True, text=True, encoding="utf-8"
    )
    if r.returncode != 0:
        raise RuntimeError(f"apertium failed ({r.returncode}): {r.stderr.strip()}")
    return r.stdout


def split_rows(out: str, n: int) -> list[str]:
    parts = _MARK_RE.split(out)
    segs, ids, tail = parts[0:-1:2], parts[1::2], parts[-1]
    if ids != [str(i) for i in range(n)] or tail.strip():
        raise RuntimeError(f"row markers missing or out of order: got {len(ids)} of {n}")
    return segs


def analyse_rows(texts: list[str], image: str = IMAGE) -> list[RowAnalysis]:
    out = _run("".join(escape(t) + _MARK.format(i) for i, t in enumerate(texts)), image)
    return [RowAnalysis(s, tuple(parse_stream(s))) for s in split_rows(out, len(texts))]


def analyse(text: str, image: str = IMAGE) -> list[Unit]:
    return list(analyse_rows([text], image)[0].units)


def main() -> None:
    """Print one unit per line: surface, then its analyses, or * when unknown."""
    for u in analyse(sys.stdin.read()):
        print(f"{u.surface}\t{'/'.join(u.analyses) if u.known else '*'}")


if __name__ == "__main__":
    main()
