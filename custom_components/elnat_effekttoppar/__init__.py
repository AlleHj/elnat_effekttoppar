# Version: 2026-12-06 - Livscykelhantering, WebSocket-API och auto-registrering av Lovelace-kort
"""Home Assistant-integration för mätning och visualisering av effekttoppar (VEAB)."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace import LOVELACE_DATA, MODE_STORAGE
from homeassistant.components.lovelace.resources import ResourceStorageCollection
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import CARD_FILENAME, DOMAIN, PLATFORMS, STATIC_URL_PATH, VERSION
from .coordinator import ElnatEffekttopparCoordinator
from .storage import EffekttopparStorage
from .websocket_api import async_register_websocket_commands

_LOGGER = logging.getLogger(__name__)

type ElnatEffekttopparConfigEntry = ConfigEntry[ElnatEffekttopparCoordinator]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
DATA_FRONTEND_REGISTERED = f"{DOMAIN}_frontend_registered"


async def async_register_frontend_card(hass: HomeAssistant) -> None:
    """Registrerar statisk JS-fil och lägger automatiskt till kortet i Lovelace-resurser."""
    if hass.data.get(DATA_FRONTEND_REGISTERED):
        return

    card_path = Path(__file__).parent / "frontend" / CARD_FILENAME
    versioned_url = f"{STATIC_URL_PATH}?v={VERSION}"

    if getattr(hass, "http", None) is not None:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL_PATH, str(card_path), cache_headers=False)]
        )

    lovelace_data = hass.data.get(LOVELACE_DATA)
    if (
        lovelace_data is not None
        and lovelace_data.resource_mode == MODE_STORAGE
        and isinstance(lovelace_data.resources, ResourceStorageCollection)
    ):
        resources = lovelace_data.resources
        if not resources.loaded:
            await resources.async_load()

        existing_item = next(
            (
                item
                for item in resources.async_items()
                if str(item.get("url", "")).split("?", maxsplit=1)[0] == STATIC_URL_PATH
            ),
            None,
        )
        if existing_item is None:
            await resources.async_create_item(
                {"res_type": "module", "url": versioned_url}
            )
            _LOGGER.debug("Registrerade Lovelace-resurs: %s", versioned_url)
        elif existing_item.get("url") != versioned_url:
            await resources.async_update_item(
                existing_item["id"],
                {"res_type": "module", "url": versioned_url},
            )
            _LOGGER.debug("Uppdaterade Lovelace-resurs till: %s", versioned_url)
    else:
        add_extra_js_url(hass, versioned_url)

    hass.data[DATA_FRONTEND_REGISTERED] = True


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registrerar globala WebSocket-kommandon och Lovelace-resurser vid start."""
    async_register_websocket_commands(hass)
    await async_register_frontend_card(hass)
    return True


async def _async_options_updated(
    hass: HomeAssistant, entry: ElnatEffekttopparConfigEntry
) -> None:
    """Anropas när användaren sparar ändrade tariffregler i OptionsFlow."""
    await entry.runtime_data.async_handle_options_update(entry)


async def async_setup_entry(
    hass: HomeAssistant, entry: ElnatEffekttopparConfigEntry
) -> bool:
    """Konfigurerar en instans av Elnät Effekttoppar med typad runtime_data och sensorer."""
    async_register_websocket_commands(hass)
    await async_register_frontend_card(hass)

    storage = EffekttopparStorage(hass, entry.entry_id)
    coordinator = ElnatEffekttopparCoordinator(hass, entry, storage)
    await coordinator.async_setup()

    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _async_on_hass_stop(_event: Event) -> None:
        """Sparar pågående ackumulator till disk när Home Assistant stängs ned."""
        await coordinator.async_shutdown()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_on_hass_stop)
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: ElnatEffekttopparConfigEntry
) -> bool:
    """Laddar ur plattformar, städar upp lyssnare/timers och sparar tillstånd."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        await entry.runtime_data.async_shutdown()
    return unload_ok
