# Version: 2026-12-06 - Enhets- och integrationstester för tidsintegrering och VEAB-regler
"""Tester för coordinator.py och livscykeln i __init__.py."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from freezegun import freeze_time
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    EVENT_HOMEASSISTANT_STOP,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util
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
    DOMAIN,
)
from custom_components.elnat_effekttoppar.coordinator import (
    ElnatEffekttopparCoordinator,
    parse_power_state_to_kw,
)

STOCKHOLM_TZ = ZoneInfo("Europe/Stockholm")


def _make_entry(
    source_entity: str = "sensor.grid_power",
    interval_minutes: str = "60",
    one_peak_per_day: bool = True,
) -> MockConfigEntry:
    """Skapar ett standardkonfigurerat MockConfigEntry enligt VEAB-profilen."""
    opts = {
        CONF_SOURCE_ENTITY: source_entity,
        CONF_ACTIVE_MONTHS: [11, 12, 1, 2, 3],
        CONF_ACTIVE_WEEKDAYS: [0, 1, 2, 3, 4],
        CONF_EXCLUDE_HOLIDAYS: True,
        CONF_DAY_START_HOUR: 7,
        CONF_DAY_END_HOUR: 20,
        CONF_PEAKS_COUNT: 3,
        CONF_ONE_PEAK_PER_DAY: one_peak_per_day,
        CONF_INTERVAL_MINUTES: interval_minutes,
    }
    return MockConfigEntry(
        domain=DOMAIN,
        title="Effekttoppar",
        unique_id=source_entity,
        data={CONF_NAME: "Effekttoppar", **opts},
        options=opts,
    )


def test_parse_power_state_units_negatives_and_invalid() -> None:
    """Verifierar W/kW/MW-konvertering, klämning av solel-export och ogiltiga värden."""
    assert parse_power_state_to_kw(None) is None
    assert parse_power_state_to_kw(State("sensor.p", STATE_UNAVAILABLE)) is None
    assert parse_power_state_to_kw(State("sensor.p", STATE_UNKNOWN)) is None
    assert parse_power_state_to_kw(State("sensor.p", "not_a_number")) is None
    assert parse_power_state_to_kw(State("sensor.p", "nan")) is None

    # Watt -> kW
    s_w = State("sensor.p", "4500", {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.WATT})
    assert parse_power_state_to_kw(s_w) == 4.5

    # kW -> kW
    s_kw = State("sensor.p", "6.25", {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.KILO_WATT})
    assert parse_power_state_to_kw(s_kw) == 6.25

    # MW -> kW
    s_mw = State("sensor.p", "0.012", {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.MEGA_WATT})
    assert parse_power_state_to_kw(s_mw) == 12.0

    # Negativ effekt (solelexport) kläms till 0.0 kW
    s_neg = State("sensor.p", "-3200", {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.WATT})
    assert parse_power_state_to_kw(s_neg) == 0.0


async def test_integration_w_to_kw_unavailable_and_negative_clamping(
    hass: HomeAssistant,
) -> None:
    """Verifierar exakt tidsintegrering över timgräns, avbrott och solelexport."""
    dt_util.set_default_time_zone(STOCKHOLM_TZ)

    with freeze_time("2026-12-01 07:00:00+01:00") as freezer:
        hass.states.async_set(
            "sensor.grid_power",
            "6000",
            {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.WATT},
        )
        entry = _make_entry()
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        coord: ElnatEffekttopparCoordinator = entry.runtime_data

        # Kl 07:00–07:30: 6000 W (6 kW -> 3.0 kWh)
        freezer.move_to("2026-12-01 07:30:00+01:00")
        hass.states.async_set(
            "sensor.grid_power",
            "4000",
            {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.WATT},
        )
        await hass.async_block_till_done()

        # Kontrollera pågående rullande snitt efter 30 min med 6 kW
        ongoing = coord.get_ongoing_live_slot(dt_util.now())
        assert ongoing == (7, 0, 6.0)

        # Kl 07:30–08:00: 4000 W (4 kW -> 2.0 kWh). Totalt 5.0 kWh -> snitt 5.0 kW!
        freezer.move_to("2026-12-01 08:00:00+01:00")
        await coord._async_on_quarter_tick(dt_util.now())

        slots_day = coord.storage.daily_slots["2026-12-01"]
        assert len(slots_day) == 1
        assert slots_day[0]["hour"] == 7
        assert slots_day[0]["avg_kw"] == 5.0
        assert slots_day[0]["is_valid_tariff"] is True

        # Kl 08:00–08:15: 4 kW (1.0 kWh), sedan unavailable kl 08:15–08:45 (0 kWh),
        # sedan -2000 W export kl 08:45–09:00 (0 kWh). Totalt 1.0 kWh -> 1.0 kW utan spik!
        freezer.move_to("2026-12-01 08:15:00+01:00")
        hass.states.async_set("sensor.grid_power", STATE_UNAVAILABLE)
        await hass.async_block_till_done()

        freezer.move_to("2026-12-01 08:45:00+01:00")
        hass.states.async_set(
            "sensor.grid_power",
            "-2000",
            {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.WATT},
        )
        await hass.async_block_till_done()

        freezer.move_to("2026-12-01 09:00:00+01:00")
        await coord._async_on_quarter_tick(dt_util.now())

        slot_08 = next(
            s for s in coord.storage.daily_slots["2026-12-01"] if s["hour"] == 8
        )
        assert slot_08["avg_kw"] == 1.0
        assert coord.metrics.daily_peak_kw == 5.0

        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_veab_holidays_eves_weekends_nights_and_summer(
    hass: HomeAssistant,
) -> None:
    """Verifierar VEAB-filtret för vinter/sommar, vardag/helg, natt samt röda dagar och aftnar."""
    dt_util.set_default_time_zone(STOCKHOLM_TZ)

    with freeze_time("2026-12-01 12:00:00+01:00"):
        entry = _make_entry()
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coord: ElnatEffekttopparCoordinator = entry.runtime_data

        # Tisdag i december: kl 07:00 och 19:00 giltiga, kl 06:00 och 20:00 ogiltiga (natt)
        assert coord.is_valid_tariff_slot(date(2026, 12, 1), 6) is False
        assert coord.is_valid_tariff_slot(date(2026, 12, 1), 7) is True
        assert coord.is_valid_tariff_slot(date(2026, 12, 1), 19) is True
        assert coord.is_valid_tariff_slot(date(2026, 12, 1), 20) is False

        # Helg (Lördag 5 dec & Söndag 6 dec 2026): ogiltiga trots kl 12:00 i december
        assert coord.is_valid_tariff_slot(date(2026, 12, 5), 12) is False
        assert coord.is_valid_tariff_slot(date(2026, 12, 6), 12) is False

        # Sommarperiod (Tisdag 12 maj 2026 kl 10:00): ogiltig
        assert coord.is_valid_tariff_slot(date(2026, 5, 12), 10) is False

        # Svenska röda dagar på vardagar under vintermånader:
        # Torsdag 1 jan 2026 (Nyårsdagen), Tisdag 6 jan 2026 (Trettondedag jul), Fredag 25 dec 2026 (Juldagen)
        assert coord.is_valid_tariff_slot(date(2026, 1, 1), 10) is False
        assert coord.is_valid_tariff_slot(date(2026, 1, 6), 10) is False
        assert coord.is_valid_tariff_slot(date(2026, 12, 25), 10) is False

        # Helgdagsaftnar på vardagar:
        # Torsdag 24 dec 2026 (Julafton), Torsdag 31 dec 2026 (Nyårsafton), Fredag 19 juni 2026 (Midsommarafton)
        assert coord.is_holiday_or_eve(date(2026, 12, 24)) is True
        assert coord.is_valid_tariff_slot(date(2026, 12, 24), 10) is False
        assert coord.is_holiday_or_eve(date(2026, 12, 31)) is True
        assert coord.is_valid_tariff_slot(date(2026, 12, 31), 10) is False
        assert coord.is_holiday_or_eve(date(2026, 6, 19)) is True

        # Kontrollera svenska orsaksbeskrivningar
        assert "Sommarperiod" in coord.classify_slot_reason(date(2026, 7, 1), 12)
        assert "Helg" in coord.classify_slot_reason(date(2026, 12, 5), 12)
        assert "Helgdag" in coord.classify_slot_reason(date(2026, 12, 24), 12)
        assert "Utanför" in coord.classify_slot_reason(date(2026, 12, 1), 22)
        assert "Giltig" in coord.classify_slot_reason(date(2026, 12, 1), 12)


async def test_one_peak_per_day_top_3_summer_zero_and_options_recalc(
    hass: HomeAssistant,
) -> None:
    """Verifierar max 1 topp per dygn, månadens Topp 3-snitt, sommar=0 samt omräkning via OptionsFlow."""
    dt_util.set_default_time_zone(STOCKHOLM_TZ)

    with freeze_time("2026-12-10 12:00:00+01:00"):
        entry = _make_entry()
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coord: ElnatEffekttopparCoordinator = entry.runtime_data

        # Tisdag 2026-12-01: Två höga vardagstimmar (9.0 kW kl 17 och 8.5 kW kl 18) + natt-topp 11.0 kW kl 02
        coord._finalize_slot(datetime(2026, 12, 1, 2, 0, tzinfo=STOCKHOLM_TZ), 60, 11.0)
        coord._finalize_slot(datetime(2026, 12, 1, 17, 0, tzinfo=STOCKHOLM_TZ), 60, 9.0)
        coord._finalize_slot(datetime(2026, 12, 1, 18, 0, tzinfo=STOCKHOLM_TZ), 60, 8.5)

        # Onsdag 2026-12-02: 6.0 kW kl 08
        coord._finalize_slot(datetime(2026, 12, 2, 8, 0, tzinfo=STOCKHOLM_TZ), 60, 6.0)
        # Torsdag 2026-12-03: 7.5 kW kl 16
        coord._finalize_slot(datetime(2026, 12, 3, 16, 0, tzinfo=STOCKHOLM_TZ), 60, 7.5)
        # Fredag 2026-12-04: 4.0 kW kl 12
        coord._finalize_slot(datetime(2026, 12, 4, 12, 0, tzinfo=STOCKHOLM_TZ), 60, 4.0)
        # Lördag 2026-12-05 (Helg): 12.0 kW kl 14 -> sparas men ignoreras av VEAB!
        coord._finalize_slot(
            datetime(2026, 12, 5, 14, 0, tzinfo=STOCKHOLM_TZ), 60, 12.0
        )

        # Juli 2026 (Sommarperiod): 10.0 kW vardag kl 15 -> snitt ska vara 0.0 kW!
        coord._finalize_slot(datetime(2026, 7, 7, 15, 0, tzinfo=STOCKHOLM_TZ), 60, 10.0)

        coord._recompute_metrics(dt_util.now())

        # Tisdagens 8.5 kW får INTE knuffa ut onsdagens 6.0 kW eftersom one_peak_per_day=True!
        # Topp 3 ska vara: #1 9.0 kW (1 dec), #2 7.5 kW (3 dec), #3 6.0 kW (2 dec) -> snitt 7.5 kW!
        peaks = coord.metrics.monthly_peaks
        assert [p["kw"] for p in peaks] == [9.0, 7.5, 6.0]
        assert coord.metrics.monthly_average_kw == 7.5

        # Sommarmånaden juli rapporterar 0.0 kW i VEAB-snitt men har max_raw_kw = 10.0 kW
        july_summary = coord.get_month_summary(2026, 7)
        assert july_summary["is_active_month"] is False
        assert july_summary["veab_avg_kw"] == 0.0
        assert july_summary["max_raw_kw"] == 10.0

        # Ändra regler i OptionsFlow: tillåt natt (start_hour=0, end_hour=24) -> 11.0 kW på tisdag natt kl 02 blir ny #1!
        new_opts = {
            **entry.options,
            CONF_DAY_START_HOUR: 0,
            CONF_DAY_END_HOUR: 24,
        }
        hass.config_entries.async_update_entry(entry, options=new_opts)
        await hass.async_block_till_done()

        peaks_after = coord.metrics.monthly_peaks
        assert [p["kw"] for p in peaks_after] == [11.0, 7.5, 6.0]
        assert round(coord.metrics.monthly_average_kw, 2) == 8.17


async def test_mid_hour_restart_persistence_and_15_min_interval(
    hass: HomeAssistant,
) -> None:
    """Verifierar att omstart mitt i en timme bevarar energi utan spikar samt 15-minutersläge."""
    dt_util.set_default_time_zone(STOCKHOLM_TZ)

    with freeze_time("2026-12-08 17:00:00+01:00") as freezer:
        hass.states.async_set(
            "sensor.grid_power",
            "8.0",
            {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.KILO_WATT},
        )
        entry = _make_entry()
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        # Kör 30 min på 8.0 kW (= 4.0 kWh) och simulera HA-stopp kl 17:30
        freezer.move_to("2026-12-08 17:30:00+01:00")
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(entry.entry_id)

        # Starta om HA 15 minuter senare (kl 17:45) med 4.0 kW under sista kvarten (17:45–18:00 = 1.0 kWh)
        # Mellan 17:30 och 17:45 var HA avstängt -> ingen falsk extrapolering (totalt 4.0 + 1.0 = 5.0 kWh -> 5.0 kW!)
        freezer.move_to("2026-12-08 17:45:00+01:00")
        hass.states.async_set(
            "sensor.grid_power",
            "4.0",
            {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.KILO_WATT},
        )
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        freezer.move_to("2026-12-08 18:00:00+01:00")
        coord = entry.runtime_data
        await coord._async_on_quarter_tick(dt_util.now())

        slot_17 = next(
            s for s in coord.storage.daily_slots["2026-12-08"] if s["hour"] == 17
        )
        assert slot_17["avg_kw"] == 5.0

    # Testa även 15-minutersintervall separat
    with freeze_time("2026-12-09 10:00:00+01:00") as freezer2:
        hass.states.async_set(
            "sensor.grid_15m",
            "12.0",
            {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.KILO_WATT},
        )
        entry_15 = _make_entry(source_entity="sensor.grid_15m", interval_minutes="15")
        entry_15.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry_15.entry_id)
        await hass.async_block_till_done()

        freezer2.move_to("2026-12-09 10:15:00+01:00")
        coord_15 = entry_15.runtime_data
        await coord_15._async_on_quarter_tick(dt_util.now())

        slots_15 = coord_15.storage.daily_slots["2026-12-09"]
        assert len(slots_15) == 1
        assert slots_15[0]["interval_minutes"] == 15
        assert slots_15[0]["avg_kw"] == 12.0
        assert coord_15.metrics.daily_peak_window == "10:00–10:15"
