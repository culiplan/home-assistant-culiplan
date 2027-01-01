"""Tests for the self-updater (custom_components/culiplan/updater.py).

The self-updater is Vincent's primary install/update path (no HACS on his
HAOS), so this suite pins the network → extract → swap → rollback shape
and verifies the zip-slip guard.
"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.culiplan import updater
from custom_components.culiplan.updater import (
    LatestRelease,
    async_check_latest,
    async_perform_update,
    is_newer,
)


# ─── is_newer ─────────────────────────────────────────────────────────────────


class TestIsNewer:
    @pytest.mark.parametrize(
        "latest,current,expected",
        [
            ("0.13.0", "0.12.0", True),
            ("0.12.1", "0.12.0", True),
            ("1.0.0", "0.99.9", True),
            ("0.12.0", "0.12.0", False),
            ("0.12.0", "0.13.0", False),
        ],
    )
    def test_comparisons(self, latest, current, expected):
        assert is_newer(latest, current) is expected

    def test_garbage_inputs_dont_raise(self):
        # Should fall back to string comparison rather than crash.
        assert isinstance(is_newer("abc.def", "ghi.jkl"), bool)

    def test_pre_release_suffix_does_not_crash(self):
        """Mixed int/str segments fall back to string comparison."""
        # Exact ordering is unspecified for pre-releases — just that it
        # returns a bool without raising.
        assert isinstance(is_newer("0.13.0", "0.13.0-beta"), bool)


# ─── async_check_latest ──────────────────────────────────────────────────────


def _make_session(
    payload: dict | None, status: int = 200, raise_exc: Exception | None = None
):
    """Return a session whose .get() yields a context manager exposing
    `status` and `json()`.
    """
    resp = MagicMock()
    resp.status = status
    resp.json = AsyncMock(return_value=payload)
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    session = MagicMock()
    if raise_exc is not None:
        session.get = MagicMock(side_effect=raise_exc)
    else:
        session.get = MagicMock(return_value=resp)
    return session


class TestAsyncCheckLatest:
    @pytest.mark.asyncio
    async def test_happy_path_returns_release(self):
        session = _make_session(
            {
                "tag_name": "v0.13.0",
                "html_url": "https://github.com/x/x/releases/v0.13.0",
                "body": "Test release notes",
                "zipball_url": "https://example.test/v0.13.0.zip",
            }
        )
        with patch(
            "custom_components.culiplan.updater.async_get_clientsession",
            return_value=session,
        ):
            release = await async_check_latest(MagicMock())

        assert isinstance(release, LatestRelease)
        assert release.version == "0.13.0"
        assert release.notes == "Test release notes"
        assert release.zipball_url == "https://example.test/v0.13.0.zip"

    @pytest.mark.asyncio
    async def test_strips_leading_v_from_tag(self):
        session = _make_session(
            {
                "tag_name": "v0.13.0",
                "zipball_url": "z",
                "html_url": "h",
                "body": "",
            }
        )
        with patch(
            "custom_components.culiplan.updater.async_get_clientsession",
            return_value=session,
        ):
            release = await async_check_latest(MagicMock())
        assert release.version == "0.13.0"

    @pytest.mark.asyncio
    async def test_http_error_returns_none(self):
        session = _make_session(None, status=503)
        with patch(
            "custom_components.culiplan.updater.async_get_clientsession",
            return_value=session,
        ):
            assert await async_check_latest(MagicMock()) is None

    @pytest.mark.asyncio
    async def test_network_error_returns_none(self):
        session = _make_session(None, raise_exc=ConnectionError("boom"))
        with patch(
            "custom_components.culiplan.updater.async_get_clientsession",
            return_value=session,
        ):
            assert await async_check_latest(MagicMock()) is None

    @pytest.mark.asyncio
    async def test_missing_fields_returns_none(self):
        session = _make_session({"tag_name": "v0.13.0"})  # no zipball_url
        with patch(
            "custom_components.culiplan.updater.async_get_clientsession",
            return_value=session,
        ):
            assert await async_check_latest(MagicMock()) is None


# ─── async_perform_update ────────────────────────────────────────────────────


@pytest.fixture
def install(tmp_path):
    """An installed 0.1.0, and a way to install a made-up release over it."""
    live = tmp_path / "custom_components" / "culiplan"
    live.mkdir(parents=True)
    (live / "manifest.json").write_text('{"version": "0.1.0"}')
    (live / "old.txt").write_text("old")
    downloads: list[str] = []

    async def run(
        version="9.9.9", *, inside=None, files=None, hacs=None, raw=None, times=1
    ):
        repo = {
            "custom_components/culiplan/manifest.json": json.dumps(
                {"version": inside or version}
            ),
            "custom_components/culiplan/__init__.py": "OK = 1\n",
            "hacs.json": json.dumps(hacs or {}),
            **(files or {}),
        }
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zf:
            for name, text in (raw if raw is not None else repo).items():
                zf.writestr(name if raw is not None else f"repo-abc/{name}", text)

        async def download(_hass, url):
            downloads.append(url)
            await asyncio.sleep(0)
            return buffer.getvalue()

        async def executor(fn, *args):
            return await asyncio.to_thread(fn, *args)

        hass = MagicMock(async_add_executor_job=executor)
        with (
            patch.object(updater, "_target_dir", lambda: live),
            patch.object(updater, "_download", download),
        ):
            release = LatestRelease(version, "", "", "https://example.test/r.zip")
            await asyncio.gather(
                *(async_perform_update(hass, release) for _ in range(times))
            )

    run.live, run.downloads = live, downloads
    return run


def _intact(live: Path) -> bool:
    """The old version is complete and nothing is left next to it."""
    return (live / "old.txt").exists() and [p.name for p in live.parent.iterdir()] == [
        "culiplan"
    ]


async def test_new_files_replace_the_old_ones(install):
    (install.live.with_suffix(".bak")).mkdir()  # left by an older updater
    await install()
    assert json.loads((install.live / "manifest.json").read_text()) == {
        "version": "9.9.9"
    }
    assert not (install.live / "old.txt").exists()
    assert [p.name for p in install.live.parent.iterdir()] == ["culiplan"]


async def test_two_accounts_install_once(install):
    await install(times=2)
    assert len(install.downloads) == 1
    assert (install.live / "__init__.py").exists()


async def test_an_older_release_does_not_replace_a_newer_one(install):
    await install("0.0.9")
    assert install.downloads == []


@pytest.mark.parametrize(
    "release",
    [
        {"inside": "9.9.8"},  # would install again after every restart
        {"hacs": {"homeassistant": "2099.1.0"}},
        {"files": {"custom_components/culiplan/api.py": "def broken(:\n"}},
        {"raw": {"../../../evil": "x"}},
        {"raw": {}},
        {"raw": {"repo/README.md": "x"}},
    ],
)
async def test_a_bad_release_is_refused(install, release):
    with pytest.raises((ValueError, SyntaxError, FileNotFoundError)):
        await install(**release)
    assert _intact(install.live)


@pytest.mark.parametrize("step", ["copytree", "rename"])
async def test_a_failed_swap_leaves_the_old_version(install, step):
    if step == "copytree":
        broken = patch.object(updater.shutil, "copytree", side_effect=OSError("full"))
    else:
        rename = Path.rename

        def second_rename_fails(self, target):
            if self.name == "new":
                raise OSError("busy")
            return rename(self, target)

        broken = patch.object(Path, "rename", second_rename_fails)
    with broken, pytest.raises(OSError):
        await install()
    assert _intact(install.live)


async def test_unfinished_work_is_cleared(install):
    work = install.live.parent / ".culiplan_update"
    work.mkdir()
    (work / "new").mkdir()
    await install()
    assert not work.exists()


async def test_a_failed_download_is_reported():
    resp = MagicMock()
    resp.raise_for_status = MagicMock(side_effect=RuntimeError("HTTP 502"))
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=False)
    session = MagicMock(get=MagicMock(return_value=resp))
    hass = MagicMock(async_add_executor_job=AsyncMock(return_value=False))
    with patch.object(updater, "async_get_clientsession", return_value=session):
        with pytest.raises(RuntimeError):
            await async_perform_update(hass, LatestRelease("9.9.9", "", "", "u"))
