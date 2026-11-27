import zipfile
from pathlib import Path

from scripts.fetch_materials import fetch_materials


def test_fetch_materials_from_archive(tmp_path):
    archive = tmp_path / "materials.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("bundle/data/official/vehicles.json", '{"vehicles": []}')
        bundle.writestr("bundle/data/official/fault_types.json", '{"fault_types": []}')
        bundle.writestr("bundle/kb/example.pdf", b"%PDF-1.4")
        bundle.writestr("bundle/kb/verified_procedures.json", "[]")

    counts = fetch_materials(archive.as_uri(), tmp_path / "target")

    assert counts == {"data": 2, "pdf": 1, "procedures": 1}
    assert (tmp_path / "target/data/official/vehicles.json").exists()
    assert (tmp_path / "target/private_kb/example.pdf").exists()
