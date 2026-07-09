from app.normalize import normalize_text, strip_type_words


def test_expands_abbreviations():
    assert normalize_text("ул. Иван Вазов") == "улица иван вазов"
    assert normalize_text("кв. Тракия") == "квартал тракия"
    assert normalize_text("ж.к. Тракия") == "жк тракия"
    assert normalize_text("гр. Пловдив") == "град пловдив"


def test_word_final_letters_survive_abbreviation_rules():
    # "с." rule must not eat the final "с" of a word ending a sentence.
    assert "адрес" in normalize_text("това е адрес. Друго изречение")


def test_unifies_quotes_and_punctuation():
    assert normalize_text("ул. „Съединение“ №1-15") == "улица съединение 1 15"


def test_strip_type_words():
    assert strip_type_words(normalize_text("ул. Иван Вазов")) == "иван вазов"
    assert strip_type_words(normalize_text("кв. Тракия")) == "тракия"
    assert strip_type_words(normalize_text("Тракия")) == "тракия"
