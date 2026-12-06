# Version: 2026-12-06 - Konfigurationsflöde och OptionsFlow med moderna HA-selektorer
"""Konfigurationsflöde (ConfigFlow och OptionsFlow) för Elnät Effekttoppar."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import probatio as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    ALLOWED_INTERVALS,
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
    DEFAULT_DAY_END_HOUR,
    DEFAULT_DAY_START_HOUR,
    DEFAULT_EXCLUDE_HOLIDAYS,
    DEFAULT_INTERVAL_MINUTES,
    DEFAULT_NAME,
    DEFAULT_ONE_PEAK_PER_DAY,
    DEFAULT_PEAKS_COUNT,
    DOMAIN,
)


def _normalize_int_list(raw: Any, fallback: list[int]) -> list[int]:
    """Konverterar en lista med strängar eller heltal till en ren lista av heltal."""
    if not isinstance(raw, (list, tuple)):
        return list(fallback)
    result: list[int] = []
    for item in raw:
        try:
            val = int(item)
        except (TypeError, ValueError):
            continue
        if val not in result:
            result.append(val)
    return result


def _normalize_tariff_input(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Normaliserar användarens formulärinmatning till konsekventa typer."""
    interval_str = str(user_input.get(CONF_INTERVAL_MINUTES, DEFAULT_INTERVAL_MINUTES))
    if interval_str not in ALLOWED_INTERVALS:
        interval_str = DEFAULT_INTERVAL_MINUTES

    return {
        CONF_SOURCE_ENTITY: str(user_input[CONF_SOURCE_ENTITY]),
        CONF_ACTIVE_MONTHS: _normalize_int_list(
            user_input.get(CONF_ACTIVE_MONTHS), DEFAULT_ACTIVE_MONTHS
        ),
        CONF_ACTIVE_WEEKDAYS: _normalize_int_list(
            user_input.get(CONF_ACTIVE_WEEKDAYS), DEFAULT_ACTIVE_WEEKDAYS
        ),
        CONF_EXCLUDE_HOLIDAYS: bool(
            user_input.get(CONF_EXCLUDE_HOLIDAYS, DEFAULT_EXCLUDE_HOLIDAYS)
        ),
        CONF_DAY_START_HOUR: int(
            user_input.get(CONF_DAY_START_HOUR, DEFAULT_DAY_START_HOUR)
        ),
        CONF_DAY_END_HOUR: int(user_input.get(CONF_DAY_END_HOUR, DEFAULT_DAY_END_HOUR)),
        CONF_PEAKS_COUNT: int(user_input.get(CONF_PEAKS_COUNT, DEFAULT_PEAKS_COUNT)),
        CONF_ONE_PEAK_PER_DAY: bool(
            user_input.get(CONF_ONE_PEAK_PER_DAY, DEFAULT_ONE_PEAK_PER_DAY)
        ),
        CONF_INTERVAL_MINUTES: interval_str,
    }


