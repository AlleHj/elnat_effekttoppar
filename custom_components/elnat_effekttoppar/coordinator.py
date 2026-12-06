# Version: 2026-12-06 - Beräkningsmotor för tidsintegrering och VEAB:s effekttoppsmodell
"""Koordinator och beräkningsmotor för Elnät Effekttoppar."""

from __future__ import annotations

import logging
import math
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from typing import Any

import holidays
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPower,
)
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ACTIVE_MONTHS,
    CONF_ACTIVE_WEEKDAYS,
    CONF_DAY_END_HOUR,
    CONF_DAY_START_HOUR,
    CONF_EXCLUDE_HOLIDAYS,
    CONF_INTERVAL_MINUTES,
    CONF_ONE_PEAK_PER_DAY,
    CONF_PEAKS_COUNT,
    CONF_SOURCE_ENTITY,
    DEFAULT_ACTIVE_MONTHS,
    DEFAULT_ACTIVE_WEEKDAYS,
    DEFAULT_DAY_END_HOUR,
    DEFAULT_DAY_START_HOUR,
    DEFAULT_EXCLUDE_HOLIDAYS,
    DEFAULT_INTERVAL_MINUTES,
    DEFAULT_ONE_PEAK_PER_DAY,
    DEFAULT_PEAKS_COUNT,
    SWEDISH_WEEKDAYS_FULL,
    SWEDISH_WEEKDAYS_SHORT,
)
from .models import (
    ActiveAccumulator,
    ComputedMetrics,
    DayEvaluation,
    MonthSummaryDict,
    PeakRecordDict,
    SlotRecordDict,
    TariffConfig,
    format_time_window,
)
from .storage import EffekttopparStorage

_LOGGER = logging.getLogger(__name__)


def extract_tariff_config(entry: ConfigEntry) -> TariffConfig:
    """Läser och normaliserar aktuell TariffConfig från ett ConfigEntry."""
    merged: dict[str, Any] = {**entry.data, **entry.options}
    raw_months = merged.get(CONF_ACTIVE_MONTHS, DEFAULT_ACTIVE_MONTHS)
    raw_weekdays = merged.get(CONF_ACTIVE_WEEKDAYS, DEFAULT_ACTIVE_WEEKDAYS)
    raw_interval = str(merged.get(CONF_INTERVAL_MINUTES, DEFAULT_INTERVAL_MINUTES))
    interval_min = 15 if raw_interval == "15" else 60

    months = (
        [int(m) for m in raw_months]
        if isinstance(raw_months, (list, tuple))
        else list(DEFAULT_ACTIVE_MONTHS)
    )
    weekdays = (
        [int(d) for d in raw_weekdays]
        if isinstance(raw_weekdays, (list, tuple))
        else list(DEFAULT_ACTIVE_WEEKDAYS)
    )

    return TariffConfig(
        source_entity=str(merged.get(CONF_SOURCE_ENTITY, "")),
        active_months=months,
        active_weekdays=weekdays,
        exclude_holidays=bool(
            merged.get(CONF_EXCLUDE_HOLIDAYS, DEFAULT_EXCLUDE_HOLIDAYS)
        ),
        day_start_hour=int(merged.get(CONF_DAY_START_HOUR, DEFAULT_DAY_START_HOUR)),
        day_end_hour=int(merged.get(CONF_DAY_END_HOUR, DEFAULT_DAY_END_HOUR)),
        peaks_count=max(1, int(merged.get(CONF_PEAKS_COUNT, DEFAULT_PEAKS_COUNT))),
        one_peak_per_day=bool(
            merged.get(CONF_ONE_PEAK_PER_DAY, DEFAULT_ONE_PEAK_PER_DAY)
        ),
        interval_minutes=interval_min,
    )


def _build_swedish_holidays_sync(years: set[int]) -> dict[int, set[date]]:
    """Bygger svenska helgdagar (SE) samt helgdagsaftnar i en bakgrundstråd."""
    result: dict[int, set[date]] = {}
    for year in sorted(years):
        se_holidays = holidays.country_holidays("SE", years=[year])
        year_dates: set[date] = set(se_holidays.keys())
        # Lägg till svenska helgdagsaftnar som i elnätsvillkor likställs med helgdag
        year_dates.add(date(year, 12, 24))  # Julafton
        year_dates.add(date(year, 12, 31))  # Nyårsafton
        # Midsommarafton infaller alltid på fredagen mellan 19 och 25 juni
        for day_num in range(19, 26):
            candidate = date(year, 6, day_num)
            if candidate.weekday() == 4:
                year_dates.add(candidate)
                break
        result[year] = year_dates
    return result


