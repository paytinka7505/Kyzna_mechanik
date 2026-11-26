"""Merge duplicate chunks produced for engines sharing one manual."""
import argparse
import json
from collections import OrderedDict
from pathlib import Path

from app.rag.builder import normalize_extracted_text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, default=Path("var/index/chunks.jsonl"))
    args = parser.parse_args()
    rows = OrderedDict()
    for line in args.index.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        row["text"] = normalize_extracted_text(row["text"])
        key = row["chunk_id"]
        if key in rows:
            rows[key]["engine_models"] = sorted(set(rows[key]["engine_models"]) | set(row["engine_models"]))
        else:
            rows[key] = row
    args.index.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows.values()) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {len(rows)} unique chunks to {args.index}")


if __name__ == "__main__":
    main()
