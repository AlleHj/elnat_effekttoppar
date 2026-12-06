# Version: 2026-12-06 - WebSocket-API för grafdata per dag, vecka, månad och år
"""WebSocket-API för Elnät Effekttoppar och dess Lovelace-kort."""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from typing import Any

import probatio as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    SWEDISH_MONTHS_FULL,
    SWEDISH_MONTHS_SHORT,
    SWEDISH_WEEKDAYS_FULL,
    SWEDISH_WEEKDAYS_SHORT,
)
from .coordinator import ElnatEffekttopparCoordinator
from .models import PeakRecordDict, SlotRecordDict, format_time_window

DATA_WS_REGISTERED = f"{DOMAIN}_ws_registered"


@callback
def async_register_websocket_commands(hass: HomeAssistant) -> None:
    """Registrerar komponentens WebSocket-kommandon en gång per Home Assistant-instans."""
    if hass.data.get(DATA_WS_REGISTERED):
        return
    websocket_api.async_register_command(hass, ws_list_entries)
    websocket_api.async_register_command(hass, ws_get_view_data)
    hass.data[DATA_WS_REGISTERED] = True


def _resolve_coordinator(
    hass: HomeAssistant, entry_id: str | None
) -> tuple[str, str, ElnatEffekttopparCoordinator] | None:
    """Hämtar begärd eller första laddade koordinatorinstans för komponenten."""
    loaded_entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not loaded_entries:
        return None
    if entry_id:
        for entry in loaded_entries:
            if entry.entry_id == entry_id:
                coord: ElnatEffekttopparCoordinator = entry.runtime_data
                return (entry.entry_id, entry.title, coord)
        return None

    first = loaded_entries[0]
    first_coord: ElnatEffekttopparCoordinator = first.runtime_data
    return (first.entry_id, first.title, first_coord)


def _format_peak_for_ui(peak: PeakRecordDict) -> dict[str, Any]:
    """Kompletterar en månadstopp med kompakt svenskt datumformat för KPI-brickorna."""
    d_obj = date.fromisoformat(peak["date"])
    month_short = SWEDISH_MONTHS_SHORT[d_obj.month].lower()
    return {
        **peak,
        "kw": round(peak["kw"], 2),
        "day_month_label": f"{peak['weekday_short']} {d_obj.day} {month_short}",
    }


