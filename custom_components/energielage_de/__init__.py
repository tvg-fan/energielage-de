"""Energielage Deutschland: Strommix, Import/Export und Dunkelflauten."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, VERSION
from .hub import EnergielageConfigEntry, Hub
from .websocket import async_register_commands

PLATFORMS = [Platform.CALENDAR, Platform.NUMBER, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
CARD_URL = f"/{DOMAIN}/energielage-card.js"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Karte und WebSocket-Befehle einmalig bereitstellen."""
    path = Path(__file__).parent / "frontend" / "energielage-card.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(path), True)]
    )
    add_extra_js_url(hass, f"{CARD_URL}?v={VERSION}")
    async_register_commands(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EnergielageConfigEntry) -> bool:
    """Speicher öffnen, Entitäten anlegen, Abruf starten."""
    hub = Hub(hass, entry)
    await hub.async_setup()
    entry.runtime_data = hub
    entry.async_on_unload(hub.async_close)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(hass, hub.async_run(), f"{DOMAIN}_abruf")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EnergielageConfigEntry) -> bool:
    """Entitäten entfernen, die Hintergrundaufgabe beendet Home Assistant."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
