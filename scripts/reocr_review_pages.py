"""Retry OCR pages with full-page orientation selection; never auto-mark them as verified."""
import json
from pathlib import Path

import fitz
from PIL import Image

from app.rag.builder import normalize_extracted_text, run_ocr


def main():
    manifest = json.loads(Path("kb_manifest.json").read_text(encoding="utf-8"))
    files = {doc["manual"]: Path("private_kb") / doc["filename"] for doc in manifest["documents"]}
    index_path = Path("var/index/chunks.jsonl")
    rows = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines() if line]
    pages = sorted({(row["document"], int(row["pdf_page"])) for row in rows if row.get("needs_visual_verification")})
    documents = {}
    for number, (manual, page_number) in enumerate(pages, start=1):
        if manual not in documents:
            documents[manual] = fitz.open(files[manual])
        page = documents[manual][page_number - 1]
        native = page.get_text("text", sort=True).strip()
        pixmap = page.get_pixmap(dpi=180)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        ocr = run_ocr(image)
        merged = normalize_extracted_text((native + "\n" + ocr).strip())
        for row in rows:
            if row["document"] == manual and int(row["pdf_page"]) == page_number and row.get("needs_visual_verification"):
                row["text"] = merged
                row["source_kind"] = "ocr"
                # Confidence is not proof of correctness. Human visual review remains mandatory.
                row["needs_visual_verification"] = True
        index_path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
        print(f"Re-OCR {number}/{len(pages)}: {manual}, PDF {page_number}", flush=True)
    index_path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    print(f"Updated {len(pages)} OCR pages; visual verification flags preserved")


if __name__ == "__main__":
    main()
