# Version: 2026-12-06 - Persistent lagring via Home Assistant Store med automatisk gallring
"""Persistent lagringshanterare för Elnät Effekttoppar."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from .const import (
    RETENTION_DAYS,
    RETENTION_MONTHS,
    SAVE_DELAY_SECONDS,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
)
from .models import (
    ActiveAccumulator,
    MonthSummaryDict,
    PeakRecordDict,
    SlotRecordDict,
    StoragePayloadDict,
)


class EffekttopparStorage:
    """Hanterar inläsning, sparning och gallring av effektdata i .storage."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initierar lagringsinstansen för ett specifikt ConfigEntry."""
        self._hass = hass
        self._entry_id = entry_id
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{STORAGE_KEY_PREFIX}.{entry_id}",
        )
        self.accumulator: ActiveAccumulator = ActiveAccumulator()
        self.daily_slots: dict[str, list[SlotRecordDict]] = {}
        self.monthly_summaries: dict[str, MonthSummaryDict] = {}

    async def async_load(self) -> None:
        """Läser in befintlig lagrad data från disk och validerar strukturen defensivt."""
        raw: dict[str, Any] | None = await self._store.async_load()
        if not raw or not isinstance(raw, dict):
            return

        acc_data = raw.get("active_accumulator")
        if isinstance(acc_data, dict):
            self.accumulator = ActiveAccumulator.from_dict(acc_data)

        raw_daily = raw.get("daily_slots")
        if isinstance(raw_daily, dict):
            parsed_daily: dict[str, list[SlotRecordDict]] = {}
            for date_key, slots in raw_daily.items():
                if not isinstance(date_key, str) or not isinstance(slots, list):
                    continue
                valid_slots: list[SlotRecordDict] = []
                for item in slots:
                    if not isinstance(item, dict):
                        continue
                    try:
                        valid_slots.append(
                            {
                                "hour": int(item.get("hour", 0)),
                                "minute": int(item.get("minute", 0)),
                                "interval_minutes": int(
                                    item.get("interval_minutes", 60)
                                ),
                                "avg_kw": max(0.0, float(item.get("avg_kw", 0.0))),
                                "is_valid_tariff": bool(
                                    item.get("is_valid_tariff", False)
                                ),
                            }
                        )
                    except (TypeError, ValueError):
                        continue
                # Sortera alltid dygnets slots kronologiskt på starttid i dygnet
                valid_slots.sort(key=lambda s: (s["hour"], s["minute"]))
                parsed_daily[date_key] = valid_slots
            self.daily_slots = parsed_daily

        raw_monthly = raw.get("monthly_summaries")
        if isinstance(raw_monthly, dict):
            parsed_monthly: dict[str, MonthSummaryDict] = {}
            for month_key, summary in raw_monthly.items():
                if not isinstance(month_key, str) or not isinstance(summary, dict):
                    continue
                raw_peaks = summary.get("top_peaks")
                peaks_list: list[PeakRecordDict] = []
                if isinstance(raw_peaks, list):
                    for p in raw_peaks:
                        if not isinstance(p, dict):
                            continue
                        try:
                            peaks_list.append(
                                {
                                    "rank": int(p.get("rank", 1)),
                                    "date": str(p.get("date", "")),
                                    "hour": int(p.get("hour", 0)),
                                    "minute": int(p.get("minute", 0)),
                                    "interval_minutes": int(
                                        p.get("interval_minutes", 60)
                                    ),
                                    "time_window": str(p.get("time_window", "")),
                                    "weekday_name": str(p.get("weekday_name", "")),
                                    "weekday_short": str(p.get("weekday_short", "")),
                                    "kw": max(0.0, float(p.get("kw", 0.0))),
                                }
                            )
                        except (TypeError, ValueError):
                            continue
                try:
                    parsed_monthly[month_key] = {
                        "month": month_key,
                        "veab_avg_kw": max(0.0, float(summary.get("veab_avg_kw", 0.0))),
                        "top_peaks": peaks_list,
                        "max_raw_kw": max(0.0, float(summary.get("max_raw_kw", 0.0))),
                        "is_active_month": bool(summary.get("is_active_month", True)),
                    }
                except (TypeError, ValueError):
                    continue
            self.monthly_summaries = parsed_monthly

    @callback
    def _build_payload(self) -> dict[str, Any]:
        """Bygger den kompletta dictionary-strukturen som sparas till JSON."""
        payload: StoragePayloadDict = {
            "active_accumulator": self.accumulator.to_dict(),
            "daily_slots": self.daily_slots,
            "monthly_summaries": self.monthly_summaries,
        }
        return dict(payload)

    @callback
    def async_schedule_save(self) -> None:
        """Schemalägger en fördröjd sparning för att undvika onödigt diskslitage."""
        self._store.async_delay_save(self._build_payload, SAVE_DELAY_SECONDS)

    async def async_save_now(self) -> None:
        """Sparar omedelbart all data till disk (används vid slot-slut och nedstängning)."""
        await self._store.async_save(self._build_payload())

    @callback
    def upsert_slot(self, date_iso: str, record: SlotRecordDict) -> None:
        """Lägger till eller uppdaterar en tim-/kvartspost för angivet datum i minnet."""
        day_list = self.daily_slots.setdefault(date_iso, [])
        # Ersätt befintlig post om samma starttid (timme + minut) redan finns
        for idx, existing in enumerate(day_list):
            if (
                existing["hour"] == record["hour"]
                and existing["minute"] == record["minute"]
            ):
                day_list[idx] = record
                return
        day_list.append(record)
        day_list.sort(key=lambda s: (s["hour"], s["minute"]))

    @callback
    def prune_old_records(self, reference_date: date) -> None:
        """Gallrar bort dygnsdata äldre än 400 dagar och månadsdata äldre än 36 månader."""
        cutoff_date_iso = (reference_date - timedelta(days=RETENTION_DAYS)).isoformat()
        expired_days = [d for d in self.daily_slots if d < cutoff_date_iso]
        for day_key in expired_days:
            del self.daily_slots[day_key]

        # Beräkna cutoff-månad exakt (RETENTION_MONTHS månader bakåt i tiden)
        total_months = (
            reference_date.year * 12 + (reference_date.month - 1) - RETENTION_MONTHS
        )
        cutoff_year = total_months // 12
        cutoff_month = (total_months % 12) + 1
        cutoff_month_str = f"{cutoff_year:04d}-{cutoff_month:02d}"

        expired_months = [m for m in self.monthly_summaries if m < cutoff_month_str]
        for month_key in expired_months:
            del self.monthly_summaries[month_key]
