"""Generate original synthetic fleet data and demo KB for local development."""
from pathlib import Path

from scripts.generate_demo_data import main as generate_data
from scripts.generate_demo_kb import main as generate_kb


def main(root: Path | str = "."):
    root = Path(root)
    generate_data(root / "data/demo")
    generate_kb(root / "data/demo_kb/chunks.jsonl")
    print("Demo data is ready: data/demo and data/demo_kb")


if __name__ == "__main__":
    main()