def _build_day_bars(
    coordinator: ElnatEffekttopparCoordinator,
    target_date: date,
    now: datetime,
    month_peaks: list[PeakRecordDict],
) -> list[dict[str, Any]]:
    """Bygger datapunkter (24 timmar eller 96 kvartar) för Dagsvyn."""
    date_iso = target_date.isoformat()
    stored_slots = coordinator.storage.daily_slots.get(date_iso, [])

    # Välj 15-minutersupplösning om dagen har 15-minutersdata eller är idag i 15m-läge
    if any(s["interval_minutes"] == 15 for s in stored_slots):
        interval = 15
    elif target_date == now.date():
        interval = coordinator.config.interval_minutes
    elif stored_slots:
        interval = stored_slots[0]["interval_minutes"]
    else:
        interval = coordinator.config.interval_minutes

    slot_map: dict[tuple[int, int], SlotRecordDict] = {
        (s["hour"], s["minute"]): s for s in stored_slots
    }

    ongoing_hm: tuple[int, int] | None = None
    ongoing_kw = 0.0
    if target_date == now.date():
        live_info = coordinator.get_ongoing_live_slot(now)
        if live_info is not None and interval == coordinator.config.interval_minutes:
            ongoing_hm = (live_info[0], live_info[1])
            ongoing_kw = live_info[2]

    # Map över månadstoppar som infaller på just detta datum
    month_rank_by_hm: dict[tuple[int, int], int] = {
        (p["hour"], p["minute"]): p["rank"]
        for p in month_peaks
        if p["date"] == date_iso
    }

    total_steps = (24 * 60) // interval
    raw_points: list[tuple[int, int, float, bool, bool]] = []
    max_valid_kw = 0.0
    day_peak_hm: tuple[int, int] | None = None

    for step in range(total_steps):
        total_min = step * interval
        hour = total_min // 60
        minute = total_min % 60
        is_current = ongoing_hm == (hour, minute)
        existing = slot_map.get((hour, minute))

        if existing is not None:
            kw = existing["avg_kw"]
            is_valid = existing["is_valid_tariff"]
        elif is_current:
            kw = ongoing_kw
            is_valid = coordinator.is_valid_tariff_slot(target_date, hour)
        else:
            kw = 0.0
            is_valid = coordinator.is_valid_tariff_slot(target_date, hour)

        raw_points.append((hour, minute, kw, is_valid, is_current))
        if is_valid and kw > max_valid_kw:
            max_valid_kw = kw
            day_peak_hm = (hour, minute)

    wd_short = SWEDISH_WEEKDAYS_SHORT[target_date.weekday()]
    m_short = SWEDISH_MONTHS_SHORT[target_date.month].lower()
    date_label = f"{wd_short} {target_date.day} {m_short} {target_date.year}"

    bars: list[dict[str, Any]] = []
    for idx, (hour, minute, kw, is_valid, is_current) in enumerate(raw_points):
        rank = month_rank_by_hm.get((hour, minute))
        is_day_peak = day_peak_hm == (hour, minute) and kw > 0.0

        if is_day_peak:
            status = "day_peak"
        elif is_valid:
            status = "valid"
        else:
            status = "inactive_gray"

        if rank is not None:
            reason = f"Ingår i månadens topp {coordinator.config.peaks_count} (#{rank})"
        elif is_day_peak:
            reason = "Dagens högsta giltiga vardagstopp"
        else:
            reason = coordinator.classify_slot_reason(target_date, hour)

        bars.append(
            {
                "index": idx,
                "date": date_iso,
                "hour": hour,
                "minute": minute,
                "label": f"{hour:02d}:{minute:02d}"
                if interval == 15
                else f"{hour:02d}:00",
                "axis_label": f"{hour:02d}" if minute == 0 else "",
                "time_window": format_time_window(hour, minute, interval),
                "kw": round(kw, 3),
                "status": status,
                "is_valid_tariff": is_valid,
                "is_current_hour": is_current,
                "is_month_top_n": rank is not None,
                "month_rank": rank,
                "tooltip_meta": {
                    "date_label": date_label,
                    "reason": reason,
                    "is_current_hour": is_current,
                },
            }
        )
    return bars


