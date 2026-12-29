"""Ersatzquelle SMARD (Bundesnetzagentur), falls Energy-Charts nicht antwortet.

SMARD liefert je Reihe Wochenblöcke ab Montag 0 Uhr Ortszeit mit Energie in MWh je
Viertelstunde. Die Antworten werden auf Form und Namen der Energy-Charts-API gebracht.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
import json
from typing import Any

import aiohttp

from .api import ApiError, NoData
from .const import TZ

BASE = "https://www.smard.de/app/chart_data"
PARALLEL = 4
MWH_TO_MW = 4  # MWh je Viertelstunde -> mittlere Leistung in MW

GENERATION = {
    "fossil_brown_coal_lignite": 1223,
    "wind_offshore": 1225,
    "hydro_run_of_river": 1226,
    "others": 1227,
    "other_renewable": 1228,
    "biomass": 4066,
    "wind_onshore": 4067,
    "solar": 4068,
    "fossil_hard_coal": 4069,
    "hydro_pumped_storage": 4070,
    "fossil_gas": 4071,
}
LOAD = {"load": 410, "residual_load": 4359}
RENEWABLE = (
    "wind_onshore",
    "wind_offshore",
    "solar",
    "hydro_run_of_river",
    "biomass",
    "other_renewable",
)
# Physikalischer Stromfluss: (Export, Import). Exporte sind positiv, Importe negativ.
FLOWS = {
    "austria": (4740, 4884),
    "belgium": (4992, 4994),
    "czech_republic": (4744, 4888),
    "denmark": (4736, 4880),
    "france": (4737, 4881),
    "luxembourg": (4738, 4882),
    "netherlands": (4739, 4883),
    "norway": (4988, 4990),
    "poland": (4741, 4885),
    "sweden": (4742, 4886),
    "switzerland": (4743, 4887),
}
CAPACITY = (186, 4076, 188)  # Wind an Land, Wind auf See, Solar, in MW zum 1. Januar
FORECAST = {"wind_onshore": 123, "wind_offshore": 3791, "solar": 125}
REGIONS = {"de": "DE", "at": "AT", "lu": "LU"}
# Nur für diese Datensätze gibt es einen Ersatz, der Strommix der übrigen Nachbarn fehlt.
DATASETS = ("de", "flow", "at", "lu")

Block = dict[int, float | None]
WEATHER = ("wind_onshore", "wind_offshore", "solar")


def week_start(day: date) -> date:
    """Montag der Woche."""
    return day - timedelta(days=day.weekday())


def _ms(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=TZ).timestamp()) * 1000


def _payload(rows: dict[int, dict[str, float | None]], keys: list[str]) -> dict[str, Any]:
    return {
        "unit": "MW",
        "interval_minutes": 15,
        "series": [{"id": k} for k in keys],
        "data": [
            {"timestamp": datetime.fromtimestamp(ts / 1000, UTC).isoformat(), "values": v}
            for ts, v in sorted(rows.items())
        ],
    }


def fill_weather(blocks: dict[str, Block], forecast: dict[str, Block]) -> set[int]:
    """Ersetzt fehlende Werte für Wind und Solar durch die Day-Ahead-Prognose.

    Nur in Viertelstunden, für die alle übrigen Energieträger gemessen vorliegen.
    Gibt die betroffenen Zeitpunkte zurück.
    """
    rest = [b for k, b in blocks.items() if k not in WEATHER and k not in LOAD]
    filled = set()
    for ts in {t for b in rest for t in b}:
        if any(b.get(ts) is None for b in rest):
            continue
        gaps = [k for k in WEATHER if blocks[k].get(ts) is None]
        if not gaps or any(forecast[k].get(ts) is None for k in gaps):
            continue
        for k in gaps:
            blocks[k][ts] = forecast[k][ts]
        if blocks["residual_load"].get(ts) is None and blocks["load"].get(ts) is not None:
            blocks["residual_load"][ts] = blocks["load"][ts] - sum(blocks[k][ts] for k in WEATHER)
        filled.add(ts)
    return filled


def generation_payload(blocks: dict[str, Block], strict: bool) -> dict[str, Any]:
    """Erzeugung und Last. Mit `strict` zählt eine Viertelstunde nur mit allen Energieträgern."""
    rows: dict[int, dict[str, float | None]] = {}
    gen = [k for k in blocks if k not in LOAD]
    for ts in sorted({t for b in blocks.values() for t in b}):
        values = {
            k: None if (v := b.get(ts)) is None else v * MWH_TO_MW
            for k, b in blocks.items()
        }
        if strict and any(values[k] is None for k in gen):
            values |= dict.fromkeys(gen)
        load = values.get("load")
        green = [values[k] for k in RENEWABLE if values.get(k) is not None]
        values["renewable_share_of_load"] = (
            100 * sum(green) / load if load and green else None
        )
        rows[ts] = values
    return _payload(rows, [*blocks, "renewable_share_of_load"])


def flow_payload(blocks: dict[str, tuple[Block, Block]]) -> dict[str, Any]:
    """Saldo je Grenze, Import positiv wie bei Energy-Charts."""
    rows: dict[int, dict[str, float | None]] = {}
    for name, (exp, imp) in blocks.items():
        for ts in exp.keys() | imp.keys():
            a, b = exp.get(ts), imp.get(ts)
            rows.setdefault(ts, {})[name] = (
                None if a is None or b is None else -(a + b) * MWH_TO_MW
            )
    return _payload(rows, list(blocks))


def monthly_caps(years: list[dict[int, float]], until: date) -> dict[str, list[float]]:
    """Jahreswerte zum 1. Januar, dazwischen linear. Nach dem letzten Wert konstant."""
    common = sorted(set.intersection(*(set(y) for y in years)))
    out: dict[str, list[float]] = {}
    for y in range(2024, until.year + 1):
        for m in range(1, 13):
            if (y, m) > (until.year, until.month):
                break
            before = [c for c in common if c <= y]
            if not before:
                continue
            a = before[-1]
            b = a + 1 if a == y and a + 1 in common else a
            part = (m - 1) / 12
            out[f"{y}-{m:02d}"] = [v[a] + (v[b] - v[a]) * part for v in years]
    return out


class SmardClient:
    """Lädt Blöcke, höchstens vier gleichzeitig."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session
        self._slots = asyncio.Semaphore(PARALLEL)

    async def _block(self, ident: int, region: str, res: str, start: int) -> Block | None:
        """Ein Block oder None, wenn SMARD ihn nicht hat."""
        url = f"{BASE}/{ident}/{region}/{ident}_{region}_{res}_{start}.json"
        try:
            async with (
                self._slots,
                self._session.get(url, timeout=aiohttp.ClientTimeout(total=30)) as resp,
            ):
                if resp.status == 404:
                    return None
                if resp.status != 200:
                    raise ApiError(f"SMARD {ident}: HTTP {resp.status}")
                doc = json.loads(await resp.read())
            return {int(ts): v for ts, v in doc["series"]}
        except TimeoutError as err:
            raise ApiError("SMARD: keine Antwort innerhalb von 30 Sekunden") from err
        except aiohttp.ClientError as err:
            raise ApiError(f"SMARD: {err!r}") from err
        except (ValueError, KeyError, TypeError) as err:
            raise ApiError(f"SMARD {ident}: unerwartete Antwort {err!r}") from err

    async def _range(self, ident: int, region: str, first: date, last: date) -> Block:
        """Viertelstunden mehrerer Wochen. Leer, wenn die Reihe dort nicht existiert."""
        weeks = []
        week = week_start(first)
        while week <= last:
            weeks.append(week)
            week += timedelta(days=7)
        parts = await asyncio.gather(
            *(self._block(ident, region, "quarterhour", _ms(w)) for w in weeks)
        )
        a, b = _ms(first), _ms(last + timedelta(days=1))
        return {
            ts: v for part in parts if part for ts, v in part.items() if a <= ts < b
        }

    async def dataset(
        self, ds: str, first: date, last: date, fill: bool = False
    ) -> dict[str, Any]:
        """Erzeugung und Last eines Landes oder die Grenzflüsse.

        Einzelne Reihen kann SMARD verspätet veröffentlichen, sie bleiben dann Lücken.
        Mit `fill` ersetzt die Day-Ahead-Prognose fehlende Werte für Wind und Solar.
        """
        if ds == "flow":
            idents = [i for pair in FLOWS.values() for i in pair]
            got = await asyncio.gather(*(self._range(i, "DE", first, last) for i in idents))
            pairs = {n: (got[2 * i], got[2 * i + 1]) for i, n in enumerate(FLOWS)}
            blocks = {n: p for n, p in pairs.items() if p[0] or p[1]}
            if not blocks:
                raise NoData("SMARD: keine Grenzflüsse")
            return flow_payload(blocks)
        idents = GENERATION | LOAD
        got = await asyncio.gather(
            *(self._range(i, REGIONS[ds], first, last) for i in idents.values())
        )
        series = dict(zip(idents, got))
        if not any(series.values()):
            raise NoData(f"SMARD {ds}: keine Daten")
        if ds == "de":
            filled: set[int] = set()
            if fill and any(None in series[k].values() or not series[k] for k in WEATHER):
                fc = await asyncio.gather(
                    *(self._range(FORECAST[k], "DE", first, last) for k in WEATHER)
                )
                filled = fill_weather(series, dict(zip(WEATHER, fc)))
            payload = generation_payload(series, strict=True)
            payload["estimated"] = sorted(filled)
            return payload
        # Nicht jedes Nachbarland hat jeden Energieträger.
        return generation_payload({k: b for k, b in series.items() if b}, strict=False)

    async def caps(self, today: date) -> dict[str, list[float]]:
        """Installierte Leistung je Monat in MW."""
        years = range(2024, today.year + 1)
        out = []
        for ident in CAPACITY:
            got = await asyncio.gather(
                *(self._block(ident, "DE", "year", _ms(date(y, 1, 1))) for y in years)
            )
            out.append(
                {
                    datetime.fromtimestamp(ts / 1000, TZ).year: v
                    for block in got
                    if block
                    for ts, v in block.items()
                    if v is not None
                }
            )
        caps = monthly_caps(out, today)
        if not caps:
            raise ApiError("SMARD: keine installierte Leistung")
        return caps

    async def forecast(self, today: date) -> dict[str, Any]:
        """Day-Ahead-Prognose für Wind und Solar, heute und morgen."""
        got = await asyncio.gather(
            *(
                self._range(i, "DE", today, today + timedelta(days=1))
                for i in FORECAST.values()
            )
        )
        rows: dict[int, dict[str, float | None]] = {}
        for name, block in zip(FORECAST, got):
            for ts, v in block.items():
                rows.setdefault(ts, {})[name] = None if v is None else v * MWH_TO_MW
        return _payload(rows, list(FORECAST))
