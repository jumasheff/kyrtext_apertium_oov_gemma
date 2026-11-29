"""Repairs, buckets and language evidence for words apertium-kir does not know.

Nothing here changes the corpus or the raw coverage. For an unknown word we try
repairs (mojibake, invisible characters, substitute letters, Latin look-alikes, a
number prefix, Roman numerals; letter-spaced words are in coverage.py) and analyse the
repaired form again; if it is known, the word counts as "repaired". Words that stay
unknown get a bucket (initials, abbreviations, Latin, ...), and Cyrillic words with
letters from other alphabets get language evidence (see letter_evidence). Only
"candidate" and "candidate_substitute_letter" are meant for the lexicon list. Labels
route words; they discard none.

Every mapping below was seen in KyrText (100-row sample, then the full run of
2026-11-29) and checked with apertium-kir. docs/labels.md has the counts.
"""

import itertools
import re

_KYRGYZ = "абвгдеёжзийклмнңоөпрстуүфхцчшщъыьэюя"
KYRGYZ_LETTERS = frozenset(_KYRGYZ)
# A letter that is neither ASCII nor Kyrgyz. Regex, not a loop: it runs on every token.
_FOREIGN_RE = re.compile(r"[^\W\d_a-zA-Z" + _KYRGYZ + _KYRGYZ.upper() + "]")

# Characters that are invisible in print and split a word for the analyser
# ("2013<U+00AD>жылдын"). Removed inside a word before it is analysed again.
INVISIBLE = "­​‌‍⁠﻿"
_INVISIBLE_TABLE = str.maketrans("", "", INVISIBLE)

# Substitute letters: a letter of another alphabet typed in place of a Kyrgyz letter.
# Old Kyrgyz fonts drew some of these code points as Kyrgyz letters (ї є ў, ...), so
# the printed text looked right; others are look-alikes (Greek θ for ө).
SUBSTITUTE_LETTERS = {
    "ѳ": "ө", "Ѳ": "Ө",  # U+0473 CYRILLIC FITA
    "ɵ": "ө", "Ɵ": "Ө",  # U+0275 LATIN BARRED O
    "θ": "ө", "Θ": "Ө",  # U+03B8 GREEK THETA ("θкмѳттүн")
    "є": "ө", "Є": "Ө",  # U+0454 UKRAINIAN IE ("кєрдї"; also Ukrainian)
    "ј": "ө", "Ј": "Ө",  # U+0458 JE ("1-бјлігі")
    "ї": "ү", "Ї": "Ү",  # U+0457 YI ("їчїн"; also Ukrainian)
    "џ": "ү", "Џ": "Ү",  # U+045F DZHE ("кєрдџ")
    "ʏ": "ү",            # U+028F LATIN SMALL CAPITAL Y ("мʏмкʏн")
    "γ": "ү",            # U+03B3 GREEK GAMMA ("жѳнγндѳ")
    "υ": "ү", "Υ": "Ү",  # U+03C5 GREEK UPSILON ("Υй", "ӨКΥМ")
    "ӊ": "ң", "Ӊ": "Ң",  # U+04CA EN WITH TAIL
    "ӈ": "ң", "Ӈ": "Ң",  # U+04C8 EN WITH HOOK ("жаӈы")
    "ҥ": "ң", "Ҥ": "Ң",  # U+04A5 LIGATURE EN GHE ("Союзтыҥ")
    "ў": "ң", "Ў": "Ң",  # U+045E SHORT U ("жаўы"; also Uzbek)
    "њ": "ң", "Њ": "Ң",  # U+045A NJE ("Кењеши")
    "ѕ": "ң", "Ѕ": "Ң",  # U+0455 DZE ("Кеѕешинин")
    "җ": "ж", "Җ": "Ж",  # U+0497 ZHE WITH DESCENDER ("җана"; also Tatar)
    # Small-capital look-alikes in a decorative font ("Кыᴩᴦыɜ"). Greek α ο ρ κ τ ε are not
    # mapped: in the full run they made only 7 tokens known, and they turn symbols such
    # as the blood group "Оα" into Kyrgyz words.
    "ᴩ": "р", "ᴦ": "г", "ɜ": "з", "ᴧ": "л", "ᴄ": "с",
}  # fmt: skip
# Letters that stand for one of two Kyrgyz letters. Both forms are analysed, and the
# repair counts only if exactly one is known (уй "cow" and үй "house" are both words).
AMBIGUOUS_LETTERS = {
    "ѵ": ("у", "ү"), "Ѵ": ("У", "Ү"),  # U+0475 IZHITSA ("болѵп", "ѵй")
    "ü": ("ү", "ң"), "Ü": ("Ү", "Ң"),  # U+00FC ("Кеüешинин"); only in a Cyrillic word
}  # fmt: skip
_SUBSTITUTE_TABLE = str.maketrans(SUBSTITUTE_LETTERS)
_SUBSTITUTE_KEYS = frozenset(SUBSTITUTE_LETTERS) | frozenset(AMBIGUOUS_LETTERS)
# і is Kazakh and Ukrainian, and ү in some old fonts. Kazakh words become Kyrgyz cognates
# when і is replaced (бөлім -> бөлүм), so і is replaced only with another substitute.
_SUBSTITUTE_I_TABLE = str.maketrans({"і": "ү", "І": "Ү"})
_MAX_AMBIGUOUS = 3  # at most 2**3 forms per word

