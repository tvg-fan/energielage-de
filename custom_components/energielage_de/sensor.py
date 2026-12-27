"""Sensoren für die aktuelle Lage."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import COUNTRY_NAMES
from .entity import EnergielageEntity
from .hub import LEVELS, EnergielageConfigEntry, Hub


@dataclass(frozen=True, kw_only=True)
class Description(SensorEntityDescription):
    """Beschreibung mit Zugriff auf den Wert."""

    value: Callable[[Hub], Any]
    attrs: Callable[[Hub], dict[str, Any]] | None = None


def _gw(key: str, get: Callable[[Hub], float | None], **kw: Any) -> Description:
    def value(hub: Hub) -> float | None:
        mw = get(hub)
        return None if mw is None else round(mw / 1000, 3)

    return Description(
        key=key,
        value=value,
        native_unit_of_measurement=UnitOfPower.GIGA_WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        **kw,
    )


def _gen(group: str) -> Callable[[Hub], float | None]:
    return lambda hub: hub.now["gen"].get(group, 0.0) if hub.now.get("gen") else None


def _percent(key: str, get: Callable[[Hub], float | None], **kw: Any) -> Description:
    return Description(
        key=key,
        value=get,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        **kw,
    )


def _time(ts: float | None) -> datetime | None:
    return None if ts is None else datetime.fromtimestamp(ts, UTC)


def _outlook(hub: Hub) -> dict[str, Any]:
    out = hub.dunkel.get("outlook")
    if not out:
        return {}
    return {
        "tiefstes_48h_mittel": out["min48"],
        "reicht_bis": _time(out["until"]),
    }


def _outlook_level(hub: Hub) -> str | None:
    out = hub.dunkel.get("outlook")
    return LEVELS[out["level"]] if out else None


SENSORS: tuple[Description, ...] = (
    _gw("last", lambda h: h.now.get("load")),
    _gw("residuallast", lambda h: h.now.get("residual")),
    _gw("import", lambda h: h.now.get("import"), attrs=lambda h: {"zusammensetzung_prozent": h.now.get("imix", {})}),
    _gw("export", lambda h: h.now.get("export"), attrs=lambda h: {"zusammensetzung_prozent": h.now.get("xmix", {})}),
    _gw("saldo", lambda h: h.now.get("net")),
    _percent("anteil_erneuerbare", lambda h: h.now.get("re_share")),
    Description(
        key="datenstand",
        value=lambda h: _time(h.now.get("ts")),
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    _gw("wind_an_land", _gen("wind_onshore")),
    _gw("wind_auf_see", _gen("wind_offshore")),
    _gw("solar", _gen("solar")),
    _gw("biomasse", _gen("biomass")),
    _gw("wasserkraft", _gen("hydro")),
    _gw("braunkohle", _gen("lignite")),
    _gw("steinkohle", _gen("hard_coal")),
    _gw("erdgas", _gen("gas")),
    _gw("speicher", _gen("storage")),
    _gw("sonstige", _gen("other")),
    _percent("auslastung_48h", lambda h: h.dunkel.get("mean48")),
    Description(
        key="dunkelflaute_stufe",
        value=lambda h: LEVELS[h.dunkel["level"]] if h.dunkel else None,
        device_class=SensorDeviceClass.ENUM,
        options=list(LEVELS.values()),
    ),
    Description(
        key="dunkelflaute_ausblick",
        value=_outlook_level,
        attrs=_outlook,
        device_class=SensorDeviceClass.ENUM,
        options=list(LEVELS.values()),
    ),
)


def _flow(code: str) -> Callable[[Hub], float | None]:
    return lambda hub: hub.now.get("flows", {}).get(code)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EnergielageConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Sensoren anlegen."""
    hub = entry.runtime_data
    entities = [EnergielageSensor(hub, d) for d in SENSORS]
    entities += [
        EnergielageSensor(hub, _gw(f"austausch_{code}", _flow(code)))
        for code in COUNTRY_NAMES
    ]
    async_add_entities(entities)


class EnergielageSensor(EnergielageEntity, SensorEntity):
    """Ein Wert der aktuellen Lage."""

    entity_description: Description

    def __init__(self, hub: Hub, description: Description) -> None:
        super().__init__(hub, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """Aktueller Wert."""
        return self.entity_description.value(self.hub)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Zusatzangaben."""
        attrs = self.entity_description.attrs
        return attrs(self.hub) if attrs else None
