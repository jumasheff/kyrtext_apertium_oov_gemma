"""Repairs, buckets and language evidence for words apertium-kir does not know.

Nothing here changes the corpus or the raw coverage. For an unknown word we try
repairs (invisible characters, legacy-font letters, Latin look-alikes, a number prefix,
Roman numerals; letter-spaced words are in coverage.py) and analyse the repaired form
again; if it is known, the word counts as "repaired". Words that stay unknown get a
bucket (initials, abbreviations, Latin, ...), and Cyrillic words with letters from other
alphabets get language evidence (see letter_evidence). Only "candidate" and
"candidate_legacy_font" are meant for the lexicon list. Labels route words; they
discard none.

Every mapping below was seen in KyrText (100-row sample, then the full run of
2026-11-29) and checked with apertium-kir.
"""

import re

_KYRGYZ = "абвгдеёжзийклмнңоөпрстуүфхцчшщъыьэюя"
KYRGYZ_LETTERS = frozenset(_KYRGYZ)
# A letter that is neither ASCII nor Kyrgyz. Regex, not a loop: it runs on every token.
_FOREIGN_RE = re.compile(r"[^\W\d_a-zA-Z" + _KYRGYZ + _KYRGYZ.upper() + "]")

# Characters that are invisible in print and split a word for the analyser
# ("2013<U+00AD>жылдын"). Removed inside a word before it is analysed again.
INVISIBLE = "­​‌‍⁠﻿"
_INVISIBLE_TABLE = str.maketrans("", "", INVISIBLE)

# Letters that old Kyrgyz fonts (and some other alphabets) put in place of ө, ү, ң.
# The fonts drew these code points as Kyrgyz letters, so the printed text looked right.
LEGACY_LETTERS = {
    "ѳ": "ө", "Ѳ": "Ө",  # U+0473 CYRILLIC FITA
    "ɵ": "ө", "Ɵ": "Ө",  # U+0275 LATIN BARRED O
    "є": "ө", "Є": "Ө",  # U+0454 UKRAINIAN IE ("кєрдї")
    "ј": "ө", "Ј": "Ө",  # U+0458 JE ("1-бјлігі")
    "ї": "ү", "Ї": "Ү",  # U+0457 YI ("їчїн")
    "џ": "ү", "Џ": "Ү",  # U+045F DZHE ("кєрдџ")
    "ʏ": "ү",            # U+028F LATIN SMALL CAPITAL Y ("мʏмкʏн")
    "γ": "ү",            # U+03B3 GREEK GAMMA ("жѳнγндѳ")
    "ӊ": "ң", "Ӊ": "Ң",  # U+04CA EN WITH TAIL
    "ў": "ң", "Ў": "Ң",  # U+045E SHORT U ("жаўы"; also Uzbek)
    "њ": "ң", "Њ": "Ң",  # U+045A NJE ("Кењеши")
    "ѕ": "ң", "Ѕ": "Ң",  # U+0455 DZE ("Кеѕешинин")
    "ü": "ң",            # U+00FC ("Кеüешинин"); only inside a Cyrillic word
}  # fmt: skip
_LEGACY_TABLE = str.maketrans(LEGACY_LETTERS)
# і is Kazakh and Ukrainian, and ү in some old fonts. Kazakh words become Kyrgyz cognates
# when і is replaced (бөлім -> бөлүм), so і is replaced only with another legacy letter.
_LEGACY_I_TABLE = str.maketrans({"і": "ү", "І": "Ү"})

# Latin letters that look like Cyrillic ones. Used only inside a word that mixes
# both scripts and whose Latin letters are all in this table ("Cот", "KР").
LATIN_TO_CYRILLIC = {
    "A": "А", "a": "а", "B": "В", "C": "С", "c": "с", "E": "Е", "e": "е", "H": "Н",
    "K": "К", "M": "М", "O": "О", "o": "о", "P": "Р", "p": "р", "T": "Т", "X": "Х",
    "x": "х", "y": "у",
}  # fmt: skip

