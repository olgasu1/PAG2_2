import pymongo
db = pymongo.MongoClient("mongodb://localhost:27017")["pogoda"]
r = list(db.daily_stats.aggregate([{"$group": {"_id": None,
     "dzien": {"$avg": "$day.temp"}, "noc": {"$avg": "$night.temp"}}}]))
print(r)