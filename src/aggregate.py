"""Agregacja przestrzenna danych pogodowych dla powiatow i wojewodztw oraz wyszukiwanie stacji.

- Dla jednostek posiadajacych stacje pomiarowe -> liczy srednia ze wszystkich stacji w tej jednostce.
- Dla jednostek bez stacji (lub bez pomiaru danego parametru) -> pobiera dane z najblizszej stacji.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import shape

import config as C

log = logging.getLogger("aggregate")

LEVELS = {"powiat": "powiat_code", "wojewodztwo": "wojewodztwo_code"}


def _r(x):
    return None if x is None else round(float(x), 2)


def haversine_km(lon1: float, lat1: float, lon2: np.ndarray | float, lat2: np.ndarray | float):
    """Odleglosc ortodromiczna (Haversine) w kilometrach (skalar lub wektor NumPy)."""
    r_earth = 6371.0088
    lon1_r, lat1_r = np.radians(lon1), np.radians(lat1)
    lon2_r, lat2_r = np.radians(lon2), np.radians(lat2)
    dlon = lon2_r - lon1_r
    dlat = lat2_r - lat1_r
    a = np.sin(dlat / 2.0) ** 2 + np.cos(lat1_r) * np.cos(lat2_r) * np.sin(dlon / 2.0) ** 2
    return 2.0 * r_earth * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


@lru_cache(maxsize=1)
def load_station_real_names() -> dict[str, dict[str, str]]:
    """Wczytuje polskie nazwy stacji (kolumna 'name1') z pliku effacility.geojson jako uzupelnienie."""
    if not C.STATIONS_GEOJSON.exists():
        return {}
    try:
        cols = ["ifcid", "name", "name1", "additional"]
        gdf = gpd.read_file(C.STATIONS_GEOJSON)
        avail = [c for c in cols if c in gdf.columns]
        sub = gdf[avail]
        mapping: dict[str, dict[str, str]] = {}
        for row in sub.itertuples(index=False):
            sid = str(getattr(row, "ifcid", "")).strip()
            if sid.endswith(".0"):
                sid = sid[:-2]
            if not sid:
                continue
            n1 = getattr(row, "name1", None)
            nm = getattr(row, "name", None)
            add = getattr(row, "additional", None)
            real_name = str(n1).strip() if pd.notna(n1) and str(n1).strip() else str(nm or sid).strip()
            station_type = str(add).strip() if pd.notna(add) and str(add).strip() else ""
            mapping[sid] = {"real_name": real_name, "station_type": station_type}
        return mapping
    except Exception as exc:
        log.warning("Nie udalo sie wczytac nazw stacji z effacility.geojson: %s", exc)
        return {}


def resolve_station_display_name(station_id: str, db_name: str | None) -> str:
    """Zwraca czytelna nazwe stacji (np. 'Krzyżanowice' zamiast numerycznego kodu '149180010')."""
    sid = str(station_id).strip()
    raw_name = str(db_name or "").strip()
    extra = load_station_real_names().get(sid, {})
    real = extra.get("real_name", "")
    if raw_name and raw_name != sid and not raw_name.isdigit():
        return raw_name
    if real and real != sid:
        return real
    return raw_name or sid


def admin_names(db, level: str = "powiat") -> dict[str, dict[str, Any]]:
    """Zwraca slownik {kod_TERYT: {name, label, parent}} dla powiatow lub wojewodztw."""
    typ = "powiat" if level == "powiat" else "wojewodztwo"
    return {
        u["code"]: {
            "name": u["name"],
            "label": u["label"],
            "parent": u.get("parent") or "",
        }
        for u in db.admin_units.find({"type": typ}, {"_id": 0, "code": 1, "name": 1, "label": 1, "parent": 1})
    }


def load_admin_units_meta(db, level: str = "powiat") -> list[dict[str, Any]]:
    """Pobiera jednostki administracyjne z MongoDB wraz ze wspolrzednymi ich centroidow."""
    typ = "powiat" if level == "powiat" else "wojewodztwo"
    units = []
    for doc in db.admin_units.find({"type": typ}, {"_id": 0}):
        pt = shape(doc["geometry"]).centroid
        units.append({
            "code": doc["code"],
            "name": doc["name"],
            "label": doc["label"],
            "parent": doc.get("parent") or "",
            "centroid_lon": float(pt.x),
            "centroid_lat": float(pt.y),
            "geometry": doc["geometry"],
        })
    return units


def load_admin_geojson(db, level: str = "powiat", cache=None) -> dict[str, Any]:
    """Zwraca FeatureCollection GeoJSON jednostek z MongoDB (z opcjonalnym cache Redis)."""
    cache_key = f"geojson:{level}"
    if cache is not None:
        cached = cache.get_json(cache_key)
        if cached is not None:
            return cached

    typ = "powiat" if level == "powiat" else "wojewodztwo"
    features = []
    for doc in db.admin_units.find({"type": typ}, {"_id": 0}):
        features.append({
            "type": "Feature",
            "id": doc["code"],
            "properties": {
                "code": doc["code"],
                "name": doc["name"],
                "label": doc["label"],
                "parent": doc.get("parent") or "",
            },
            "geometry": doc["geometry"],
        })
    fc = {"type": "FeatureCollection", "features": features}
    if cache is not None and features:
        cache.set_json(cache_key, fc, ttl=7200)
    return fc


def aggregate_units(db, dates, part: str = "day", level: str = "powiat", fill_nearest: bool = True) -> dict[str, dict[str, Any]]:
    """Agreguje dane pogodowe dla powiatow lub wojewodztw:
    1. Gdy w jednostce jest 1 lub wiecej stacji z pomiarem -> liczy SREDNIA ze wszystkich tych stacji.
    2. Gdy w jednostce nie ma stacji (lub brak pomiaru danego parametru) i fill_nearest=True ->
       pobiera wartosc z NAJBLIZSZEJ stacji meteorologicznej z danymi.
    """
    field = LEVELS[level]

    stations: dict[str, dict[str, Any]] = {}
    for s in db.stations.find({}, {"_id": 0}):
        sid = s["station_id"]
        coords = s["location"]["coordinates"]
        stations[sid] = {
            "station_id": sid,
            "display_name": resolve_station_display_name(sid, s.get("name")),
            "lon": float(coords[0]),
            "lat": float(coords[1]),
            "powiat_code": s.get("powiat_code", ""),
            "wojewodztwo_code": s.get("wojewodztwo_code", ""),
        }

    per_station_raw: dict[str, dict[str, list[float]]] = {}
    for doc in db.daily_stats.find({"date": {"$in": list(dates)}}, {"_id": 0, "station_id": 1, part: 1}):
        sid = doc["station_id"]
        if sid not in stations:
            continue
        pdata = doc.get(part) or {}
        bucket = per_station_raw.setdefault(sid, {"temp": [], "wind_kmh": [], "precip": []})
        if pdata.get("temp") is not None:
            bucket["temp"].append(float(pdata["temp"]))
        if pdata.get("wind") is not None:
            bucket["wind_kmh"].append(float(pdata["wind"]) * 3.6)  # m/s -> km/h
        if pdata.get("precip") is not None:
            bucket["precip"].append(float(pdata["precip"]))

    station_means: dict[str, dict[str, float | None]] = {
        sid: {p: (sum(v) / len(v) if v else None) for p, v in vals.items()}
        for sid, vals in per_station_raw.items()
    }

    stations_by_unit: dict[str, list[str]] = {}
    for sid, s_meta in stations.items():
        ucode = s_meta.get(field, "")
        if ucode:
            stations_by_unit.setdefault(ucode, []).append(sid)

    param_vectors: dict[str, dict[str, Any]] = {}
    for p in ("temp", "wind_kmh", "precip"):
        valid_sids = [sid for sid, m in station_means.items() if m.get(p) is not None]
        param_vectors[p] = {
            "sids": valid_sids,
            "lons": np.array([stations[sid]["lon"] for sid in valid_sids], dtype=float),
            "lats": np.array([stations[sid]["lat"] for sid in valid_sids], dtype=float),
            "vals": [float(station_means[sid][p]) for sid in valid_sids],
        }

    units_meta = load_admin_units_meta(db, level=level)
    out: dict[str, dict[str, Any]] = {}

    for u in units_meta:
        code = u["code"]
        u_lon, u_lat = u["centroid_lon"], u["centroid_lat"]
        local_sids = stations_by_unit.get(code, [])

        unit_vals: dict[str, float | None] = {}
        local_counts: dict[str, int] = {}
        fallback_info: dict[str, dict[str, Any]] = {}

        for p in ("temp", "wind_kmh", "precip"):
            local_p_vals = [
                float(station_means[sid][p])
                for sid in local_sids
                if sid in station_means and station_means[sid].get(p) is not None
            ]
            local_counts[p] = len(local_p_vals)

            if local_p_vals:
                unit_vals[p] = _r(sum(local_p_vals) / len(local_p_vals))
            elif fill_nearest and len(param_vectors[p]["sids"]) > 0:
                pv = param_vectors[p]
                dists = haversine_km(u_lon, u_lat, pv["lons"], pv["lats"])
                idx = int(np.argmin(dists))
                near_sid = pv["sids"][idx]
                near_dist = float(dists[idx])
                unit_vals[p] = _r(pv["vals"][idx])
                fallback_info[p] = {
                    "station_id": near_sid,
                    "station_name": stations[near_sid]["display_name"],
                    "distance_km": round(near_dist, 1),
                }
            else:
                unit_vals[p] = None

        n_local_params = sum(1 for c in local_counts.values() if c > 0)
        max_local_st = max(local_counts.values()) if local_counts else 0

        if n_local_params == 3:
            source_type = "własne"
            source_desc = (
                f"Średnia ze stacji w jednostce (do {max_local_st} stacji)"
                if max_local_st > 1
                else "Stacja pomiarowa w jednostce (1 stacja)"
            )
            nearest_name = None
            nearest_dist = 0.0
        elif n_local_params == 0 and fallback_info:
            source_type = "najbliższa"
            primary_fb = fallback_info.get("temp") or fallback_info.get("wind_kmh") or fallback_info.get("precip")
            nearest_name = primary_fb["station_name"]
            nearest_dist = primary_fb["distance_km"]
            unique_fb = {v["station_name"]: v["distance_km"] for v in fallback_info.values()}
            if len(unique_fb) == 1:
                source_desc = f"Najbliższa stacja: {nearest_name} ({nearest_dist:.1f} km)"
            else:
                parts_txt = ", ".join(f"{nm} ({dk:.1f} km)" for nm, dk in list(unique_fb.items())[:2])
                source_desc = f"Najbliższe stacje: {parts_txt}"
        elif fallback_info:
            source_type = "mieszane"
            primary_fb = fallback_info.get("temp") or fallback_info.get("wind_kmh") or fallback_info.get("precip")
            nearest_name = primary_fb["station_name"]
            nearest_dist = primary_fb["distance_km"]
            source_desc = f"Własne stacje (śr. z {max_local_st}) + najbliższa: {nearest_name} ({nearest_dist:.1f} km)"
        else:
            source_type = "brak"
            source_desc = "Brak danych pomiarowych"
            nearest_name = None
            nearest_dist = None

        out[code] = {
            "temp": unit_vals["temp"],
            "wind_kmh": unit_vals["wind_kmh"],
            "precip": unit_vals["precip"],
            "n_stations_total": len(local_sids),
            "n_temp": local_counts["temp"],
            "n_wind": local_counts["wind_kmh"],
            "n_precip": local_counts["precip"],
            "source_type": source_type,
            "source_desc": source_desc,
            "nearest_station": nearest_name,
            "nearest_dist_km": nearest_dist,
        }

    return out


def find_nearest_stations(
    db,
    lat: float,
    lon: float,
    limit: int = 10,
    max_distance_km: float | None = None,
    date_str: str | None = None,
    part: str = "day",
    cache=None,
) -> list[dict[str, Any]]:
    """Wyszukuje K najblizszych stacji meteorologicznych wzgledem (lat, lon) przez indeks 2dsphere ($near) w MongoDB."""
    max_d_key = f"{max_distance_km:.1f}" if max_distance_km else "all"
    cache_key = f"nearest:{lat:.4f}:{lon:.4f}:{limit}:{max_d_key}:{date_str or 'none'}:{part}"
    if cache is not None:
        cached = cache.get_json(cache_key)
        if cached is not None:
            return cached

    near_query: dict[str, Any] = {
        "$geometry": {"type": "Point", "coordinates": [float(lon), float(lat)]},
    }
    if max_distance_km is not None and max_distance_km > 0:
        near_query["$maxDistance"] = float(max_distance_km) * 1000.0

    try:
        docs = list(db.stations.find({"location": {"$near": near_query}}, {"_id": 0}).limit(int(limit)))
    except Exception:
        all_docs = list(db.stations.find({}, {"_id": 0}))
        all_docs.sort(
            key=lambda s: float(haversine_km(lon, lat, s["location"]["coordinates"][0], s["location"]["coordinates"][1]))
        )
        if max_distance_km is not None and max_distance_km > 0:
            all_docs = [
                s for s in all_docs
                if float(haversine_km(lon, lat, s["location"]["coordinates"][0], s["location"]["coordinates"][1])) <= max_distance_km
            ]
        docs = all_docs[: int(limit)]

    stats_by_sid: dict[str, dict[str, Any]] = {}
    if date_str and docs:
        sids = [d["station_id"] for d in docs]
        for st_doc in db.daily_stats.find(
            {"date": date_str, "station_id": {"$in": sids}},
            {"_id": 0, "station_id": 1, "day": 1, "night": 1},
        ):
            stats_by_sid[st_doc["station_id"]] = st_doc

    extra_names = load_station_real_names()
    results = []
    for idx, s in enumerate(docs, start=1):
        sid = s["station_id"]
        s_lon, s_lat = float(s["location"]["coordinates"][0]), float(s["location"]["coordinates"][1])
        dist_km = float(haversine_km(lon, lat, s_lon, s_lat))
        pdata = stats_by_sid.get(sid, {}).get(part, {}) if date_str else {}
        wind_ms = pdata.get("wind")
        results.append({
            "lp": idx,
            "station_id": sid,
            "name": resolve_station_display_name(sid, s.get("name")),
            "station_type": extra_names.get(sid, {}).get("station_type", ""),
            "distance_km": round(dist_km, 2),
            "lat": round(s_lat, 5),
            "lon": round(s_lon, 5),
            "powiat": s.get("powiat", ""),
            "wojewodztwo": s.get("wojewodztwo", ""),
            "params": ", ".join(s.get("params", [])),
            "temp": pdata.get("temp"),
            "wind_kmh": round(float(wind_ms) * 3.6, 2) if wind_ms is not None else None,
            "precip": pdata.get("precip"),
        })

    if cache is not None and results:
        cache.set_json(cache_key, results, ttl=1800)

    return results


def load_all_stations_for_map(db) -> list[dict[str, Any]]:
    """Pobiera liste stacji z MongoDB do opcjonalnego wyswietlenia na mapie."""
    out = []
    for s in db.stations.find({}, {"_id": 0}):
        sid = s["station_id"]
        lon, lat = s["location"]["coordinates"]
        out.append({
            "station_id": sid,
            "name": resolve_station_display_name(sid, s.get("name")),
            "lon": float(lon),
            "lat": float(lat),
            "powiat": s.get("powiat", ""),
            "wojewodztwo": s.get("wojewodztwo", ""),
            "params": ", ".join(s.get("params", [])),
        })
    return out
