# Version: 2026-12-06 - Konstanter och standardvärden enligt VEAB:s säsongsmodell
"""Konstanter och standardinställningar för Elnät Effekttoppar."""

from typing import Final

from homeassistant.const import Platform

DOMAIN: Final[str] = "elnat_effekttoppar"
VERSION: Final[str] = "0.1.0"
PLATFORMS: Final[list[Platform]] = [Platform.SENSOR]

# Lagringskonstanter
STORAGE_VERSION: Final[int] = 1
STORAGE_KEY_PREFIX: Final[str] = DOMAIN
RETENTION_DAYS: Final[int] = 400
RETENTION_MONTHS: Final[int] = 36
SAVE_DELAY_SECONDS: Final[float] = 60.0

# Frontend & statiska resurser
STATIC_URL_PATH: Final[str] = f"/api/{DOMAIN}/static/{DOMAIN}-card.js"
CARD_FILENAME: Final[str] = f"{DOMAIN}-card.js"

# Konfigurationsnycklar
CONF_NAME: Final[str] = "name"
CONF_SOURCE_ENTITY: Final[str] = "source_entity"
CONF_ACTIVE_MONTHS: Final[str] = "active_months"
CONF_ACTIVE_WEEKDAYS: Final[str] = "active_weekdays"
CONF_EXCLUDE_HOLIDAYS: Final[str] = "exclude_holidays"
CONF_DAY_START_HOUR: Final[str] = "day_start_hour"
CONF_DAY_END_HOUR: Final[str] = "day_end_hour"
CONF_PEAKS_COUNT: Final[str] = "peaks_count"
CONF_ONE_PEAK_PER_DAY: Final[str] = "one_peak_per_day"
CONF_INTERVAL_MINUTES: Final[str] = "interval_minutes"

# Standardvärden enligt Växjö Energi (VEAB) säsongsmodell (nov-mars, mån-fre 07-20)
DEFAULT_NAME: Final[str] = "Effekttoppar"
DEFAULT_ACTIVE_MONTHS: Final[list[int]] = [11, 12, 1, 2, 3]
DEFAULT_ACTIVE_WEEKDAYS: Final[list[int]] = [0, 1, 2, 3, 4]
DEFAULT_EXCLUDE_HOLIDAYS: Final[bool] = True
DEFAULT_DAY_START_HOUR: Final[int] = 7
DEFAULT_DAY_END_HOUR: Final[int] = 20
DEFAULT_PEAKS_COUNT: Final[int] = 3
DEFAULT_ONE_PEAK_PER_DAY: Final[bool] = True
DEFAULT_INTERVAL_MINUTES: Final[str] = "60"

ALLOWED_INTERVALS: Final[tuple[str, ...]] = ("60", "15")

# Svenska visningsnamn för veckodagar och månader i attribut och WebSocket-svar
SWEDISH_WEEKDAYS_FULL: Final[tuple[str, ...]] = (
    "Måndag",
    "Tisdag",
    "Onsdag",
    "Torsdag",
    "Fredag",
    "Lördag",
    "Söndag",
)
SWEDISH_WEEKDAYS_SHORT: Final[tuple[str, ...]] = (
    "Mån",
    "Tis",
    "Ons",
    "Tor",
    "Fre",
    "Lör",
    "Sön",
)
SWEDISH_MONTHS_FULL: Final[tuple[str, ...]] = (
    "",
    "Januari",
    "Februari",
    "Mars",
    "April",
    "Maj",
    "Juni",
    "Juli",
    "Augusti",
    "September",
    "Oktober",
    "November",
    "December",
)
SWEDISH_MONTHS_SHORT: Final[tuple[str, ...]] = (
    "",
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Maj",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Okt",
    "Nov",
    "Dec",
)

# Sensornycklar
SENSOR_MONTHLY_AVERAGE: Final[str] = "monthly_average"
SENSOR_MONTHLY_PEAK_1: Final[str] = "monthly_peak_1"
SENSOR_MONTHLY_PEAK_2: Final[str] = "monthly_peak_2"
SENSOR_MONTHLY_PEAK_3: Final[str] = "monthly_peak_3"
SENSOR_DAILY_PEAK: Final[str] = "daily_peak"
SENSOR_WEEKLY_PEAK: Final[str] = "weekly_peak"
SENSOR_PREVIOUS_MONTH_AVERAGE: Final[str] = "previous_month_average"
