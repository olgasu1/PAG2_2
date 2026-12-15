"""Glowny modul analizy pogodowo-sportowej z obsluga cache Redis, rankingow, statystyk i eksportu."""
from __future__ import annotations

import io
import json
import logging
import math
from datetime import date as date_cls, timedelta
from typing import Any

import pandas as pd
import pymongo
import redis

import config as C
from aggregate import admin_names, aggregate_units
from scoring import score_unit, verdict

log = logging.getLogger("analysis")

MAP_LAYERS = {
    "score_total": {
        "label": "Ogólnie (temp + wiatr + opady)",
        "short": "Ocena ogólna",
        "value_col": "score_total",
    },
    "score_wind": {
        "label": "Wiatr",
        "short": "Warunki wiatrowe",
        "value_col": "score_wind",
    },
    "score_precip": {
        "label": "Opady",
        "short": "Warunki opadowe",
        "value_col": "score_precip",
    },
    "score_temp": {
        "label": "Temperatura",
        "short": "Warunki termiczne",
        "value_col": "score_temp",
    },
}


def get_mongo_db(timeout_ms: int = 4000):
    """Zwraca uchwyt do bazy MongoDB."""
    client = pymongo.MongoClient(C.MONGO_URI, serverSelectionTimeoutMS=timeout_ms)
    return client[C.MONGO_DB]


def available_date_bounds() -> tuple[date_cls, date_cls]:
    """Zakres dat projektu z config.py (marzec - maj)."""
    y = C.YEAR
    m_min, m_max = min(C.MONTHS), max(C.MONTHS)
    start = date_cls(y, m_min, 1)
    end = date_cls(y, 12, 31) if m_max == 12 else date_cls(y, m_max + 1, 1) - timedelta(days=1)
    return start, end


class RedisManager:
    """Warstwa cache i struktur rankingowych (Sorted Sets) w Redis."""

    PREFIX = "pogoda:v4"

    def __init__(self, host: str = C.REDIS_HOST, port: int = C.REDIS_PORT, ttl: int = 3600):
        self.host = host
        self.port = port
        self.ttl = ttl
        self._client: redis.Redis | None = None
        self._connect()

    def _connect(self) -> None:
        try:
            client = redis.Redis(
                host=self.host,
                port=self.port,
                decode_responses=True,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
            )
            client.ping()
            self._client = client
        except Exception as exc:
            log.warning("Redis niedostepny (%s:%s): %s", self.host, self.port, exc)
            self._client = None

    @property
    def available(self) -> bool:
        if self._client is None:
            return False
        try:
            self._client.ping()
            return True
        except Exception:
            self._client = None
            return False

    def _k(self, suffix: str) -> str:
        return f"{self.PREFIX}:{suffix}"

    def get_json(self, suffix: str) -> Any | None:
        if not self.available:
            return None
        try:
            raw = self._client.get(self._k(suffix))
            if raw is not None:
                self._client.incr(self._k("metrics:hits"))
                return json.loads(raw)
            self._client.incr(self._k("metrics:misses"))
        except Exception as exc:
            log.debug("Blad odczytu z Redis: %s", exc)
        return None

    def set_json(self, suffix: str, payload: Any, ttl: int | None = None) -> None:
        if not self.available:
            return
        try:
            self._client.setex(
                self._k(suffix),
                ttl or self.ttl,
                json.dumps(payload, ensure_ascii=False),
            )
        except Exception as exc:
            log.debug("Blad zapisu do Redis: %s", exc)

    def store_ranking_zset(self, suffix: str, rows: list[dict], score_key: str = "score_total") -> None:
        """Zapisuje ranking jednostek w strukturze Sorted Set (ZSET) w Redis."""
        if not self.available:
            return
        try:
            key = self._k(f"zset:{suffix}")
            mapping = {
                f"{r['code']}|{r['label']}": float(r[score_key])
                for r in rows
                if r.get(score_key) is not None
            }
            if mapping:
                pipe = self._client.pipeline()
                pipe.delete(key)
                pipe.zadd(key, mapping)
                pipe.expire(key, self.ttl)
                pipe.execute()
        except Exception as exc:
            log.debug("Blad zapisu ZSET w Redis: %s", exc)

    def clear(self) -> int:
        if not self.available:
            return 0
        try:
            keys = list(self._client.scan_iter("pogoda:*"))
            if keys:
                return int(self._client.delete(*keys))
        except Exception as exc:
            log.debug("Blad czyszczenia Redis: %s", exc)
        return 0

    def status(self) -> dict[str, Any]:
        if not self.available:
            return {
                "connected": False,
                "host": self.host,
                "port": self.port,
                "keys": 0,
                "hits": 0,
                "misses": 0,
                "memory": "-",
            }
        try:
            keys = list(self._client.scan_iter(f"{self.PREFIX}:*"))
            hits = int(self._client.get(self._k("metrics:hits")) or 0)
            misses = int(self._client.get(self._k("metrics:misses")) or 0)
            info = self._client.info("memory")
            return {
                "connected": True,
                "host": self.host,
                "port": self.port,
                "keys": len(keys),
                "hits": hits,
                "misses": misses,
                "memory": info.get("used_memory_human", "-"),
            }
        except Exception:
            return {
                "connected": False,
                "host": self.host,
                "port": self.port,
                "keys": 0,
                "hits": 0,
                "misses": 0,
                "memory": "-",
            }


