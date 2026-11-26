import hashlib
import json
import re
from pathlib import Path
from typing import Any

import fitz

from app.rag.engine_map import engine_group


def extract_pdf(pdf_path: Path, engine: str, manual: str, ocr: bool = True) -> list[dict[str, Any]]:
    """Extract page-bound chunks. OCR is used only for pages with sparse native text."""
    chunks = []
    document = fitz.open(pdf_path)
    sha256 = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    for page_index, page in enumerate(document):
        pdf_page = page_index + 1
        native = page.get_text("text", sort=True).strip()
        text = native
        source_kind = "text"
        alphanumeric = len(re.sub(r"\W", "", native))
        if ocr and alphanumeric < 80:
            try:
                import pytesseract
                pixmap = page.get_pixmap(dpi=300)
                from PIL import Image
                image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                ocr_text = pytesseract.image_to_string(image, lang="rus+eng").strip()
                if len(ocr_text) > len(native):
                    text = ocr_text
                    source_kind = "ocr"
            except Exception as exc:
                # OCR failure must not silently replace native text or stop the whole index.
                print(f"OCR skipped for {pdf_path.name} page {pdf_page}: {exc}")
        if not text.strip():
            continue
        section = next((line.strip() for line in text.splitlines() if line.strip()), "")
        for number, part in enumerate(chunk_page(text), start=1):
            chunks.append({
                "chunk_id": f"{sha256[:12]}:p{pdf_page}:c{number}",
                "document": manual,
                "engine_models": [engine],
                "engine_group": engine_group(engine),
                "pdf_page": pdf_page,
                "section": section[:300],
                "source_kind": source_kind,
                "text": part,
                "source_sha256": sha256,
                "needs_visual_verification": source_kind == "ocr",
            })
    return chunks


def chunk_page(text: str, max_chars: int = 2200, overlap: int = 350) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text).strip()
    if len(text) <= max_chars:
        return [text]
    result = []
    start = 0
    while start < len(text):
        end = min(len(text), start + max_chars)
        if end < len(text):
            paragraph = text.rfind("\n", start + max_chars // 2, end)
            if paragraph > start:
                end = paragraph
        result.append(text[start:end].strip())
        if end == len(text):
            break
        start = max(end - overlap, start + 1)
    return result


def build_index(manifest_path: Path, kb_path: Path, output: Path, ocr: bool = True):
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    output.mkdir(parents=True, exist_ok=True)
    all_chunks = []
    for doc in manifest["documents"]:
        pdf = kb_path / doc["filename"]
        if not pdf.exists():
            raise FileNotFoundError(f"Manual not found: {pdf}")
        for engine in doc["engines"]:
            all_chunks.extend(extract_pdf(pdf, engine, doc["manual"], ocr=ocr))
    target = output / "chunks.jsonl"
    target.write_text(
        "\n".join(json.dumps(c, ensure_ascii=False) for c in all_chunks) + "\n",
        encoding="utf-8",
    )
    (output / "index_manifest.json").write_text(json.dumps({
        "source_manifest": str(manifest_path), "chunks": len(all_chunks),
        "documents": manifest["documents"],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(all_chunks)} chunks to {target}")
