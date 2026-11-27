"""Download task materials at deploy time. URLs come from environment variables."""
import argparse
import os
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path


def _download(url: str, destination: Path) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as response, destination.open("wb") as output:
        shutil.copyfileobj(response, output)
    return destination


def _safe_extract(archive: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                member_path = (target / member.filename).resolve()
                if target.resolve() not in member_path.parents and member_path != target.resolve():
                    raise ValueError("Архив содержит недопустимый путь")
            bundle.extractall(target)
        return
    if tarfile.is_tarfile(archive):
        with tarfile.open(archive) as bundle:
            for member in bundle.getmembers():
                member_path = (target / member.name).resolve()
                if target.resolve() not in member_path.parents and member_path != target.resolve():
                    raise ValueError("Архив содержит недопустимый путь")
            bundle.extractall(target)
        return
    raise ValueError("Поддерживаются только zip и tar.gz архивы материалов")


def _find_one(root: Path, name: str) -> Path | None:
    matches = sorted(p for p in root.rglob(name) if p.is_file())
    if not matches:
        return None
    preferred = [p for p in matches if "official" in p.parts or "data" in p.parts]
    return (preferred or matches)[0]


def _copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def fetch_materials(url: str, root: Path = Path(".")) -> dict[str, int]:
    root = root.resolve()
    counts = {"data": 0, "pdf": 0, "procedures": 0}
    with tempfile.TemporaryDirectory(prefix="dm-materials-") as temporary:
        temporary_path = Path(temporary)
        archive = _download(url, temporary_path / "materials")
        extracted = temporary_path / "unpacked"
        _safe_extract(archive, extracted)

        for name, destination in (("vehicles.json", root / "data/official/vehicles.json"),
                                  ("fault_types.json", root / "data/official/fault_types.json")):
            found = _find_one(extracted, name)
            if found:
                _copy(found, destination)
                counts["data"] += 1

        for pdf in sorted(extracted.rglob("*.pdf")):
            _copy(pdf, root / "private_kb" / pdf.name)
            counts["pdf"] += 1

        procedures = _find_one(extracted, "verified_procedures.json")
        if procedures:
            _copy(procedures, root / "private_kb/verified_procedures.json")
            counts["procedures"] += 1
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Download task materials from MATERIALS_URL")
    parser.add_argument("--root", default=".")
    parser.add_argument("--url", default=os.environ.get("MATERIALS_URL", ""))
    args = parser.parse_args()
    if not args.url:
        raise SystemExit("MATERIALS_URL не задан. Укажите ссылку в .env или через --url.")
    counts = fetch_materials(args.url, Path(args.root))
    print(
        "Материалы загружены: "
        f"data={counts['data']}, pdf={counts['pdf']}, procedures={counts['procedures']}"
    )


if __name__ == "__main__":
    main()