def analyze(
    db,
    dates,
    sport: str = "bieganie",
    part: str = "day",
    level: str = "powiat",
    mode: str = "weighted",
    include_empty: bool = True,
    cache: RedisManager | None = None,
    return_cache_flag: bool = False,
):
    """Wykonuje analize przestrzenno-czasowa jednostek administracyjnych (z obsluga cache Redis)."""
    dates_sorted = sorted(list(dates))
    dates_key = (
        "_".join(dates_sorted)
        if len(dates_sorted) <= 3
        else f"{dates_sorted[0]}..{dates_sorted[-1]}({len(dates_sorted)})"
    )
    cache_suffix = f"analysis:{level}:{dates_key}:{part}:{sport}:{mode}:{int(include_empty)}"

    if cache is not None:
        cached = cache.get_json(cache_suffix)
        if cached is not None:
            return (cached, True) if return_cache_flag else cached

    agg = aggregate_units(db, dates_sorted, part, level=level, fill_nearest=True)
    names = admin_names(db, level)
    result = []

    for code, nm in names.items():
        a = agg.get(code)
        if (a is None or a.get("temp") is None) and not include_empty:
            continue
        a = a or {
            "temp": None, "wind_kmh": None, "precip": None,
            "n_stations_total": 0, "n_temp": 0, "n_wind": 0, "n_precip": 0,
            "source_type": "brak", "source_desc": "Brak danych",
            "nearest_station": None, "nearest_dist_km": None,
        }
        sc = score_unit(sport, a["temp"], a["wind_kmh"], a["precip"], mode=mode)
        result.append({
            "code": code,
            **nm,
            **a,
            **sc,
            "verdict": sc.get("verdict") or verdict(sc["score_total"]),
        })

    result.sort(
        key=lambda r: (r["score_total"] is not None, r["score_total"] if r["score_total"] is not None else -1.0),
        reverse=True,
    )

    if cache is not None and result:
        cache.set_json(cache_suffix, result)
        cache.store_ranking_zset(f"{level}:{dates_key}:{part}:{sport}:{mode}", result)

    return (result, False) if return_cache_flag else result


# ---------------------------------------------------------------------------
# Rankingi, statystyki opisowe oraz eksport danych (CSV, GeoJSON, Parquet)
# ---------------------------------------------------------------------------

EXPORT_COLUMNS = [
    "rank", "code", "name", "label", "parent",
    "temp", "wind_kmh", "precip",
    "score_total", "score_temp", "score_wind", "score_precip",
    "verdict", "source_type", "source_desc",
    "n_stations_total", "n_temp", "n_wind", "n_precip",
]

PARAM_LABELS = {
    "temp": "Temperatura [°C]",
    "wind_kmh": "Prędkość wiatru [km/h]",
    "precip": "Suma opadów [mm]",
    "score_total": "Ocena ogólna [0–1]",
    "score_temp": "Ocena temperatury [0–1]",
    "score_wind": "Ocena wiatru [0–1]",
    "score_precip": "Ocena opadów [0–1]",
}


def build_ranking_dataframe(rows: list[dict[str, Any]], sort_by: str = "score_total") -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    df = df.sort_values(by=[sort_by, "score_total"], ascending=[False, False], na_position="last").reset_index(drop=True)
    df.insert(0, "rank", df.index + 1)
    return df


def to_wide_dataframe(rows: list[dict[str, Any]]) -> pd.DataFrame:
    df = build_ranking_dataframe(rows)
    if df.empty:
        return df
    cols = [c for c in EXPORT_COLUMNS if c in df.columns]
    return df[cols]


