"""Reine Rechenlogik ohne Home-Assistant-Bezug, damit sie sich testen lässt.

Rohdaten eines Tages: {"iv": Minuten je Wert, "k": {Serie: [Werte ab 0 Uhr Ortszeit]}}
Leistungen in MW, Energien in MWh.
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, timedelta
from typing import Any

from .const import (
    COUNTRIES,
    DAY_MARK_SLOTS,
    GROUPS,
    MIN_VALID,
    NOT_GENERATION,
    SERIES_GROUP,
    SLOT,
    TZ,
    UNKNOWN,
    WINDOW,
)

RawDay = dict[str, Any]


def day_start(day: date) -> int:
    """Epoche des Tagesbeginns in Ortszeit."""
    return int(datetime(day.year, day.month, day.day, tzinfo=TZ).timestamp())


def day_slots(day: date) -> int:
    """Viertelstunden des Tages: 96, bei Zeitumstellung 92 oder 100."""
    return (day_start(day + timedelta(days=1)) - day_start(day)) // SLOT


def day_of(ts: float) -> date:
    """Ortstag eines Zeitpunkts."""
    return datetime.fromtimestamp(ts, TZ).date()


def group_of(series: str) -> str | None:
    """Erzeugungsgruppe einer Serie, None wenn sie keine Erzeugung ist."""
    if series in NOT_GENERATION or series.endswith("_consumption"):
        return None
    return SERIES_GROUP.get(series, "other")


def parse_payload(payload: dict[str, Any], factor: float = 1.0) -> dict[date, RawDay]:
    """Zerlegt eine API-Antwort in Ortstage."""
    iv = int(payload.get("interval_minutes") or 15)
    days: dict[date, RawDay] = {}
    starts: dict[date, int] = {}
    keys = [s["id"] for s in payload.get("series", []) if "id" in s]
    for row in payload.get("data") or []:
        ts = datetime.fromisoformat(row["timestamp"]).timestamp()
        day = day_of(ts)
        if day not in days:
            starts[day] = day_start(day)
            n = day_slots(day) * 15 // iv
            days[day] = {"iv": iv, "k": {k: [None] * n for k in keys}}
        raw = days[day]
        idx = int(ts - starts[day]) // (iv * 60)
        for key, value in (row.get("values") or {}).items():
            series = raw["k"].setdefault(
                key, [None] * (day_slots(day) * 15 // iv)
            )
            if value is not None and 0 <= idx < len(series):
                series[idx] = round(float(value) * factor, 1)
    # Tage ganz ohne Werte (Zukunft) nicht als Daten behandeln
    return {
        d: r
        for d, r in days.items()
        if any(v is not None for s in r["k"].values() for v in s)
    }


def merge_raw(old: RawDay | None, new: RawDay) -> RawDay:
    """Neue Werte gewinnen, vorhandene werden nie durch Lücken ersetzt."""
    if old is None:
        return new
    # Zwei Quellen werden nie in einem Tag gemischt, weil sie anders abgrenzen.
    # Die Ersatzquelle verdrängt die Hauptquelle nur, wenn sie weiter reicht.
    if old.get("src") != new.get("src"):
        return old if new.get("src") and filled(new) <= filled(old) else new
    if old["iv"] != new["iv"]:
        return new
    keys = dict(old["k"])
    for key, values in new["k"].items():
        prev = keys.get(key)
        if prev is None or len(prev) != len(values):
            keys[key] = values
        else:
            keys[key] = [b if b is not None else a for a, b in zip(prev, values)]
    out = {**new, "k": keys}
    # Behaltene Schätzwerte bleiben als solche erkennbar.
    wind = new["k"].get("wind_onshore") or []
    kept = [i for i in old.get("est", []) if i >= len(wind) or wind[i] is None]
    if kept:
        out["est"] = sorted({*kept, *new.get("est", [])})
    return out


def mark_estimated(days: dict[date, RawDay], stamps: list[int]) -> None:
    """Vermerkt je Tag die Viertelstunden, in denen Wind und Solar Prognosewerte sind."""
    for ts in stamps:
        day = day_of(ts / 1000)
        if day in days:
            days[day].setdefault("est", []).append((ts // 1000 - day_start(day)) // SLOT)


def filled(raw: RawDay) -> float:
    """Zeitpunkt des letzten Werts, als Anteil des Tages."""
    last = max(
        (i + 1) / len(s) for s in raw["k"].values() for i, v in enumerate(s) if v is not None
    )
    return last


def at(raw: RawDay | None, key: str, slot: int) -> float | None:
    """Wert einer Serie in einer Viertelstunde, auch bei gröberer Auflösung."""
    if raw is None:
        return None
    values = raw["k"].get(key)
    if values is None:
        return None
    i = slot * 15 // raw["iv"]
    return values[i] if i < len(values) else None


def slot_mix(raw: RawDay | None, slot: int) -> dict[str, float]:
    """Erzeugung je Gruppe in MW, ohne Lücken und negative Werte."""
    out: dict[str, float] = {}
    if raw is None:
        return out
    for key in raw["k"]:
        group = group_of(key)
        if group is None:
            continue
        value = at(raw, key, slot)
        if value is not None and value > 0:
            out[group] = out.get(group, 0.0) + value
    return out


def _add(target: dict[str, float], key: str, value: float) -> None:
    target[key] = target.get(key, 0.0) + value


def _peak(peaks: dict[str, Any], name: str, value: float | None, ts: int) -> None:
    if value is None:
        return
    for kind, better in (("max", lambda a, b: a > b), ("min", lambda a, b: a < b)):
        key = f"{name}_{kind}"
        if key not in peaks or better(value, peaks[key][0]):
            peaks[key] = [round(value, 1), ts]


def cf_slots(
    raw: RawDay | None, day: date, cap: tuple[float, float, float] | None
) -> list[float | None]:
    """Kapazitätsfaktor Wind + Solar je Viertelstunde (0 bis 1)."""
    n = day_slots(day)
    total = sum(cap) if cap else 0.0
    if raw is None or total <= 0:
        return [None] * n
    out: list[float | None] = []
    for i in range(n):
        parts = [at(raw, k, i) for k in ("wind_onshore", "wind_offshore", "solar")]
        if any(p is None for p in parts):
            out.append(None)
        else:
            out.append(sum(p for p in parts if p is not None) / total)
    return out


def aggregate_day(
    day: date,
    de: RawDay | None,
    flow: RawDay | None,
    neighbours: dict[str, RawDay | None],
    cap: tuple[float, float, float] | None,
    until: int | None = None,
) -> dict[str, Any]:
    """Summiert einen Tag. `until` begrenzt auf die ersten n Viertelstunden."""
    n = day_slots(day)
    start = day_start(day)
    stop = n if until is None else max(0, min(n, until))
    gen: dict[str, float] = {}
    imp: dict[str, float] = {}
    exp: dict[str, float] = {}
    imix: dict[str, float] = {}
    xmix: dict[str, float] = {}
    peaks: dict[str, Any] = {}
    load = residual = re_load = re_base = 0.0
    n_load = n_gen = n_flow = 0
    res_hour: list[list[float]] = [[] for _ in range((n + 3) // 4)]
    h = 0.25
    for i in range(stop):
        ts = start + i * SLOT
        mix = slot_mix(de, i)
        total = sum(mix.values())
        if total > 0:
            n_gen += 1
            for group, mw in mix.items():
                _add(gen, group, mw * h)
            _peak(peaks, "wind", mix.get("wind_onshore", 0) + mix.get("wind_offshore", 0), ts)
            _peak(peaks, "solar", mix.get("solar", 0), ts)
        ld = at(de, "load", i)
        if ld is not None:
            n_load += 1
            load += ld * h
            _peak(peaks, "load", ld, ts)
            share = at(de, "renewable_share_of_load", i)
            if share is not None:
                re_load += share / 100 * ld * h
                re_base += ld * h
                _peak(peaks, "share", share, ts)
        res = at(de, "residual_load", i)
        if res is not None:
            residual += res * h
            res_hour[i // 4].append(res)
            _peak(peaks, "residual", res, ts)
        # Jede Grenze einzeln: positive Flüsse sind Import, negative Export.
        slot_imp = slot_exp = 0.0
        seen = False
        for series, code in COUNTRIES.items():
            mw = at(flow, series, i)
            if mw is None:
                continue
            seen = True
            if mw > 0:
                slot_imp += mw
                _add(imp, code, mw * h)
                nmix = slot_mix(neighbours.get(code), i)
                ntotal = sum(nmix.values())
                if ntotal > 0:
                    for group, value in nmix.items():
                        _add(imix, group, mw * h * value / ntotal)
                else:
                    _add(imix, UNKNOWN, mw * h)
            elif mw < 0:
                slot_exp -= mw
                _add(exp, code, -mw * h)
        if seen:
            n_flow += 1
            _peak(peaks, "net", slot_imp - slot_exp, ts)
            if slot_exp > 0:
                if total > 0:
                    for group, value in mix.items():
                        _add(xmix, group, slot_exp * h * value / total)
                else:
                    _add(xmix, UNKNOWN, slot_exp * h)
    cf = [c for c in cf_slots(de, day, cap)[:stop] if c is not None]
    smard = any(r is not None and r.get("src") == "smard" for r in (de, flow))
    rnd = lambda d: {k: round(v, 1) for k, v in d.items()}  # noqa: E731
    return {
        "gen": rnd(gen),
        "imp": rnd(imp),
        "exp": rnd(exp),
        "imix": rnd(imix),
        "xmix": rnd(xmix),
        "load": round(load, 1),
        "residual": round(residual, 1),
        "re_load": round(re_load, 1),
        "re_base": round(re_base, 1),
        "smard": smard,
        "est": len([i for i in (de or {}).get("est", []) if i < stop]),
        "slots": n,
        "n_load": n_load,
        "n_gen": n_gen,
        "n_flow": n_flow,
        "peaks": peaks,
        "res_hour": [round(sum(x) / len(x), 1) if x else None for x in res_hour],
        "cf": round(sum(cf) / len(cf), 5) if len(cf) >= 0.5 * n else None,
    }


def sum_days(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Fasst Tageswerte zu einem Zeitraum zusammen."""
    out: dict[str, Any] = {
        k: {} for k in ("gen", "imp", "exp", "imix", "xmix")
    }
    for key in ("load", "residual", "re_load", "re_base"):
        out[key] = sum(r[key] for r in rows)
    for key in ("slots", "n_load", "n_gen", "n_flow"):
        out[key] = sum(r[key] for r in rows)
    for row in rows:
        for part in ("gen", "imp", "exp", "imix", "xmix"):
            for k, v in row[part].items():
                _add(out[part], k, v)
    out["gen_total"] = sum(out["gen"].values())
    out["import"] = sum(out["imp"].values())
    out["export"] = sum(out["exp"].values())
    out["net"] = out["import"] - out["export"]
    out["re_share"] = (
        100 * out["re_load"] / out["re_base"] if out["re_base"] > 0 else None
    )
    out["days"] = len(rows)
    out["est"] = sum(r.get("est", 0) for r in rows)
    out["smard_days"] = sum(1 for r in rows if r.get("smard"))
    return out


