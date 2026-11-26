import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

import fitz
import numpy as np

from app.rag.engine_map import engine_group


_EASYOCR_READER = None


def run_ocr(image) -> str:
    """Prefer system Tesseract; use project-isolated EasyOCR as a portable fallback."""
    if shutil.which("tesseract"):
        import pytesseract
        return pytesseract.image_to_string(image, lang="rus+eng").strip()
    global _EASYOCR_READER
    if _EASYOCR_READER is None:
        import easyocr
        model_dir = Path("var/models/easyocr")
        model_dir.mkdir(parents=True, exist_ok=True)
        _EASYOCR_READER = easyocr.Reader(
            ["ru", "en"], gpu=False, model_storage_directory=str(model_dir),
            download_enabled=True, verbose=True,
        )
    def evaluate(candidate):
        result = _EASYOCR_READER.readtext(np.asarray(candidate), detail=1, paragraph=False)
        if not result:
            return "", 0.0
        confidence = sum(float(item[2]) for item in result) / len(result)
        return "\n".join(item[1] for item in result).strip(), confidence

    best_text, best_score = evaluate(image)
    # Full-page rotation is required for scanned drawings; rotating only text boxes is not enough.
    if best_score < 0.45:
        for angle in (-90, 90, 180):
            text, score = evaluate(image.rotate(angle, expand=True))
            if score > best_score:
                best_text, best_score = text, score
    return best_text


def extract_pdf(pdf_path: Path, engines: list[str], manual: str, ocr: bool = True) -> list[dict[str, Any]]:
    """Extract page-bound chunks. OCR is used only for pages with sparse native text."""
    chunks = []
    group = engine_group(engines[0])
    if any(engine_group(engine) != group for engine in engines):
        raise ValueError(f"Документ {manual} содержит двигатели из разных групп")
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
                pixmap = page.get_pixmap(dpi=220)
                from PIL import Image
                image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                ocr_text = run_ocr(image)
                if ocr_text:
                    text = (native + "\n" + ocr_text).strip()
                    source_kind = "ocr"
            except Exception as exc:
                # OCR failure must not silently replace native text or stop the whole index.
                print(f"OCR skipped for {pdf_path.name} page {pdf_page}: {exc}")
        if not text.strip():
            continue
        text = normalize_extracted_text(text)
        section = next((line.strip() for line in text.splitlines() if line.strip()), "")
        for number, part in enumerate(chunk_page(text), start=1):
            chunks.append({
                "chunk_id": f"{sha256[:12]}:p{pdf_page}:c{number}",
                "document": manual,
                "engine_models": engines,
                "engine_group": group,
                "pdf_page": pdf_page,
                "section": section[:300],
                "source_kind": source_kind,
                "text": part,
                "source_sha256": sha256,
                "needs_visual_verification": source_kind == "ocr",
            })
    return chunks


def normalize_extracted_text(text: str) -> str:
    # Repair line-wrap hyphenation while preserving all source words and page boundaries.
    text = re.sub(r"([A-Za-zА-Яа-яЁё])[-\u00ad]\n([a-zа-яё])", r"\1\2", text)
    return text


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
        all_chunks.extend(extract_pdf(pdf, doc["engines"], doc["manual"], ocr=ocr))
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
