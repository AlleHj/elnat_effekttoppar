# Version: 2026-12-06 - Sju effektsensorer enligt VEAB:s säsongsmodell
"""Sensorplattform för Elnät Effekttoppar."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import ElnatEffekttopparConfigEntry
from .const import (
    DOMAIN,
    SENSOR_DAILY_PEAK,
    SENSOR_MONTHLY_AVERAGE,
    SENSOR_MONTHLY_PEAK_1,
    SENSOR_MONTHLY_PEAK_2,
    SENSOR_MONTHLY_PEAK_3,
    SENSOR_PREVIOUS_MONTH_AVERAGE,
    SENSOR_WEEKLY_PEAK,
    VERSION,
)
from .coordinator import ElnatEffekttopparCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ElnatEffekttopparConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Skapar och registrerar de sju effektsensorerna för en instans."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        MonthlyAverageSensor(coordinator, entry),
        MonthlyPeakRankSensor(coordinator, entry, rank=1, key=SENSOR_MONTHLY_PEAK_1),
        MonthlyPeakRankSensor(coordinator, entry, rank=2, key=SENSOR_MONTHLY_PEAK_2),
        MonthlyPeakRankSensor(coordinator, entry, rank=3, key=SENSOR_MONTHLY_PEAK_3),
        DailyPeakSensor(coordinator, entry),
        WeeklyPeakSensor(coordinator, entry),
        PreviousMonthAverageSensor(coordinator, entry),
    ]
    async_add_entities(entities)


class ElnatEffekttopparBaseSensor(RestoreSensor):
    """Gemensam basklass för alla effektsensorer i Elnät Effekttoppar."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_suggested_display_precision = 2

    def __init__(
        self,
        coordinator: ElnatEffekttopparCoordinator,
        entry: ElnatEffekttopparConfigEntry,
        sensor_key: str,
    ) -> None:
        """Initierar sensorn med unikt ID, översättningsnyckel och gemensam DeviceInfo."""
        self.coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_{sensor_key}"
        self._attr_translation_key = sensor_key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Växjö Energi (VEAB-modell)",
            model="Effekttoppsmätare",
            entry_type=DeviceEntryType.SERVICE,
            sw_version=VERSION,
        )

    async def async_added_to_hass(self) -> None:
        """Prenumererar på realtidsuppdateringar från koordinatorn när sensorn läggs till."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_listener(self._handle_coordinator_update)
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Skriver nytt tillstånd till Home Assistant när beräkningarna uppdaterats."""
        self.async_write_ha_state()


