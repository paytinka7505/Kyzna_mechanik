"""Validate private index structure and emit metadata-only QA report."""
import json
from collections import Counter
from pathlib import Path

import fitz


def main():
    manifest = json.loads(Path("kb_manifest.json").read_text(encoding="utf-8"))
    chunks = [json.loads(line) for line in Path("var/index/chunks.jsonl").read_text(encoding="utf-8").splitlines() if line]
    ids = [c["chunk_id"] for c in chunks]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate chunk_id in index")
    documents = []
    for doc in manifest["documents"]:
        path = Path("private_kb") / doc["filename"]
        with fitz.open(path) as pdf:
            pages = len(pdf)
        own = [c for c in chunks if c["document"] == doc["manual"]]
        if not own:
            raise ValueError(f"No chunks for {doc['manual']}")
        if any(not 1 <= int(c["pdf_page"]) <= pages for c in own):
            raise ValueError(f"Page outside PDF for {doc['manual']}")
        ocr_pages = sorted({int(c["pdf_page"]) for c in own if c.get("needs_visual_verification")})
        documents.append({
            "manual": doc["manual"], "pdf_pages": pages, "chunks": len(own),
            "source_kinds": dict(Counter(c.get("source_kind", "text") for c in own)),
            "ocr_pages_requiring_visual_review": ocr_pages,
        })
    groups = Counter(c["engine_group"] for c in chunks)
    report = {"chunks": len(chunks), "engine_groups": dict(groups), "documents": documents}
    Path("var/kb_validation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