# Roman numerals typed with Cyrillic Х (and Ukrainian І): apertium knows XXI, not ХХI.
# Only well-formed numerals count: ХХХХ is a placeholder in court texts, ID is a word.
ROMAN = re.compile(r"[IVXLCDMХІ]{2,}")
ROMAN_TO_LATIN = str.maketrans({"Х": "X", "І": "I"})
_ROMAN_VALID = re.compile(r"M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")

# "10-сентябрында", "10сентябрында", "хх-августундагы": apertium keeps these as one
# unknown unit although "сентябрында" alone is known.
NUMBER_PREFIX = re.compile(r"(?:\d+-?|[хxХX]{2,}-)(.*[^\W\d_].*)")

INITIALS = re.compile(r"(?:[^\W\d_]\.)*[^\W\d_]\.?")  # к, С., с.и
NUMBER_ABBREVIATION = re.compile(r"\d+-[^\W\d_]{1,3}\.?")  # 1-б, 139-ст, 3-п
PLACEHOLDER = re.compile(r"\d*[хx]{2,}")  # anonymised dates and names: 20хх, хх, ХХХХ
CAPS_WITH_SUFFIX = re.compile(r"[A-ZА-ЯЁҢӨҮ]{2,}-?[a-zа-яёңөү]+")  # КЖКнын, БРИКСтин

# Buckets that are not lexicon material. all_caps and caps_with_suffix are kept apart
# from this: they are abbreviations and names, which a lexicon may want.
NOISE_BUCKETS = frozenset(
    {
        "single_letter_or_initials",
        "number_abbreviation",
        "placeholder",
        "latin",
        "mixed_script",
        "other_script",
        "with_digits",
        "glued_suffix",
    }
)

# Language evidence from letters. Strong: the letter is used by that language only (in
# this corpus). Weak: shared by several languages or by the legacy fonts; the row decides.
KAZAKH_LETTERS = frozenset("әұһӘҰҺ")
UZBEK_TAJIK_LETTERS = frozenset("ҳҷӣӯҲҶӢӮ")
UKRAINIAN_LETTERS = frozenset("ґҐ")
KAZ_UZB_LETTERS = frozenset("қғҚҒ")  # Kazakh, Uzbek, Tajik
KAZ_UKR_LETTERS = frozenset("іІ")  # Kazakh, Ukrainian (and legacy-font ү)
LEGACY_OR_UKRAINIAN = frozenset("їєЇЄ")
LEGACY_OR_UZBEK = frozenset("ўЎ")
LEGACY_ONLY = frozenset(LEGACY_LETTERS) - LEGACY_OR_UKRAINIAN - LEGACY_OR_UZBEK

# Labels for words of other languages. Not lexicon material, and not noise either.
FOREIGN_LABELS = frozenset(
    {
        "may_be_kazakh",
        "may_be_uzbek_tajik",
        "may_be_ukrainian",
        "may_be_kazakh_or_uzbek_tajik",
        "may_be_kazakh_or_ukrainian",
    }
)


def script(word: str) -> str:
    letters = [c for c in word if c.isalpha()]
    cyr = any("Ѐ" <= c <= "ӿ" for c in letters)
    lat = any(c.isascii() for c in letters)
    return "mixed" if cyr and lat else "cyrillic" if cyr else "latin" if lat else "other"


def strip_invisible(word: str) -> str:
    return word.translate(_INVISIBLE_TABLE)


def fix_legacy(word: str) -> str:
    """Legacy-font letters to Kyrgyz ө ү ң, in a word that has a Cyrillic letter."""
    if not any("Ѐ" <= c <= "ӿ" for c in word):
        return word
    out = word.translate(_LEGACY_TABLE)
    return out.translate(_LEGACY_I_TABLE) if out != word else out


