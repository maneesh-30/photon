"""Paths must look the same on every system, because imports are matched against them."""
from app.services.manifest_builder import build_manifest


def test_paths_use_forward_slashes(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "deliver.js").write_text("export const tries = 3;\n")
    assert "src/deliver.js" in str(build_manifest(str(tmp_path)))
