"""Verifica e installazione aggiornamenti da GitHub Releases."""

from __future__ import annotations

import json
import logging
import os
import platform
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QSettings, QThread, QTimer, pyqtSignal

import config
from services.update_plan import (
    install_differs_from_manifest,
    manifests_differ,
    stage_delta_zip,
)
from utils.version_compare import is_newer_version, normalize_version_label, version_tuple

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadati di un aggiornamento disponibile."""

    version: str
    tag: str
    notes: str
    download_url: str
    download_size: int
    asset_id: int = 0
    kind: str = "installer"
    asset_updated_at: str = ""


def update_client_enabled() -> bool:
    """Aggiornamenti online su installazione frozen Windows o macOS."""
    return sys.platform in {"win32", "darwin"} and getattr(sys, "frozen", False)


def macos_update_arch() -> str:
    """Architettura del pacchetto Mac: arm64 oppure x86_64."""
    machine = platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    return "x86_64"


def macos_dmg_suffix() -> str:
    """Suffisso del dmg Mac per l'architettura corrente."""
    return f"-macOS-{macos_update_arch()}.dmg"


def current_macos_app_bundle() -> Path:
    """Percorso di KaraokeManager.app quando l'eseguibile è frozen."""
    return Path(sys.executable).resolve().parents[2]


def github_request_headers(*, accept: str = "application/vnd.github+json") -> dict[str, str]:
    """Intestazioni HTTP per l'API GitHub, con Bearer token se configurato."""
    headers = {
        "User-Agent": config.UPDATE_USER_AGENT,
        "Accept": accept,
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }
    token = config.resolve_update_github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def select_latest_published_release(releases: list) -> dict | None:
    """Sceglie la release pubblicata con il numero di versione più alto.

    Ignora bozze e prerelease. A parità di versione tiene la prima voce,
    perché l'API GitHub elenca per prima la più recente.
    """
    best: dict | None = None
    best_version = ""
    for release in releases:
        if not isinstance(release, dict):
            continue
        if release.get("draft") or release.get("prerelease"):
            continue
        version = normalize_version_label(str(release.get("tag_name") or ""))
        if not version:
            continue
        if best is None or is_newer_version(version, best_version):
            best = release
            best_version = version
    return best


def github_timestamp(raw: str) -> float:
    """Converte un timestamp ISO GitHub in epoch UTC. 0 se non valido."""
    text = (raw or "").strip()
    if not text:
        return 0.0
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        logger.warning("Timestamp GitHub non valido: %s", raw)
        return 0.0


def local_install_root() -> Path:
    """Cartella i cui file di programma si confrontano con il manifest pubblicato."""
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        return current_macos_app_bundle()
    return config.INSTALL_DIR


def windows_layout_install(root: Path) -> bool:
    """True se l'installazione ha il layout Windows con manifest o exe."""
    return (root / "KaraokeManager.exe").is_file() or (
        root / config.UPDATE_MANIFEST_ASSET
    ).is_file()


def load_local_manifest(root: Path) -> dict | None:
    """Legge manifest.json locale, se presente e valido."""
    path = root / config.UPDATE_MANIFEST_ASSET
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Manifest locale illeggibile (%s): %s", path, exc)
        return None
    return payload if isinstance(payload, dict) else None


def local_install_mtime(root: Path) -> float:
    """Data di modifica dell'installazione locale, per confrontare un dmg ripubblicato."""
    try:
        return root.stat().st_mtime
    except OSError as exc:
        logger.warning("Data installazione non leggibile (%s): %s", root, exc)
        return 0.0


