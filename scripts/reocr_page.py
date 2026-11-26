"""Reprocess one PDF page with an explicit rotation for human OCR review."""
import argparse
import json
from pathlib import Path

import fitz
from PIL import Image

from app.rag.builder import normalize_extracted_text, run_ocr


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manual", required=True)
    parser.add_argument("--page", type=int, required=True)
    parser.add_argument("--angle", type=int, choices=[-90, 90, 180], required=True)
    args = parser.parse_args()
    manifest = json.loads(Path("kb_manifest.json").read_text(encoding="utf-8"))
    doc = next(item for item in manifest["documents"] if item["manual"] == args.manual)
    pdf = fitz.open(Path("private_kb") / doc["filename"])
    page = pdf[args.page - 1]
    native = page.get_text("text", sort=True).strip()
    pixmap = page.get_pixmap(dpi=180)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    ocr = run_ocr(image.rotate(args.angle, expand=True))
    index_path = Path("var/index/chunks.jsonl")
    rows = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines() if line]
    found = False
    for row in rows:
        if row["document"] == args.manual and int(row["pdf_page"]) == args.page:
            row["text"] = normalize_extracted_text((native + "\n" + ocr).strip())
            row["source_kind"] = "ocr"
            row["needs_visual_verification"] = True
            found = True
    if not found:
        raise ValueError("Page is not present in index")
    index_path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")
    print(ocr[:2500])


if __name__ == "__main__":
    main()
