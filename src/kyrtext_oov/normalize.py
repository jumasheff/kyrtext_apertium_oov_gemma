"""Repairs and buckets for words apertium-kir does not know.

Nothing here changes the corpus or the raw coverage. For an unknown word we try
repairs (look-alike letters, a number prefix, Roman numerals, letter-spaced words)
and analyse the repaired form again; if it is known, the word counts as "repaired".
Words that stay unknown get a bucket (initials, abbreviations, Latin, ...); only the
"candidate" bucket is meant for the lexicon list. Buckets route words, they discard none.

Every mapping below was seen in the 100-row KyrText sample (seed 1).
"""

import re

KYRGYZ_LETTERS = frozenset("абвгдеёжзийклмнңоөпрстуүфхцчшщъыьэюя")

# Letters from other Cyrillic alphabets used in place of Kyrgyz ө and ң.
# Kazakh letters (ә ғ қ ұ і һ) are NOT mapped: they mark Kazakh text (step 4).
LOOKALIKE_LETTERS = {
    "ѳ": "ө",  # U+0473 CYRILLIC SMALL LETTER FITA
    "Ѳ": "Ө",  # U+0472
    "ӊ": "ң",  # U+04CA CYRILLIC SMALL LETTER EN WITH TAIL
    "Ӊ": "Ң",  # U+04C9
}

# Latin letters that look like Cyrillic ones. Used only inside a word that mixes
# both scripts and whose Latin letters are all in this table ("Cот", "KР").
LATIN_TO_CYRILLIC = {
    "A": "А", "a": "а", "B": "В", "C": "С", "c": "с", "E": "Е", "e": "е", "H": "Н",
    "K": "К", "M": "М", "O": "О", "o": "о", "P": "Р", "p": "р", "T": "Т", "X": "Х",
    "x": "х", "y": "у",
}  # fmt: skip

# Roman numerals typed with Cyrillic Х (and Ukrainian І): apertium knows XXI, not ХХI.
ROMAN = re.compile(r"[IVXLCDMХІ]{2,}")
ROMAN_TO_LATIN = str.maketrans({"Х": "X", "І": "I"})

# "10-сентябрында", "10сентябрында", "хх-августундагы": apertium keeps these as one
# unknown unit although "сентябрында" alone is known.
NUMBER_PREFIX = re.compile(r"(?:\d+-?|[хxХX]{2,}-)(.*[^\W\d_].*)")

INITIALS = re.compile(r"(?:[^\W\d_]\.)*[^\W\d_]\.?")  # к, С., с.и
NUMBER_ABBREVIATION = re.compile(r"\d+-[^\W\d_]{1,3}\.?")  # 1-б, 139-ст, 3-п
PLACEHOLDER = re.compile(r"\d*[хx]{2,}")  # anonymised dates: 20хх, хх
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


def script(word: str) -> str:
    letters = [c for c in word if c.isalpha()]
    cyr = any("Ѐ" <= c <= "ӿ" for c in letters)
    lat = any(c.isascii() for c in letters)
    return "mixed" if cyr and lat else "cyrillic" if cyr else "latin" if lat else "other"


def fix_lookalikes(word: str) -> str:
    word = "".join(LOOKALIKE_LETTERS.get(c, c) for c in word)
    if script(word) == "mixed":
        latin = {c for c in word if c.isascii() and c.isalpha()}
        if latin <= LATIN_TO_CYRILLIC.keys():
            word = "".join(LATIN_TO_CYRILLIC.get(c, c) for c in word)
    return word


def repairs(word: str) -> list[tuple[str, str]]:
    """Repaired forms to analyse again, as (how, form), most specific first."""
    out = []
    if ROMAN.fullmatch(word) and any(c in word for c in "ХІ"):
        out.append(("roman_numeral", word.translate(ROMAN_TO_LATIN)))
    fixed = fix_lookalikes(word)
    if fixed != word:
        out.append(("lookalike", fixed))
    m = NUMBER_PREFIX.fullmatch(fixed)
    if m:
        out.append(("number_prefix", m.group(1)))
    return out


def bucket(word: str) -> str:
    """Bucket for a word that stays unknown after repairs (word: after fix_lookalikes)."""
    if ROMAN.fullmatch(word):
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


def foreign_letters(word: str) -> set[str]:
    """Non-ASCII letters outside the Kyrgyz alphabet (Kazakh, fita, Greek, ...)."""
    return {c for c in word.lower() if c.isalpha() and not c.isascii() and c not in KYRGYZ_LETTERS}
