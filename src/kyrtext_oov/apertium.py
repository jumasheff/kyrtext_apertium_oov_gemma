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
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

IMAGE = (
    "ghcr.io/kyrgyz-nlp/apertium-kir"
    "@sha256:f79ff191e65caff6a9fd0e598c7f65e0b95cbfa390277c006d0dfd7a46278402"
)
KIR_COMMIT = "c5d15a1181eabc0b8dbf96290dafce8bad5b6232"  # image label, apertium-kir upstream
MODE = "kir-morph"  # hfst-proc -w /opt/apertium-kir/kir.automorf.hfst

_RESERVED = frozenset("[]^$/\\@<>{}*#+~")
_ESCAPE_TABLE = str.maketrans({c: "\\" + c for c in _RESERVED})

# The corpus is ~9.5 GB and the analyser output ~18x that, so parsing is done with
# regular expressions (C speed), not a Python loop over characters.
# A unit: ^surface$ or ^surface/analyses$, where surface has no unescaped / or $.
_UNIT_RE = re.compile(r"\^([^\\/$]*(?:\\.[^\\/$]*)*)((?:/[^\\$]*(?:\\.[^\\$]*)*)?)\$", re.S)
_ESCAPED_RE = re.compile(r"\\(.)", re.S)
_BARE_CARET_RE = re.compile(r"(?<!\\)(?:\\\\)*\^")  # a ^ not escaped by a backslash


def provenance() -> dict:
    return {"image": IMAGE, "apertium_kir_commit": KIR_COMMIT, "mode": MODE, "format": "none"}


def escape(text: str) -> str:
    return text.translate(_ESCAPE_TABLE)


def _unescape(s: str) -> str:
    return _ESCAPED_RE.sub(r"\1", s) if "\\" in s else s


def _split_fields(s: str) -> list[str]:
    """Split on unescaped "/"."""
    fields, buf, i = [], [], 0
    while i < len(s):
        if s[i] == "\\":
            buf.append(s[i : i + 2])
            i += 2
        elif s[i] == "/":
            fields.append("".join(buf))
            buf = []
            i += 1
        else:
            buf.append(s[i])
            i += 1
    fields.append("".join(buf))
    return fields


@dataclass(frozen=True)
class Unit:
    """One lexical unit: a surface form and its analyses (empty when unknown).

    raw is the escaped part after the surface as in the stream: "/a1/a2", or "/*w"
    for an unknown word. The analyses are split from it only when asked for.
    """

    surface: str
    raw: str = ""

    @property
    def known(self) -> bool:
        return bool(self.raw) and not self.raw.startswith("/*")

    @property
    def analyses(self) -> tuple[str, ...]:
        if not self.known:
            return ()
        return tuple(_unescape(a) for a in _split_fields(self.raw[1:]))


def lex(stream: str) -> Iterator[str | Unit]:
    """Split Apertium stream format into blanks (unescaped str) and units.

    A unit is ^surface/analysis1/analysis2$; an unknown word is ^w/*w$.
    Joining blanks and unit surfaces gives back the analysed text (see restore_text).
    """
    pos = 0
    for m in _UNIT_RE.finditer(stream):
        if m.start() > pos:
            yield _blank(stream, pos, m.start())
        yield Unit(_unescape(m.group(1)), m.group(2))
        pos = m.end()
    if pos < len(stream):
        yield _blank(stream, pos, len(stream))


def _blank(stream: str, start: int, end: int) -> str:
    gap = stream[start:end]
    m = _BARE_CARET_RE.search(gap)
    if m:
        raise ValueError(f"unterminated lexical unit at offset {start + m.end() - 1}")
    return _unescape(gap)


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


def _analyse_streams(texts: list[str], image: str) -> list[str]:
    out = _run("".join(escape(t) + _MARK.format(i) for i, t in enumerate(texts)), image)
    return split_rows(out, len(texts))


# hfst-proc sometimes returns one unknown unit for several words, "^кабыл алгыч/*кабыл
# алгыч$", when a multiword entry ("кабыл ал-") starts to match and then fails. Whether
# it does depends on where the words are in the input stream, so the same row came out
# differently in a 1M- and a 3M-character batch (KyrText test split, 2026-11-29). Each
# word of such a unit is analysed again on its own, which does not depend on the batch.
_MAYBE_MULTI_RE = re.compile(r"\^[^$^]*\s[^$^]*/\*")  # cheap pre-check, may over-match
_SPACE_RE = re.compile(r"(\s+)")


def _resplit_multiword_unknowns(streams: list[str], image: str) -> list[str]:
    todo = []  # (stream index, unit start, unit end, [word, space, word, ...])
    for i, s in enumerate(streams):
        if not _MAYBE_MULTI_RE.search(s):
            continue
        for m in _UNIT_RE.finditer(s):
            surface = _unescape(m.group(1))
            if m.group(2).startswith("/*") and _SPACE_RE.search(surface):
                todo.append((i, m.start(), m.end(), _SPACE_RE.split(surface)))
    if not todo:
        return streams
    words = [w for *_, parts in todo for w in parts[0::2] if w]
    analysed = iter(_analyse_streams(words, image))
    out, pos, buf = list(streams), {}, defaultdict(list)
    for i, start, end, parts in todo:
        s = streams[i]
        buf[i].append(s[pos.get(i, 0) : start])
        for k, part in enumerate(parts):
            if k % 2:
                buf[i].append(part)  # whitespace: a blank, nothing to escape
            elif part:
                buf[i].append(next(analysed))
        pos[i] = end
    for i, pieces in buf.items():
        out[i] = "".join(pieces) + streams[i][pos[i] :]
    return out


def analyse_rows(texts: list[str], image: str = IMAGE) -> list[RowAnalysis]:
    streams = _resplit_multiword_unknowns(_analyse_streams(texts, image), image)
    return [RowAnalysis(s, tuple(parse_stream(s))) for s in streams]


def analyse(text: str, image: str = IMAGE) -> list[Unit]:
    return list(analyse_rows([text], image)[0].units)


def main() -> None:
    """Print one unit per line: surface, then its analyses, or * when unknown."""
    for u in analyse(sys.stdin.read()):
        print(f"{u.surface}\t{'/'.join(u.analyses) if u.known else '*'}")


if __name__ == "__main__":
    main()
