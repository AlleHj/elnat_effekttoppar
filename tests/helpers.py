# Version: 2026-12-06 - Gemensamma testhjälpare kompatibla med både .venv/CI och ha-venv
"""Gemensamma testtyper och MockConfigEntry utan statiska importkrockar i Pylance/Mypy."""

from __future__ import annotations

import importlib
import importlib.util
from collections.abc import Callable, Coroutine
from typing import Any

from aiohttp import ClientWebSocketResponse

type WebSocketGenerator = Callable[..., Coroutine[Any, Any, ClientWebSocketResponse]]

HAS_PHCC: bool = (
    importlib.util.find_spec("pytest_homeassistant_custom_component") is not None
)
HAS_PHA: bool = importlib.util.find_spec("pytest_homeassistant") is not None

_COMMON_MODULE_NAME: str = (
    "pytest_homeassistant_custom_component.common"
    if HAS_PHCC
    else "pytest_homeassistant.common"
)
MockConfigEntry: Any = importlib.import_module(_COMMON_MODULE_NAME).MockConfigEntry

__all__ = ["HAS_PHA", "HAS_PHCC", "MockConfigEntry", "WebSocketGenerator"]
