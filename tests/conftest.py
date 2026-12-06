# Version: 2026-12-06 - Gemensamma pytest-fixturer med nolltolerans mot utfasningsvarningar
"""Gemensamma pytest-fixturer för enhets- och integrationstester av elnat_effekttoppar."""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Generator
from unittest.mock import patch

import pytest
from homeassistant.util import dt as dt_util

# Stöd både pytest_homeassistant (HA Core) och pytest_homeassistant_custom_component (CI)
if importlib.util.find_spec("pytest_homeassistant_custom_component") is not None:
    pytest_plugins = "pytest_homeassistant_custom_component"
elif importlib.util.find_spec("pytest_homeassistant") is not None:
    pytest_plugins = "pytest_homeassistant"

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


@pytest.fixture(autouse=True)
def restore_default_timezone() -> Generator[None]:
    """Återställer standardtidszonen efter varje test för att förhindra tillståndsläckage."""
    original_tz = dt_util.DEFAULT_TIME_ZONE
    yield
    dt_util.DEFAULT_TIME_ZONE = original_tz


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    enable_custom_integrations: None,
) -> Generator[None]:
    """Aktiverar inläsning av custom_components under samtliga tester."""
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