def rolling_mean(cf: list[float | None]) -> list[float | None]:
    """48-Stunden-Mittel, jeweils dem Fensterende zugeordnet."""
    total = 0.0
    valid = 0
    out: list[float | None] = []
    for i, value in enumerate(cf):
        if value is not None:
            total += value
            valid += 1
        if i >= WINDOW:
            old = cf[i - WINDOW]
            if old is not None:
                total -= old
                valid -= 1
        if i >= WINDOW - 1 and valid >= MIN_VALID * WINDOW:
            out.append(total / valid)
        else:
            out.append(None)
    return out


def mark_windows(means: list[float | None], limit: float) -> list[bool]:
    """Markiert jede Viertelstunde, die zu einem Fenster unter der Schwelle gehört."""
    marks = [False] * len(means)
    until = len(means)  # kleinster bereits markierter Index
    for i in range(len(means) - 1, -1, -1):
        m = means[i]
        if m is not None and m < limit:
            lo = max(0, i - WINDOW + 1)
            for j in range(lo, min(i + 1, until)):
                marks[j] = True
            until = lo
    return marks


def find_events(
    t0: int,
    cf: list[float | None],
    means: list[float | None],
    marks: list[bool],
    limit: float,
) -> list[dict[str, Any]]:
    """Zusammenhängende Ereignisse mit Beginn, Ende und Tiefstwert."""
    events = []
    i = 0
    n = len(marks)
    while i < n:
        if not marks[i]:
            i += 1
            continue
        j = i
        while j < n and marks[j]:
            j += 1
        lows = [m for m in means[i:j] if m is not None and m < limit]
        vals = [c for c in cf[i:j] if c is not None]
        events.append(
            {
                "start": t0 + i * SLOT,
                "end": t0 + j * SLOT,
                "hours": (j - i) / 4,
                "min48": round(100 * min(lows), 2) if lows else None,
                "min": round(100 * min(vals), 2) if vals else None,
                "mean": round(100 * sum(vals) / len(vals), 2) if vals else None,
                "open": j == n,
            }
        )
        i = j
    return events