# Latin letters that look like Cyrillic ones. Used only inside a word that mixes
# both scripts and whose Latin letters are all in this table ("Cот", "KР").
LATIN_TO_CYRILLIC = {
    "A": "А", "a": "а", "B": "В", "C": "С", "c": "с", "E": "Е", "e": "е", "H": "Н",
    "K": "К", "M": "М", "O": "О", "o": "о", "P": "Р", "p": "р", "T": "Т", "X": "Х",
    "x": "х", "y": "у",
}  # fmt: skip

# Roman numerals typed with Cyrillic Х, Ukrainian І, palochka Ӏ or Greek Χ Ι: apertium
# knows XXI, not ХХI. Only well-formed numerals count: ХХХХ is a placeholder in court
# texts, ID is a word.
_ROMAN_FOREIGN = {"Х": "X", "І": "I", "Ӏ": "I", "Χ": "X", "Ι": "I"}
ROMAN = re.compile(r"[IVXLCDM" + "".join(_ROMAN_FOREIGN) + "]{2,}")
ROMAN_TO_LATIN = str.maketrans(_ROMAN_FOREIGN)
_ROMAN_VALID = re.compile(r"M{0,4}(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})")

# Mojibake: Cyrillic text decoded with the wrong code page. "Ðîññèÿ" is cp1251 read as
# Latin-1 (Россия); "СЂРѕ" is UTF-8 read as cp1251. cp1251 has no ө ү ң, so most of
# these words are Russian.
_LATIN1_HIGH_RE = re.compile("[\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff]")  # À-ÿ without × ÷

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
        "mojibake",
    }
)

# Language evidence from letters. Strong: the letter is used by that language only (in
# this corpus). Weak: shared by several languages or used as a substitute; the row decides.
KAZAKH_LETTERS = frozenset("әұһӘҰҺ")
UZBEK_TAJIK_LETTERS = frozenset("ҳҷӣӯҲҶӢӮ")
UKRAINIAN_LETTERS = frozenset("ґҐ")
# Letters of other Cyrillic alphabets seen in KyrText, each in under 200 tokens: Bashkir,
# Serbian/Macedonian, Ossetian, Chuvash, Azerbaijani, Abkhaz, Udmurt, Yakut, Altai/Mari/
# Komi, Kurdish, and old Cyrillic.
OTHER_CYRILLIC_LETTERS = frozenset("ҡҙҫћђѓќљӕӑӗӳҹԥҭӟҕӧӱӓԑԝԛѣѫѡꙁѿѽѱҠҘҪЋЂЃЌЉӔӐӖӲҸԤҬӞҔӦӰӒԐԜԚѢѪѠꙀѾѼѰ")
KAZ_UZB_LETTERS = frozenset("қғҚҒ")  # Kazakh, Uzbek, Tajik
KAZ_UKR_LETTERS = frozenset("іІ")  # Kazakh, Ukrainian (and a substitute for ү)
SUBSTITUTE_OR_LANGUAGE = {
    **dict.fromkeys("їєЇЄ", "ukrainian"),
    **dict.fromkeys("ўЎ", "uzbek_tajik"),
    **dict.fromkeys("җҖ", "other_cyrillic"),
}
SUBSTITUTE_ONLY = (frozenset(SUBSTITUTE_LETTERS) | frozenset(AMBIGUOUS_LETTERS)) - frozenset(
    SUBSTITUTE_OR_LANGUAGE
)

