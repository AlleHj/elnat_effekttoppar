# Version: 2026-12-06 - Tester för statisk sökväg och Lovelace-registrering av grafkortet
"""Tester för auto-registrering av Lovelace-kortet och frontend-resursen."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.components.lovelace import (
    LOVELACE_DATA,
    MODE_STORAGE,
    MODE_YAML,
    LovelaceData,
)
from homeassistant.components.lovelace.resources import ResourceStorageCollection
from homeassistant.core import HomeAssistant

from custom_components.elnat_effekttoppar import (
    DATA_FRONTEND_REGISTERED,
    async_register_frontend_card,
)
from custom_components.elnat_effekttoppar.const import (
    CARD_FILENAME,
    STATIC_URL_PATH,
    VERSION,
)


def test_frontend_card_js_file_structure() -> None:
    """Verifierar att bundlad Web Component-fil finns och innehåller alla nyckelfunktioner."""
    js_path = (
        Path(__file__).resolve().parents[1]
        / "custom_components"
        / "elnat_effekttoppar"
        / "frontend"
        / CARD_FILENAME
    )
    assert js_path.is_file()
    content = js_path.read_text(encoding="utf-8")

    assert "elnat-effekttoppar-card" in content
    assert "elnat-effekttoppar-card-editor" in content
    assert "getConfigElement" in content
    assert "window.customCards" in content
    assert "Sommarperiod (apr–okt) – Ingen effektavgift" in content
    assert "bar-shadow-night" in content
    assert "avg-ref-line" in content


async def test_lovelace_storage_create_and_version_update(hass: HomeAssistant) -> None:
    """Verifierar skapande och versionsuppdatering av Lovelace-resurs i storage-läge."""
    mock_http = MagicMock()
    mock_http.async_register_static_paths = AsyncMock()
    hass.http = mock_http

    mock_resources = MagicMock(spec=ResourceStorageCollection)
    mock_resources.loaded = False
    mock_resources.async_load = AsyncMock()
    mock_resources.async_items = MagicMock(return_value=[])
    mock_resources.async_create_item = AsyncMock()
    mock_resources.async_update_item = AsyncMock()

    hass.data[LOVELACE_DATA] = LovelaceData(
        resource_mode=MODE_STORAGE,
        dashboards={},
        resources=mock_resources,
        yaml_dashboards={},
    )

    hass.data.pop(DATA_FRONTEND_REGISTERED, None)
    await async_register_frontend_card(hass)

    mock_http.async_register_static_paths.assert_awaited_once()
    mock_resources.async_load.assert_awaited_once()
    mock_resources.async_create_item.assert_awaited_once_with(
        {"res_type": "module", "url": f"{STATIC_URL_PATH}?v={VERSION}"}
    )

    # Idempotens: andra anropet gör ingenting eftersom flaggan är satt
    await async_register_frontend_card(hass)
    assert mock_resources.async_create_item.await_count == 1

    # Simulera gammal version i Lovelace-resurserna -> ska uppdatera till ny ?v=VERSION
    hass.data.pop(DATA_FRONTEND_REGISTERED, None)
    mock_resources.loaded = True
    mock_resources.async_items = MagicMock(
        return_value=[
            {"id": "res_123", "res_type": "module", "url": f"{STATIC_URL_PATH}?v=0.0.1"}
        ]
    )
    await async_register_frontend_card(hass)
    mock_resources.async_update_item.assert_awaited_once_with(
        "res_123",
        {"res_type": "module", "url": f"{STATIC_URL_PATH}?v={VERSION}"},
    )


async def test_lovelace_yaml_mode_fallback(hass: HomeAssistant) -> None:
    """Verifierar reservregistrering via add_extra_js_url när Lovelace körs i YAML-läge."""
    hass.data[LOVELACE_DATA] = LovelaceData(
        resource_mode=MODE_YAML,
        dashboards={},
        resources=MagicMock(),
        yaml_dashboards={},
    )
    hass.data.pop(DATA_FRONTEND_REGISTERED, None)

    with patch(
        "custom_components.elnat_effekttoppar.add_extra_js_url"
    ) as mock_extra_js:
        await async_register_frontend_card(hass)
        mock_extra_js.assert_called_once_with(hass, f"{STATIC_URL_PATH}?v={VERSION}")
