import pytest

from app.domain import ToolError


def test_search_is_engine_isolated(retriever):
    for engine in ["ЯМЗ-236М2", "ЯМЗ-536", "ЗМЗ-5234.10", "ЗМЗ-40904.10", "ЗМЗ-40905.10"]:
        results = retriever.search(engine, "турбокомпрессор наддув осмотр", 2)
        assert results
        assert all(r["chunk_id"].startswith("demo:") for r in results)


def test_foreign_reference_is_rejected(retriever):
    results = retriever.search("ЯМЗ-536", "турбокомпрессор наддув осмотр", 1)
    retriever.register_evidence("conv", results)
    ref = results[0]
    with pytest.raises(ToolError) as error:
        retriever.validate_reference("conv", "ЯМЗ-236М2", ref["chunk_id"], ref["manual"], ref["pdf_page"])
    assert error.value.code == "FOREIGN_ENGINE_REFERENCE"


def test_unreturned_reference_is_rejected(retriever):
    results = retriever.search("ЯМЗ-536", "турбокомпрессор наддув осмотр", 1)
    with pytest.raises(ToolError) as error:
        retriever.validate_reference("other", "ЯМЗ-536", results[0]["chunk_id"], results[0]["manual"], results[0]["pdf_page"])
    assert error.value.code == "NO_VALID_REFERENCES"


def test_unverified_ocr_reference_is_rejected(retriever):
    results = retriever.search("ЯМЗ-536", "турбокомпрессор наддув осмотр", 1)
    retriever.register_evidence("ocr", results)
    ref = results[0]
    retriever.by_id[ref["chunk_id"]]["needs_visual_verification"] = True
    with pytest.raises(ToolError) as error:
        retriever.validate_reference("ocr", "ЯМЗ-536", ref["chunk_id"], ref["manual"], ref["pdf_page"])
    assert error.value.code == "UNVERIFIED_REFERENCE"


def test_numeric_ranges_accept_typographic_variants(retriever):
    retriever.by_id["ranges"] = {
        "chunk_id": "ranges",
        "text": (
            "Момент силы затяжки от 32 до 40 Н·м, для другого узла 118–147 Н·м. "
            "Давление масла 400…635 кПа (4,1—6,5 кгс/см2). "
            "Частота 700±50 мин-1."
        ),
    }
    retriever._evidence["ranges"].add("ranges")
    retriever.verify_operations(
        "ranges", ["ranges"],
        [
            "Затянуть 32–40 Н·м; давление 400…635 кПа (4.1-6.5 кгс/см²).",
            "Нижняя граница 118 Н·м.",
            "Проверить при 50 мин⁻¹.",
        ],
    )


def test_unverified_number_is_rejected(retriever):
    results = retriever.search("ЯМЗ-536", "момент затяжки крышек коренных подшипников", 1)
    retriever.register_evidence("numbers", results)
    with pytest.raises(ToolError) as error:
        retriever.verify_operations("numbers", [results[0]["chunk_id"]], ["Затянуть 999 Н·м"])
    assert error.value.code == "UNVERIFIED_OPERATION"