def _format_github_http_error(exc: urllib.error.HTTPError) -> str:
    if exc.code == 404:
        if config.resolve_update_github_token():
            return (
                "Release non trovata su GitHub. Verifica che esista un tag con "
                f"{config.UPDATE_INSTALLER_ASSET!r} allegato."
            )
        return (
            "Repository GitHub non raggiungibile (404). Se il repo è privato, "
            "serve il file github_update_token.txt nella cartella di installazione "
            "oppure la variabile KAROKAPP_GITHUB_TOKEN."
        )
    if exc.code in (401, 403):
        return (
            "Accesso GitHub negato: token mancante, scaduto o senza permesso "
            "Contents: Read sul repository."
        )
    return f"HTTP {exc.code}: {exc.reason}"


class _UpdateCheckWorker(QThread):
    """Interroga l'API GitHub Releases in background."""

    completed = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(
        self,
        repo: str,
        asset_name: str,
        current_version: str,
        *,
        thorough: bool = False,
    ) -> None:
        super().__init__()
        self._repo = repo
        self._asset_name = asset_name
        self._current_version = current_version
        self._thorough = thorough

    def run(self) -> None:
        try:
            release = self._fetch_latest_release()
            if release is None:
                self.completed.emit(None)
                return
            info = self._release_to_info(release)
            version = normalize_version_label(str(release.get("tag_name") or ""))
            if info is None:
                if (
                    sys.platform == "darwin"
                    and version
                    and is_newer_version(version, self._current_version)
                ):
                    self.failed.emit(
                        "La release non include il pacchetto Mac per questo processore"
                    )
                    return
                self.completed.emit(None)
                return
            if is_newer_version(info.version, self._current_version):
                self.completed.emit(info)
                return
            if (
                self._thorough
                and version_tuple(info.version) == version_tuple(self._current_version)
                and self._same_version_needs_refresh(release, info)
            ):
                logger.info(
                    "Release %s ripubblicata: i file installati non coincidono con GitHub",
                    info.tag,
                )
                self.completed.emit(info)
                return
            self.completed.emit(None)
        except urllib.error.HTTPError as exc:
            logger.exception("Controllo aggiornamenti fallito (HTTP)")
            self.failed.emit(_format_github_http_error(exc))
        except Exception as exc:  # noqa: BLE001 - propagato alla UI
            logger.exception("Controllo aggiornamenti fallito")
            self.failed.emit(str(exc))

    def _api_request(self, url: str) -> dict | list:
        request = urllib.request.Request(url, headers=github_request_headers())
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    def _fetch_latest_release(self) -> dict | None:
        releases = self._api_request(
            f"https://api.github.com/repos/{self._repo}/releases?per_page=30"
        )
        if isinstance(releases, list):
            chosen = select_latest_published_release(releases)
            if chosen is not None:
                return chosen
        url = f"https://api.github.com/repos/{self._repo}/releases/latest"
        try:
            data = self._api_request(url)
            return data if isinstance(data, dict) else None
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
        return None

    def _same_version_needs_refresh(self, release: dict, info: ReleaseInfo) -> bool:
        """True se la stessa versione è stata ripubblicata con file diversi."""
        root = local_install_root()
        if windows_layout_install(root):
            published = self._download_release_manifest(release)
            if published is None:
                return False
            local_manifest = load_local_manifest(root)
            if local_manifest is not None and manifests_differ(local_manifest, published):
                return True
            return install_differs_from_manifest(root, published)
        asset_ts = github_timestamp(info.asset_updated_at)
        local_ts = local_install_mtime(root)
        return asset_ts > 0 and local_ts > 0 and asset_ts > local_ts

    def _download_release_manifest(self, release: dict) -> dict | None:
        """Scarica manifest.json allegato alla release."""
        assets = release.get("assets") or []
        chosen: dict | None = None
        for asset in assets:
            if isinstance(asset, dict) and str(asset.get("name") or "") == (
                config.UPDATE_MANIFEST_ASSET
            ):
                chosen = asset
                break
        if chosen is None:
            logger.warning("Release senza %s", config.UPDATE_MANIFEST_ASSET)
            return None
        asset_id = int(chosen.get("id") or 0)
        if asset_id > 0:
            url = f"https://api.github.com/repos/{self._repo}/releases/assets/{asset_id}"
            headers = github_request_headers(accept="application/octet-stream")
        else:
            url = str(chosen.get("browser_download_url") or "")
            headers = github_request_headers()
        if not url:
            return None
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return payload if isinstance(payload, dict) else None

    def _release_to_info(self, release: dict) -> ReleaseInfo | None:
        tag = str(release.get("tag_name") or "")
        version = normalize_version_label(tag)
        assets = release.get("assets") or []
        download_url = ""
        download_size = 0
        asset_id = 0
        asset_updated_at = ""
        kind = "installer"
        delta_name = f"{config.UPDATE_DELTA_PREFIX}{self._current_version}.zip"
        chosen: dict | None = None
        fallback: dict | None = None
        mac_suffix = macos_dmg_suffix()
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            name = str(asset.get("name") or "")
            if sys.platform == "darwin":
                if name.endswith(mac_suffix) and name.startswith("KaraokeManager-"):
                    fallback = asset
                    kind = "dmg"
                continue
            if name == delta_name and (config.INSTALL_DIR / "apply_update.ps1").is_file():
                chosen = asset
                kind = "delta"
                break
            if name == self._asset_name:
                fallback = asset
        if chosen is None:
            chosen = fallback
            if sys.platform != "darwin":
                kind = "installer"
        if isinstance(chosen, dict):
            download_url = str(chosen.get("browser_download_url") or "")
            download_size = int(chosen.get("size") or 0)
            asset_id = int(chosen.get("id") or 0)
            asset_updated_at = str(chosen.get("updated_at") or "")
        if not download_url and asset_id <= 0:
            missing = self._asset_name
            if sys.platform == "darwin":
                missing = f"KaraokeManager-*{macos_dmg_suffix()}"
            logger.warning("Release %s senza asset %r", tag, missing)
            return None
        notes = str(release.get("body") or release.get("name") or "").strip()
        return ReleaseInfo(
            version=version,
            tag=tag,
            notes=notes,
            download_url=download_url,
            download_size=download_size,
            asset_id=asset_id,
            kind=kind,
            asset_updated_at=asset_updated_at,
        )