def _build_daily_bar_item(
    coordinator: ElnatEffekttopparCoordinator,
    day_date: date,
    now: datetime,
    month_ranks_by_date: dict[str, int],
    short_axis_label: str,
) -> dict[str, Any]:
    """Bygger en rik dygnspost för Veckovyn eller Månadsvyn (inkl. natt-skuggstapel)."""
    d_iso = day_date.isoformat()
    is_today = day_date == now.date()
    day_eval = coordinator.evaluate_day(
        day_date, include_ongoing_locked=is_today, now=now
    )
    rank = month_ranks_by_date.get(d_iso)

    valid_kw = round(day_eval.valid_peak_kw or 0.0, 3)
    raw_kw = round(day_eval.raw_peak_kw, 3)
    has_higher_night_peak = (
        day_eval.has_valid_window and raw_kw > valid_kw and raw_kw > 0.0
    )

    if rank is not None:
        status = "top_peak"
        reason = f"Ingår i månadens topp {coordinator.config.peaks_count} (#{rank})"
    elif day_eval.has_valid_window:
        status = "valid"
        reason = (
            f"Giltigt vardagsdygn ({coordinator.config.day_start_hour:02d}:00–"
            f"{coordinator.config.day_end_hour:02d}:00)"
        )
    else:
        status = "inactive_gray"
        reason = coordinator.classify_slot_reason(
            day_date, coordinator.config.day_start_hour
        )

    wd_short = SWEDISH_WEEKDAYS_SHORT[day_date.weekday()]
    m_short = SWEDISH_MONTHS_SHORT[day_date.month].lower()

    return {
        "date": d_iso,
        "day_number": day_date.day,
        "label": short_axis_label,
        "full_label": f"{wd_short} {day_date.day} {m_short} {day_date.year}",
        "weekday_short": wd_short,
        "valid_kw": valid_kw,
        "raw_kw": raw_kw,
        "display_kw": valid_kw if day_eval.has_valid_window else raw_kw,
        "valid_window": day_eval.valid_window,
        "raw_window": day_eval.raw_window,
        "has_valid_window": day_eval.has_valid_window,
        "has_higher_night_peak": has_higher_night_peak,
        "is_month_top_n": rank is not None,
        "month_rank": rank,
        "is_today": is_today,
        "status": status,
        "reason": reason,
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/list_entries",
    }
)
@callback
def ws_list_entries(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Returnerar alla konfigurerade instanser av Elnät Effekttoppar för kort-editorn."""
    entries = [
        {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "source_entity": entry.runtime_data.config.source_entity,
        }
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
    ]
    connection.send_result(msg["id"], {"entries": entries})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/get_view_data",
        vol.Optional("entry_id"): str,
        vol.Required("view"): vol.In(["day", "week", "month", "year"]),
        vol.Optional("target_date"): str,
    }
)
@websocket_api.async_response
async def ws_get_view_data(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Returnerar skräddarsydd grafdata och KPI-sammanfattning för vald vy och period."""
    resolved = _resolve_coordinator(hass, msg.get("entry_id"))
    if resolved is None:
        connection.send_error(
            msg["id"],
            "not_found",
            "Ingen aktiv instans av Elnät Effekttoppar hittades.",
        )
        return

    resolved_entry_id, entry_title, coordinator = resolved
    now = dt_util.now()
    today = now.date()

    raw_target = msg.get("target_date")
    if raw_target:
        try:
            target_date = date.fromisoformat(raw_target)
        except ValueError:
            connection.send_error(
                msg["id"],
                "invalid_date",
                f"Ogiltigt ISO-datum: {raw_target}",
            )
            return
    else:
        target_date = today

    await coordinator._async_ensure_holiday_years(
        {target_date.year - 1, target_date.year, target_date.year + 1}
    )

    view: str = msg["view"]
    month_summary = coordinator.get_month_summary(
        target_date.year, target_date.month, now=now
    )
    formatted_peaks = [_format_peak_for_ui(p) for p in month_summary["top_peaks"]]
    month_label = f"{SWEDISH_MONTHS_FULL[target_date.month]} {target_date.year}"

    if view == "day":
        wd_full = SWEDISH_WEEKDAYS_FULL[target_date.weekday()]
        m_short = SWEDISH_MONTHS_SHORT[target_date.month].lower()
        period_label = f"{wd_full} {target_date.day} {m_short} {target_date.year}"
        bars = _build_day_bars(
            coordinator, target_date, now, month_summary["top_peaks"]
        )

    elif view == "week":
        monday = target_date - timedelta(days=target_date.weekday())
        sunday = monday + timedelta(days=6)
        iso_week = target_date.isocalendar().week
        m1 = SWEDISH_MONTHS_SHORT[monday.month].lower()
        m2 = SWEDISH_MONTHS_SHORT[sunday.month].lower()
        if monday.month == sunday.month:
            period_label = (
                f"Vecka {iso_week} • {monday.day}–{sunday.day} {m1} {sunday.year}"
            )
        else:
            period_label = f"Vecka {iso_week} • {monday.day} {m1} – {sunday.day} {m2} {sunday.year}"

        # En vecka kan spänna över ett månadsskifte – hämta månadstoppar för båda månaderna
        ranks_by_date: dict[str, int] = {}
        for ym in {(monday.year, monday.month), (sunday.year, sunday.month)}:
            ms = coordinator.get_month_summary(ym[0], ym[1], now=now)
            for p in ms["top_peaks"]:
                ranks_by_date[p["date"]] = p["rank"]

        bars = []
        for offset in range(7):
            d_curr = monday + timedelta(days=offset)
            wd_s = SWEDISH_WEEKDAYS_SHORT[d_curr.weekday()]
            lbl = f"{wd_s} {d_curr.day}/{d_curr.month}"
            bars.append(
                _build_daily_bar_item(coordinator, d_curr, now, ranks_by_date, lbl)
            )

    elif view == "month":
        period_label = month_label
        days_in_month = calendar.monthrange(target_date.year, target_date.month)[1]
        ranks_by_date = {p["date"]: p["rank"] for p in month_summary["top_peaks"]}
        bars = []
        for day_num in range(1, days_in_month + 1):
            d_curr = date(target_date.year, target_date.month, day_num)
            bars.append(
                _build_daily_bar_item(
                    coordinator, d_curr, now, ranks_by_date, str(day_num)
                )
            )

    else:  # view == "year"
        period_label = str(target_date.year)
        year_summaries = [
            coordinator.get_month_summary(target_date.year, m_idx, now=now)
            for m_idx in range(1, 13)
        ]
        highest_veab_avg = max(
            (s["veab_avg_kw"] for s in year_summaries if s["is_active_month"]),
            default=0.0,
        )
        bars = []
        for m_idx, s_month in enumerate(year_summaries, start=1):
            veab_kw = round(s_month["veab_avg_kw"], 3)
            raw_kw = round(s_month["max_raw_kw"], 3)
            is_act = s_month["is_active_month"]
            if is_act and veab_kw > 0.0 and veab_kw == highest_veab_avg:
                m_status = "top_peak"
            elif is_act:
                m_status = "valid"
            else:
                m_status = "inactive_gray"

            bars.append(
                {
                    "month": f"{target_date.year:04d}-{m_idx:02d}",
                    "month_num": m_idx,
                    "target_date": f"{target_date.year:04d}-{m_idx:02d}-01",
                    "label": SWEDISH_MONTHS_SHORT[m_idx],
                    "full_label": f"{SWEDISH_MONTHS_FULL[m_idx]} {target_date.year}",
                    "veab_avg_kw": veab_kw,
                    "max_raw_kw": raw_kw,
                    "display_kw": veab_kw if is_act else raw_kw,
                    "has_higher_raw_peak": is_act and raw_kw > veab_kw and raw_kw > 0.0,
                    "is_active_month": is_act,
                    "recorded_peaks_count": len(s_month["top_peaks"]),
                    "peaks": [_format_peak_for_ui(p) for p in s_month["top_peaks"]],
                    "status": m_status,
                }
            )

    cfg = coordinator.config
    connection.send_result(
        msg["id"],
        {
            "entry_id": resolved_entry_id,
            "title": entry_title,
            "view": view,
            "target_date": target_date.isoformat(),
            "today_date": today.isoformat(),
            "period_label": period_label,
            "month_label": month_label,
            "is_active_month": month_summary["is_active_month"],
            "monthly_average_kw": round(month_summary["veab_avg_kw"], 2),
            "recorded_peaks_count": len(formatted_peaks),
            "peaks_count": cfg.peaks_count,
            "top_peaks": formatted_peaks,
            "settings": {
                "active_months": cfg.active_months,
                "active_weekdays": cfg.active_weekdays,
                "exclude_holidays": cfg.exclude_holidays,
                "day_start_hour": cfg.day_start_hour,
                "day_end_hour": cfg.day_end_hour,
                "peaks_count": cfg.peaks_count,
                "one_peak_per_day": cfg.one_peak_per_day,
                "interval_minutes": cfg.interval_minutes,
            },
            "bars": bars,
        },
    )
