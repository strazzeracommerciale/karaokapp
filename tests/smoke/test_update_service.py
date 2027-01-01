"""Smoke test confronto versioni e update service."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import config
from services.update_service import (
    ReleaseInfo,
    UpdateService,
    _UpdateCheckWorker,
    github_request_headers,
    macos_dmg_suffix,
    select_latest_published_release,
)
from utils.version_compare import (
    is_newer_version,
    normalize_version_label,
    version_tuple,
)


def test_version_compare() -> None:
    assert version_tuple("v2.0") == (2, 0)
    assert is_newer_version("2.1", "2.0")
    assert not is_newer_version("2.0", "2.0.1")
    assert normalize_version_label("v2.0.3") == "2.0.3"


def test_release_info_from_api_payload() -> None:
    original = sys.platform
    try:
        sys.platform = "win32"
        worker = _UpdateCheckWorker("owner/repo", "KaraokeManager-Setup.exe", "1.0")
        release = {
            "tag_name": "v2.1",
            "body": "Novità",
            "assets": [
                {
                    "id": 42,
                    "name": "KaraokeManager-Setup.exe",
                    "browser_download_url": "https://example.com/setup.exe",
                    "size": 1024,
                }
            ],
        }
        info = worker._release_to_info(release)
        assert info is not None
        assert info.version == "2.1"
        assert info.asset_id == 42
        assert info.kind == "installer"
        assert info.download_url.endswith("setup.exe")
    finally:
        sys.platform = original


def test_matching_delta_is_preferred(monkeypatch, tmp_path) -> None:
    script = tmp_path / "apply_update.ps1"
    script.write_text("# apply\n", encoding="utf-8")
    monkeypatch.setattr(config, "INSTALL_DIR", tmp_path)
    worker = _UpdateCheckWorker("owner/repo", "KaraokeManager-Setup.exe", "2.2.6")
    release = {
        "tag_name": "v2.2.7",
        "body": "",
        "assets": [
            {
                "id": 7,
                "name": "KaraokeManager-Setup.exe",
                "browser_download_url": "https://example.com/setup.exe",
                "size": 900,
            },
            {
                "id": 8,
                "name": "KaraokeManager-delta-from-2.2.6.zip",
                "browser_download_url": "https://example.com/delta.zip",
                "size": 40,
            },
        ],
    }
    info = worker._release_to_info(release)
    assert info is not None
    assert info.kind == "delta"
    assert info.asset_id == 8
    assert info.download_size == 40


def test_github_request_headers_include_token(monkeypatch) -> None:
    monkeypatch.setattr(config, "resolve_update_github_token", lambda: "ghp_test")
    headers = github_request_headers()
    assert headers["Authorization"] == "Bearer ghp_test"
    asset_headers = github_request_headers(accept="application/octet-stream")
    assert asset_headers["Accept"] == "application/octet-stream"


def test_macos_release_picks_dmg_for_current_arch() -> None:
    """Su macOS la release sceglie il dmg dell'architettura corrente."""
    original = sys.platform
    try:
        sys.platform = "darwin"
        worker = _UpdateCheckWorker("owner/repo", "KaraokeManager-Setup.exe", "3.0.2")
        suffix = macos_dmg_suffix()
        release = {
            "tag_name": "v3.0.3",
            "body": "",
            "assets": [
                {
                    "id": 1,
                    "name": "KaraokeManager-Setup.exe",
                    "browser_download_url": "https://example.com/setup.exe",
                    "size": 900,
                },
                {
                    "id": 9,
                    "name": f"KaraokeManager-3.0.3{suffix}",
                    "browser_download_url": "https://example.com/mac.dmg",
                    "size": 1200,
                },
            ],
        }
        info = worker._release_to_info(release)
        assert info is not None
        assert info.kind == "dmg"
        assert info.asset_id == 9
        assert info.download_url.endswith("mac.dmg")
    finally:
        sys.platform = original


def test_select_latest_release_picks_highest_same_day_version() -> None:
    releases = [
        {
            "tag_name": "v3.0.3",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-12-27T10:00:00Z",
        },
        {
            "tag_name": "v3.0.4",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-12-27T18:00:00Z",
        },
        {"tag_name": "v3.0.5", "draft": True, "prerelease": False},
        {"tag_name": "runtime-mpv", "draft": False, "prerelease": True},
    ]
    chosen = select_latest_published_release(releases)
    assert chosen is not None
    assert chosen["tag_name"] == "v3.0.4"


def test_same_version_delta_is_preferred(monkeypatch, tmp_path) -> None:
    script = tmp_path / "apply_update.ps1"
    script.write_text("# apply\n", encoding="utf-8")
    monkeypatch.setattr(config, "INSTALL_DIR", tmp_path)
    worker = _UpdateCheckWorker("owner/repo", "KaraokeManager-Setup.exe", "3.0.3")
    release = {
        "tag_name": "v3.0.3",
        "body": "",
        "assets": [
            {
                "id": 7,
                "name": "KaraokeManager-Setup.exe",
                "browser_download_url": "https://example.com/setup.exe",
                "size": 900,
            },
            {
                "id": 11,
                "name": "KaraokeManager-delta-from-3.0.3.zip",
                "browser_download_url": "https://example.com/delta-303.zip",
                "size": 40,
                "updated_at": "2026-12-27T15:49:46Z",
            },
        ],
    }
    info = worker._release_to_info(release)
    assert info is not None
    assert info.kind == "delta"
    assert info.asset_id == 11
    assert info.version == "3.0.3"


