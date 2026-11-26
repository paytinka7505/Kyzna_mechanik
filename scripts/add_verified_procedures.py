"""Merge manually reviewed, page-bound procedure cards into the private index."""
import json
from pathlib import Path


def main():
    index_path = Path("var/index/chunks.jsonl")
    cards_path = Path("private_kb/verified_procedures.json")
    rows = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines() if line]
    cards = json.loads(cards_path.read_text(encoding="utf-8")) if cards_path.exists() else []
    by_id = {row["chunk_id"]: row for row in rows}
    for card in cards:
        if not card.get("verification") or card.get("needs_visual_verification"):
            raise ValueError(f"Unverified procedure card: {card.get('chunk_id')}")
        by_id[card["chunk_id"]] = card
    index_path.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in by_id.values()) + "\n",
        encoding="utf-8",
    )
    print(f"Merged {len(cards)} reviewed procedures; total chunks={len(by_id)}")


if __name__ == "__main__":
    main()
