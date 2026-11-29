import pytest

from kyrtext_oov import normalize as nz


@pytest.mark.parametrize(
    "word, fixed",
    [
        ("Cот", "Сот"),  # Latin C
        ("cомду", "сомду"),
        ("KР", "КР"),
        ("АКИpress", "АКИpress"),  # r, s have no Cyrillic twin: a name, left alone
        ("Netflixте", "Netflixте"),
        ("СuСl", "СuСl"),
        ("китеп", "китеп"),
    ],
)
def test_fix_lookalikes(word, fixed):
    assert nz.fix_lookalikes(word) == fixed


@pytest.mark.parametrize(
    "word, fixed",
    [
        ("тѳмѳнкү", "төмөнкү"),  # fita
        ("чоӊойгон", "чоңойгон"),  # en with tail
        ("їчїн", "үчүн"),  # old-font ї є ў
        ("сїйлєшїўїз", "сүйлөшүңүз"),
        ("кєрдџ", "көрдү"),  # џ
        ("Кењеши", "Кеңеши"),
        ("1-бјлігі", "1-бөлүгү"),  # ј, and і together with another legacy letter
        ("ЈКМЈТІНІН", "ӨКМӨТҮНҮН"),
        ("мʏмкʏн", "мүмкүн"),
        ("жѳнγндѳ", "жөнүндө"),
        ("Кеѕешинин", "Кеңешинин"),
        ("бір", "бір"),  # і alone: Kazakh or Ukrainian, not replaced
        ("қазақ", "қазақ"),  # Kazakh letters are not mapped
        ("Süddeutsche", "Süddeutsche"),  # no Cyrillic letter: not mapped
        ("XVІ", "XVІ"),  # Roman numeral with Ukrainian І: roman() handles it
        ("2013­жылдын", "2013жылдын"),  # soft hyphen
        ("Cот", "Сот"),
    ],
)
def test_normal_form(word, fixed):
    assert nz.normal_form(word) == fixed


def test_repairs():
    assert nz.repairs("ХХI") == [("roman_numeral", "XXI")]
    assert nz.repairs("тѳмѳнкү") == [("legacy_font", "төмөнкү")]
    assert nz.repairs("10-сентябрында") == [("number_prefix", "сентябрында")]
    assert nz.repairs("хх-августундагы") == [("number_prefix", "августундагы")]
    assert nz.repairs("10сентябрында") == [("number_prefix", "сентябрында")]
    assert nz.repairs("ххсентябрында") == []  # placeholder needs the hyphen
    assert nz.repairs("10-кѳчѳ") == [
        ("legacy_font", "10-көчө"),
        ("legacy_font+number_prefix", "көчө"),
    ]
    assert nz.repairs("2013­жылдын") == [
        ("invisible_char", "2013жылдын"),
        ("invisible_char+number_prefix", "жылдын"),
    ]
    assert nz.repairs("ХХХХ") == []  # not a well-formed numeral: a placeholder
    assert nz.repairs("доогер") == []
    assert nz.repairs("1-") == []


@pytest.mark.parametrize(
    "word, label",
    [
        ("к", "single_letter_or_initials"),
        ("С.", "single_letter_or_initials"),
        ("С.И", "single_letter_or_initials"),
        ("1-б", "number_abbreviation"),
        ("139-ст", "number_abbreviation"),
        ("хх", "placeholder"),
        ("20хх", "placeholder"),
        ("ХХХХ", "placeholder"),
        ("ХХ", "roman_numeral"),
        ("XXVII", "roman_numeral"),
        ("ID", "latin"),  # not a well-formed numeral
        ("barakelde", "latin"),
        ("АКИpress", "mixed_script"),
        ("ἐξ", "other_script"),
        ("БРИКС", "all_caps"),
        ("КЖКнын", "caps_with_suffix"),
        ("8°Скүндүз", "with_digits"),
        ("доогер", "candidate"),
        ("Бейшеналиев", "candidate"),
    ],
)
def test_bucket(word, label):
    assert nz.bucket(word) == label


@pytest.mark.parametrize(
    "word, evidence",
    [
        ("және", "kazakh"),
        ("бұны", "kazakh"),
        ("қызметіне", "kazakh"),  # қ together with і
        ("ҳақида", "uzbek_tajik"),
        ("ґендерних", "ukrainian"),
        ("ѳндүрүлсүн", "legacy_font"),  # legacy-only letter
        ("дїжїр", "legacy_font_or_ukrainian"),
        ("Київ", "legacy_font_or_ukrainian"),
        ("бўйича", "legacy_font_or_uzbek_tajik"),
        ("қажет", "kazakh_or_uzbek_tajik"),
        ("бір", "kazakh_or_ukrainian"),
        ("доогер", None),
    ],
)
def test_letter_evidence(word, evidence):
    assert nz.letter_evidence(word) == evidence


def test_foreign_letters():
    assert nz.foreign_letters("Қазақстан") == {"қ"}
    assert nz.foreign_letters("тѳмѳн") == {"ѳ"}
    assert nz.foreign_letters("Кыргызстан Wi") == set()
