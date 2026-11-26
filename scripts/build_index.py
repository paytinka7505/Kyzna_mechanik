import argparse
from pathlib import Path

from app.rag.builder import build_index


def main():
    parser = argparse.ArgumentParser(description="Build private page-level manual index")
    parser.add_argument("--manifest", type=Path, default=Path("kb_manifest.json"))
    parser.add_argument("--kb-path", type=Path, default=Path("private_kb"))
    parser.add_argument("--output", type=Path, default=Path("var/index"))
    parser.add_argument("--no-ocr", action="store_true")
    args = parser.parse_args()
    build_index(args.manifest, args.kb_path, args.output, ocr=not args.no_ocr)


if __name__ == "__main__":
    main()