def parse_power_state_to_kw(state: State | None) -> float | None:
    """Konverterar ett Home Assistant-tillstånd till icke-negativ effekt i kW."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        raw_value = float(state.state)
    except (TypeError, ValueError):
        return None

    if math.isnan(raw_value) or math.isinf(raw_value):
        return None

    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit == UnitOfPower.WATT:
        kw = raw_value / 1000.0
    elif unit == UnitOfPower.MEGA_WATT:
        kw = raw_value * 1000.0
    else:
        kw = raw_value

    # Negativa värden (solelexport) kläms alltid till 0.0 kW
    return max(0.0, kw)


def align_slot_start(local_dt: datetime, interval_minutes: int) -> datetime:
    """Justerar en lokal tidsstämpel nedåt till närmaste fasta klockintervall."""
    aligned_minute = (local_dt.minute // interval_minutes) * interval_minutes
    return local_dt.replace(minute=aligned_minute, second=0, microsecond=0)


def next_slot_boundary(slot_start: datetime, interval_minutes: int) -> datetime:
    """Beräknar nästa intervallgräns säkert över sommar-/vintertidsomställningar via UTC."""
    next_utc = dt_util.as_utc(slot_start) + timedelta(minutes=interval_minutes)
    return dt_util.as_local(next_utc)


def previous_month_key(ref_date: date) -> str:
    """Returnerar föregående kalendermånad på formatet 'YYYY-MM'."""
    if ref_date.month == 1:
        return f"{ref_date.year - 1:04d}-12"
    return f"{ref_date.year:04d}-{ref_date.month - 1:02d}"


class ElnatEffekttopparCoordinator:
    """Ansvarar för händelsestyrd tidsintegrering, VEAB-filtrering och sensorvärden."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        storage: EffekttopparStorage,
    ) -> None:
        """Initierar koordinatorn med aktuell konfiguration och lagringsinstans."""
        self.hass = hass
        self.entry = entry
        self.storage = storage
        self.config: TariffConfig = extract_tariff_config(entry)
        self.metrics: ComputedMetrics = ComputedMetrics()

        self._holiday_cache: dict[int, set[date]] = {}
        self._listeners: list[Callable[[], None]] = []
        self._unsub_state: Callable[[], None] | None = None
        self._unsub_timer: Callable[[], None] | None = None

    async def async_setup(self) -> None:
        """Laddar lagring, förvärmer helgdagskalender och startar lyssnare."""
        await self.storage.async_load()

        now = dt_util.now()
        await self._async_ensure_holiday_years(self._collect_relevant_years(now.date()))

        # Återställ pågående ackumulator säkert utan att extrapolera över nedtid
        self._reconcile_accumulator_after_startup(now)

        # Läs aktuellt startvärde från källsensorn
        initial_state = self.hass.states.get(self.config.source_entity)
        initial_kw = parse_power_state_to_kw(initial_state)
        self.storage.accumulator.last_power_kw = initial_kw
        self.storage.accumulator.last_sample_ts_iso = now.isoformat()

        # Säkerställ att sparade månadssammanfattningar är uppdaterade
        self._rebuild_all_monthly_summaries()
        self._recompute_metrics(now)

        self._subscribe_source_entity()
        self._unsub_timer = async_track_time_change(
            self.hass,
            self._async_on_quarter_tick,
            minute=[0, 15, 30, 45],
            second=0,
        )

    async def async_shutdown(self) -> None:
        """Integrerar fram till nu, avregistrerar lyssnare och sparar till disk."""
        if self._unsub_state is not None:
            self._unsub_state()
            self._unsub_state = None
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None

        now = dt_util.now()
        self._integrate_until(now, new_power_kw=self.storage.accumulator.last_power_kw)
        self._recompute_metrics(now)
        await self.storage.async_save_now()

    @callback
    def async_add_listener(
        self, update_callback: Callable[[], None]
    ) -> Callable[[], None]:
        """Registrerar en sensorlyssnare som anropas när beräknade mätvärden uppdateras."""
        self._listeners.append(update_callback)

        @callback
        def _remove() -> None:
            """Tar bort registrerad lyssnare vid avregistrering av entitet."""
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return _remove

    @callback
    def _notify_listeners(self) -> None:
        """Meddelar samtliga anslutna sensorer att nya värden finns tillgängliga."""
        for listener in list(self._listeners):
            listener()

    def _collect_relevant_years(self, ref_date: date) -> set[int]:
        """Samlar alla kalenderår som finns i historiken plus omgivande år."""
        years: set[int] = {ref_date.year - 1, ref_date.year, ref_date.year + 1}
        for day_iso in self.storage.daily_slots:
            if len(day_iso) >= 4 and day_iso[:4].isdigit():
                years.add(int(day_iso[:4]))
        return years

    async def _async_ensure_holiday_years(self, years: set[int]) -> None:
        """Laddar saknade års svenska helgdagar via executor utan blockerande I/O."""
        missing = {y for y in years if y not in self._holiday_cache}
        if not missing:
            return
        loaded = await self.hass.async_add_executor_job(
            _build_swedish_holidays_sync, missing
        )
        self._holiday_cache.update(loaded)

    @callback
    def is_holiday_or_eve(self, check_date: date) -> bool:
        """Kontrollerar i minnescachen om ett datum är svensk röd dag eller helgdagsafton."""
        year_set = self._holiday_cache.get(check_date.year)
        if year_set is None:
            return False
        return check_date in year_set

    @callback
    def is_active_day(self, check_date: date) -> bool:
        """Returnerar True om angivet datum har aktiva tariffvillkor (månad, vardag, ej helg)."""
        if check_date.month not in self.config.active_months:
            return False
        if check_date.weekday() not in self.config.active_weekdays:
            return False
        return not (self.config.exclude_holidays and self.is_holiday_or_eve(check_date))

    @callback
    def is_valid_tariff_slot(self, check_date: date, hour: int) -> bool:
        """Returnerar True om en slot uppfyller samtliga VEAB-giltighetsregler."""
        if not self.is_active_day(check_date):
            return False
        return self.config.day_start_hour <= hour < self.config.day_end_hour

    @callback
    def classify_slot_reason(self, check_date: date, hour: int) -> str:
        """Ger en tydlig svensk förklaringstext till varför en slot räknas eller ignoreras."""
        if check_date.month not in self.config.active_months:
            return "Räknas ej av VEAB (Sommarperiod)"
        if check_date.weekday() not in self.config.active_weekdays:
            return "Räknas ej av VEAB (Helg)"
        if self.config.exclude_holidays and self.is_holiday_or_eve(check_date):
            return "Räknas ej av VEAB (Helgdag / Aftondag)"
        if not (self.config.day_start_hour <= hour < self.config.day_end_hour):
            return (
                f"Räknas ej av VEAB (Utanför {self.config.day_start_hour:02d}:00–"
                f"{self.config.day_end_hour:02d}:00)"
            )
        return (
            f"Giltig vardagstid ({self.config.day_start_hour:02d}:00–"
            f"{self.config.day_end_hour:02d}:00)"
        )

    @callback
    def _reconcile_accumulator_after_startup(self, now: datetime) -> None:
        """Återställer pågående ackumulator vid omstart utan att skapa spikar efter avbrott."""
        acc = self.storage.accumulator
        current_slot = align_slot_start(now, self.config.interval_minutes)

        if acc.slot_start_iso is None:
            self.storage.accumulator = ActiveAccumulator(
                slot_start_iso=current_slot.isoformat(),
                interval_minutes=self.config.interval_minutes,
                accumulated_kwh=0.0,
                elapsed_seconds=0.0,
                last_sample_ts_iso=now.isoformat(),
                last_power_kw=None,
            )
            return

        parsed_saved_start = dt_util.parse_datetime(acc.slot_start_iso)
        if parsed_saved_start is None:
            self.storage.accumulator = ActiveAccumulator(
                slot_start_iso=current_slot.isoformat(),
                interval_minutes=self.config.interval_minutes,
                last_sample_ts_iso=now.isoformat(),
            )
            return

        saved_start_local = dt_util.as_local(parsed_saved_start)
        if (
            saved_start_local == current_slot
            and acc.interval_minutes == self.config.interval_minutes
        ):
            # Samma pågående timme/kvart som före omstart: behåll insamlad energi!
            acc.last_sample_ts_iso = now.isoformat()
            acc.last_power_kw = None
            return

        # Om en tidigare slot hade uppmätt energi innan omstarten sparas den rent
        if saved_start_local < current_slot and acc.elapsed_seconds > 0:
            self._finalize_slot(
                saved_start_local,
                acc.interval_minutes,
                acc.accumulated_kwh,
            )

        self.storage.accumulator = ActiveAccumulator(
            slot_start_iso=current_slot.isoformat(),
            interval_minutes=self.config.interval_minutes,
            accumulated_kwh=0.0,
            elapsed_seconds=0.0,
            last_sample_ts_iso=now.isoformat(),
            last_power_kw=None,
        )

    @callback
    def _subscribe_source_entity(self) -> None:
        """Prenumererar på tillståndsändringar från den valda effektsensorn."""
        if self._unsub_state is not None:
            self._unsub_state()
            self._unsub_state = None
        if not self.config.source_entity:
            return
        self._unsub_state = async_track_state_change_event(
            self.hass,
            [self.config.source_entity],
            self._async_on_source_state_change,
        )

    @callback
    def _async_on_source_state_change(
        self, event: Event[EventStateChangedData]
    ) -> None:
        """Hanterar ny mätpunkt från källsensorn i realtid."""
        new_state = event.data.get("new_state")
        event_time = dt_util.as_local(event.time_fired)
        new_kw = parse_power_state_to_kw(new_state)

        closed_any = self._integrate_until(event_time, new_power_kw=new_kw)
        self._recompute_metrics(event_time)
        self._notify_listeners()

        if closed_any:
            self.hass.async_create_task(self.storage.async_save_now())
        else:
            self.storage.async_schedule_save()

    async def _async_on_quarter_tick(self, now: datetime) -> None:
        """Körs vid varje hel kvart för att stänga avslutade intervall exakt på klockslaget."""
        local_now = dt_util.as_local(now)
        await self._async_ensure_holiday_years({local_now.year, local_now.year + 1})
        # Läs även färskt tillstånd om källsensorn legat helt stilla under timmen
        current_state = self.hass.states.get(self.config.source_entity)
        current_kw = parse_power_state_to_kw(current_state)

        closed_any = self._integrate_until(local_now, new_power_kw=current_kw)
        if closed_any:
            self.storage.prune_old_records(local_now.date())
        self._recompute_metrics(local_now)
        self._notify_listeners()

        if closed_any:
            await self.storage.async_save_now()
        else:
            self.storage.async_schedule_save()

    @callback
    def _integrate_until(
        self, target_local_dt: datetime, new_power_kw: float | None
    ) -> bool:
        """Integrerar effekt stegvis fram till target_local_dt och delar vid intervallgränser."""
        acc = self.storage.accumulator
        interval_min = self.config.interval_minutes
        target_slot_start = align_slot_start(target_local_dt, interval_min)

        if acc.slot_start_iso is None or acc.last_sample_ts_iso is None:
            acc.slot_start_iso = target_slot_start.isoformat()
            acc.interval_minutes = interval_min
            acc.accumulated_kwh = 0.0
            acc.elapsed_seconds = 0.0
            acc.last_sample_ts_iso = target_local_dt.isoformat()
            acc.last_power_kw = new_power_kw
            return False

        parsed_slot = dt_util.parse_datetime(acc.slot_start_iso)
        parsed_last = dt_util.parse_datetime(acc.last_sample_ts_iso)
        if parsed_slot is None or parsed_last is None:
            acc.slot_start_iso = target_slot_start.isoformat()
            acc.interval_minutes = interval_min
            acc.accumulated_kwh = 0.0
            acc.elapsed_seconds = 0.0
            acc.last_sample_ts_iso = target_local_dt.isoformat()
            acc.last_power_kw = new_power_kw
            return False

        cur_slot_start = dt_util.as_local(parsed_slot)
        cursor_dt = dt_util.as_local(parsed_last)
        cursor_dt = min(cursor_dt, target_local_dt)

        closed_any_slot = False
        held_power_kw = acc.last_power_kw

        # Stega fram över eventuella passerade tim-/kvartsgränser
        while True:
            cur_slot_end = next_slot_boundary(cur_slot_start, acc.interval_minutes)
            if target_local_dt < cur_slot_end:
                # Vi befinner oss fortfarande inom innevarande intervall
                delta_sec = (target_local_dt - cursor_dt).total_seconds()
                if delta_sec > 0 and held_power_kw is not None:
                    acc.accumulated_kwh += held_power_kw * (delta_sec / 3600.0)
                    acc.elapsed_seconds += delta_sec
                acc.slot_start_iso = cur_slot_start.isoformat()
                acc.last_sample_ts_iso = target_local_dt.isoformat()
                acc.last_power_kw = new_power_kw
                break

            # Integrera fram till exakt slut på detta intervall och stäng sloten
            delta_sec = (cur_slot_end - cursor_dt).total_seconds()
            if delta_sec > 0 and held_power_kw is not None:
                acc.accumulated_kwh += held_power_kw * (delta_sec / 3600.0)
                acc.elapsed_seconds += delta_sec

            if acc.elapsed_seconds > 0 or held_power_kw is not None:
                self._finalize_slot(
                    cur_slot_start,
                    acc.interval_minutes,
                    acc.accumulated_kwh,
                )
                closed_any_slot = True

            # Nollställ för nästa intervall
            cur_slot_start = align_slot_start(cur_slot_end, interval_min)
            cursor_dt = cur_slot_end
            acc.interval_minutes = interval_min
            acc.accumulated_kwh = 0.0
            acc.elapsed_seconds = 0.0

        return closed_any_slot

    @callback
    def _finalize_slot(
        self,
        slot_start: datetime,
        interval_minutes: int,
        accumulated_kwh: float,
    ) -> None:
        """Beräknar periodmedeleffekt (kW) för avslutat intervall och lagrar posten."""
        interval_hours = interval_minutes / 60.0
        avg_kw = round(max(0.0, accumulated_kwh / interval_hours), 4)
        date_iso = slot_start.date().isoformat()
        is_valid = self.is_valid_tariff_slot(slot_start.date(), slot_start.hour)

        record: SlotRecordDict = {
            "hour": slot_start.hour,
            "minute": slot_start.minute,
            "interval_minutes": interval_minutes,
            "avg_kw": avg_kw,
            "is_valid_tariff": is_valid,
        }
        self.storage.upsert_slot(date_iso, record)
        month_key = f"{slot_start.year:04d}-{slot_start.month:02d}"
        self.storage.monthly_summaries[month_key] = self._compute_month_summary(
            slot_start.year, slot_start.month
        )

    async def async_handle_options_update(self, entry: ConfigEntry) -> None:
        """Omutvärderar all befintlig historik direkt när användaren ändrar regler i UI."""
        now = dt_util.now()
        old_source = self.config.source_entity
        old_interval = self.config.interval_minutes

        # Integrera pågående period fram till nu innan reglerna skiftas
        self._integrate_until(now, new_power_kw=self.storage.accumulator.last_power_kw)

        self.entry = entry
        self.config = extract_tariff_config(entry)
        await self._async_ensure_holiday_years(self._collect_relevant_years(now.date()))

        if self.config.interval_minutes != old_interval:
            # Starta ny ackumulator anpassad efter det nya mätintervallet
            if (
                self.storage.accumulator.elapsed_seconds > 0
                and self.storage.accumulator.slot_start_iso
            ):
                parsed = dt_util.parse_datetime(self.storage.accumulator.slot_start_iso)
                if parsed is not None:
                    self._finalize_slot(
                        dt_util.as_local(parsed),
                        old_interval,
                        self.storage.accumulator.accumulated_kwh,
                    )
            aligned = align_slot_start(now, self.config.interval_minutes)
            current_kw = parse_power_state_to_kw(
                self.hass.states.get(self.config.source_entity)
            )
            self.storage.accumulator = ActiveAccumulator(
                slot_start_iso=aligned.isoformat(),
                interval_minutes=self.config.interval_minutes,
                accumulated_kwh=0.0,
                elapsed_seconds=0.0,
                last_sample_ts_iso=now.isoformat(),
                last_power_kw=current_kw,
            )

        if self.config.source_entity != old_source:
            self._subscribe_source_entity()
            new_kw = parse_power_state_to_kw(
                self.hass.states.get(self.config.source_entity)
            )
            self.storage.accumulator.last_power_kw = new_kw
            self.storage.accumulator.last_sample_ts_iso = now.isoformat()

        # Omutvärdera is_valid_tariff på varenda historisk slot mot de nya reglerna!
        for date_iso, slots in self.storage.daily_slots.items():
            try:
                slot_date = date.fromisoformat(date_iso)
            except ValueError:
                continue
            for slot in slots:
                slot["is_valid_tariff"] = self.is_valid_tariff_slot(
                    slot_date, slot["hour"]
                )

        self._rebuild_all_monthly_summaries()
        self._recompute_metrics(now)
        self._notify_listeners()
        await self.storage.async_save_now()

    @callback
    def _rebuild_all_monthly_summaries(self) -> None:
        """Bygger om månadssammanfattningar för alla månader som har slothistorik."""
        months_in_slots: set[tuple[int, int]] = set()
        for date_iso in self.storage.daily_slots:
            if len(date_iso) >= 7:
                try:
                    y = int(date_iso[:4])
                    m = int(date_iso[5:7])
                    months_in_slots.add((y, m))
                except ValueError:
                    continue

        # Uppdatera även befintliga månader som ligger i monthly_summaries
        for month_key in list(self.storage.monthly_summaries):
            if len(month_key) == 7:
                try:
                    y = int(month_key[:4])
                    m = int(month_key[5:7])
                    if any(d.startswith(month_key) for d in self.storage.daily_slots):
                        months_in_slots.add((y, m))
                    else:
                        # Behåll äldre arkiverade månader men uppdatera is_active_month
                        existing = self.storage.monthly_summaries[month_key]
                        is_act = m in self.config.active_months
                        existing["is_active_month"] = is_act
                        if not is_act:
                            existing["veab_avg_kw"] = 0.0
                            existing["top_peaks"] = []
                except ValueError:
                    continue

        for year, month in sorted(months_in_slots):
            key = f"{year:04d}-{month:02d}"
            self.storage.monthly_summaries[key] = self._compute_month_summary(
                year, month
            )

    @callback
    def evaluate_day(
        self,
        day_date: date,
        include_ongoing_locked: bool = False,
        now: datetime | None = None,
    ) -> DayEvaluation:
        """Utvärderar ett enskilt dygn och hittar både giltig VEAB-topp och rå 24h-topp."""
        date_iso = day_date.isoformat()
        eval_res = DayEvaluation(
            date_iso=date_iso,
            has_valid_window=self.is_active_day(day_date),
        )
        slots = list(self.storage.daily_slots.get(date_iso, []))

        # Inkludera vid behov redan låst energi i pågående timme/kvart
        if include_ongoing_locked and now is not None and day_date == now.date():
            locked_slot = self._get_ongoing_locked_slot(now)
            if locked_slot is not None:
                replaced = False
                for idx, s in enumerate(slots):
                    if (
                        s["hour"] == locked_slot["hour"]
                        and s["minute"] == locked_slot["minute"]
                    ):
                        if locked_slot["avg_kw"] > s["avg_kw"]:
                            slots[idx] = locked_slot
                        replaced = True
                        break
                if not replaced and locked_slot["avg_kw"] > 0.0:
                    slots.append(locked_slot)

        for slot in slots:
            kw = slot["avg_kw"]
            win = format_time_window(
                slot["hour"], slot["minute"], slot["interval_minutes"]
            )
            if kw > eval_res.raw_peak_kw or (
                kw == eval_res.raw_peak_kw and eval_res.raw_window is None and kw > 0
            ):
                eval_res.raw_peak_kw = kw
                eval_res.raw_window = win

            if slot["is_valid_tariff"] and (
                eval_res.valid_peak_kw is None or kw > eval_res.valid_peak_kw
            ):
                eval_res.valid_peak_kw = kw
                eval_res.valid_window = win
                eval_res.valid_hour = slot["hour"]
                eval_res.valid_minute = slot["minute"]
                eval_res.valid_interval_minutes = slot["interval_minutes"]

        return eval_res

    @callback
    def _get_ongoing_locked_slot(self, now: datetime) -> SlotRecordDict | None:
        """Returnerar redan uppnådd minsta periodmedeleffekt för pågående slot."""
        acc = self.storage.accumulator
        if acc.slot_start_iso is None:
            return None
        parsed_start = dt_util.parse_datetime(acc.slot_start_iso)
        if parsed_start is None:
            return None
        start_local = dt_util.as_local(parsed_start)
        if start_local.date() != now.date():
            return None

        extra_kwh = 0.0
        if acc.last_sample_ts_iso is not None and acc.last_power_kw is not None:
            parsed_last = dt_util.parse_datetime(acc.last_sample_ts_iso)
            if parsed_last is not None:
                delta_s = max(
                    0.0, (now - dt_util.as_local(parsed_last)).total_seconds()
                )
                extra_kwh = acc.last_power_kw * (delta_s / 3600.0)

        total_kwh = acc.accumulated_kwh + extra_kwh
        interval_hours = acc.interval_minutes / 60.0
        locked_kw = round(max(0.0, total_kwh / interval_hours), 4)
        return {
            "hour": start_local.hour,
            "minute": start_local.minute,
            "interval_minutes": acc.interval_minutes,
            "avg_kw": locked_kw,
            "is_valid_tariff": self.is_valid_tariff_slot(
                start_local.date(), start_local.hour
            ),
        }

    @callback
    def get_ongoing_live_slot(self, now: datetime) -> tuple[int, int, float] | None:
        """Returnerar (timme, minut, rullande_snitt_kw) för innevarande pågående slot i Dagsvyn."""
        acc = self.storage.accumulator
        if acc.slot_start_iso is None:
            return None
        parsed_start = dt_util.parse_datetime(acc.slot_start_iso)
        if parsed_start is None:
            return None
        start_local = dt_util.as_local(parsed_start)
        if start_local != align_slot_start(now, self.config.interval_minutes):
            return None

        extra_s = 0.0
        extra_kwh = 0.0
        if acc.last_sample_ts_iso is not None:
            parsed_last = dt_util.parse_datetime(acc.last_sample_ts_iso)
            if parsed_last is not None:
                extra_s = max(
                    0.0, (now - dt_util.as_local(parsed_last)).total_seconds()
                )
                if acc.last_power_kw is not None:
                    extra_kwh = acc.last_power_kw * (extra_s / 3600.0)

        total_elapsed = acc.elapsed_seconds + extra_s
        total_kwh = acc.accumulated_kwh + extra_kwh
        if total_elapsed > 0:
            live_kw = round(max(0.0, total_kwh / (total_elapsed / 3600.0)), 4)
        elif acc.last_power_kw is not None:
            live_kw = round(max(0.0, acc.last_power_kw), 4)
        else:
            live_kw = 0.0
        return (start_local.hour, start_local.minute, live_kw)

    @callback
    def _compute_month_summary(
        self,
        year: int,
        month: int,
        include_ongoing_locked: bool = False,
        now: datetime | None = None,
    ) -> MonthSummaryDict:
        """Beräknar månadens Topp N, VEAB-snitt och högsta råa timme."""
        month_prefix = f"{year:04d}-{month:02d}"
        is_active = month in self.config.active_months
        max_raw_kw = 0.0
        candidates: list[tuple[float, str, int, int, int]] = []

        matching_dates = sorted(
            d for d in self.storage.daily_slots if d.startswith(month_prefix)
        )
        if (
            include_ongoing_locked
            and now is not None
            and now.year == year
            and now.month == month
            and now.date().isoformat() not in matching_dates
        ):
            matching_dates.append(now.date().isoformat())

        for date_iso in matching_dates:
            try:
                day_dt = date.fromisoformat(date_iso)
            except ValueError:
                continue

            if self.config.one_peak_per_day:
                day_eval = self.evaluate_day(
                    day_dt,
                    include_ongoing_locked=include_ongoing_locked,
                    now=now,
                )
                max_raw_kw = max(max_raw_kw, day_eval.raw_peak_kw)
                if (
                    is_active
                    and day_eval.valid_peak_kw is not None
                    and day_eval.valid_peak_kw > 0.0
                    and day_eval.valid_hour is not None
                    and day_eval.valid_minute is not None
                ):
                    candidates.append(
                        (
                            day_eval.valid_peak_kw,
                            date_iso,
                            day_eval.valid_hour,
                            day_eval.valid_minute,
                            day_eval.valid_interval_minutes,
                        )
                    )
            else:
                # Alla giltiga slots under månaden kan ingå om one_peak_per_day är False
                slots = list(self.storage.daily_slots.get(date_iso, []))
                if include_ongoing_locked and now is not None and day_dt == now.date():
                    locked = self._get_ongoing_locked_slot(now)
                    if locked is not None and locked["avg_kw"] > 0.0:
                        slots.append(locked)
                for s in slots:
                    max_raw_kw = max(max_raw_kw, s["avg_kw"])
                    if is_active and s["is_valid_tariff"] and s["avg_kw"] > 0.0:
                        candidates.append(
                            (
                                s["avg_kw"],
                                date_iso,
                                s["hour"],
                                s["minute"],
                                s["interval_minutes"],
                            )
                        )

        # Sortera högst effekt först; vid exakt lika effekt vinner tidigaste datum/tid
        candidates.sort(key=lambda item: (-item[0], item[1], item[2], item[3]))
        selected = candidates[: self.config.peaks_count] if is_active else []

        top_peaks: list[PeakRecordDict] = []
        for idx, (kw, d_iso, hour, minute, iv_min) in enumerate(selected, start=1):
            d_obj = date.fromisoformat(d_iso)
            wd_idx = d_obj.weekday()
            top_peaks.append(
                {
                    "rank": idx,
                    "date": d_iso,
                    "hour": hour,
                    "minute": minute,
                    "interval_minutes": iv_min,
                    "time_window": format_time_window(hour, minute, iv_min),
                    "weekday_name": SWEDISH_WEEKDAYS_FULL[wd_idx],
                    "weekday_short": SWEDISH_WEEKDAYS_SHORT[wd_idx],
                    "kw": round(kw, 4),
                }
            )

        if is_active and top_peaks:
            veab_avg = round(
                sum(p["kw"] for p in top_peaks) / len(top_peaks),
                4,
            )
        else:
            veab_avg = 0.0

        return {
            "month": month_prefix,
            "veab_avg_kw": veab_avg,
            "top_peaks": top_peaks,
            "max_raw_kw": round(max_raw_kw, 4),
            "is_active_month": is_active,
        }

    @callback
    def get_month_summary(
        self, year: int, month: int, now: datetime | None = None
    ) -> MonthSummaryDict:
        """Hämtar månadssammanfattning (live-beräknad för innevarande månad, annars lagrad)."""
        ref_now = now or dt_util.now()
        if year == ref_now.year and month == ref_now.month:
            return self._compute_month_summary(
                year, month, include_ongoing_locked=True, now=ref_now
            )
        month_key = f"{year:04d}-{month:02d}"
        if any(d.startswith(month_key) for d in self.storage.daily_slots):
            return self._compute_month_summary(year, month)
        stored = self.storage.monthly_summaries.get(month_key)
        if stored is not None:
            return stored
        return {
            "month": month_key,
            "veab_avg_kw": 0.0,
            "top_peaks": [],
            "max_raw_kw": 0.0,
            "is_active_month": month in self.config.active_months,
        }

    @callback
    def _recompute_metrics(self, now: datetime) -> None:
        """Uppdaterar samtliga 7 sensorvärden utifrån aktuell tidpunkt och historik."""
        today = now.date()
        cur_month = self.get_month_summary(today.year, today.month, now=now)
        day_eval = self.evaluate_day(today, include_ongoing_locked=True, now=now)

        # Innevarande ISO-vecka (Måndag .. Söndag)
        monday = today - timedelta(days=today.weekday())
        weekly_valid_kw = 0.0
        weekly_valid_date: str | None = None
        weekly_valid_win: str | None = None
        weekly_raw_kw = 0.0
        weekly_raw_date: str | None = None

        for offset in range(7):
            d_curr = monday + timedelta(days=offset)
            if d_curr > today:
                break
            d_eval = self.evaluate_day(
                d_curr,
                include_ongoing_locked=(d_curr == today),
                now=now,
            )
            if (
                d_eval.valid_peak_kw is not None
                and d_eval.valid_peak_kw > weekly_valid_kw
            ):
                weekly_valid_kw = d_eval.valid_peak_kw
                weekly_valid_date = d_curr.isoformat()
                weekly_valid_win = d_eval.valid_window
            if d_eval.raw_peak_kw > weekly_raw_kw:
                weekly_raw_kw = d_eval.raw_peak_kw
                weekly_raw_date = d_curr.isoformat()

        prev_key = previous_month_key(today)
        prev_year = int(prev_key[:4])
        prev_month_num = int(prev_key[5:7])
        prev_summary = self.get_month_summary(prev_year, prev_month_num, now=now)

        self.metrics = ComputedMetrics(
            monthly_average_kw=cur_month["veab_avg_kw"],
            is_active_month=cur_month["is_active_month"],
            monthly_peaks=cur_month["top_peaks"],
            daily_peak_kw=day_eval.valid_peak_kw or 0.0,
            daily_peak_window=day_eval.valid_window,
            is_active_day=day_eval.has_valid_window,
            raw_daily_max_kw=day_eval.raw_peak_kw,
            raw_daily_max_window=day_eval.raw_window,
            weekly_peak_kw=weekly_valid_kw,
            weekly_peak_date=weekly_valid_date,
            weekly_peak_window=weekly_valid_win,
            raw_weekly_max_kw=weekly_raw_kw,
            raw_weekly_max_date=weekly_raw_date,
            previous_month_str=prev_key,
            previous_month_is_active=prev_summary["is_active_month"],
            previous_month_average_kw=prev_summary["veab_avg_kw"],
            previous_month_peaks=prev_summary["top_peaks"],
        )

    @callback
    def force_time_step(self, target_dt: datetime) -> None:
        """Hjälpmetod för deterministisk framspolning av tid till specifik lokal tidpunkt."""
        local_dt = dt_util.as_local(target_dt)
        current_state = self.hass.states.get(self.config.source_entity)
        current_kw = parse_power_state_to_kw(current_state)
        self._integrate_until(local_dt, new_power_kw=current_kw)
        self._recompute_metrics(local_dt)
        self._notify_listeners()


def local_midnight(day_date: date) -> datetime:
    """Returnerar lokal midnatt (00:00:00) för angivet datum."""
    naive = datetime.combine(day_date, time(0, 0, 0))
    return naive.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
