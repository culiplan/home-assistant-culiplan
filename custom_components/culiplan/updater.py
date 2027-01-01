"""Self-updater for the Culiplan Home Assistant integration.

Downloads the latest release from GitHub, replaces the integration's own
files on disk with a backup/rollback safety net, and lets the caller trigger
a HA restart to apply the new code.

Design notes
------------
* All blocking I/O (zipfile extraction, shutil operations, Path operations)
  runs via ``hass.async_add_executor_job`` so the event loop is never blocked.
* Network download uses the HA shared ``aiohttp.ClientSession`` obtained via
  ``async_get_clientsession(hass)`` (Platinum rule ``inject-websession``).
* Zip-slip is guarded by resolving every extracted entry path relative to
  the temp directory and asserting it stays inside.
* Two linked accounts have an updater each. One lock lets them take turns, and
  the version on disk tells the second one that the work is done.
* Nothing is replaced before the download is checked: the version inside it is
  the one that was announced, this Home Assistant is new enough, and every
  Python file can be read by this Python.
* The new files are written completely next to the integration, then two quick
  renames swap the folders. The work folder holds no ``manifest.json`` at its
  top, so Home Assistant never mistakes it for an integration.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import aiohttp
from awesomeversion import AwesomeVersion
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

_GITHUB_LATEST_URL = (
    "https://api.github.com/repos/culiplan/home-assistant-culiplan/releases/latest"
)

# Timeout for the GitHub API call and the zip download
_API_TIMEOUT = aiohttp.ClientTimeout(total=15)
_DOWNLOAD_TIMEOUT = aiohttp.ClientTimeout(total=120)

# Size of chunks written to disk during streaming download (64 KiB)
_CHUNK_SIZE = 65536

_WORK_DIR = ".culiplan_update"
_update_lock = asyncio.Lock()


@dataclass
class LatestRelease:
    """Metadata for the latest GitHub release."""

    version: str
    html_url: str
    notes: str
    zipball_url: str
    published_at: datetime | None = None


async def async_check_latest(hass: HomeAssistant) -> LatestRelease | None:
    """Fetch the latest release from GitHub.

    Returns a :class:`LatestRelease` if the API call succeeds and the
    response contains the expected fields, or ``None`` on any network /
    parse error (logged at DEBUG level so it does not clutter production
    logs).
    """
    session = async_get_clientsession(hass)
    try:
        async with session.get(
            _GITHUB_LATEST_URL,
            headers={"Accept": "application/vnd.github+json"},
            timeout=_API_TIMEOUT,
        ) as resp:
            if resp.status != 200:
                _LOGGER.debug(
                    "[culiplan][updater] GitHub releases API returned HTTP %s",
                    resp.status,
                )
                return None
            data = await resp.json(content_type=None)
    except Exception as exc:  # noqa: BLE001
        _LOGGER.debug(
            "[culiplan][updater] Could not reach GitHub releases API: %s", exc
        )
        return None

    try:
        tag: str = str(data["tag_name"])
        version = tag.lstrip("v")
        html_url: str = str(data.get("html_url", ""))
        notes: str = str(data.get("body") or "")
        zipball_url: str = str(data["zipball_url"])
        published_at = dt_util.parse_datetime(str(data.get("published_at") or ""))
    except (KeyError, TypeError) as exc:
        _LOGGER.debug(
            "[culiplan][updater] Unexpected GitHub API response shape: %s", exc
        )
        return None

    return LatestRelease(
        version=version,
        html_url=html_url,
        notes=notes,
        zipball_url=zipball_url,
        published_at=published_at,
    )


def is_newer(latest: str, current: str) -> bool:
    """Return True if *latest* is strictly newer than *current*.

    Compares dotted semver strings numerically (e.g. "0.6.0" > "0.5.0").
    Non-numeric segments are compared lexicographically so the function
    degrades gracefully rather than raising on pre-release suffixes.
    """

    def _to_tuple(v: str) -> tuple[int | str, ...]:
        parts: list[int | str] = []
        for seg in v.strip().split("."):
            try:
                parts.append(int(seg))
            except ValueError:
                parts.append(seg)
        return tuple(parts)

    try:
        return _to_tuple(latest) > _to_tuple(current)
    except TypeError:
        # Mixed int/str comparison fallback — compare raw strings
        return latest > current


def _target_dir() -> Path:
    return Path(__file__).parent


def _manifest_version(folder: Path) -> str | None:
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        return str(manifest["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _already_installed(version: str) -> bool:
    """Return whether the files on disk are this version or a newer one."""
    on_disk = _manifest_version(_target_dir())
    return on_disk is not None and not is_newer(version, on_disk)


def _check_download(repo_root: Path, source: Path, version: str) -> None:
    """Raise when these files must not replace the working ones."""
    found = _manifest_version(source)
    if found != version:
        raise ValueError(f"Release {version} contains version {found}")

    try:
        hacs = json.loads((repo_root / "hacs.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        hacs = {}
    minimum = hacs.get("homeassistant")
    if minimum and AwesomeVersion(HA_VERSION) < AwesomeVersion(minimum):
        raise ValueError(f"Culiplan {version} needs Home Assistant {minimum} or newer")

    for file in source.rglob("*.py"):
        compile(file.read_bytes(), str(file), "exec")


def _extract(zip_path: Path, extract_dir: Path) -> Path:
    """Unpack the release and return its top folder."""
    extract_dir.mkdir()
    with zipfile.ZipFile(zip_path) as zf:
        # Every member must stay inside extract_dir. Not a string prefix: a
        # sibling like ".../extractedX" would pass that.
        root = extract_dir.resolve()
        for member in zf.infolist():
            if not (extract_dir / member.filename).resolve().is_relative_to(root):
                raise ValueError(f"Zip-slip detected for member: {member.filename}")
        zf.extractall(extract_dir)

    folders = [p for p in extract_dir.iterdir() if p.is_dir()]
    if not folders:
        raise ValueError("Zip archive appears to be empty")
    return folders[0]


def _swap_in(source: Path) -> None:
    """Replace the integration with *source*, or leave it as it was."""
    target = _target_dir()
    work = target.parent / _WORK_DIR
    new, old = work / "new", work / "old"

    if work.exists():
        shutil.rmtree(work)
    work.mkdir()
    try:
        shutil.copytree(source, new)
        os.sync()  # a power cut must not find the new folder with empty files
        target.rename(old)
        try:
            new.rename(target)
        except OSError:
            old.rename(target)
            raise
    finally:
        if target.exists():
            shutil.rmtree(work, ignore_errors=True)
            # Left behind by the updater of 0.16.8 and older.
            shutil.rmtree(target.with_suffix(".bak"), ignore_errors=True)


def _apply_update(zip_bytes: bytes, version: str) -> None:
    """Blocking: unpack, check and swap in the files."""
    with tempfile.TemporaryDirectory() as tmp:
        zip_path = Path(tmp) / "release.zip"
        zip_path.write_bytes(zip_bytes)
        repo_root = _extract(zip_path, Path(tmp) / "extracted")
        source = repo_root / "custom_components" / "culiplan"
        if not source.is_dir():
            raise FileNotFoundError("custom_components/culiplan/ not found in the zip")
        _check_download(repo_root, source, version)
        _swap_in(source)


async def _download(hass: HomeAssistant, url: str) -> bytes:
    """Read the release into memory: a few MB, and no disk work in the loop."""
    buffer = bytearray()
    async with async_get_clientsession(hass).get(
        url, timeout=_DOWNLOAD_TIMEOUT, allow_redirects=True
    ) as resp:
        resp.raise_for_status()
        async for chunk in resp.content.iter_chunked(_CHUNK_SIZE):
            buffer.extend(chunk)
    return bytes(buffer)


async def async_perform_update(hass: HomeAssistant, release: LatestRelease) -> None:
    """Put the files of *release* on disk. They are used after a restart.

    Does nothing when they are there already. Raises when the download fails or
    is refused; the installed files are then untouched.
    """
    async with _update_lock:
        if await hass.async_add_executor_job(_already_installed, release.version):
            return
        _LOGGER.info("[culiplan][updater] Downloading %s", release.version)
        try:
            zip_bytes = await _download(hass, release.zipball_url)
            await hass.async_add_executor_job(_apply_update, zip_bytes, release.version)
        except Exception as exc:
            _LOGGER.error("[culiplan][updater] Update failed: %s", exc)
            raise
        _LOGGER.info("[culiplan][updater] %s is installed", release.version)
