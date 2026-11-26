"""Fail if secrets, manuals or private derived indexes are tracked by Git."""
import subprocess
import sys

FORBIDDEN_SUFFIXES = (".pdf", ".sqlite", ".sqlite3", ".db", "embeddings.npy", "bm25.pkl")
FORBIDDEN_PARTS = ("/private_kb/", "/kb/", "/var/index/", "/.env")


def main():
    files = subprocess.check_output(["git", "ls-files"], text=True).splitlines()
    violations = []
    for name in files:
        normalized = "/" + name.replace("\\", "/")
        if normalized.endswith(FORBIDDEN_SUFFIXES) or any(part in normalized for part in FORBIDDEN_PARTS):
            if normalized != "/.env.example" and normalized != "/data/demo_kb/chunks.jsonl":
                violations.append(name)
        if normalized.endswith("/chunks.jsonl") and normalized != "/data/demo_kb/chunks.jsonl":
            violations.append(name)
    if violations:
        print("Private files must not be committed:\n" + "\n".join(sorted(set(violations))))
        sys.exit(1)
    print("Git private-file check OK")


if __name__ == "__main__":
    main()