def classify_days(
    first: date,
    last: date,
    t0: int,
    low: list[bool],
    tense: list[bool],
    daily_cf: dict[date, float | None],
    limit: float,
) -> dict[date, dict[str, Any]]:
    """Stufe je Tag: 3 Dunkelflaute, 2 angespannt, 1 unauffällig, 0 keine Daten."""
    out = {}
    day = first
    while day <= last:
        a = (day_start(day) - t0) // SLOT
        b = a + day_slots(day)
        cf = daily_cf.get(day)
        if sum(low[a:b]) >= DAY_MARK_SLOTS:
            level = 3
        elif sum(tense[a:b]) >= DAY_MARK_SLOTS:
            level = 2
        elif cf is not None:
            level = 1
        else:
            level = 0
        out[day] = {
            "level": level,
            "cf": round(100 * cf, 2) if cf is not None else None,
            "short": level < 3 and cf is not None and cf < limit,
        }
        day += timedelta(days=1)
    return out


def duration_curve(values: list[float], points: int = 101) -> list[float]:
    """Dauerlinie: absteigend sortiert, auf feste Stützstellen reduziert."""
    if not values:
        return []
    data = sorted(values, reverse=True)
    last = len(data) - 1
    return [round(data[round(i * last / (points - 1))], 1) for i in range(points)]


