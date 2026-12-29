"""Steuert Abruf, Speicherung und Auswertung."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
import threading
from time import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send

from . import calc
from .api import ApiError, EnergyChartsClient, NoData, RateLimited, Unreachable
from .const import (
    ATTRIBUTION,
    ATTRIBUTION_SMARD,
    CHECK_FROM,
    CHECK_TO,
    CHECK_URL,
    CHECK_VALUES,
    COUNTRIES,
    COUNTRY_NAMES,
    DEFAULT_THRESHOLD_LOW,
    DEFAULT_THRESHOLD_TENSE,
    DOMAIN,
    GROUPS,
    HISTORY_START,
    SLOT,
    TZ,
    UNKNOWN,
    WINDOW,
)
from .smard import DATASETS as SMARD_DATASETS, SmardClient
from .statistics import push_statistics
from .store import Store

_LOGGER = logging.getLogger(__name__)

SIGNAL_UPDATE = f"{DOMAIN}_update"
DB_FILE = "energielage_de.db"

LIVE_S = 15 * 60
NEIGHBOUR_S = 60 * 60
FORECAST_S = 3 * 60 * 60
CAPS_S = 24 * 60 * 60
FALLBACK_AFTER = 2  # Fehlversuche in Folge, bis die Ersatzquelle übernimmt
SMARD_PAUSE_S = 2
SMARD_DEEP_S = 6 * 60 * 60  # so oft wird die ganze letzte Woche nachgeladen
LEVELS = {0: "keine Daten", 1: "unauffällig", 2: "angespannt", 3: "Dunkelflaute"}

DATASETS = {"de": ("public_power", "de"), "flow": ("cbpf", "de")} | {
    code: ("public_power", code) for code in COUNTRIES.values()
}

type EnergielageConfigEntry = ConfigEntry[Hub]


@dataclass
class Job:
    """Eine Anfrage an die API."""

    key: str
    run: Callable[[], Awaitable[None]]
    smard: bool = False


class Hub:
    """Hält Zustand und Hintergrundaufgabe."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.client = EnergyChartsClient(async_get_clientsession(hass))
        self.smard = SmardClient(async_get_clientsession(hass))
        self.store: Store = None  # type: ignore[assignment]
        self.daily: dict[date, dict[str, Any]] = {}
        self.caps: dict[str, list[float]] = {}
        self.forecast: dict[date, dict[str, Any]] = {}
        self.low = DEFAULT_THRESHOLD_LOW
        self.tense = DEFAULT_THRESHOLD_TENSE
        self.now: dict[str, Any] = {}
        self.dunkel: dict[str, Any] = {}
        self.days: dict[date, dict[str, Any]] = {}
        self.events: list[dict[str, Any]] = []
        self.last_error: str | None = None
        self.offline_since: float | None = None
        self._offline = 0
        self._retry_at = 0.0
        self._smard_fails = 0
        self._smard_retry_at = 0.0
        self.caps_smard = False
        self._cf: dict[date, list[float | None]] = {}
        self._last: dict[str, float] = {}
        self._fails: dict[str, tuple[int, float]] = {}
        self._done: set[str] = set()
        self._calc_lock = threading.Lock()

    # ---- Start und Ende ----

    async def async_setup(self) -> None:
        """Öffnet den Speicher und lädt den letzten Stand."""
        await self.hass.async_add_executor_job(self._open)

    def _open(self) -> None:
        self.store = Store(self.hass.config.path(DB_FILE))
        self.daily = self.store.load_daily()
        self.caps = self.store.get_meta("caps", {})
        self.caps_smard = self.store.get_meta("caps_smard", False)
        self._done = set(self.store.get_meta("done", []))
        self.low = self.store.get_meta("low", DEFAULT_THRESHOLD_LOW)
        self.tense = self.store.get_meta("tense", DEFAULT_THRESHOLD_TENSE)
        for day in self.daily:
            self._load_cf(day)
        self._refresh()

    async def async_close(self) -> None:
        """Schließt den Speicher."""
        await self.hass.async_add_executor_job(self.store.close)

    async def async_set_threshold(self, name: str, value: float) -> None:
        """Ändert eine Schwelle und rechnet die Einstufung neu."""

        def _apply() -> None:
            setattr(self, name, value)
            self.store.set_meta(name, value)
            self._refresh()

        await self.hass.async_add_executor_job(_apply)
        self._notify()

    @callback
    def _notify(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    # ---- Abrufplan ----

    async def async_run(self) -> None:
        """Endlosschleife: aktuelle Daten zuerst, Historie in den Lücken."""
        while True:
            job = self._next_job() if time() >= self._retry_at else None
            if job is None and self.fallback and time() >= self._smard_retry_at:
                job = self._next_smard_job()
            if job is not None and job.smard:
                await self._run_smard(job)
                continue
            if job is None:
                await asyncio.sleep(5 if self._offline else 20)
                continue
            try:
                await job.run()
            except RateLimited as err:
                _LOGGER.debug("%s: %s", job.key, err)
            except Unreachable as err:
                # Ausfall der Quelle: alles pausiert kurz, statt jeden Block einzeln scheitern zu lassen.
                self.last_error = str(err)
                self._failed(job.key)
                if self._offline == 0:
                    self.offline_since = time()
                    _LOGGER.warning("Energy-Charts nicht erreichbar: %s", err)
                self._offline += 1
                self._notify()
                self._retry_at = time() + min(60 * self._offline, 600)
            except ApiError as err:
                self.last_error = str(err)
                self._failed(job.key)
                _LOGGER.warning("Abruf fehlgeschlagen: %s", err)
            except asyncio.CancelledError:
                raise
            except Exception:
                self._failed(job.key)
                _LOGGER.exception("Fehler bei %s", job.key)
            else:
                if self._offline:
                    _LOGGER.warning("Energy-Charts ist wieder erreichbar")
                self._offline = 0
                self.offline_since = None
                self.last_error = None
                self._fails.pop(job.key, None)
                self._notify()

    @property
    def fallback(self) -> bool:
        """Energy-Charts ist länger weg, SMARD springt ein."""
        return self._offline >= FALLBACK_AFTER

    async def _run_smard(self, job: Job) -> None:
        """Ein Abruf bei SMARD. Fehler dort zählen nicht als Ausfall der Hauptquelle."""
        try:
            await job.run()
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            self._failed(job.key)
            self._smard_fails += 1
            self._smard_retry_at = time() + min(60 * self._smard_fails, 600)
            if isinstance(err, ApiError):
                _LOGGER.warning("Ersatzquelle: %s", err)
            else:
                _LOGGER.exception("Fehler bei %s", job.key)
        else:
            self._smard_fails = 0
            self._fails.pop(job.key, None)
        self._notify()
        await asyncio.sleep(SMARD_PAUSE_S)

    def _failed(self, key: str) -> None:
        count = self._fails.get(key, (0, 0.0))[0] + 1
        self._fails[key] = (count, time() + min(300 * 2 ** (count - 1), 3600))
        self._last.pop(key, None)

    def _due(self, key: str, every: float) -> bool:
        return time() - self._last.get(key, 0) >= every and self._ready(key)

    def _ready(self, key: str) -> bool:
        return time() >= self._fails.get(key, (0, 0.0))[1]

    def _next_job(self) -> Job | None:
        if self._due("caps", CAPS_S):
            return Job("caps", self._fetch_caps)
        for ds in ("de", "flow"):
            if self._due(ds, LIVE_S):
                return Job(ds, lambda ds=ds: self._fetch_live(ds))
        for kind in ("wind_onshore", "wind_offshore", "solar"):
            key = f"fc_{kind}"
            if self._due(key, FORECAST_S):
                return Job(key, lambda kind=kind: self._fetch_forecast(kind))
        for code in COUNTRIES.values():
            if self._due(code, NEIGHBOUR_S):
                return Job(code, lambda code=code: self._fetch_live(code))
        for key, ds, first, last in self._history():
            if key not in self._done and self._ready(key):
                return Job(
                    key,
                    lambda key=key, ds=ds, first=first, last=last: self._fetch_history(
                        key, ds, first, last
                    ),
                )
        return None

    def _next_smard_job(self) -> Job | None:
        """Dieselbe Reihenfolge wie bei der Hauptquelle, soweit SMARD die Daten hat."""
        if (not self.caps or self.caps_smard) and self._due("sm:caps", CAPS_S):
            return Job("sm:caps", self._smard_caps, True)
        for ds, every in (("de", LIVE_S), ("flow", LIVE_S)):
            if self._due(f"sm:{ds}", every):
                return Job(f"sm:{ds}", lambda ds=ds: self._smard_live(ds), True)
        if self._due("sm:fc", FORECAST_S):
            return Job("sm:fc", self._smard_forecast, True)
        for ds in ("at", "lu"):
            if self._due(f"sm:{ds}", NEIGHBOUR_S):
                return Job(f"sm:{ds}", lambda ds=ds: self._smard_live(ds), True)
        for key, ds, first, last in self._history():
            sm_key = f"sm:{key}"
            if (
                ds in SMARD_DATASETS
                and not key.startswith("rev:")
                and not {key, sm_key} & self._done
                and self._ready(sm_key)
            ):
                return Job(
                    sm_key,
                    lambda sm_key=sm_key, ds=ds, first=first, last=last: self._smard_history(
                        sm_key, ds, first, last
                    ),
                    True,
                )
        return None

    def _history(self) -> list[tuple[str, str, date, date]]:
        """Monatsblöcke, neueste zuerst, Deutschland vor den Nachbarn."""
        today = datetime.now(TZ).date()
        months = []
        first = HISTORY_START
        while first <= today:
            months.append((first, min(calc.month_after(first) - timedelta(days=1), today)))
            first = calc.month_after(first)
        months.reverse()
        blocks = []
        # Abgeschlossener Vormonat wird ab dem 4. Tag einmal neu geladen (Korrekturen).
        if len(months) > 1 and today.day >= 4:
            a, b = months[1]
            blocks += [(f"rev:{ds}:{a:%Y-%m}", ds, a, b) for ds in ("de", "flow")]
        for sets in (("de", "flow"), tuple(COUNTRIES.values())):
            blocks += [
                (f"{ds}:{a:%Y-%m}", ds, a, b) for a, b in months for ds in sets
            ]
        return blocks

    def progress(self) -> dict[str, Any]:
        """Fortschritt des Nachladens."""
        blocks = [b for b in self._history() if not b[0].startswith("rev:")]
        de = [b for b in blocks if b[1] in ("de", "flow")]
        nb = [b for b in blocks if b[1] not in ("de", "flow")]
        return {
            "de_done": sum(self._has(b[0]) for b in de),
            "de_total": len(de),
            "neighbours_done": sum(self._has(b[0]) for b in nb),
            "neighbours_total": len(nb),
            "error": self.last_error,
            "offline_since": self.offline_since,
            "fallback": self.fallback,
        }

    def _has(self, key: str) -> bool:
        return key in self._done or f"sm:{key}" in self._done

    # ---- Abrufe ----

    async def _fetch_caps(self) -> None:
        payload = await self.client.get(
            "installed_power", {"country": "de", "time_step": "monthly"}
        )

        def _save() -> None:
            caps = {}
            for row in payload.get("data") or []:
                v = row.get("values") or {}
                month = row["timestamp"][:7]
                if month < "2023-12" or v.get("wind_onshore") is None or v.get("solar_ac") is None:
                    continue
                caps[month] = [
                    1000 * v["wind_onshore"],
                    1000 * (v.get("wind_offshore") or 0),
                    1000 * v["solar_ac"],
                ]
            if not caps:
                raise ApiError("installed_power ohne Werte")
            self._set_caps(caps, False)

        await self.hass.async_add_executor_job(_save)
        self._last["caps"] = time()

    def _set_caps(self, caps: dict[str, list[float]], smard: bool) -> None:
        changed = caps != self.caps
        self.caps = caps
        self.caps_smard = smard
        self.store.set_meta("caps", caps)
        self.store.set_meta("caps_smard", smard)
        if changed and self.daily:
            self._recompute(list(self.daily))

    async def _fetch_live(self, ds: str) -> None:
        """Holt gestern und heute, nach einer Pause auch die Lücke davor."""
        today = datetime.now(TZ).date()
        start = today - timedelta(days=1)
        last = await self.hass.async_add_executor_job(
            self.store.get_meta, f"last:{ds}"
        )
        if last:
            start = max(
                min(start, date.fromisoformat(last) - timedelta(days=1)),
                today - timedelta(days=31),
            )
        self._last[ds] = time()
        try:
            days = await self._fetch(ds, start, today)
        except NoData:
            return
        await self.hass.async_add_executor_job(
            self.store.set_meta, f"last:{ds}", today.isoformat()
        )
        if ds in ("de", "flow"):
            rows = await self.hass.async_add_executor_job(self._stat_rows, days)
            push_statistics(self.hass, rows)

    async def _fetch_history(self, key: str, ds: str, first: date, last: date) -> None:
        try:
            days = await self._fetch(ds, first, last)
        except NoData:
            days = []
        self._done.add(key)
        await self.hass.async_add_executor_job(
            self.store.set_meta, "done", sorted(self._done)
        )
        if ds in ("de", "flow"):
            rows = await self.hass.async_add_executor_job(self._stat_rows, days)
            push_statistics(self.hass, rows)

    async def _fetch(self, ds: str, first: date, last: date) -> list[date]:
        endpoint, country = DATASETS[ds]
        payload = await self.client.get(
            endpoint,
            {"country": country, "start": first.isoformat(), "end": last.isoformat()},
        )

        return await self._save_payload(ds, payload)

    async def _save_payload(
        self, ds: str, payload: dict[str, Any], src: str | None = None
    ) -> list[date]:
        def _save() -> list[date]:
            factor = 1000.0 if str(payload.get("unit")).upper() == "GW" else 1.0
            parsed = calc.parse_payload(payload, factor)
            if src:
                for raw in parsed.values():
                    raw["src"] = src
                calc.mark_estimated(parsed, payload.get("estimated", []))
            merged = {
                d: calc.merge_raw(self.store.get_raw(ds, d), raw)
                for d, raw in parsed.items()
            }
            self.store.put_raw(ds, merged)
            days = list(merged)
            self._recompute(days)
            return days

        return await self.hass.async_add_executor_job(_save)

    async def _smard_caps(self) -> None:
        caps = await self.smard.caps(datetime.now(TZ).date())
        await self.hass.async_add_executor_job(self._set_caps, caps, True)
        self._last["sm:caps"] = time()

    async def _smard_live(self, ds: str) -> None:
        """Gestern und heute, nach einer Pause auch die Lücke davor."""
        today = datetime.now(TZ).date()
        start = today - timedelta(days=1)
        meta = f"sm_last:{ds}"
        if last := await self.hass.async_add_executor_job(self.store.get_meta, meta):
            start = max(
                min(start, date.fromisoformat(last) - timedelta(days=1)),
                today - timedelta(days=31),
            )
        # SMARD reicht Werte teils erst nach Tagen nach.
        deep = self._due(f"sm_deep:{ds}", SMARD_DEEP_S)
        if deep:
            start = min(start, today - timedelta(days=7))
        self._last[f"sm:{ds}"] = time()
        days = await self._smard_store(ds, start, today)
        if deep:
            self._last[f"sm_deep:{ds}"] = time()
        if days:
            await self.hass.async_add_executor_job(
                self.store.set_meta, meta, today.isoformat()
            )

    async def _smard_history(self, key: str, ds: str, first: date, last: date) -> None:
        await self._smard_store(ds, first, last)
        self._done.add(key)
        await self.hass.async_add_executor_job(
            self.store.set_meta, "done", sorted(self._done)
        )

    async def _smard_store(self, ds: str, first: date, last: date) -> list[date]:
        try:
            week_ago = datetime.now(TZ).date() - timedelta(days=7)
            payload = await self.smard.dataset(ds, first, last, fill=last >= week_ago)
        except NoData:
            return []
        days = await self._save_payload(ds, payload, "smard")
        if ds in ("de", "flow"):
            rows = await self.hass.async_add_executor_job(self._stat_rows, days)
            push_statistics(self.hass, rows)
        return days

    async def _smard_forecast(self) -> None:
        today = datetime.now(TZ).date()
        payload = await self.smard.forecast(today)

        def _save() -> None:
            self.forecast = calc.parse_payload(payload)
            self._refresh()

        await self.hass.async_add_executor_job(_save)
        self._last["sm:fc"] = time()

    async def _fetch_forecast(self, kind: str) -> None:
        payload = await self.client.get(
            "public_power_forecast",
            {"country": "de", "production_type": kind, "forecast_type": "current"},
        )

        def _save() -> None:
            # Die Serie wird unabhängig von ihrer Kennung in der API einheitlich benannt.
            for row in payload.get("data") or []:
                values = [v for v in (row.get("values") or {}).values() if v is not None]
                row["values"] = {kind: values[0]} if values else {}
            payload["series"] = [{"id": kind}]
            today = datetime.now(TZ).date()
            merged = {d: r for d, r in self.forecast.items() if d >= today}
            for d, raw in calc.parse_payload(payload).items():
                merged[d] = calc.merge_raw(merged.get(d), raw)
            self.forecast = merged
            self._refresh()

        await self.hass.async_add_executor_job(_save)
        self._last[f"fc_{kind}"] = time()

    # ---- Auswertung (Executor) ----

    def _load_cf(self, day: date) -> None:
        self._cf[day] = calc.cf_slots(
            self.store.get_raw("de", day), day, calc.caps_for(self.caps, day)
        )

    def _recompute(self, days: list[date]) -> None:
        with self._calc_lock:
            rows = {}
            for day in days:
                raw = self.store.get_raw_day(day)
                cap = calc.caps_for(self.caps, day)
                rows[day] = calc.aggregate_day(
                    day, raw.get("de"), raw.get("flow"), raw, cap
                )
                self._cf[day] = calc.cf_slots(raw.get("de"), day, cap)
            self.daily = dict(sorted({**self.daily, **rows}.items()))
            self.store.put_daily(rows)
        self._refresh()

    def _refresh(self) -> None:
        """Berechnet Dunkelflaute und die aktuellen Werte neu."""
        with self._calc_lock:
            self._refresh_dunkel()
            self._refresh_now()

    def _refresh_dunkel(self) -> None:
        if not self.daily:
            return
        first, last = min(self.daily), max(self.daily)
        cf: list[float | None] = []
        day = first
        while day <= last:
            cf.extend(self._cf.get(day) or [None] * calc.day_slots(day))
            day += timedelta(days=1)
        t0 = calc.day_start(first)
        means = calc.rolling_mean(cf)
        low = calc.mark_windows(means, self.low / 100)
        tense = calc.mark_windows(means, self.tense / 100)
        self.events = calc.find_events(t0, cf, means, low, self.low / 100)
        self.days = calc.classify_days(
            first,
            last,
            t0,
            low,
            tense,
            {d: r["cf"] for d, r in self.daily.items()},
            self.low / 100,
        )
        cur = next((i for i in range(len(means) - 1, -1, -1) if cf[i] is not None), None)
        mean = means[cur] if cur is not None else None
        self.dunkel = {
            "mean48": round(100 * mean, 2) if mean is not None else None,
            "cf": round(100 * cf[cur], 2) if cur is not None else None,
            "level": self._level(mean),
            "at": t0 + cur * SLOT if cur is not None else None,
            "outlook": self._outlook(t0, cf, cur),
        }

    def _level(self, mean: float | None) -> int:
        if mean is None:
            return 0
        if mean < self.low / 100:
            return 3
        return 2 if mean < self.tense / 100 else 1

    def _outlook(
        self, t0: int, cf: list[float | None], cur: int | None
    ) -> dict[str, Any] | None:
        """Führt das 48-Stunden-Mittel mit der Prognose fort."""
        if cur is None or not self.forecast:
            return None
        base = cf[max(0, cur - WINDOW + 1) : cur + 1]
        future: list[float | None] = []
        for i in range(cur + 1, cur + 1 + 3 * 96):
            ts = t0 + i * SLOT
            day = calc.day_of(ts)
            cap = calc.caps_for(self.caps, day)
            raw = self.forecast.get(day)
            slot = (ts - calc.day_start(day)) // SLOT
            parts = [
                calc.at(raw, k, slot) for k in ("wind_onshore", "wind_offshore", "solar")
            ]
            if cap is None or any(p is None for p in parts):
                break
            future.append(sum(parts) / sum(cap))
        if not future:
            return None
        means = calc.rolling_mean(base + future)[len(base) :]
        known = [(m, i) for i, m in enumerate(means) if m is not None]
        if not known:
            return None
        low, i_low = min(known)
        return {
            "until": t0 + (cur + len(future) + 1) * SLOT,
            "min48": round(100 * low, 2),
            "min_at": t0 + (cur + 1 + i_low) * SLOT,
            "end48": round(100 * known[-1][0], 2),
            "level": self._level(low),
            "cf": [[t0 + (cur + 1 + i) * SLOT, round(100 * f, 2)] for i, f in enumerate(future)],
            "mean": [
                [t0 + (cur + 1 + i) * SLOT, round(100 * m, 2)] for m, i in known
            ],
        }

    def _last_slot(self, ds: str, keys: tuple[str, ...]) -> tuple[date, int, dict] | None:
        today = datetime.now(TZ).date()
        for day in (today, today - timedelta(days=1), today - timedelta(days=2)):
            raw = self.store.get_raw(ds, day)
            if raw is None:
                continue
            for i in range(calc.day_slots(day) - 1, -1, -1):
                if all(calc.at(raw, k, i) is not None for k in keys):
                    return day, i, raw
        return None

    def _refresh_now(self) -> None:
        now: dict[str, Any] = {}
        if found := self._last_slot("de", ("load", "wind_onshore", "solar")):
            day, i, raw = found
            now |= {
                "ts": calc.day_start(day) + i * SLOT,
                "gen": calc.slot_mix(raw, i),
                "load": calc.at(raw, "load", i),
                "residual": calc.at(raw, "residual_load", i),
                "re_share": calc.at(raw, "renewable_share_of_load", i),
                "estimated": i in raw.get("est", []),
            }
        if found := self._last_slot("flow", ("france", "austria")):
            day, last, raw = found
            # Länder melden versetzt: die vollständigste der letzten vier Viertelstunden zählt.
            i = max(
                range(last, max(-1, last - 4), -1),
                key=lambda n: sum(calc.at(raw, s, n) is not None for s in COUNTRIES),
            )
            flows = {
                code: mw
                for series, code in COUNTRIES.items()
                if (mw := calc.at(raw, series, i)) is not None
            }
            imp = sum(v for v in flows.values() if v > 0)
            exp = -sum(v for v in flows.values() if v < 0)
            now |= {
                "flow_ts": calc.day_start(day) + i * SLOT,
                "flows": flows,
                "flow_missing": [c for c in COUNTRIES.values() if c not in flows],
                "import": imp,
                "export": exp,
                "net": imp - exp,
            }
            now |= self._mix_now(day, i, flows)
        self.now = now

    def _mix_now(self, day: date, i: int, flows: dict[str, float]) -> dict[str, Any]:
        """Rechnerische Zusammensetzung im selben Moment, in Prozent."""
        imix: dict[str, float] = {}
        for code, mw in flows.items():
            if mw <= 0:
                continue
            mix = calc.slot_mix(self.store.get_raw(code, day), i)
            total = sum(mix.values())
            if not total:
                imix[UNKNOWN] = imix.get(UNKNOWN, 0) + mw
            for g, v in mix.items():
                imix[g] = imix.get(g, 0) + mw * v / total
        xmix = calc.slot_mix(self.store.get_raw("de", day), i)

        def pct(d: dict[str, float]) -> dict[str, float]:
            total = sum(d.values())
            return {k: round(100 * v / total, 1) for k, v in d.items()} if total else {}

        return {"imix": pct(imix), "xmix": pct(xmix)}

    # ---- Abfragen für die Oberfläche (Executor) ----

    def overview(self) -> dict[str, Any]:
        """Grunddaten für alle Ansichten."""
        return {
            "now": self.now,
            "dunkel": self.dunkel,
            "low": self.low,
            "tense": self.tense,
            "levels": LEVELS,
            "groups": GROUPS | {UNKNOWN: "Unbekannt"},
            "countries": COUNTRY_NAMES,
            "progress": self.progress(),
            "first": min(self.daily).isoformat() if self.daily else None,
            "attribution": self.attribution,
            "days": len(self.daily),
            "smard_days": sum(1 for r in self.daily.values() if r.get("smard")),
            "caps_smard": self.caps_smard,
        }

    @property
    def attribution(self) -> str:
        """Nennt SMARD, sobald Werte von dort enthalten sind."""
        smard = sum(1 for r in self.daily.values() if r.get("smard"))
        if not smard:
            return ATTRIBUTION
        if smard == len(self.daily):
            return ATTRIBUTION_SMARD
        return f"{ATTRIBUTION}; {ATTRIBUTION_SMARD}"

    def _rows(self, first: date, last: date, end_ts: float | None = None) -> list[dict]:
        """Tageswerte, am Ende bei Bedarf auf einen Zeitpunkt gekürzt."""
        rows = []
        day = first
        while day <= last:
            start = calc.day_start(day)
            if end_ts is not None and start >= end_ts:
                break
            row = self.daily.get(day)
            if row is not None:
                slots = calc.day_slots(day)
                if end_ts is not None and start + slots * SLOT > end_ts:
                    raw = self.store.get_raw_day(day)
                    row = calc.aggregate_day(
                        day,
                        raw.get("de"),
                        raw.get("flow"),
                        raw,
                        calc.caps_for(self.caps, day),
                        until=round((end_ts - start) / SLOT),
                    )
                rows.append(row)
            day += timedelta(days=1)
        return rows

    def period(self, kind: str, ref: date) -> dict[str, Any]:
        """Summen, Vergleiche und Verlauf eines Zeitraums."""
        first, last = calc.period_bounds(kind, ref)
        t_first = calc.day_start(first)
        t_last = calc.day_start(last + timedelta(days=1))
        now_ts = self.now.get("ts")
        elapsed: float | None = None
        if now_ts and t_first <= now_ts < t_last:
            elapsed = now_ts + SLOT - t_first
        rows = self._rows(first, last, t_first + elapsed if elapsed else None)
        out: dict[str, Any] = {
            "kind": kind,
            "first": first.isoformat(),
            "last": last.isoformat(),
            "running": elapsed is not None,
            "total": calc.sum_days(rows),
            "expected_days": (last - first).days + 1,
        }
        for name, bounds in (
            ("prev", calc.previous_period(kind, first)),
            ("year_ago", calc.year_ago(kind, first)),
        ):
            a, b = bounds
            end = None
            if elapsed is not None:
                end = min(calc.day_start(a) + elapsed, calc.day_start(b + timedelta(days=1)))
            cmp_rows = self._rows(a, b, end)
            needed = (
                (b - a).days + 1
                if end is None
                else (calc.day_of(end - 1) - a).days + 1
            )
            total = calc.sum_days(cmp_rows)
            complete = len(cmp_rows) == needed and total["n_load"] >= 0.9 * max(
                1, (end - calc.day_start(a)) / SLOT if end else total["slots"]
            )
            out[name] = {
                "first": a.isoformat(),
                "last": b.isoformat(),
                "total": total if complete else None,
            }
        out["series"] = (
            self._hourly(first, last) if kind in ("day", "week") else self._bars(kind, first, last)
        )
        return out

    def _hourly(self, first: date, last: date) -> dict[str, Any]:
        """Mittlere Leistung in GW je Stunde."""
        rows = []
        day = first
        while day <= last:
            start = calc.day_start(day)
            de = self.store.get_raw("de", day)
            flow = self.store.get_raw("flow", day)
            for h in range(0, calc.day_slots(day), 4):
                gen: dict[str, float] = {}
                loads, nets = [], []
                n = 0
                for i in range(h, h + 4):
                    mix = calc.slot_mix(de, i)
                    if mix:
                        n += 1
                        for g, v in mix.items():
                            gen[g] = gen.get(g, 0) + v
                    if (ld := calc.at(de, "load", i)) is not None:
                        loads.append(ld)
                    fl = [calc.at(flow, s, i) for s in COUNTRIES]
                    if any(f is not None for f in fl):
                        nets.append(
                            (
                                sum(f for f in fl if f is not None and f > 0),
                                -sum(f for f in fl if f is not None and f < 0),
                            )
                        )
                rows.append(
                    {
                        "t": start + h * SLOT,
                        "gen": {g: round(v / n / 1000, 2) for g, v in gen.items()} if n else None,
                        "load": round(sum(loads) / len(loads) / 1000, 2) if loads else None,
                        "imp": round(sum(x[0] for x in nets) / len(nets) / 1000, 2) if nets else None,
                        "exp": round(sum(x[1] for x in nets) / len(nets) / 1000, 2) if nets else None,
                    }
                )
            day += timedelta(days=1)
        return {"unit": "GW", "step": "hour", "rows": rows}

    def _bars(self, kind: str, first: date, last: date) -> dict[str, Any]:
        """Energie in GWh je Tag oder Monat."""
        rows = []
        day = first
        while day <= last:
            end = day if kind == "month" else calc.month_after(day) - timedelta(days=1)
            part = self._rows(day, end)
            total = calc.sum_days(part) if part else None
            rows.append(
                {
                    "t": calc.day_start(day),
                    "gen": {g: round(v / 1000, 1) for g, v in total["gen"].items()}
                    if total and total["n_gen"]
                    else None,
                    "load": round(total["load"] / 1000, 1) if total and total["n_load"] else None,
                    "imp": round(total["import"] / 1000, 1) if total and total["n_flow"] else None,
                    "exp": round(total["export"] / 1000, 1) if total and total["n_flow"] else None,
                }
            )
            day = end + timedelta(days=1)
        return {"unit": "GWh", "step": "day" if kind == "month" else "month", "rows": rows}

    def country(self, code: str, kind: str, ref: date) -> dict[str, Any]:
        """Strommix eines Nachbarlands und Austausch mit Deutschland."""
        first, last = calc.period_bounds(kind, ref)
        gen: dict[str, float] = {}
        have = 0
        day = first
        while day <= min(last, datetime.now(TZ).date()):
            if raw := self.store.get_raw(code, day):
                have += 1
                step = raw["iv"] // 15 or 1
                for i in range(0, calc.day_slots(day), step):
                    for g, v in calc.slot_mix(raw, i).items():
                        gen[g] = gen.get(g, 0) + v * raw["iv"] / 60
            day += timedelta(days=1)
        rows = self._rows(first, last)
        return {
            "code": code,
            "gen": {g: round(v, 1) for g, v in gen.items()},
            "days": have,
            "imp": sum(r["imp"].get(code, 0) for r in rows),
            "exp": sum(r["exp"].get(code, 0) for r in rows),
        }

    def calendar(self, year: int) -> dict[str, Any]:
        """Stufen aller Tage und Ereignisse eines Jahres."""
        a, b = calc.day_start(date(year, 1, 1)), calc.day_start(date(year + 1, 1, 1))
        return {
            "year": year,
            "years": sorted({d.year for d in self.days}, reverse=True),
            "days": {d.isoformat(): v for d, v in self.days.items() if d.year == year},
            "events": [e for e in self.events if e["start"] < b and e["end"] > a],
        }

    def day_cf(self, day: date) -> dict[str, Any]:
        """Auslastung und 48-Stunden-Mittel rund um einen Tag."""
        a, b = day - timedelta(days=1), day + timedelta(days=1)
        cf: list[float | None] = []
        d = a - timedelta(days=2)
        t0 = calc.day_start(d)
        while d <= b:
            cf.extend(self._cf.get(d) or [None] * calc.day_slots(d))
            d += timedelta(days=1)
        means = calc.rolling_mean(cf)
        lo = (calc.day_start(a) - t0) // SLOT
        pct = lambda v: round(100 * v, 2) if v is not None else None  # noqa: E731
        return {
            "day": day.isoformat(),
            "info": self.days.get(day),
            "rows": [
                [t0 + i * SLOT, pct(cf[i]), pct(means[i])] for i in range(lo, len(cf), 2)
            ],
        }

    def stats(self) -> dict[str, Any]:
        """Rekorde, Monate, Dauerlinien und Dunkelflauten je Jahr."""
        peaks: dict[str, Any] = {}
        for row in self.daily.values():
            for key, (value, ts) in row["peaks"].items():
                best = peaks.get(key)
                if (
                    best is None
                    or (key.endswith("_max") and value > best[0])
                    or (key.endswith("_min") and value < best[0])
                ):
                    peaks[key] = [value, ts]
        years: dict[int, dict[str, Any]] = {}
        for year in sorted({d.year for d in self.daily}):
            rows = {d: r for d, r in self.daily.items() if d.year == year}
            months = []
            for m in range(1, 13):
                part = [r for d, r in rows.items() if d.month == m]
                if not part:
                    months.append(None)
                    continue
                t = calc.sum_days(part)
                months.append(
                    {
                        "gen": t["gen"],
                        "gen_total": t["gen_total"],
                        "load": t["load"],
                        "import": t["import"],
                        "export": t["export"],
                        "re_share": t["re_share"],
                        "days": t["days"],
                    }
                )
            total = calc.sum_days(list(rows.values()))
            events = [e for e in self.events if calc.day_of(e["start"]).year == year]
            years[year] = {
                "months": months,
                "total": {
                    k: total[k]
                    for k in ("gen", "gen_total", "load", "import", "export", "net", "re_share", "days")
                },
                "duration": calc.duration_curve(
                    [v for r in rows.values() for v in r["res_hour"] if v is not None]
                ),
                "events": len(events),
                "event_hours": sum(e["hours"] for e in events),
                "longest": max((e["hours"] for e in events), default=0),
                "tense_days": sum(
                    1 for d, v in self.days.items() if d.year == year and v["level"] == 2
                ),
                "low_days": sum(
                    1 for d, v in self.days.items() if d.year == year and v["level"] == 3
                ),
            }
        return {"peaks": peaks, "years": years}

    def check(self) -> dict[str, Any]:
        """Vergleich des 3. Quartals 2026 mit Destatis."""
        rows = self._rows(CHECK_FROM, CHECK_TO)
        total = calc.sum_days(rows)
        gen = total["gen"]
        own = {
            "total": total["gen_total"],
            "wind": gen.get("wind_onshore", 0) + gen.get("wind_offshore", 0),
            "solar": gen.get("solar", 0),
            "coal": gen.get("lignite", 0) + gen.get("hard_coal", 0),
            "gas": gen.get("gas", 0),
            "hydro": gen.get("hydro", 0),
            "import": total["import"],
            "export": total["export"],
        }
        need = (CHECK_TO - CHECK_FROM).days + 1
        slots = max(1, total["slots"])
        return {
            "url": CHECK_URL,
            "complete": len(rows) == need,
            "coverage": round(100 * total["n_gen"] / slots, 2),
            "coverage_flow": round(100 * total["n_flow"] / slots, 2),
            "rows": [
                {
                    "key": k,
                    "name": name,
                    "ref": ref,
                    "own": round(own[k] / 1e6, 2),
                    "diff": round(100 * (own[k] / 1e6 / ref - 1), 1),
                    "goal": goal,
                }
                for k, (name, ref, goal) in CHECK_VALUES.items()
            ],
        }

    def _stat_rows(self, days: list[date]) -> dict[str, list[tuple[int, float, float, float]]]:
        """Stundenwerte (Mittel, Min, Max in MW) für die Langzeitstatistik."""
        out: dict[str, list[tuple[int, float, float, float]]] = {}
        this_hour = int(time()) // 3600 * 3600
        for day in days:
            de = self.store.get_raw("de", day)
            flow = self.store.get_raw("flow", day)
            start = calc.day_start(day)
            for h in range(0, calc.day_slots(day), 4):
                ts = start + h * SLOT
                if ts >= this_hour:
                    break
                acc: dict[str, list[float]] = {}
                for i in range(h, h + 4):
                    mix = calc.slot_mix(de, i)
                    if mix:
                        for g in GROUPS:
                            if g in mix or any(
                                calc.group_of(k) == g for k in de["k"]
                            ):
                                acc.setdefault(g, []).append(mix.get(g, 0.0))
                    for key, name in (("load", "load"), ("residual_load", "residual_load")):
                        if (v := calc.at(de, key, i)) is not None:
                            acc.setdefault(name, []).append(v)
                    fl = [
                        f for s in COUNTRIES if (f := calc.at(flow, s, i)) is not None
                    ]
                    if fl:
                        acc.setdefault("import", []).append(sum(f for f in fl if f > 0))
                        acc.setdefault("export", []).append(-sum(f for f in fl if f < 0))
                for name, vals in acc.items():
                    if len(vals) == 4:
                        out.setdefault(name, []).append(
                            (ts, sum(vals) / 4, min(vals), max(vals))
                        )
        return out
