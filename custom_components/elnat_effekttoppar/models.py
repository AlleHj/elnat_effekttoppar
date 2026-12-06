# Version: 2026-12-06 - Typade datamodeller för tidsintegrering, dygns- och månadstoppar
"""Datamodeller och serialiserbara strukturer för Elnät Effekttoppar."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TypedDict


class ActiveAccumulatorDict(TypedDict):
    """Serialiserbar struktur för pågående mätperiod i lagringen."""

    slot_start_iso: str | None
    interval_minutes: int
    accumulated_kwh: float
    elapsed_seconds: float
    last_sample_ts_iso: str | None
    last_power_kw: float | None


class SlotRecordDict(TypedDict):
    """Serialiserbar post för en avslutad tim- eller kvartsperiod."""

    hour: int
    minute: int
    interval_minutes: int
    avg_kw: float
    is_valid_tariff: bool


class PeakRecordDict(TypedDict):
    """Serialiserbar post för en identifierad effekttopp i en månad."""

    rank: int
    date: str
    hour: int
    minute: int
    interval_minutes: int
    time_window: str
    weekday_name: str
    weekday_short: str
    kw: float


class MonthSummaryDict(TypedDict):
    """Serialiserbar månadssammanfattning för årsvy och historik."""

    month: str
    veab_avg_kw: float
    top_peaks: list[PeakRecordDict]
    max_raw_kw: float
    is_active_month: bool


class StoragePayloadDict(TypedDict):
    """Rotstruktur i JSON-filen under .storage/."""

    active_accumulator: ActiveAccumulatorDict
    daily_slots: dict[str, list[SlotRecordDict]]
    monthly_summaries: dict[str, MonthSummaryDict]


@dataclass(slots=True)
class TariffConfig:
    """Typad konfiguration för VEAB-tariffens regler."""

    source_entity: str
    active_months: list[int]
    active_weekdays: list[int]
    exclude_holidays: bool
    day_start_hour: int
    day_end_hour: int
    peaks_count: int
    one_peak_per_day: bool
    interval_minutes: int


@dataclass(slots=True)
class ActiveAccumulator:
    """Håller tillstånd för innevarande mätperiod (timme eller kvart)."""

    slot_start_iso: str | None = None
    interval_minutes: int = 60
    accumulated_kwh: float = 0.0
    elapsed_seconds: float = 0.0
    last_sample_ts_iso: str | None = None
    last_power_kw: float | None = None

    def to_dict(self) -> ActiveAccumulatorDict:
        """Konverterar ackumulatorn till en JSON-serialiserbar dictionary."""
        return {
            "slot_start_iso": self.slot_start_iso,
            "interval_minutes": self.interval_minutes,
            "accumulated_kwh": round(self.accumulated_kwh, 6),
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "last_sample_ts_iso": self.last_sample_ts_iso,
            "last_power_kw": (
                round(self.last_power_kw, 6) if self.last_power_kw is not None else None
            ),
        }

    @classmethod
    def from_dict(
        cls, data: ActiveAccumulatorDict | dict[str, object]
    ) -> ActiveAccumulator:
        """Skapar en ActiveAccumulator från sparad dictionary med defensiv typning."""
        raw_start = data.get("slot_start_iso")
        raw_interval = data.get("interval_minutes", 60)
        raw_kwh = data.get("accumulated_kwh", 0.0)
        raw_elapsed = data.get("elapsed_seconds", 0.0)
        raw_last_ts = data.get("last_sample_ts_iso")
        raw_last_kw = data.get("last_power_kw")

        return cls(
            slot_start_iso=str(raw_start) if isinstance(raw_start, str) else None,
            interval_minutes=int(raw_interval)
            if isinstance(raw_interval, (int, float))
            else 60,
            accumulated_kwh=float(raw_kwh)
            if isinstance(raw_kwh, (int, float))
            else 0.0,
            elapsed_seconds=float(raw_elapsed)
            if isinstance(raw_elapsed, (int, float))
            else 0.0,
            last_sample_ts_iso=str(raw_last_ts)
            if isinstance(raw_last_ts, str)
            else None,
            last_power_kw=float(raw_last_kw)
            if isinstance(raw_last_kw, (int, float))
            else None,
        )


@dataclass(slots=True)
class DayEvaluation:
    """Sammanställd dygnsbild med både giltig VEAB-topp och rå 24h-topp."""

    date_iso: str
    valid_peak_kw: float | None = None
    valid_window: str | None = None
    valid_hour: int | None = None
    valid_minute: int | None = None
    valid_interval_minutes: int = 60
    raw_peak_kw: float = 0.0
    raw_window: str | None = None
    has_valid_window: bool = False


@dataclass(slots=True)
class ComputedMetrics:
    """Aktuella beräknade värden som exponeras till samtliga 7 sensorer."""

    monthly_average_kw: float = 0.0
    is_active_month: bool = True
    monthly_peaks: list[PeakRecordDict] = field(default_factory=list)
    daily_peak_kw: float = 0.0
    daily_peak_window: str | None = None
    is_active_day: bool = True
    raw_daily_max_kw: float = 0.0
    raw_daily_max_window: str | None = None
    weekly_peak_kw: float = 0.0
    weekly_peak_date: str | None = None
    weekly_peak_window: str | None = None
    raw_weekly_max_kw: float = 0.0
    raw_weekly_max_date: str | None = None
    previous_month_str: str = ""
    previous_month_is_active: bool = True
    previous_month_average_kw: float = 0.0
    previous_month_peaks: list[PeakRecordDict] = field(default_factory=list)


def format_time_window(hour: int, minute: int, interval_minutes: int) -> str:
    """Formaterar ett tidsfönster läsbart, t.ex. '17:00–18:00' eller '17:15–17:30'."""
    start_total = hour * 60 + minute
    end_total = start_total + interval_minutes
    end_hour = end_total // 60
    end_minute = end_total % 60
    return f"{hour:02d}:{minute:02d}–{end_hour:02d}:{end_minute:02d}"
