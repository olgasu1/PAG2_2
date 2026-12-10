import config as C

LEVELS = {"powiat": "powiat_code", "wojewodztwo": "wojewodztwo_code"}


def aggregate_units(db, dates, part, level="powiat"):
    field = LEVELS[level]
    cnt = lambda p: {"$sum": {"$cond": [{"$gt": [f"${part}.{p}", None]}, 1, 0]}}
    pipeline = [
        {"$match": {"date": {"$in": list(dates)}, field: {"$ne": ""}}},
        {"$group": {
            "_id": f"${field}",
            "temp": {"$avg": f"${part}.temp"},
            "wind": {"$avg": f"${part}.wind"},
            "precip": {"$avg": f"${part}.precip"},
            "n_temp": cnt("temp"), "n_wind": cnt("wind"), "n_precip": cnt("precip"),
        }},
    ]
    out = {}
    for r in db.daily_stats.aggregate(pipeline):
        out[r["_id"]] = {
            "temp": _r(r["temp"]),
            "wind_kmh": _r(r["wind"] * 3.6) if r["wind"] is not None else None,   # m/s -> km/h
            "precip": _r(r["precip"]),
            "n_temp": r["n_temp"], "n_wind": r["n_wind"], "n_precip": r["n_precip"],
        }
    return out


def _r(x):
    return None if x is None else round(x, 2)


def admin_names(db, level):
    typ = "powiat" if level == "powiat" else "wojewodztwo"
    return {u["code"]: {"name": u["name"], "label": u["label"]}
            for u in db.admin_units.find({"type": typ}, {"code": 1, "name": 1, "label": 1})}