class _UpdateDownloadWorker(QThread):
    """Scarica l'installer in background."""

    progress = pyqtSignal(int)
    completed = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, repo: str, release: ReleaseInfo, destination: Path) -> None:
        super().__init__()
        self._repo = repo
        self._release = release
        self._destination = destination

    def run(self) -> None:
        try:
            if self._release.asset_id > 0:
                url = (
                    f"https://api.github.com/repos/{self._repo}/releases/assets/"
                    f"{self._release.asset_id}"
                )
            else:
                url = self._release.download_url
            request = urllib.request.Request(
                url,
                headers=github_request_headers(accept="application/octet-stream"),
            )
            with urllib.request.urlopen(request, timeout=300) as response:
                total = int(response.headers.get("Content-Length") or 0)
                if total <= 0:
                    total = self._release.download_size
                self._destination.parent.mkdir(parents=True, exist_ok=True)
                downloaded = 0
                chunk_size = 256 * 1024
                with self._destination.open("wb") as handle:
                    while True:
                        chunk = response.read(chunk_size)
                        if not chunk:
                            break
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if total > 0:
                            percent = min(100, int(downloaded * 100 / total))
                            self.progress.emit(percent)
                self.progress.emit(100)
            self.completed.emit(str(self._destination))
        except urllib.error.HTTPError as exc:
            logger.exception("Download aggiornamento fallito (HTTP)")
            self.failed.emit(_format_github_http_error(exc))
        except Exception as exc:  # noqa: BLE001
            logger.exception("Download aggiornamento fallito")
            self.failed.emit(str(exc))


