import pytest

from kyrtext_oov import normalize as nz


@pytest.mark.parametrize(
    "word, fixed",
    [
        ("тѳмѳнкү", "төмөнкү"),  # fita
        ("чоӊойгон", "чоңойгон"),  # en with tail
        ("Cот", "Сот"),  # Latin C
        ("cомду", "сомду"),
        ("KР", "КР"),
        ("АКИpress", "АКИpress"),  # r, s have no Cyrillic twin: a name, left alone
        ("Netflixте", "Netflixте"),
        ("СuСl", "СuСl"),
        ("қазақ", "қазақ"),  # Kazakh letters are not mapped
        ("китеп", "китеп"),
    ],
)
def test_fix_lookalikes(word, fixed):
    assert nz.fix_lookalikes(word) == fixed


def test_repairs():
    assert nz.repairs("ХХI") == [("roman_numeral", "XXI")]
    assert nz.repairs("тѳмѳнкү") == [("lookalike", "төмөнкү")]
    assert nz.repairs("10-сентябрында") == [("number_prefix", "сентябрында")]
    assert nz.repairs("хх-августундагы") == [("number_prefix", "августундагы")]
    assert nz.repairs("10сентябрында") == [("number_prefix", "сентябрында")]
    assert nz.repairs("ххсентябрында") == []  # placeholder needs the hyphen
    assert nz.repairs("10-кѳчѳ") == [("lookalike", "10-көчө"), ("number_prefix", "көчө")]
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
        ("ХХ", "roman_numeral"),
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


def test_foreign_letters():
    assert nz.foreign_letters("Қазақстан") == {"қ"}
    assert nz.foreign_letters("тѳмѳн") == {"ѳ"}
    assert nz.foreign_letters("Кыргызстан Wi") == set()