def fix_lookalikes(word: str) -> str:
    """Latin look-alikes to Cyrillic, in a mixed-script word ("Cот" -> "Сот")."""
    if script(word) == "mixed":
        latin = {c for c in word if c.isascii() and c.isalpha()}
        if latin <= LATIN_TO_CYRILLIC.keys():
            word = "".join(LATIN_TO_CYRILLIC.get(c, c) for c in word)
    return word


_NORMALISERS = (
    ("invisible_char", strip_invisible),
    ("legacy_font", fix_legacy),
    ("lookalike", fix_lookalikes),
)


def normal_form(word: str) -> str:
    """The word after all letter-level repairs (the spelling a lexicon would use)."""
    for _, f in _NORMALISERS:
        word = f(word)
    return word


def roman(word: str) -> str | None:
    """The Latin form of a well-formed Roman numeral of 2+ letters, else None."""
    if not ROMAN.fullmatch(word):
        return None
    latin = word.translate(ROMAN_TO_LATIN)
    return latin if _ROMAN_VALID.fullmatch(latin) else None


def repairs(word: str) -> list[tuple[str, str]]:
    """Repaired forms to analyse again, as (how, form), fewest steps first.

    Letter-level repairs add up ("invisible_char+legacy_font"); a number prefix is
    then cut from the last form.
    """
    out = []
    r = roman(word)
    if r and any(c in word for c in "ХІ"):
        out.append(("roman_numeral", r))
    steps, form = [], word
    for how, f in _NORMALISERS:
        new = f(form)
        if new != form:
            steps.append(how)
            form = new
            out.append(("+".join(steps), form))
    m = NUMBER_PREFIX.fullmatch(form)
    if m:
        out.append(("+".join([*steps, "number_prefix"]), m.group(1)))
    return out


def bucket(word: str) -> str:
    """Bucket for a word that stays unknown after repairs (word: its normal_form)."""
    if roman(word):
        return "roman_numeral"
    if PLACEHOLDER.fullmatch(word.lower()):
        return "placeholder"
    if INITIALS.fullmatch(word):
        return "single_letter_or_initials"
    if NUMBER_ABBREVIATION.fullmatch(word):
        return "number_abbreviation"
    sc = script(word)
    if sc != "cyrillic":
        return {"latin": "latin", "mixed": "mixed_script"}.get(sc, "other_script")
    letters = [c for c in word if c.isalpha()]
    if len(letters) >= 2 and all(c.isupper() for c in letters):
        return "all_caps"
    if CAPS_WITH_SUFFIX.fullmatch(word):
        return "caps_with_suffix"
    if any(c.isdigit() for c in word):
        return "with_digits"
    return "candidate"


def letter_evidence(word: str) -> str | None:
    """What the letters of an unknown Cyrillic word say about its language.

    The first rule that matches wins. kazakh, uzbek_tajik, ukrainian and legacy_font
    are strong; the four "_or_" results are weak and are decided by the row
    (coverage.label_unknown). None: only Kyrgyz letters.
    """
    s = set(word)
    if s & KAZAKH_LETTERS or (s & KAZ_UZB_LETTERS and s & KAZ_UKR_LETTERS):
        return "kazakh"
    if s & UZBEK_TAJIK_LETTERS:
        return "uzbek_tajik"
    if s & UKRAINIAN_LETTERS:
        return "ukrainian"
    if s & LEGACY_ONLY:
        return "legacy_font"
    if s & LEGACY_OR_UKRAINIAN:
        return "legacy_font_or_ukrainian"
    if s & LEGACY_OR_UZBEK:
        return "legacy_font_or_uzbek_tajik"
    if s & KAZ_UZB_LETTERS:
        return "kazakh_or_uzbek_tajik"
    if s & KAZ_UKR_LETTERS:
        return "kazakh_or_ukrainian"
    return None


def foreign_letters(word: str) -> set[str]:
    """Non-ASCII letters outside the Kyrgyz alphabet (Kazakh, fita, Greek, ...)."""
    return {c for c in _FOREIGN_RE.findall(word.lower()) if c.isalpha()}