class UpdateService(QObject):
    """Coordina controllo, download e avvio installer Inno Setup."""

    update_available = pyqtSignal(object)
    check_failed = pyqtSignal(str)
    download_progress = pyqtSignal(int)
    download_completed = pyqtSignal(str)
    download_failed = pyqtSignal(str)
    up_to_date = pyqtSignal()

    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self._settings = settings or QSettings(config.APP_NAME, config.APP_NAME)
        self._check_worker: _UpdateCheckWorker | None = None
        self._download_worker: _UpdateDownloadWorker | None = None
        self._pending_release: ReleaseInfo | None = None
        self._auto_apply_after_check = False
        self._busy = False
        self._download_kind = "installer"

    @property
    def is_busy(self) -> bool:
        return self._busy

    def pending_release(self) -> ReleaseInfo | None:
        """Release in attesa di installazione con un click."""
        return self._pending_release

    def schedule_startup_check(self) -> None:
        """Controlla aggiornamenti poco dopo l'avvio (con cooldown)."""
        if not update_client_enabled():
            return
        if self._is_on_cooldown():
            return
        if self._is_skipped_version_pending():
            return
        QTimer.singleShot(config.UPDATE_CHECK_DELAY_MS, self.check_for_updates)

    def one_click_update(self) -> None:
        """Un click: interroga sempre GitHub e installa l'ultima release."""
        if self._busy:
            return
        self._pending_release = None
        self._auto_apply_after_check = True
        self.check_for_updates(manual=True)

    def check_for_updates(self, *, manual: bool = False) -> None:
        """Avvia il controllo remoto."""
        if self._busy:
            return
        if not manual and self._is_on_cooldown():
            return
        self._busy = True
        self._touch_last_check()
        asset_name = config.UPDATE_INSTALLER_ASSET
        if sys.platform == "darwin":
            asset_name = f"KaraokeManager-*{macos_dmg_suffix()}"
        self._check_worker = _UpdateCheckWorker(
            config.UPDATE_GITHUB_REPO,
            asset_name,
            config.APP_VERSION,
            thorough=manual,
        )
        self._check_worker.completed.connect(self._on_check_completed)
        self._check_worker.failed.connect(self._on_check_failed)
        self._check_worker.finished.connect(self._clear_check_worker)
        self._check_worker.start()

    def download_update(self, release: ReleaseInfo) -> None:
        """Scarica l'installer della release indicata."""
        if self._busy:
            return
        self._busy = True
        self._download_kind = release.kind
        if release.kind == "delta":
            asset_name = f"{config.UPDATE_DELTA_PREFIX}{config.APP_VERSION}.zip"
        elif release.kind == "dmg":
            asset_name = f"KaraokeManager-{release.version}-macOS-{macos_update_arch()}.dmg"
        else:
            asset_name = config.UPDATE_INSTALLER_ASSET
        destination = config.TEMP_DIR / asset_name
        if destination.is_file():
            try:
                destination.unlink()
            except OSError:
                pass
        self._download_worker = _UpdateDownloadWorker(
            config.UPDATE_GITHUB_REPO,
            release,
            destination,
        )
        self._download_worker.progress.connect(self.download_progress.emit)
        self._download_worker.completed.connect(self._on_download_completed)
        self._download_worker.failed.connect(self._on_download_failed)
        self._download_worker.finished.connect(self._clear_download_worker)
        self._download_worker.start()

    @staticmethod
    def launch_installer(setup_path: str | Path) -> None:
        """Avvia l'installer Inno Setup e chiude l'app corrente."""
        path = Path(setup_path)
        if not path.is_file():
            raise FileNotFoundError(f"Installer non trovato: {path}")
        subprocess.Popen(
            [
                str(path),
                "/SILENT",
                "/CLOSEAPPLICATIONS",
                "/NORESTART",
            ],
            cwd=str(path.parent),
            close_fds=True,
        )
        logger.info("Installer aggiornamento avviato: %s", path)

    def launch_delta(self, zip_path: str | Path) -> None:
        """Verifica il delta e lo applica solo dopo la chiusura del programma."""
        script = config.INSTALL_DIR / "apply_update.ps1"
        if not script.is_file():
            raise FileNotFoundError(f"Script di aggiornamento assente: {script}")
        staging = config.TEMP_DIR / "delta-staging"
        stage_delta_zip(Path(zip_path), staging)
        subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
                "-Staging",
                str(staging),
                "-InstallDir",
                str(config.INSTALL_DIR),
                "-WaitPid",
                str(os.getpid()),
            ],
            cwd=str(config.INSTALL_DIR),
            close_fds=True,
        )
        logger.info("Delta aggiornamento avviato da %s", zip_path)

    def launch_mac_dmg(self, dmg_path: str | Path) -> None:
        """Applica il dmg Mac solo dopo la chiusura del programma."""
        script = config.INSTALL_DIR / "apply_update_mac.sh"
        if not script.is_file():
            raise FileNotFoundError(f"Script di aggiornamento assente: {script}")
        app_bundle = current_macos_app_bundle()
        subprocess.Popen(
            [
                "/bin/bash",
                str(script),
                str(Path(dmg_path)),
                str(app_bundle),
                str(os.getpid()),
            ],
            cwd=str(app_bundle.parent),
            close_fds=True,
            start_new_session=True,
        )
        logger.info("Aggiornamento Mac avviato da %s", dmg_path)

    def apply_downloaded(self, path: str | Path) -> None:
        """Applica l'aggiornamento scaricato: delta, dmg Mac o installer Windows."""
        if self._download_kind == "delta":
            self.launch_delta(path)
            return
        if self._download_kind == "dmg":
            self.launch_mac_dmg(path)
            return
        self.launch_installer(path)

    def _on_check_completed(self, release: object) -> None:
        self._busy = False
        if release is None:
            self._pending_release = None
            self.up_to_date.emit()
            return
        if not isinstance(release, ReleaseInfo):
            return
        same_version_refresh = version_tuple(release.version) == version_tuple(
            config.APP_VERSION
        )
        if self._is_skipped(release.version) and not same_version_refresh:
            self._pending_release = None
            self.up_to_date.emit()
            return
        self._pending_release = release
        self.update_available.emit(release)
        if self._auto_apply_after_check:
            self._auto_apply_after_check = False
            self.download_update(release)

    def _on_check_failed(self, message: str) -> None:
        self._auto_apply_after_check = False
        self._busy = False
        self.check_failed.emit(message)

    def _on_download_completed(self, path: str) -> None:
        self._busy = False
        self._pending_release = None
        self.download_completed.emit(path)

    def _on_download_failed(self, message: str) -> None:
        self._busy = False
        self.download_failed.emit(message)

    def _clear_check_worker(self) -> None:
        self._check_worker = None

    def _clear_download_worker(self) -> None:
        self._download_worker = None

    def _is_skipped(self, version: str) -> bool:
        skipped = self._settings.value(config.UPDATE_SETTINGS_SKIP_VERSION_KEY, "")
        if not skipped:
            return False
        return not is_newer_version(version, str(skipped))

    def _touch_last_check(self) -> None:
        self._settings.setValue(
            config.UPDATE_SETTINGS_LAST_CHECK_KEY,
            int(time.time()),
        )

    def _is_on_cooldown(self) -> bool:
        raw = self._settings.value(config.UPDATE_SETTINGS_LAST_CHECK_KEY, 0)
        try:
            last = int(raw)
        except (TypeError, ValueError):
            last = 0
        if last <= 0:
            return False
        elapsed_hours = (time.time() - last) / 3600
        return elapsed_hours < config.UPDATE_CHECK_COOLDOWN_HOURS

    def _is_skipped_version_pending(self) -> bool:
        skipped = self._settings.value(config.UPDATE_SETTINGS_SKIP_VERSION_KEY, "")
        if not skipped:
            return False
        return not is_newer_version(config.APP_VERSION, str(skipped))
