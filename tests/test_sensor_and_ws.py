# Version: 2026-12-06 - Tester för de 7 effektsensorerna och WebSocket-API:t
"""Enhets- och integrationstester för sensor.py och websocket_api.py."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from freezegun import freeze_time
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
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

STOCKHOLM_TZ = ZoneInfo("Europe/Stockholm")


def _create_entry() -> MockConfigEntry:
    """Skapar ett MockConfigEntry för sensor- och WebSocket-tester."""
    opts = {
        CONF_SOURCE_ENTITY: "sensor.hus_effekt",
        CONF_ACTIVE_MONTHS: [11, 12, 1, 2, 3],
        CONF_ACTIVE_WEEKDAYS: [0, 1, 2, 3, 4],
        CONF_EXCLUDE_HOLIDAYS: True,
        CONF_DAY_START_HOUR: 7,
        CONF_DAY_END_HOUR: 20,
        CONF_PEAKS_COUNT: 3,
        CONF_ONE_PEAK_PER_DAY: True,
        CONF_INTERVAL_MINUTES: "60",
    }
    return MockConfigEntry(
        domain=DOMAIN,
        title="Effekttoppar",
        unique_id="sensor.hus_effekt",
        data={CONF_NAME: "Effekttoppar", **opts},
        options=opts,
    )


async def test_all_seven_sensors_and_attributes(hass: HomeAssistant) -> None:
    """Verifierar alla 7 sensorer, enheter, DeviceInfo och extra_state_attributes."""
    dt_util.set_default_time_zone(STOCKHOLM_TZ)

    with freeze_time("2026-12-04 19:00:00+01:00"):
        hass.states.async_set(
            "sensor.hus_effekt",
            "5.5",
            {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.KILO_WATT},
        )
        entry = _create_entry()
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        ent_reg = er.async_get(hass)
        entries_for_cfg = er.async_entries_for_config_entry(ent_reg, entry.entry_id)
        assert len(entries_for_cfg) == 7

        by_unique: dict[str, str] = {
            e.unique_id.replace(f"{entry.entry_id}_", ""): e.entity_id
            for e in entries_for_cfg
        }
        expected_keys = {
            "monthly_average",
            "monthly_peak_1",
            "monthly_peak_2",
            "monthly_peak_3",
            "daily_peak",
            "weekly_peak",
            "previous_month_average",
        }
        assert set(by_unique.keys()) == expected_keys

        # Kontrollera tomma startvärden innan toppar registrerats
        p1_empty = hass.states.get(by_unique["monthly_peak_1"])
        assert p1_empty is not None and float(p1_empty.state) == 0.0
        assert p1_empty.attributes["date"] is None

        # Populera data i november (föregående månad) och innevarande vecka i december
        coord = entry.runtime_data
        coord._finalize_slot(
            datetime(2026, 11, 10, 17, 0, tzinfo=STOCKHOLM_TZ), 60, 6.0
        )
        coord._finalize_slot(
            datetime(2026, 11, 12, 18, 0, tzinfo=STOCKHOLM_TZ), 60, 8.0
        )

        # Tisdag 1 dec: natt 10.0 kW + vardag 7.0 kW
        coord._finalize_slot(datetime(2026, 12, 1, 2, 0, tzinfo=STOCKHOLM_TZ), 60, 10.0)
        coord._finalize_slot(datetime(2026, 12, 1, 17, 0, tzinfo=STOCKHOLM_TZ), 60, 7.0)
        # Torsdag 3 dec: vardag 5.0 kW
        coord._finalize_slot(datetime(2026, 12, 3, 8, 0, tzinfo=STOCKHOLM_TZ), 60, 5.0)
        # Fredag 4 dec (idag): natt 9.2 kW + vardag 6.0 kW
        coord._finalize_slot(datetime(2026, 12, 4, 3, 0, tzinfo=STOCKHOLM_TZ), 60, 9.2)
        coord._finalize_slot(datetime(2026, 12, 4, 16, 0, tzinfo=STOCKHOLM_TZ), 60, 6.0)

        coord._recompute_metrics(dt_util.now())
        coord._notify_listeners()
        await hass.async_block_till_done()

        # 1. Månadens effektmedeltal: snitt av (7.0, 6.0, 5.0) = 6.0 kW
        s_avg = hass.states.get(by_unique["monthly_average"])
        assert s_avg is not None
        assert float(s_avg.state) == 6.0
        assert s_avg.attributes["unit_of_measurement"] == UnitOfPower.KILO_WATT
        assert s_avg.attributes["active_month"] is True
        assert s_avg.attributes["recorded_peaks_count"] == 3

        # 2-4. Månadstopp #1, #2, #3
        p1 = hass.states.get(by_unique["monthly_peak_1"])
        p2 = hass.states.get(by_unique["monthly_peak_2"])
        p3 = hass.states.get(by_unique["monthly_peak_3"])
        assert p1 is not None and float(p1.state) == 7.0
        assert p1.attributes["date"] == "2026-12-01"
        assert p1.attributes["time_window"] == "17:00–18:00"
        assert p1.attributes["weekday_name"] == "Tisdag"
        assert p2 is not None and float(p2.state) == 6.0
        assert p3 is not None and float(p3.state) == 5.0

        # 5. Dagens effekttopp (Fredag 4 dec): giltig 6.0 kW, rå natt-topp 9.2 kW
        s_day = hass.states.get(by_unique["daily_peak"])
        assert s_day is not None
        assert float(s_day.state) == 6.0
        assert s_day.attributes["raw_daily_max_kw"] == 9.2
        assert s_day.attributes["raw_daily_max_window"] == "03:00–04:00"

        # 6. Veckans effekttopp: giltig 7.0 kW (1 dec), rå 10.0 kW (1 dec)
        s_week = hass.states.get(by_unique["weekly_peak"])
        assert s_week is not None
        assert float(s_week.state) == 7.0
        assert s_week.attributes["date"] == "2026-12-01"
        assert s_week.attributes["raw_weekly_max_kw"] == 10.0

        # 7. Föregående månads medeltal (2026-11): snitt av (8.0, 6.0) = 7.0 kW
        s_prev = hass.states.get(by_unique["previous_month_average"])
        assert s_prev is not None
        assert float(s_prev.state) == 7.0
        assert s_prev.attributes["month"] == "2026-11"
        assert len(s_prev.attributes["peaks"]) == 2

        assert await hass.config_entries.async_unload(entry.entry_id)


async def test_websocket_views_day_week_month_year_and_errors(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
) -> None:
    """Verifierar WebSocket-API:t för list_entries samt day, week, month, year och felkoder."""
    dt_util.set_default_time_zone(STOCKHOLM_TZ)

    hass.states.async_set(
        "sensor.hus_effekt",
        "4.8",
        {ATTR_UNIT_OF_MEASUREMENT: UnitOfPower.KILO_WATT},
    )
    entry = _create_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Anslut autentiserad WebSocket-klient innan tiden fryses
    client = await hass_ws_client(hass)

    with freeze_time("2026-12-04 17:30:00+01:00"):
        coord = entry.runtime_data
        # Tisdag 1 dec: nattladdning 9.5 kW kl 02 + vardagstopp 6.8 kW kl 17
        coord._finalize_slot(datetime(2026, 12, 1, 2, 0, tzinfo=STOCKHOLM_TZ), 60, 9.5)
        coord._finalize_slot(datetime(2026, 12, 1, 17, 0, tzinfo=STOCKHOLM_TZ), 60, 6.8)
        # Juli 2026 (sommar): 7.2 kW
        coord._finalize_slot(datetime(2026, 7, 15, 14, 0, tzinfo=STOCKHOLM_TZ), 60, 7.2)

        # 1. list_entries
        await client.send_json({"id": 1, "type": f"{DOMAIN}/list_entries"})
        res_list = await client.receive_json()
        assert res_list["success"] is True
        assert len(res_list["result"]["entries"]) == 1
        assert res_list["result"]["entries"][0]["entry_id"] == entry.entry_id

        # 2. day-vy (utan explicit entry_id -> väljer första automatiskt)
        await client.send_json(
            {
                "id": 2,
                "type": f"{DOMAIN}/get_view_data",
                "view": "day",
                "target_date": "2026-12-01",
            }
        )
        res_day = await client.receive_json()
        assert res_day["success"] is True
        bars_day = res_day["result"]["bars"]
        assert len(bars_day) == 24
        assert bars_day[2]["status"] == "inactive_gray"
        assert bars_day[2]["kw"] == 9.5
        assert bars_day[17]["status"] == "day_peak"
        assert bars_day[17]["month_rank"] == 1

        # 3. week-vy (kontrollera natt-skuggstapel has_higher_night_peak på tisdag 1 dec!)
        await client.send_json(
            {
                "id": 3,
                "type": f"{DOMAIN}/get_view_data",
                "entry_id": entry.entry_id,
                "view": "week",
                "target_date": "2026-12-04",
            }
        )
        res_week = await client.receive_json()
        assert res_week["success"] is True
        bars_week = res_week["result"]["bars"]
        assert len(bars_week) == 7
        tuesday_bar = bars_week[1]  # Mån=0, Tis=1 (2026-12-01)
        assert tuesday_bar["valid_kw"] == 6.8
        assert tuesday_bar["raw_kw"] == 9.5
        assert tuesday_bar["has_higher_night_peak"] is True
        assert tuesday_bar["status"] == "top_peak"
        assert tuesday_bar["month_rank"] == 1

        # 4. month-vy (december har 31 dagar)
        await client.send_json(
            {
                "id": 4,
                "type": f"{DOMAIN}/get_view_data",
                "view": "month",
                "target_date": "2026-12-04",
            }
        )
        res_month = await client.receive_json()
        assert res_month["success"] is True
        assert len(res_month["result"]["bars"]) == 31
        assert res_month["result"]["monthly_average_kw"] == 6.8

        # 5. year-vy (12 månader: juli ska vara inaktiv sommar med veab_avg_kw=0.0 och max_raw_kw=7.2)
        await client.send_json(
            {
                "id": 5,
                "type": f"{DOMAIN}/get_view_data",
                "view": "year",
                "target_date": "2026-12-04",
            }
        )
        res_year = await client.receive_json()
        assert res_year["success"] is True
        bars_year = res_year["result"]["bars"]
        assert len(bars_year) == 12
        july_bar = bars_year[6]
        assert july_bar["is_active_month"] is False
        assert july_bar["veab_avg_kw"] == 0.0
        assert july_bar["max_raw_kw"] == 7.2
        assert july_bar["status"] == "inactive_gray"

        # 6. Felhantering: ogiltigt datum & okänt entry_id
        await client.send_json(
            {
                "id": 6,
                "type": f"{DOMAIN}/get_view_data",
                "view": "day",
                "target_date": "not-a-date",
            }
        )
        res_bad_date = await client.receive_json()
        assert res_bad_date["success"] is False
        assert res_bad_date["error"]["code"] == "invalid_date"

        await client.send_json(
            {
                "id": 7,
                "type": f"{DOMAIN}/get_view_data",
                "entry_id": "missing_entry",
                "view": "day",
            }
        )
        res_not_found = await client.receive_json()
        assert res_not_found["success"] is False
        assert res_not_found["error"]["code"] == "not_found"

    assert await hass.config_entries.async_unload(entry.entry_id)
