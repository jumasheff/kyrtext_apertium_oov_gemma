from kyrtext_oov.sample import normalize


def test_normalize_strips_quotes_and_case():
    assert normalize(" «Жетки чекити». ") == "жетки чекити"
