from app.agent.local import LocalAgent


def test_quote_never_cuts_inside_normative_number():
    text = "Первая строка\nВторая строка\nмоментом силы от 421 до 461 Нм\nследующая строка"
    quote = LocalAgent.safe_quote(text, 35)
    assert quote == "Первая строка\nВторая строка"
    assert "421" not in quote


def test_f08_timing_extraction_keeps_mark_alignment_steps():
    text = (
        "установить муфту привода топливного насоса на вал;\n"
        "проворачивая коленчатый вал, совместить метку на шкиве "
        "с установочным углом опережения впрыска топлива;\n"
        "ослабить затяжку гаек и совместить метку Е на муфте опережения впрыска."
    )
    operations = LocalAgent.extract_timing_operations(text)
    assert len(operations) == 2
    assert all("метк" in operation.lower() for operation in operations)
    assert all("впрыск" in operation.lower() for operation in operations)


def test_prose_operations_are_literal_source_sentences():
    text = "Общее описание узла. После отсоединения проверить надёжность крепления штуцера. Деталь считается исправной."
    operations = LocalAgent.extract_operations(text)
    assert operations == ["После отсоединения проверить надёжность крепления штуцера."]
    assert operations[0] in text
