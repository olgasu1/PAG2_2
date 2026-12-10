"""Etap 4a: statystyki stacja-dzien-czesc doby (dzien/noc wg Astral) -> kolekcja daily_stats.

Dzien = pomiary miedzy wschodem a zachodem Slonca danego dnia lokalnego,
noc   = reszta tego samego dnia lokalnego (przed wschodem i po zachodzie).
Temperatura, wiatr: srednia. Opad: SUMA (mm). Parametr bez dostatecznego pokrycia = None
(nigdy 0 - brak pomiaru to nie brak opadu).

Uruchomienie:  python src/daily_stats.py      (po import_data.py; trwa ok. 1-3 min)
"""
import logging
import os

import pymongo

import config as C
from astro import is_day, sun_times_utc

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("daily_stats")

MIN_COVERAGE = float(os.getenv("MIN_COVERAGE", "0.7"))   # min. odsetek oczekiwanych odczytow
STEP_MIN = 10


def summarize_part(readings, hours):
    expected = hours * 60 / STEP_MIN
    out = {"hours": round(hours, 2)}
    for p in ("temp", "wind", "precip"):
        vals = [r[p] for r in readings if p in r]
        n = len(vals)
        ok = expected > 0 and n / expected >= MIN_COVERAGE
        out[f"n_{p}"] = n
        if p == "precip":
            out[p] = round(sum(vals), 2) if ok else None
        else:
            out[p] = round(sum(vals) / n, 2) if ok else None
        if p == "wind":
            out["wind_max"] = round(max(vals), 2) if ok else None
    return out


def split_day_night(readings, sunrise, sunset):
    day = [r for r in readings if is_day(r["t"], sunrise, sunset)]
    night = [r for r in readings if not is_day(r["t"], sunrise, sunset)]
    return day, night


def build(db):
    stations = {s["station_id"]: s for s in db.stations.find()}
    db.daily_stats.drop()
    batch, total = [], 0
    for doc in db.measurements.find({}, batch_size=500):
        st = stations.get(doc["station_id"])
        if st is None:
            continue
        lon, lat = st["location"]["coordinates"]
        sunrise, sunset = sun_times_utc(lat, lon, doc["date"])
        day_h = (sunset - sunrise).total_seconds() / 3600
        day, night = split_day_night(doc["readings"], sunrise, sunset)
        batch.append({
            "station_id": doc["station_id"], "date": doc["date"],
            "powiat_code": st.get("powiat_code", ""), "wojewodztwo_code": st.get("wojewodztwo_code", ""),
            "sunrise": sunrise, "sunset": sunset,
            "day": summarize_part(day, day_h),
            "night": summarize_part(night, 24 - day_h),
        })
        if len(batch) >= 2000:
            db.daily_stats.insert_many(batch)
            total += len(batch)
            batch = []
    if batch:
        db.daily_stats.insert_many(batch)
        total += len(batch)
    db.daily_stats.create_index([("date", 1), ("station_id", 1)], unique=True)
    db.daily_stats.create_index([("date", 1), ("powiat_code", 1)])
    db.daily_stats.create_index([("date", 1), ("wojewodztwo_code", 1)])
    log.info("daily_stats: %d dokumentow (stacja-dzien)", total)


if __name__ == "__main__":
    client = pymongo.MongoClient(C.MONGO_URI)
    build(client[C.MONGO_DB])
