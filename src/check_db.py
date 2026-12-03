"""Kontrola jakosci importu - uruchom po import_data.py."""
import pymongo

import config as C

db = pymongo.MongoClient(C.MONGO_URI)[C.MONGO_DB]
for name in ("admin_units", "stations", "measurements"):
    print(f"{name}: {db[name].count_documents({})} dokumentow")

print("\nPrzykladowa stacja:", db.stations.find_one({}, {"_id": 0}))

print("\nStacje z kompletem 3 parametrow:",
      db.stations.count_documents({"params.2": {"$exists": True}}))

print("\nPowiaty z najwieksza liczba stacji (top 10):")
for r in db.stations.aggregate([
        {"$group": {"_id": {"kod": "$powiat_code", "nazwa": "$powiat"}, "n": {"$sum": 1}}},
        {"$sort": {"n": -1}}, {"$limit": 10}]):
    print("  ", r)

with_data = set(db.stations.distinct("powiat_code"))
all_pow = set(db.admin_units.distinct("code", {"type": "powiat"}))
print(f"\nPowiaty bez zadnej stacji z danymi: {len(all_pow - with_data)} z {len(all_pow)}")

doc = db.measurements.find_one({}, {"_id": 0})
if doc:
    print("\nPrzykladowy dokument pomiarowy:", doc["station_id"], doc["date"],
          "odczytow:", len(doc["readings"]), "| pierwszy:", doc["readings"][0])
