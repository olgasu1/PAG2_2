"""Szybki test modulu analiz w konsoli (zanim powstanie GUI).
Przyklad:  python src/run_analysis.py --date 2025-04-12 --sport bieganie --part day --level powiat
"""
import argparse

import pymongo

import config as C
from analysis import analyze

ap = argparse.ArgumentParser()
ap.add_argument("--date", default="2025-04-12")
ap.add_argument("--sport", choices=["bieganie", "rower"], default="bieganie")
ap.add_argument("--part", choices=["day", "night"], default="day")
ap.add_argument("--level", choices=["powiat", "wojewodztwo"], default="powiat")
ap.add_argument("--mode", choices=["min", "weighted"], default="min")
a = ap.parse_args()

db = pymongo.MongoClient(C.MONGO_URI)[C.MONGO_DB]
res = analyze(db, [a.date], a.sport, a.part, a.level, a.mode)
with_total = sorted([r for r in res if r["score_total"] is not None],
                    key=lambda r: r["score_total"], reverse=True)
print(f"{a.date} | {a.sport} | {a.part} | {a.level}: {len(res)} jednostek, "
      f"z pelna ocena: {len(with_total)}, bez danych (brak ktoregos parametru): {len(res) - len(with_total)}")

fmt = "{:<34} temp={:>6} wiatr={:>6} km/h opad={:>5} mm  ocena={:.2f} ({})"
def show(rows):
    for r in rows:
        print(fmt.format(r["label"][:34], r["temp"], r["wind_kmh"], r["precip"], r["score_total"], r["verdict"]))
print("\nNAJLEPSZE 10:"); show(with_total[:10])
print("\nNAJGORSZE 10:"); show(with_total[-10:])
