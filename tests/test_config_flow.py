# Version: 2026-12-06 - Tester för ConfigFlow och OptionsFlow i elnat_effekttoppar
"""Enhets- och integrationstester för konfigurationsflödet."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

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
    DEFAULT_ACTIVE_MONTHS,
    DEFAULT_ACTIVE_WEEKDAYS,
    DOMAIN,
)


async def test_config_flow_veab_defaults_and_duplicate_abort(
    hass: HomeAssistant,
) -> None:
    """Verifierar skapande av instans med VEAB-standardvärden samt dubblettskydd."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Villa Effekttoppar",
            CONF_SOURCE_ENTITY: "sensor.hus_effekt_w",
            CONF_ACTIVE_MONTHS: ["11", "12", "1", "2", "3"],
            CONF_ACTIVE_WEEKDAYS: ["0", "1", "2", "3", "4"],
            CONF_EXCLUDE_HOLIDAYS: True,
            CONF_DAY_START_HOUR: 7,
            CONF_DAY_END_HOUR: 20,
            CONF_PEAKS_COUNT: 3,
            CONF_ONE_PEAK_PER_DAY: True,
            CONF_INTERVAL_MINUTES: "60",
        },
    )
    await hass.async_block_till_done()

    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["title"] == "Villa Effekttoppar"
    assert result2["options"][CONF_SOURCE_ENTITY] == "sensor.hus_effekt_w"
    assert result2["options"][CONF_ACTIVE_MONTHS] == DEFAULT_ACTIVE_MONTHS
    assert result2["options"][CONF_ACTIVE_WEEKDAYS] == DEFAULT_ACTIVE_WEEKDAYS
    assert result2["options"][CONF_DAY_START_HOUR] == 7
    assert result2["options"][CONF_DAY_END_HOUR] == 20
    assert result2["options"][CONF_PEAKS_COUNT] == 3
    assert result2["options"][CONF_INTERVAL_MINUTES] == "60"

    # Försök konfigurera samma källsensor igen -> ska avbrytas med already_configured
    dup_init = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    dup_res = await hass.config_entries.flow.async_configure(
        dup_init["flow_id"],
        {
            CONF_NAME: "Dubblett",
            CONF_SOURCE_ENTITY: "sensor.hus_effekt_w",
            CONF_ACTIVE_MONTHS: ["11", "12", "1", "2", "3"],
            CONF_ACTIVE_WEEKDAYS: ["0", "1", "2", "3", "4"],
            CONF_EXCLUDE_HOLIDAYS: True,
            CONF_DAY_START_HOUR: 7,
            CONF_DAY_END_HOUR: 20,
            CONF_PEAKS_COUNT: 3,
            CONF_ONE_PEAK_PER_DAY: True,
            CONF_INTERVAL_MINUTES: "60",
        },
    )
    assert dup_res["type"] is FlowResultType.ABORT
    assert dup_res["reason"] == "already_configured"


async def test_config_flow_invalid_hour_range(hass: HomeAssistant) -> None:
    """Verifierar att ogiltigt tidsfönster (start >= slut) ger felmeddelande i UI."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    invalid = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Effekttoppar",
            CONF_SOURCE_ENTITY: "sensor.grid_power",
            CONF_ACTIVE_MONTHS: ["11", "12", "1", "2", "3"],
            CONF_ACTIVE_WEEKDAYS: ["0", "1", "2", "3", "4"],
            CONF_EXCLUDE_HOLIDAYS: True,
            CONF_DAY_START_HOUR: 20,
            CONF_DAY_END_HOUR: 7,
            CONF_PEAKS_COUNT: 3,
            CONF_ONE_PEAK_PER_DAY: True,
            CONF_INTERVAL_MINUTES: "60",
        },
    )
    assert invalid["type"] is FlowResultType.FORM
    assert invalid["errors"] == {"base": "invalid_hour_range"}


async def test_options_flow_update_and_validation(hass: HomeAssistant) -> None:
    """Verifierar OptionsFlow både för valideringsfel och lyckad uppdatering."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Effekttoppar",
        unique_id="sensor.grid_power",
        data={
            CONF_NAME: "Effekttoppar",
            CONF_SOURCE_ENTITY: "sensor.grid_power",
            CONF_ACTIVE_MONTHS: [11, 12, 1, 2, 3],
            CONF_ACTIVE_WEEKDAYS: [0, 1, 2, 3, 4],
            CONF_EXCLUDE_HOLIDAYS: True,
            CONF_DAY_START_HOUR: 7,
            CONF_DAY_END_HOUR: 20,
            CONF_PEAKS_COUNT: 3,
            CONF_ONE_PEAK_PER_DAY: True,
            CONF_INTERVAL_MINUTES: "60",
        },
        options={
            CONF_SOURCE_ENTITY: "sensor.grid_power",
            CONF_ACTIVE_MONTHS: [11, 12, 1, 2, 3],
            CONF_ACTIVE_WEEKDAYS: [0, 1, 2, 3, 4],
            CONF_EXCLUDE_HOLIDAYS: True,
            CONF_DAY_START_HOUR: 7,
            CONF_DAY_END_HOUR: 20,
            CONF_PEAKS_COUNT: 3,
            CONF_ONE_PEAK_PER_DAY: True,
            CONF_INTERVAL_MINUTES: "60",
        },
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    opt_init = await hass.config_entries.options.async_init(entry.entry_id)
    assert opt_init["type"] is FlowResultType.FORM
    assert opt_init["step_id"] == "init"

    # Testa ogiltigt timintervall i OptionsFlow
    opt_bad = await hass.config_entries.options.async_configure(
        opt_init["flow_id"],
        {
            CONF_SOURCE_ENTITY: "sensor.grid_power",
            CONF_ACTIVE_MONTHS: ["11", "12", "1", "2", "3"],
            CONF_ACTIVE_WEEKDAYS: ["0", "1", "2", "3", "4"],
            CONF_EXCLUDE_HOLIDAYS: True,
            CONF_DAY_START_HOUR: 18,
            CONF_DAY_END_HOUR: 18,
            CONF_PEAKS_COUNT: 3,
            CONF_ONE_PEAK_PER_DAY: True,
            CONF_INTERVAL_MINUTES: "60",
        },
    )
    assert opt_bad["type"] is FlowResultType.FORM
    assert opt_bad["errors"] == {"base": "invalid_hour_range"}

    # Testa giltig ändring (t.ex. 15 min intervall och 5 toppar samt ny källsensor)
    opt_ok = await hass.config_entries.options.async_configure(
        opt_bad["flow_id"],
        {
            CONF_SOURCE_ENTITY: "sensor.ny_effekt",
            CONF_ACTIVE_MONTHS: ["12", "1", "2"],
            CONF_ACTIVE_WEEKDAYS: ["0", "1", "2", "3", "4"],
            CONF_EXCLUDE_HOLIDAYS: False,
            CONF_DAY_START_HOUR: 6,
            CONF_DAY_END_HOUR: 22,
            CONF_PEAKS_COUNT: 5,
            CONF_ONE_PEAK_PER_DAY: False,
            CONF_INTERVAL_MINUTES: "15",
        },
    )
    assert opt_ok["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_INTERVAL_MINUTES] == "15"
    assert entry.options[CONF_PEAKS_COUNT] == 5
    assert entry.options[CONF_ONE_PEAK_PER_DAY] is False
    assert entry.options[CONF_ACTIVE_MONTHS] == [12, 1, 2]
    assert entry.unique_id == "sensor.ny_effekt"