# Labels for words of other languages. Not lexicon material, and not noise either.
FOREIGN_LABELS = frozenset(
    {
        "may_be_kazakh",
        "may_be_uzbek_tajik",
        "may_be_ukrainian",
        "may_be_other_cyrillic",
        "may_be_kazakh_or_uzbek_tajik",
        "may_be_kazakh_or_ukrainian",
    }
)


def script(word: str) -> str:
    """cyrillic, latin, other (Greek, Arabic, ...), or mixed. In a word with a Cyrillic
    letter, substitute letters from other scripts (ɵ θ γ ...) count as Cyrillic."""
    letters = [c for c in word if c.isalpha()]
    cyr = any("Ѐ" <= c <= "ӿ" for c in letters)
    lat = any(c.isascii() for c in letters)
    oth = any(not c.isascii() and not "Ѐ" <= c <= "ӿ" and not (cyr and c in _SUBSTITUTE_KEYS)
              for c in letters)  # fmt: skip
    if cyr and (lat or oth):
        return "mixed"
    return "cyrillic" if cyr else "latin" if lat else "other"


def _plain_cyrillic(s: str) -> bool:
    """Letters only from the Kyrgyz alphabet (which has all Russian letters)."""
    letters = [c for c in s.lower() if c.isalpha()]
    return bool(letters) and all(c in KYRGYZ_LETTERS for c in letters)


def fix_mojibake(word: str) -> str:
    """Cyrillic text decoded with the wrong code page, re-decoded; else the word.

    The result must be plain Kyrgyz/Russian letters: "Сё" happens to be valid UTF-8 read
    as cp1251 too ("Ѹ"), so short words are not re-decoded that way.
    """
    if len(word) >= 3 and len(_LATIN1_HIGH_RE.findall(word)) >= 0.6 * len(word):
        try:
            out = word.encode("latin-1").decode("cp1251")
        except UnicodeError:
            pass
        else:
            if _plain_cyrillic(out):
                return out
    if len(word) >= 4 and ("Р" in word or "С" in word):  # UTF-8 read as cp1251: Р.. С..
        try:
            out = word.encode("cp1251").decode("utf-8")
        except UnicodeError:
            return word
        if out != word and _plain_cyrillic(out):
            return out
    return word


def strip_invisible(word: str) -> str:
    return word.translate(_INVISIBLE_TABLE)


def fix_substitutes(word: str) -> list[str]:
    """Substitute letters to Kyrgyz letters, in a word that has a Cyrillic letter.

    One form, or one per reading of the ambiguous letters (at most 2**_MAX_AMBIGUOUS).
    """
    if not any("Ѐ" <= c <= "ӿ" for c in word):
        return [word]
    out = word.translate(_SUBSTITUTE_TABLE)
    amb = [i for i, c in enumerate(out) if c in AMBIGUOUS_LETTERS]
    if out != word:
        out = out.translate(_SUBSTITUTE_I_TABLE)
    if not amb or len(amb) > _MAX_AMBIGUOUS:
        return [out]
    forms = []
    for choice in itertools.product((0, 1), repeat=len(amb)):
        s = list(out)
        for i, k in zip(amb, choice, strict=True):
            s[i] = AMBIGUOUS_LETTERS[s[i]][k]
        forms.append("".join(s))
    return forms