class MonthlyAverageSensor(ElnatEffekttopparBaseSensor):
    """Sensor för månadens effektmedeltal enligt VEAB:s regler."""

    def __init__(
        self,
        coordinator: ElnatEffekttopparCoordinator,
        entry: ElnatEffekttopparConfigEntry,
    ) -> None:
        """Initierar sensorn för månadens effektmedeltal."""
        super().__init__(coordinator, entry, SENSOR_MONTHLY_AVERAGE)

    @property
    def native_value(self) -> float:
        """Returnerar månadens debiterbara medeleffekt i kW (0.0 under sommarperiod)."""
        return round(self.coordinator.metrics.monthly_average_kw, 4)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar metadata för månadens aktiva status och registrerade toppar."""
        metrics = self.coordinator.metrics
        return {
            "active_month": metrics.is_active_month,
            "recorded_peaks_count": len(metrics.monthly_peaks),
            "target_peaks_count": self.coordinator.config.peaks_count,
            "peaks": [
                {
                    "rank": p["rank"],
                    "date": p["date"],
                    "hour_label": p["time_window"],
                    "kw": round(p["kw"], 2),
                }
                for p in metrics.monthly_peaks
            ],
        }


class MonthlyPeakRankSensor(ElnatEffekttopparBaseSensor):
    """Sensor för en specifik månadstopp (#1, #2 eller #3)."""

    def __init__(
        self,
        coordinator: ElnatEffekttopparCoordinator,
        entry: ElnatEffekttopparConfigEntry,
        rank: int,
        key: str,
    ) -> None:
        """Initierar sensorn för angiven rangordning bland månadens toppar."""
        super().__init__(coordinator, entry, key)
        self._rank = rank

    @property
    def native_value(self) -> float:
        """Returnerar månadstoppens värde i kW eller 0.0 om toppen ännu ej registrerats."""
        peaks = self.coordinator.metrics.monthly_peaks
        if len(peaks) >= self._rank:
            return round(peaks[self._rank - 1]["kw"], 4)
        return 0.0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar datum, tidsfönster och veckodagsnamn för månadstoppen."""
        peaks = self.coordinator.metrics.monthly_peaks
        if len(peaks) >= self._rank:
            p = peaks[self._rank - 1]
            return {
                "date": p["date"],
                "time_window": p["time_window"],
                "weekday_name": p["weekday_name"],
            }
        return {
            "date": None,
            "time_window": None,
            "weekday_name": None,
        }


class DailyPeakSensor(ElnatEffekttopparBaseSensor):
    """Sensor för dagens hittills högsta giltiga effekttopp."""

    def __init__(
        self,
        coordinator: ElnatEffekttopparCoordinator,
        entry: ElnatEffekttopparConfigEntry,
    ) -> None:
        """Initierar sensorn för dagens effekttopp."""
        super().__init__(coordinator, entry, SENSOR_DAILY_PEAK)

    @property
    def native_value(self) -> float:
        """Returnerar dagens högsta giltiga tim-/kvartstopp i kW."""
        return round(self.coordinator.metrics.daily_peak_kw, 4)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar tidsfönster, aktiv-dag-flagga samt dagens högsta råa 24h-topp."""
        m = self.coordinator.metrics
        return {
            "time_window": m.daily_peak_window,
            "is_active_day": m.is_active_day,
            "raw_daily_max_kw": round(m.raw_daily_max_kw, 2),
            "raw_daily_max_window": m.raw_daily_max_window,
        }


class WeeklyPeakSensor(ElnatEffekttopparBaseSensor):
    """Sensor för innevarande veckas (mån–sön) högsta giltiga effekttopp."""

    def __init__(
        self,
        coordinator: ElnatEffekttopparCoordinator,
        entry: ElnatEffekttopparConfigEntry,
    ) -> None:
        """Initierar sensorn för veckans effekttopp."""
        super().__init__(coordinator, entry, SENSOR_WEEKLY_PEAK)

    @property
    def native_value(self) -> float:
        """Returnerar veckans högsta giltiga effekttopp i kW."""
        return round(self.coordinator.metrics.weekly_peak_kw, 4)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar datum och tidsfönster för veckans giltiga och råa effekttopp."""
        m = self.coordinator.metrics
        return {
            "date": m.weekly_peak_date,
            "time_window": m.weekly_peak_window,
            "raw_weekly_max_kw": round(m.raw_weekly_max_kw, 2),
            "raw_weekly_max_date": m.raw_weekly_max_date,
        }


class PreviousMonthAverageSensor(ElnatEffekttopparBaseSensor):
    """Sensor för föregående kalendermånads slutgiltiga VEAB-medeltal."""

    def __init__(
        self,
        coordinator: ElnatEffekttopparCoordinator,
        entry: ElnatEffekttopparConfigEntry,
    ) -> None:
        """Initierar sensorn för föregående månads effektmedeltal."""
        super().__init__(coordinator, entry, SENSOR_PREVIOUS_MONTH_AVERAGE)

    @property
    def native_value(self) -> float:
        """Returnerar föregående kalendermånads VEAB-snitt i kW."""
        return round(self.coordinator.metrics.previous_month_average_kw, 4)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnerar månadens beteckning (YYYY-MM) och dess registrerade toppar."""
        m = self.coordinator.metrics
        return {
            "month": m.previous_month_str,
            "is_active_month": m.previous_month_is_active,
            "peaks": [
                {
                    "rank": p["rank"],
                    "date": p["date"],
                    "time_window": p["time_window"],
                    "weekday_name": p["weekday_name"],
                    "kw": round(p["kw"], 2),
                }
                for p in m.previous_month_peaks
            ],
        }