def period_bounds(kind: str, ref: date) -> tuple[date, date]:
    """Erster und letzter Tag des Zeitraums, Woche ab Montag."""
    if kind == "day":
        return ref, ref
    if kind == "week":
        a = ref - timedelta(days=ref.weekday())
        return a, a + timedelta(days=6)
    if kind == "month":
        a = ref.replace(day=1)
        return a, month_after(a) - timedelta(days=1)
    if kind == "year":
        return date(ref.year, 1, 1), date(ref.year, 12, 31)
    raise ValueError(kind)


def month_after(first: date) -> date:
    """Erster Tag des Folgemonats."""
    return date(first.year + first.month // 12, first.month % 12 + 1, 1)


def previous_period(kind: str, first: date) -> tuple[date, date]:
    """Der direkt davor liegende Zeitraum."""
    return period_bounds(kind, first - timedelta(days=1))


def year_ago(kind: str, first: date) -> tuple[date, date]:
    """Vergleichszeitraum im Vorjahr, Wochen bleiben auf Montag ausgerichtet."""
    if kind == "week":
        return period_bounds("week", first - timedelta(days=364))
    try:
        ref = first.replace(year=first.year - 1)
    except ValueError:  # 29. Februar
        ref = date(first.year - 1, 2, 28)
    return period_bounds(kind, ref)


def caps_for(
    caps: dict[str, list[float]], day: date
) -> tuple[float, float, float] | None:
    """Installierte Leistung in MW des Monats, sonst der letzte bekannte Monat davor."""
    if not caps:
        return None
    months = sorted(caps)
    i = bisect_right(months, day.strftime("%Y-%m")) - 1
    on, off, sol = caps[months[max(i, 0)]]
    return on, off, sol


def group_order(values: dict[str, float]) -> list[str]:
    """Gruppen in fester Reihenfolge, die im Zeitraum vorkommen."""
    return [g for g in (*GROUPS, UNKNOWN) if values.get(g)]