def test_same_version_refresh_when_manifest_differs(monkeypatch, tmp_path) -> None:
    (tmp_path / "KaraokeManager.exe").write_bytes(b"old")
    (tmp_path / "manifest.json").write_text(
        '{"version":"3.0.3","files":[{"path":"KaraokeManager.exe","sha256":"00","size":3}]}',
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "INSTALL_DIR", tmp_path)
    worker = _UpdateCheckWorker(
        "owner/repo",
        "KaraokeManager-Setup.exe",
        "3.0.3",
        thorough=True,
    )
    published = {
        "version": "3.0.3",
        "files": [{"path": "KaraokeManager.exe", "sha256": "11", "size": 3}],
    }
    worker._download_release_manifest = lambda release: published  # type: ignore[method-assign]
    info = ReleaseInfo("3.0.3", "v3.0.3", "", "https://example.com/delta.zip", 40, 11, "delta")
    assert worker._same_version_needs_refresh({"assets": []}, info)


def test_same_version_refresh_skipped_when_hashes_match(monkeypatch, tmp_path) -> None:
    payload = b"same"
    (tmp_path / "KaraokeManager.exe").write_bytes(payload)
    from services.update_plan import build_manifest

    manifest = build_manifest(tmp_path, "3.0.3")
    (tmp_path / "manifest.json").write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "INSTALL_DIR", tmp_path)
    worker = _UpdateCheckWorker(
        "owner/repo",
        "KaraokeManager-Setup.exe",
        "3.0.3",
        thorough=True,
    )
    worker._download_release_manifest = lambda release: manifest  # type: ignore[method-assign]
    info = ReleaseInfo("3.0.3", "v3.0.3", "", "https://example.com/delta.zip", 40, 11, "delta")
    assert not worker._same_version_needs_refresh({"assets": []}, info)


def test_one_click_update_always_rechecks() -> None:
    settings = MagicMock()
    settings.value.side_effect = lambda key, default=None: {
        config.UPDATE_SETTINGS_SKIP_VERSION_KEY: "",
        config.UPDATE_SETTINGS_LAST_CHECK_KEY: 0,
    }.get(key, default)
    service = UpdateService(settings=settings)
    service._pending_release = ReleaseInfo(
        "3.0.3",
        "v3.0.3",
        "",
        "https://example.com/old.zip",
        10,
        1,
        "delta",
    )
    called: list[bool] = []

    def fake_check(*, manual: bool = False) -> None:
        called.append(manual)

    service.check_for_updates = fake_check  # type: ignore[method-assign]
    service.one_click_update()
    assert called == [True]
    assert service.pending_release() is None
    assert service._auto_apply_after_check is True


def test_manual_check_bypasses_cooldown() -> None:
    settings = MagicMock()
    settings.value.side_effect = lambda key, default=None: {
        config.UPDATE_SETTINGS_SKIP_VERSION_KEY: "",
        config.UPDATE_SETTINGS_LAST_CHECK_KEY: 10**12,
    }.get(key, default)
    service = UpdateService(settings=settings)
    started: list[bool] = []

    class FakeWorker:
        def __init__(self, *args, thorough: bool = False, **kwargs) -> None:
            started.append(thorough)
            self.completed = MagicMock()
            self.failed = MagicMock()
            self.finished = MagicMock()

        def start(self) -> None:
            return None

    import services.update_service as update_mod

    original = update_mod._UpdateCheckWorker
    update_mod._UpdateCheckWorker = FakeWorker  # type: ignore[misc,assignment]
    try:
        service.check_for_updates(manual=False)
        assert started == []
        service.check_for_updates(manual=True)
        assert started == [True]
    finally:
        update_mod._UpdateCheckWorker = original


def test_skipped_release_not_offered() -> None:
    settings = MagicMock()
    settings.value.side_effect = lambda key, default=None: {
        config.UPDATE_SETTINGS_SKIP_VERSION_KEY: "2.1",
        config.UPDATE_SETTINGS_LAST_CHECK_KEY: 0,
    }.get(key, default)
    service = UpdateService(settings=settings)
    release = ReleaseInfo("2.1", "v2.1", "", "https://x/y.exe", 0)
    up_to_date: list[int] = []
    available: list[ReleaseInfo] = []
    service.up_to_date.connect(lambda: up_to_date.append(1))
    service.update_available.connect(available.append)
    service._on_check_completed(release)
    assert up_to_date == [1]
    assert available == []
    assert service.pending_release() is None


if __name__ == "__main__":
    test_version_compare()
    test_release_info_from_api_payload()
    test_macos_release_picks_dmg_for_current_arch()
    test_select_latest_release_picks_highest_same_day_version()
    test_skipped_release_not_offered()
    test_one_click_update_always_rechecks()
    print("OK")
