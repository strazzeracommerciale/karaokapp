"""Il fetch mpv punta ai file ospitati sul repository e gli hash coincidono."""

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

_SCRIPT = ROOT / "build" / "fetch_mpv.ps1"
_EXPECTED = {
    "mpv.exe": "1156426aa36a2046bfdb2d772020f8dc2f50debc638b7cd0fe8fc977fe079b86",
    "d3dcompiler_43.dll": "4b074a3976399dc735484f5d43d04b519b7bdee8ac719d9ab8ed6bd4e6be0345",
    "vulkan-1.dll": "8644669401d2c080ea10cfea2ba8a7c63d76e10a4e7ae8246837df1dfd157ea8",
}


def test_fetch_script_uses_hosted_runtime_release() -> None:
    """Lo script scarica mpv dalla release runtime-mpv-20260928 di questo repo."""
    text = _SCRIPT.read_text(encoding="utf-8")
    assert "runtime-mpv-20260928" in text
    assert "strazzeracommerciale/karaokapp/releases/download" in text
    for name, digest in _EXPECTED.items():
        assert name in text
        assert digest in text


def test_local_mpv_matches_expected_hashes() -> None:
    """I tre file mpv locali sono quelli ascoltati in prova."""
    folder = ROOT / "mpv"
    for name, digest in _EXPECTED.items():
        path = folder / name
        assert path.is_file(), f"manca {path}"
        hasher = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                hasher.update(chunk)
        assert hasher.hexdigest() == digest, name


def test_ci_build_workflow_fetches_mpv_without_publishing() -> None:
    """La CI di prova scarica mpv e non crea una GitHub Release."""
    workflow = (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch" in workflow
    assert "fetch_mpv.ps1" in workflow
    assert "softprops/action-gh-release" not in workflow
    release = (ROOT / ".github" / "workflows" / "release-windows.yml").read_text(encoding="utf-8")
    assert "tags:" in release


if __name__ == "__main__":
    test_fetch_script_uses_hosted_runtime_release()
    test_local_mpv_matches_expected_hashes()
    test_ci_build_workflow_fetches_mpv_without_publishing()
    print("ok")
