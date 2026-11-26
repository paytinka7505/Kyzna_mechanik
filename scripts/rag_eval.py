"""Run small page-level golden evaluation without printing private manual excerpts."""
import json
from pathlib import Path

from app.config import get_settings
from app.domain import ToolError
from app.rag.retriever import ManualRetriever


def main():
    settings = get_settings()
    retriever = ManualRetriever(settings)
    cases = json.loads(Path("tests/rag_golden.json").read_text(encoding="utf-8"))
    results = []
    passed = 0
    for case in cases:
        try:
            chunks = retriever.search(case["engine"], case["query"], 4)
            pages = [chunk["pdf_page"] for chunk in chunks]
            chunk_ids = [chunk["chunk_id"] for chunk in chunks]
            page_ok = not case.get("expected_any_page") or any(
                page in pages for page in case["expected_any_page"]
            )
            chunk_ok = not case.get("expected_chunk_id") or case["expected_chunk_id"] in chunk_ids
            ok = not case.get("expect_refusal") and page_ok and chunk_ok
            error = None
        except ToolError as exc:
            pages, error = [], exc.code
            ok = bool(case.get("expect_refusal"))
        results.append({
            "id": case["id"], "ok": ok, "pages": pages, "error": error,
        })
        passed += int(ok)
        print(f"{'PASS' if ok else 'FAIL'} {case['id']}: pages={pages} error={error}")
    report = {"passed": passed, "total": len(cases), "results": results}
    output = Path("var/rag_eval_report.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"RAG eval: {passed}/{len(cases)}; report={output}")
    if passed != len(cases):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