def fix_lookalikes(word: str) -> str:
    """Latin look-alikes to Cyrillic, in a mixed-script word ("Cот" -> "Сот")."""
    if script(word) == "mixed":
        latin = {c for c in word if c.isascii() and c.isalpha()}
        if latin <= LATIN_TO_CYRILLIC.keys():
            word = "".join(LATIN_TO_CYRILLIC.get(c, c) for c in word)
    return word


_NORMALISERS = (
    ("mojibake", lambda w: [fix_mojibake(w)]),
    ("invisible_char", lambda w: [strip_invisible(w)]),
    ("substitute_letter", fix_substitutes),
    ("lookalike", lambda w: [fix_lookalikes(w)]),
)


def normal_forms(word: str) -> list[str]:
    """The word after all letter-level repairs: the spellings a lexicon would use.

    More than one only when an ambiguous letter has two readings.
    """
    forms = [word]
    for _, f in _NORMALISERS:
        forms = sorted({g for w in forms for g in f(w)})
    return forms


def normal_form(word: str) -> str:
    """The first of normal_forms (for bucketing, where the readings do not differ)."""
    return normal_forms(word)[0]


def roman(word: str) -> str | None:
    """The Latin form of a well-formed Roman numeral of 2+ letters, else None."""
    if not ROMAN.fullmatch(word):
        return None
    latin = word.translate(ROMAN_TO_LATIN)
    return latin if _ROMAN_VALID.fullmatch(latin) else None


def repairs(word: str) -> list[tuple[str, list[str]]]:
    """Repaired forms to analyse again, as (how, forms), fewest steps first.

    Letter-level repairs add up ("invisible_char+substitute_letter"); a number prefix
    is then cut from the last forms. A step has several forms only when an ambiguous
    letter has two readings; it counts as a repair only if exactly one form is known.
    """
    out = []
    r = roman(word)
    if r and any(c in word for c in _ROMAN_FOREIGN):
        out.append(("roman_numeral", [r]))
    steps, forms = [], [word]
    for how, f in _NORMALISERS:
        new = sorted({g for w in forms for g in f(w)})
        if new != forms:
            steps.append(how)
            forms = new
            out.append(("+".join(steps), forms))
    cut = sorted({m.group(1) for w in forms if (m := NUMBER_PREFIX.fullmatch(w))})
    if cut:
        out.append(("+".join([*steps, "number_prefix"]), cut))
    return out


def looks_like_mojibake(word: str) -> bool:
    return fix_mojibake(word) != word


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

    The first rule that matches wins. kazakh, uzbek_tajik, ukrainian, other_cyrillic and
    substitute_letter are strong; the "_or_" results are weak and are decided by the row
    (coverage.language_labels). None: only Kyrgyz letters.
    """
    s = set(word)
    if s & KAZAKH_LETTERS or (s & KAZ_UZB_LETTERS and s & KAZ_UKR_LETTERS):
        return "kazakh"
    if s & UZBEK_TAJIK_LETTERS:
        return "uzbek_tajik"
    if s & UKRAINIAN_LETTERS:
        return "ukrainian"
    if s & OTHER_CYRILLIC_LETTERS:
        return "other_cyrillic"
    if s & SUBSTITUTE_ONLY:
        return "substitute_letter"
    for c in word:
        if c in SUBSTITUTE_OR_LANGUAGE:
            return f"substitute_letter_or_{SUBSTITUTE_OR_LANGUAGE[c]}"
    if s & KAZ_UZB_LETTERS:
        return "kazakh_or_uzbek_tajik"
    if s & KAZ_UKR_LETTERS:
        return "kazakh_or_ukrainian"
    return None


def foreign_letters(word: str) -> set[str]:
    """Non-ASCII letters outside the Kyrgyz alphabet (Kazakh, fita, Greek, ...)."""
    return {c for c in _FOREIGN_RE.findall(word.lower()) if c.isalpha()}