def to_long_dataframe(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Konwersja z formatu szerokiego na dlugi przy uzyciu pd.melt (Lab 10/11)."""
    wide = to_wide_dataframe(rows)
    if wide.empty:
        return wide
    value_vars = [
        c for c in ("temp", "wind_kmh", "precip", "score_total", "score_temp", "score_wind", "score_precip")
        if c in wide.columns
    ]
    return pd.melt(
        wide,
        id_vars=["rank", "code", "label", "verdict", "source_type"],
        value_vars=value_vars,
        var_name="measurement_type",
        value_name="value",
    )


def export_csv_bytes(rows: list[dict[str, Any]], long_format: bool = False) -> bytes:
    df = to_long_dataframe(rows) if long_format else to_wide_dataframe(rows)
    return df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig")


def export_parquet_bytes(rows: list[dict[str, Any]], long_format: bool = False) -> bytes:
    df = to_long_dataframe(rows) if long_format else to_wide_dataframe(rows)
    buf = io.BytesIO()
    df.to_parquet(buf, index=False)
    return buf.getvalue()


def build_enriched_geojson(base_geojson: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_code = {}
    ranked = build_ranking_dataframe(rows)
    if not ranked.empty:
        for rec in ranked.to_dict(orient="records"):
            by_code[rec["code"]] = rec

    features = []
    for feat in base_geojson.get("features", []):
        code = feat["properties"]["code"]
        props = dict(feat["properties"])
        r = by_code.get(code)
        if r:
            props.update({
                "rank": int(r["rank"]),
                "temp": r["temp"],
                "wind_kmh": r["wind_kmh"],
                "precip": r["precip"],
                "score_total": r["score_total"],
                "score_temp": r["score_temp"],
                "score_wind": r["score_wind"],
                "score_precip": r["score_precip"],
                "verdict": r["verdict"],
                "verdict_temp": r.get("verdict_temp", ""),
                "verdict_wind": r.get("verdict_wind", ""),
                "verdict_precip": r.get("verdict_precip", ""),
                "source_type": r["source_type"],
                "source_desc": r["source_desc"],
                "n_stations_total": int(r["n_stations_total"]),
                "temp_str": f"{r['temp']:.2f} °C" if r["temp"] is not None else "brak",
                "wind_str": f"{r['wind_kmh']:.2f} km/h" if r["wind_kmh"] is not None else "brak",
                "precip_str": f"{r['precip']:.2f} mm" if r["precip"] is not None else "brak",
                "score_total_str": f"{r['score_total']:.2f} ({r['verdict']})" if r["score_total"] is not None else "brak",
                "score_wind_str": f"{r['score_wind']:.2f} ({r.get('verdict_wind', '')})" if r["score_wind"] is not None else "brak",
                "score_precip_str": f"{r['score_precip']:.2f} ({r.get('verdict_precip', '')})" if r["score_precip"] is not None else "brak",
                "score_temp_str": f"{r['score_temp']:.2f} ({r.get('verdict_temp', '')})" if r["score_temp"] is not None else "brak",
            })
        features.append({
            "type": "Feature",
            "id": code,
            "properties": props,
            "geometry": feat["geometry"],
        })
    return {"type": "FeatureCollection", "features": features}


def export_geojson_bytes(base_geojson: dict[str, Any], rows: list[dict[str, Any]]) -> bytes:
    fc = build_enriched_geojson(base_geojson, rows)
    return json.dumps(fc, ensure_ascii=False, indent=2).encode("utf-8")


def compute_descriptive_statistics(rows: list[dict[str, Any]]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    records = []
    for col, label in PARAM_LABELS.items():
        if col not in df.columns:
            continue
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        if s.empty:
            continue
        mean_v = float(s.mean())
        std_v = float(s.std(ddof=1)) if len(s) > 1 else 0.0
        q1 = float(s.quantile(0.25))
        med = float(s.median())
        q3 = float(s.quantile(0.75))
        min_v = float(s.min())
        max_v = float(s.max())
        iqr = q3 - q1
        skew_v = float(s.skew()) if len(s) > 2 else 0.0
        kurt_v = float(s.kurt()) if len(s) > 3 else 0.0
        cv_pct = (std_v / abs(mean_v) * 100.0) if abs(mean_v) > 1e-9 else None

        records.append({
            "Parametr": label,
            "Liczba jednostek (N)": int(len(s)),
            "Średnia": round(mean_v, 2),
            "Odch. std": round(std_v, 2),
            "Min": round(min_v, 2),
            "Q1 (25%)": round(q1, 2),
            "Mediana": round(med, 2),
            "Q3 (75%)": round(q3, 2),
            "Max": round(max_v, 2),
            "IQR (Q3-Q1)": round(iqr, 2),
            "Rozstęp (Max-Min)": round(max_v - min_v, 2),
            "Skośność": round(skew_v, 2) if not math.isnan(skew_v) else 0.0,
            "Kurtoza": round(kurt_v, 2) if not math.isnan(kurt_v) else 0.0,
            "Wsp. zmienności [%]": round(cv_pct, 1) if cv_pct is not None else None,
        })
    return pd.DataFrame(records)


def compute_verdict_breakdown(rows: list[dict[str, Any]]) -> pd.DataFrame:
    order = ["bardzo dobre", "dobre", "srednie", "slabe", "zle", "brak danych"]
    labels_pl = {
        "bardzo dobre": "Bardzo dobre (0.90 – 1.00)",
        "dobre": "Dobre (0.60 – 0.89)",
        "srednie": "Średnie (0.40 – 0.59)",
        "slabe": "Słabe (0.20 – 0.39)",
        "zle": "Złe (0.00 – 0.19)",
        "brak danych": "Brak danych",
    }
    total = max(len(rows), 1)
    counts = {k: 0 for k in order}
    for r in rows:
        v = r.get("verdict", "brak danych")
        counts[v] = counts.get(v, 0) + 1

    out = []
    for k in order:
        if k == "brak danych" and counts[k] == 0:
            continue
        out.append({
            "Kategoria warunków": labels_pl[k],
            "Kod": k,
            "Liczba jednostek": counts[k],
            "Udział [%]": round(counts[k] / total * 100.0, 1),
        })
    return pd.DataFrame(out)
