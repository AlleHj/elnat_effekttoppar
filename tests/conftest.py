# Version: 2026-12-06 - Gemensamma pytest-fixturer kompatibla med både ha-venv och .venv/CI
"""Gemensamma pytest-fixturer för enhets- och integrationstester av elnat_effekttoppar."""

from __future__ import annotations

import logging
from collections.abc import Generator
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.util import dt as dt_util

from tests.helpers import HAS_PHA, HAS_PHCC

REPO_ROOT = Path(__file__).resolve().parents[1]

pytest_plugins: str = (
    "pytest_homeassistant_custom_component" if HAS_PHCC else "pytest_homeassistant"
)

DEPRECATION_MARKERS: tuple[str, ...] = (
    "Detected that custom integration",
    "deprecated",
)


def pytest_configure(config: pytest.Config) -> None:
    """Filtrerar bort känt tredjepartsbrus i externa bibliotek utan att röra pytest.ini."""
    config.addinivalue_line(
        "filterwarnings",
        "ignore::DeprecationWarning:homeassistant.*",
    )
    config.addinivalue_line(
        "filterwarnings",
        "ignore:It is recommended to use web\\.(AppKey|RequestKey) instances for keys:UserWarning:homeassistant.*",
    )


if HAS_PHA and not HAS_PHCC:

    @pytest.fixture
    def hass_config_dir(tmp_path: Path) -> str:
        """Pekar HA Cores testkatalog på en isolerad temp-mapp med custom_components symlänkad."""
        (tmp_path / "custom_components").symlink_to(
            REPO_ROOT / "custom_components", target_is_directory=True
        )
        return str(tmp_path)


@pytest.fixture(autouse=True)
def restore_default_timezone() -> Generator[None]:
    """Återställer standardtidszonen efter varje test för att förhindra tillståndsläckage."""
    original_tz = dt_util.DEFAULT_TIME_ZONE
    yield
    dt_util.DEFAULT_TIME_ZONE = original_tz


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    request: pytest.FixtureRequest,
) -> Generator[None]:
    """Aktiverar custom_components automatiskt i alla tester som använder hass-fixturen."""
    if "hass" in request.fixturenames:
        request.getfixturevalue("enable_custom_integrations")
    yield


@pytest.fixture(autouse=True)
def skip_persistent_notifications() -> Generator[None]:
    """Förhindrar skapande av persistent_notification under enhetstester."""
    with (
        patch("homeassistant.components.persistent_notification.async_create"),
        patch("homeassistant.components.persistent_notification.async_dismiss"),
    ):
        yield


@pytest.fixture(autouse=True)
def fail_on_deprecations_and_errors(
    caplog: pytest.LogCaptureFixture,
) -> Generator[None]:
    """Underkänner testet vid utfasningsvarningar eller oväntade ERROR-loggar från komponenten."""
    yield
    bad_records: list[str] = []
    for record in caplog.records:
        msg = record.getMessage()
        is_component_log = (
            "elnat_effekttoppar" in record.name
            or "elnat_effekttoppar" in msg
            or record.name.startswith("homeassistant.helpers.frame")
            or record.name.startswith("homeassistant.helpers.deprecation")
        )
        if (
            is_component_log
            and record.levelno >= logging.WARNING
            and any(marker.lower() in msg.lower() for marker in DEPRECATION_MARKERS)
        ):
            bad_records.append(f"DEPRECATION ({record.name}): {msg}")
        if "elnat_effekttoppar" in record.name and record.levelno >= logging.ERROR:
            bad_records.append(f"ERROR ({record.name}): {msg}")

    assert not bad_records, f"Otillåtna loggmeddelanden upptäcktes: {bad_records}"
