"""Create original synthetic snippets for offline development, not real repair norms."""
import json
from pathlib import Path

from app.rag.engine_map import GROUP_ENGINES, GROUP_MANUALS


def main(out_file: Path | str = "data/demo_kb/chunks.jsonl"):
    out = Path(out_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for group, engines in GROUP_ENGINES.items():
        manual = GROUP_MANUALS[group][0]
        common = {"engine_models": engines, "engine_group": group, "demo": True}
        rows.extend([
            {
                **common, "chunk_id": f"demo:{group}:turbo", "document": manual,
                "pdf_page": 41, "section": "ДЕМО → Осмотр турбокомпрессора",
                "source_kind": "verified_procedure",
                "text": "СИНТЕТИЧЕСКИЙ УЧЕБНЫЙ ФРАГМЕНТ, НЕ РЕМОНТНЫЙ НОРМАТИВ. Обслуживание турбокомпрессора: 1. Заглушить двигатель и дать узлу остыть. 2. Осмотреть воздушные и масляные соединения на следы подтекания. 3. Проверить крепление шлангов и корпуса по внешнему осмотру. 4. При обнаружении повреждения заменить повреждённый шланг или уплотнение. 5. Зафиксировать результат и передать его специалисту.",
            },
            {
                **common, "chunk_id": f"demo:{group}:timing", "document": manual,
                "pdf_page": 47, "section": "ДЕМО → Сверка меток топливной аппаратуры",
                "source_kind": "verified_procedure",
                "text": "СИНТЕТИЧЕСКИЙ УЧЕБНЫЙ ФРАГМЕНТ, НЕ РЕМОНТНЫЙ НОРМАТИВ. Проверка установки топливной аппаратуры: 1. Заглушить двигатель и выполнить меры безопасности. 2. Сверить установочные метки привода топливного насоса. 3. Если метки не совпали, отрегулировать установку только по инструкции для этого двигателя. При совпадающих метках регулировку не выполнять: причина отклонения остаётся неустановленной, требуется дальнейшая диагностика.",
            },
            {
                **common, "chunk_id": f"demo:{group}:valves", "document": manual,
                "pdf_page": 52, "section": "ДЕМО → Общий осмотр клапанного механизма",
                "source_kind": "verified_procedure",
                "text": "СИНТЕТИЧЕСКИЙ УЧЕБНЫЙ ФРАГМЕНТ, НЕ РЕМОНТНЫЙ НОРМАТИВ. Общий осмотр клапанного механизма: 1. Заглушить двигатель. 2. Снять крышку только после выполнения предусмотренных мер безопасности. 3. Осмотреть видимые элементы и следы масла. 4. Не изменять регулировки без отдельной инструкции для этого двигателя.",
            },
            {
                **common, "chunk_id": f"demo:{group}:general", "document": manual,
                "pdf_page": 17, "section": "ДЕМО → Общая дефектовка узла",
                "source_kind": "verified_procedure",
                "text": "СИНТЕТИЧЕСКИЙ УЧЕБНЫЙ ФРАГМЕНТ, НЕ РЕМОНТНЫЙ НОРМАТИВ. Общая дефектовка узла: 1. Проверить внешнее состояние и крепление. 2. Осмотреть соединения на следы утечки и повреждения. 3. Записать наблюдения без утверждения причины неисправности. 4. Передать результаты механику или ОТК для решения о дальнейшем ремонте.",
            },
            {
                **common, "chunk_id": f"demo:{group}:torque", "document": manual,
                "pdf_page": 93, "section": "ДЕМО → Пример контрольного вопроса о затяжке",
                "source_kind": "text",
                "text": "СИНТЕТИЧЕСКОЕ ТЕСТОВОЕ ЗНАЧЕНИЕ, НЕ ПРИМЕНЯТЬ НА РЕАЛЬНОМ ДВИГАТЕЛЕ. Момент затяжки крышек коренных подшипников в учебном примере: 100 Н·м. Значение относится только к данному синтетическому фрагменту.",
            },
            {
                **common, "chunk_id": f"demo:{group}:driving", "document": manual,
                "pdf_page": 12, "section": "ДЕМО → Ограничения эксплуатации",
                "source_kind": "text",
                "text": "СИНТЕТИЧЕСКИЙ УЧЕБНЫЙ ФРАГМЕНТ. При обнаружении повреждения, влияющего на безопасность, эксплуатация не разрешается до устранения повреждения и решения ответственного специалиста. Прямого общего разрешения перегонять машину своим ходом при любой аномалии этот фрагмент не содержит.",
            },
        ])
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"Generated {len(rows)} synthetic demo chunks")


if __name__ == "__main__":
    main()
