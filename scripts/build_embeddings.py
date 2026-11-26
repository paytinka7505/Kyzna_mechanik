"""Optional dense embeddings for a previously built private index."""
import argparse
import json
from pathlib import Path

import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, default=Path("var/index"))
    parser.add_argument("--model", default="intfloat/multilingual-e5-small")
    args = parser.parse_args()
    from sentence_transformers import SentenceTransformer
    chunks = [json.loads(line) for line in (args.index / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if line]
    model = SentenceTransformer(args.model)
    texts = ["passage: " + c["text"] for c in chunks]
    matrix = model.encode(texts, normalize_embeddings=True, show_progress_bar=True)
    np.save(args.index / "embeddings.npy", np.asarray(matrix, dtype=np.float32))
    print(f"Saved {len(chunks)} embeddings")


if __name__ == "__main__":
    main()
