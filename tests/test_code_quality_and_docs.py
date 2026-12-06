# Version: 2026-12-06 - Kvalitets-, dokumentations- och kantfallstester för elnat_effekttoppar
"""Verifierar svenska kodkommentarer, versionsstämplar, README, LICENSE, HACS och extra kantfall."""

from __future__ import annotations

import ast
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from freezegun import freeze_time
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.elnat_effekttoppar.const import (
    CONF_ACTIVE_MONTHS,
    CONF_ACTIVE_WEEKDAYS,
    CONF_DAY_END_HOUR,
    CONF_DAY_START_HOUR,
    CONF_EXCLUDE_HOLIDAYS,
    CONF_INTERVAL_MINUTES,
    CONF_NAME,
    CONF_ONE_PEAK_PER_DAY,
    CONF_PEAKS_COUNT,
    CONF_SOURCE_ENTITY,
    DOMAIN,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPONENT_DIR = REPO_ROOT / "custom_components" / "elnat_effekttoppar"
STOCKHOLM_TZ = ZoneInfo("Europe/Stockholm")


def test_python_files_have_version_headers_and_docstrings() -> None:
    """Säkerställer att samtliga .py-filer har versionsstämpel samt docstrings på alla funktioner/klasser."""
    py_files = sorted(COMPONENT_DIR.glob("*.py"))
    assert len(py_files) >= 8

    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        first_line = source.splitlines()[0]
        assert first_line.startswith("# Version: 2026-"), (
            f"{py_file.name} saknar korrekt versionsstämpel högst upp"
        )

        tree = ast.parse(source, filename=str(py_file))
        assert ast.get_docstring(tree), f"Modul-docstring saknas i {py_file.name}"

        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node)
                assert doc and len(doc.strip()) > 5, (
                    f"Docstring saknas på {node.name} i {py_file.name}"
                )


def test_readme_license_manifest_and_hacs_metadata() -> None:
    """Verifierar svensk README med synkad versions-badge, MIT-licens samt manifest/hacs.json."""
    manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert "categories" not in manifest
    assert manifest["domain"] == DOMAIN
    assert manifest["integration_type"] == "device"
    assert "holidays>=0.40" in manifest["requirements"]
    version = manifest["version"]

    hacs = json.loads((REPO_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert "name" in hacs
    assert "homeassistant" in hacs

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert f"version-{version}-blue.svg" in readme
    assert "Växjö Energi" in readme
    assert "Månadens effektmedeltal" in readme
    assert "elnat-effekttoppar-card" in readme

    license_txt = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_txt
    assert "2026" in license_txt
    assert "AlleHj" in license_txt


async def test_multiple_peaks_same_day_when_disabled_and_96_quarter_bars(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Verifierar one_peak_per_day=False samt 96 datapunkter i Dagsvyn vid 15-minutersintervall."""
    dt_util.set_default_time_zone(STOCKHOLM_TZ)
    opts = {
        CONF_SOURCE_ENTITY: "sensor.kvarts_effekt",
        CONF_ACTIVE_MONTHS: [11, 12, 1, 2, 3],
        CONF_ACTIVE_WEEKDAYS: [0, 1, 2, 3, 4],
        CONF_EXCLUDE_HOLIDAYS: True,
        CONF_DAY_START_HOUR: 7,
        CONF_DAY_END_HOUR: 20,
        CONF_PEAKS_COUNT: 3,
        CONF_ONE_PEAK_PER_DAY: False,
        CONF_INTERVAL_MINUTES: "15",
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Kvartsmätning",
        unique_id="sensor.kvarts_effekt",
        data={CONF_NAME: "Kvartsmätning", **opts},
        options=opts,
    )
    hass.states.async_set(
        "sensor.kvarts_effekt",
        "6.0",
        {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.KILO_WATT},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    client = await hass_ws_client(hass)

    with freeze_time("2026-12-02 12:05:00+01:00"):
        coord = entry.runtime_data
        # Tre kvartar samma dag ska alla räknas när one_peak_per_day=False
        coord._finalize_slot(
            datetime(2026, 12, 2, 7, 0, tzinfo=STOCKHOLM_TZ), 15, 2.5
        )  # 10.0 kW
        coord._finalize_slot(
            datetime(2026, 12, 2, 7, 15, tzinfo=STOCKHOLM_TZ), 15, 2.0
        )  # 8.0 kW
        coord._finalize_slot(
            datetime(2026, 12, 2, 7, 30, tzinfo=STOCKHOLM_TZ), 15, 1.5
        )  # 6.0 kW
        coord._recompute_metrics(dt_util.now())

        assert [p["kw"] for p in coord.metrics.monthly_peaks] == [10.0, 8.0, 6.0]
        assert coord.metrics.monthly_average_kw == 8.0

        await client.send_json(
            {
                "id": 1,
                "type": f"{DOMAIN}/get_view_data",
                "entry_id": entry.entry_id,
                "view": "day",
                "target_date": "2026-12-02",
            }
        )
        res = await client.receive_json()
        assert res["success"] is True
        assert len(res["result"]["bars"]) == 96

    assert await hass.config_entries.async_unload(entry.entry_id)