def _build_tariff_schema(defaults: Mapping[str, Any], include_name: bool) -> vol.Schema:
    """Bygger voluptuous-schema med moderna selektorer för ConfigFlow eller OptionsFlow."""
    fields: dict[Any, Any] = {}

    if include_name:
        fields[
            vol.Required(CONF_NAME, default=str(defaults.get(CONF_NAME, DEFAULT_NAME)))
        ] = TextSelector(TextSelectorConfig(type=TextSelectorType.TEXT))

    source_default = defaults.get(CONF_SOURCE_ENTITY)
    if isinstance(source_default, str) and source_default:
        fields[vol.Required(CONF_SOURCE_ENTITY, default=source_default)] = (
            EntitySelector(EntitySelectorConfig(domain="sensor", device_class="power"))
        )
    else:
        fields[vol.Required(CONF_SOURCE_ENTITY)] = EntitySelector(
            EntitySelectorConfig(domain="sensor", device_class="power")
        )

    default_months = [
        str(m)
        for m in _normalize_int_list(
            defaults.get(CONF_ACTIVE_MONTHS), DEFAULT_ACTIVE_MONTHS
        )
    ]
    default_weekdays = [
        str(d)
        for d in _normalize_int_list(
            defaults.get(CONF_ACTIVE_WEEKDAYS), DEFAULT_ACTIVE_WEEKDAYS
        )
    ]

    fields[vol.Required(CONF_ACTIVE_MONTHS, default=default_months)] = SelectSelector(
        SelectSelectorConfig(
            options=[str(m) for m in range(1, 13)],
            multiple=True,
            mode=SelectSelectorMode.DROPDOWN,
            translation_key="active_months",
        )
    )
    fields[vol.Required(CONF_ACTIVE_WEEKDAYS, default=default_weekdays)] = (
        SelectSelector(
            SelectSelectorConfig(
                options=[str(d) for d in range(7)],
                multiple=True,
                mode=SelectSelectorMode.DROPDOWN,
                translation_key="active_weekdays",
            )
        )
    )
    fields[
        vol.Required(
            CONF_EXCLUDE_HOLIDAYS,
            default=bool(defaults.get(CONF_EXCLUDE_HOLIDAYS, DEFAULT_EXCLUDE_HOLIDAYS)),
        )
    ] = BooleanSelector()
    fields[
        vol.Required(
            CONF_DAY_START_HOUR,
            default=int(defaults.get(CONF_DAY_START_HOUR, DEFAULT_DAY_START_HOUR)),
        )
    ] = NumberSelector(
        NumberSelectorConfig(min=0, max=23, step=1, mode=NumberSelectorMode.BOX)
    )
    fields[
        vol.Required(
            CONF_DAY_END_HOUR,
            default=int(defaults.get(CONF_DAY_END_HOUR, DEFAULT_DAY_END_HOUR)),
        )
    ] = NumberSelector(
        NumberSelectorConfig(min=1, max=24, step=1, mode=NumberSelectorMode.BOX)
    )
    fields[
        vol.Required(
            CONF_PEAKS_COUNT,
            default=int(defaults.get(CONF_PEAKS_COUNT, DEFAULT_PEAKS_COUNT)),
        )
    ] = NumberSelector(
        NumberSelectorConfig(min=1, max=10, step=1, mode=NumberSelectorMode.BOX)
    )
    fields[
        vol.Required(
            CONF_ONE_PEAK_PER_DAY,
            default=bool(defaults.get(CONF_ONE_PEAK_PER_DAY, DEFAULT_ONE_PEAK_PER_DAY)),
        )
    ] = BooleanSelector()
    fields[
        vol.Required(
            CONF_INTERVAL_MINUTES,
            default=str(defaults.get(CONF_INTERVAL_MINUTES, DEFAULT_INTERVAL_MINUTES)),
        )
    ] = SelectSelector(
        SelectSelectorConfig(
            options=list(ALLOWED_INTERVALS),
            multiple=False,
            mode=SelectSelectorMode.DROPDOWN,
            translation_key="interval_minutes",
        )
    )

    return vol.Schema(fields)


class ElnatEffekttopparConfigFlow(ConfigFlow, domain=DOMAIN):
    """Hanterar nyinstallation av Elnät Effekttoppar i Home Assistants UI."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Returnerar OptionsFlow-hanteraren för att ändra tariffinställningar."""
        return ElnatEffekttopparOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Visar och validerar initiala konfigurationssteget för användaren."""
        errors: dict[str, str] = {}

        if user_input is not None:
            normalized = _normalize_tariff_input(user_input)
            if normalized[CONF_DAY_START_HOUR] >= normalized[CONF_DAY_END_HOUR]:
                errors["base"] = "invalid_hour_range"
            else:
                await self.async_set_unique_id(normalized[CONF_SOURCE_ENTITY])
                self._abort_if_unique_id_configured()

                title = (
                    str(user_input.get(CONF_NAME, DEFAULT_NAME)).strip() or DEFAULT_NAME
                )
                return self.async_create_entry(
                    title=title,
                    data={CONF_NAME: title, **normalized},
                    options=normalized,
                )

        defaults: Mapping[str, Any] = user_input if user_input is not None else {}
        return self.async_show_form(
            step_id="user",
            data_schema=_build_tariff_schema(defaults, include_name=True),
            errors=errors,
        )


class ElnatEffekttopparOptionsFlow(OptionsFlow):
    """Hanterar ändring av tariffregler efter att integrationen installerats."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Visar och validerar inställningsformuläret för befintlig instans."""
        errors: dict[str, str] = {}
        merged_current: dict[str, Any] = {
            **self.config_entry.data,
            **self.config_entry.options,
        }

        if user_input is not None:
            normalized = _normalize_tariff_input(user_input)
            if normalized[CONF_DAY_START_HOUR] >= normalized[CONF_DAY_END_HOUR]:
                errors["base"] = "invalid_hour_range"
            else:
                new_source = normalized[CONF_SOURCE_ENTITY]
                if new_source != self.config_entry.unique_id:
                    self.hass.config_entries.async_update_entry(
                        self.config_entry,
                        unique_id=new_source,
                    )
                return self.async_create_entry(title="", data=normalized)

        defaults: Mapping[str, Any] = (
            user_input if user_input is not None else merged_current
        )
        return self.async_show_form(
            step_id="init",
            data_schema=_build_tariff_schema(defaults, include_name=False),
            errors=errors,
        )
