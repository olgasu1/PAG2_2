"""Szybki test modulu analiz w konsoli (z obsluga MongoDB oraz cache Redis).
Przyklad:  python src/run_analysis.py --date 2025-04-12 --sport bieganie --part day --level powiat
"""
import argparse

import pymongo

import config as C
from analysis import RedisManager, analyze

ap = argparse.ArgumentParser()
ap.add_argument("--date", default="2025-04-12")
ap.add_argument("--sport", choices=["bieganie", "rower"], default="bieganie")
ap.add_argument("--part", choices=["day", "night"], default="day")
ap.add_argument("--level", choices=["powiat", "wojewodztwo"], default="powiat")
ap.add_argument("--mode", choices=["weighted", "min"], default="weighted")
a = ap.parse_args()

db = pymongo.MongoClient(C.MONGO_URI)[C.MONGO_DB]
cache = RedisManager()
res, from_redis = analyze(db, [a.date], a.sport, a.part, a.level, a.mode, cache=cache, return_cache_flag=True)
with_total = sorted([r for r in res if r["score_total"] is not None],
                    key=lambda r: r["score_total"], reverse=True)

n_local = sum(1 for r in res if r.get("source_type") == "własne")
n_mixed = sum(1 for r in res if r.get("source_type") == "mieszane")
n_nearest = sum(1 for r in res if r.get("source_type") == "najbliższa")

print(
    f"{a.date} | {a.sport} | {a.part} | {a.level} | zrodlo={'REDIS' if from_redis else 'MONGODB'}: "
    f"{len(res)} jednostek, z pelna ocena: {len(with_total)} "
    f"(wlasne stacje: {n_local}, mieszane: {n_mixed}, najblizsza stacja: {n_nearest})"
)

fmt = "{:<34} temp={:>6} wiatr={:>6} km/h opad={:>5} mm  ocena={:.2f} ({:<12}) | {}"


def show(rows):
    for r in rows:
        print(fmt.format(
            r["label"][:34], r["temp"], r["wind_kmh"], r["precip"],
            r["score_total"], r["verdict"], r.get("source_desc", ""),
        ))


print("\nNAJLEPSZE 10:")
show(with_total[:10])
print("\nNAJGORSZE 10:")
show(with_total[-10:])
