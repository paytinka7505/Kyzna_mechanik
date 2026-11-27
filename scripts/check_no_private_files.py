"""Fail if secrets, task materials or private derived indexes are tracked by Git."""
import subprocess
import sys

FORBIDDEN_SUFFIXES = (".pdf", ".sqlite", ".sqlite3", ".db", "embeddings.npy", "bm25.pkl")
FORBIDDEN_PARTS = (
    "/private_kb/",
    "/kb/",
    "/var/",
    "/data/official/",
    "/data/demo/",
    "/data/demo_kb/",
)
FORBIDDEN_FILES = {".env", "kb_manifest.json", "kb_manifest.local.json"}
ALLOWED_DATA_FILES = {"data/.gitkeep", "data/README.md"}


def main():
    files = subprocess.check_output(["git", "ls-files"], text=True).splitlines()
    violations = []
    for name in files:
        normalized = "/" + name.replace("\\", "/")
        if name.replace("\\", "/") in ALLOWED_DATA_FILES:
            continue
        if normalized.endswith(FORBIDDEN_SUFFIXES):
            violations.append(name)
            continue
        if any(part in normalized for part in FORBIDDEN_PARTS):
            violations.append(name)
            continue
        if name.replace("\\", "/") in FORBIDDEN_FILES:
            violations.append(name)
            continue
        if normalized.endswith("/chunks.jsonl"):
            violations.append(name)
    if violations:
        print("Private or task files must not be committed:\n" + "\n".join(sorted(set(violations))))
        sys.exit(1)
    print("Git private-file check OK")


if __name__ == "__main__":
    main()
