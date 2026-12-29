"""Gemeinsame Basis der Entitäten."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .hub import SIGNAL_UPDATE, Hub


class EnergielageEntity(Entity):
    """Aktualisiert sich, sobald der Hub neue Daten meldet."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, hub: Hub, key: str) -> None:
        self.hub = hub
        self._attr_unique_id = f"{DOMAIN}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, "deutschland")},
            name="Energielage Deutschland",
            manufacturer="Fraunhofer ISE",
            model="Energy-Charts API v2",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.energy-charts.info",
        )

    @property
    def attribution(self) -> str:
        """Quelle der gerade geladenen Daten."""
        return self.hub.attribution

    async def async_added_to_hass(self) -> None:
        """Auf neue Daten hören."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_UPDATE, self.async_write_ha_state
            )
        )
