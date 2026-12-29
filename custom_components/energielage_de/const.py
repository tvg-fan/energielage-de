"""Konstanten der Integration Energielage Deutschland."""

from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

DOMAIN = "energielage_de"
VERSION = "1.1.0"
TZ = ZoneInfo("Europe/Berlin")

API_BASE = "https://api.energy-charts.info/v2"
# Standardlimit der API: 2 Anfragen pro Minute.
MIN_INTERVAL_S = 31.0

HISTORY_START = date(2024, 1, 1)
SLOT = 900  # Sekunden je Viertelstunde
WINDOW = 192  # 48 Stunden in Viertelstunden
MIN_VALID = 0.95  # Mindestanteil gültiger Werte je 48-Stunden-Fenster
DAY_MARK_SLOTS = 24  # ab 6 Stunden zählt ein Tag zu einer Stufe

DEFAULT_THRESHOLD_LOW = 6.0  # Dunkelflaute, Mockert et al. 2023
DEFAULT_THRESHOLD_TENSE = 10.0  # eigene Vorstufe

ATTRIBUTION = "energy-charts.info (Fraunhofer ISE), CC BY 4.0"
ATTRIBUTION_SMARD = "SMARD.de (Bundesnetzagentur), CC BY 4.0"

# Serie in cbpf -> Länderkürzel in public_power
COUNTRIES: dict[str, str] = {
    "austria": "at",
    "belgium": "be",
    "czech_republic": "cz",
    "denmark": "dk",
    "france": "fr",
    "luxembourg": "lu",
    "netherlands": "nl",
    "norway": "no",
    "poland": "pl",
    "sweden": "se",
    "switzerland": "ch",
}
COUNTRY_NAMES: dict[str, str] = {
    "at": "Österreich",
    "be": "Belgien",
    "cz": "Tschechien",
    "dk": "Dänemark",
    "fr": "Frankreich",
    "lu": "Luxemburg",
    "nl": "Niederlande",
    "no": "Norwegen",
    "pl": "Polen",
    "se": "Schweden",
    "ch": "Schweiz",
}

GROUPS: dict[str, str] = {
    "gas": "Erdgas",
    "hard_coal": "Steinkohle",
    "lignite": "Braunkohle",
    "hydro": "Wasserkraft",
    "wind_onshore": "Wind an Land",
    "biomass": "Biomasse",
    "wind_offshore": "Wind auf See",
    "solar": "Solar",
    "nuclear": "Kernenergie",
    "storage": "Speicher",
    "other": "Sonstige",
}
UNKNOWN = "unknown"

SERIES_GROUP: dict[str, str] = {
    "fossil_gas": "gas",
    "fossil_hard_coal": "hard_coal",
    "fossil_brown_coal_lignite": "lignite",
    "hydro_run_of_river": "hydro",
    "hydro_water_reservoir": "hydro",
    "wind_onshore": "wind_onshore",
    "biomass": "biomass",
    "wind_offshore": "wind_offshore",
    "solar": "solar",
    "nuclear": "nuclear",
    "hydro_pumped_storage": "storage",
    "battery": "storage",
}
# Diese Serien sind keine Erzeugung und gehören nicht in den Mix.
NOT_GENERATION = {
    "load",
    "residual_load",
    "renewable_share_of_load",
    "renewable_share_of_generation",
    "cross_border_electricity_trading",
}

# Prüfwerte: Destatis, Pressemitteilung 421 vom Dezember 2026 (vorläufig), Mrd. kWh
CHECK_FROM = date(2026, 7, 1)
CHECK_TO = date(2026, 9, 30)
CHECK_URL = (
    "https://www.destatis.de/DE/Presse/Pressemitteilungen/2026/12/PD26_421_43312.html"
)
CHECK_VALUES: dict[str, tuple[str, float, float | None]] = {
    "total": ("Einspeisung gesamt", 109.1, None),
    "wind": ("Wind", 30.9, 3.0),
    "solar": ("Photovoltaik", 28.8, None),
    "coal": ("Kohle", 23.2, 3.0),
    "gas": ("Erdgas", 10.9, None),
    "hydro": ("Wasserkraft", 2.9, None),
    "import": ("Import (physikalisch)", 14.9, 5.0),
    "export": ("Export (physikalisch)", 16.1, 5.0),
}
