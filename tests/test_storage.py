# Version: 2026-12-06 - Enhetstester för datamodeller och persistent lagring
"""Tester för models.py och storage.py i elnat_effekttoppar."""

from __future__ import annotations

from datetime import date

from homeassistant.core import HomeAssistant

from custom_components.elnat_effekttoppar.models import (
    ActiveAccumulator,
    format_time_window,
)
from custom_components.elnat_effekttoppar.storage import EffekttopparStorage


def test_format_time_window() -> None:
    """Verifierar formatering av både 60-minuters och 15-minuters tidsfönster."""
    assert format_time_window(7, 0, 60) == "07:00–08:00"
    assert format_time_window(17, 15, 15) == "17:15–17:30"
    assert format_time_window(23, 0, 60) == "23:00–24:00"


def test_accumulator_roundtrip_and_defensive_parsing() -> None:
    """Verifierar serialisering och defensiv deserialisering av ActiveAccumulator."""
    acc = ActiveAccumulator(
        slot_start_iso="2026-12-01T17:00:00+01:00",
        interval_minutes=60,
        accumulated_kwh=3.4567891,
        elapsed_seconds=1800.0,
        last_sample_ts_iso="2026-12-01T17:30:00+01:00",
        last_power_kw=6.9135782,
    )
    as_dict = acc.to_dict()
    restored = ActiveAccumulator.from_dict(as_dict)
    assert restored.slot_start_iso == "2026-12-01T17:00:00+01:00"
    assert restored.interval_minutes == 60
    assert restored.accumulated_kwh == 3.456789
    assert restored.elapsed_seconds == 1800.0
    assert restored.last_power_kw == 6.913578

    # Defensiv hantering av skadad/ogiltig data
    fallback = ActiveAccumulator.from_dict(
        {"slot_start_iso": 123, "last_power_kw": "bad"}
    )
    assert fallback.slot_start_iso is None
    assert fallback.last_power_kw is None
    assert fallback.interval_minutes == 60


async def test_storage_save_load_upsert_and_prune(hass: HomeAssistant) -> None:
    """Verifierar sparning, laddning, uppdatering av slots samt 400d/36m gallring."""
    storage = EffekttopparStorage(hass, "entry_test_1")
    await storage.async_load()
    assert storage.daily_slots == {}

    # Upsert och uppdatering av befintlig timme samt sortering
    storage.upsert_slot(
        "2026-12-02",
        {
            "hour": 18,
            "minute": 0,
            "interval_minutes": 60,
            "avg_kw": 5.2,
            "is_valid_tariff": True,
        },
    )
    storage.upsert_slot(
        "2026-12-02",
        {
            "hour": 7,
            "minute": 0,
            "interval_minutes": 60,
            "avg_kw": 4.1,
            "is_valid_tariff": True,
        },
    )
    storage.upsert_slot(
        "2026-12-02",
        {
            "hour": 18,
            "minute": 0,
            "interval_minutes": 60,
            "avg_kw": 6.8,
            "is_valid_tariff": True,
        },
    )
    assert [s["hour"] for s in storage.daily_slots["2026-12-02"]] == [7, 18]
    assert storage.daily_slots["2026-12-02"][1]["avg_kw"] == 6.8

    # Lägg till gammal post (>400 dagar) och gammal månad (>36 månader) för gallringstest
    storage.upsert_slot(
        "2025-01-01",
        {
            "hour": 10,
            "minute": 0,
            "interval_minutes": 60,
            "avg_kw": 3.0,
            "is_valid_tariff": True,
        },
    )
    storage.monthly_summaries["2022-11"] = {
        "month": "2022-11",
        "veab_avg_kw": 5.0,
        "top_peaks": [],
        "max_raw_kw": 5.0,
        "is_active_month": True,
    }
    storage.monthly_summaries["2026-11"] = {
        "month": "2026-11",
        "veab_avg_kw": 6.2,
        "top_peaks": [
            {
                "rank": 1,
                "date": "2026-11-10",
                "hour": 17,
                "minute": 0,
                "interval_minutes": 60,
                "time_window": "17:00–18:00",
                "weekday_name": "Tisdag",
                "weekday_short": "Tis",
                "kw": 6.2,
            }
        ],
        "max_raw_kw": 7.5,
        "is_active_month": True,
    }

    storage.prune_old_records(date(2026, 12, 6))
    assert "2025-01-01" not in storage.daily_slots
    assert "2026-12-02" in storage.daily_slots
    assert "2022-11" not in storage.monthly_summaries
    assert "2026-11" in storage.monthly_summaries

    storage.async_schedule_save()
    await storage.async_save_now()

    # Ladda i en ny instans för att verifiera persistens på disk
    reloaded = EffekttopparStorage(hass, "entry_test_1")
    await reloaded.async_load()
    assert len(reloaded.daily_slots["2026-12-02"]) == 2
    assert reloaded.daily_slots["2026-12-02"][1]["avg_kw"] == 6.8
    assert reloaded.monthly_summaries["2026-11"]["veab_avg_kw"] == 6.2
    assert reloaded.monthly_summaries["2026-11"]["top_peaks"][0]["kw"] == 6.2
