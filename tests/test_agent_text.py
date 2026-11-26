from app.agent.local import LocalAgent


def test_quote_never_cuts_inside_normative_number():
    text = "Первая строка\nВторая строка\nмоментом силы от 421 до 461 Нм\nследующая строка"
    quote = LocalAgent.safe_quote(text, 35)
    assert quote == "Первая строка\nВторая строка"
    assert "421" not in quote


def test_prose_operations_are_literal_source_sentences():
    text = "Общее описание узла. После отсоединения проверить надёжность крепления штуцера. Деталь считается исправной."
    operations = LocalAgent.extract_operations(text)
    assert operations == ["После отсоединения проверить надёжность крепления штуцера."]
    assert operations[0] in text
