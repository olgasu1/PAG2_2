from aggregate import admin_names, aggregate_units
from scoring import score_unit, verdict


def analyze(db, dates, sport, part, level="powiat", mode="min", include_empty=True):
    agg = aggregate_units(db, dates, part, level)
    names = admin_names(db, level)
    result = []
    for code, nm in names.items():
        a = agg.get(code)
        if a is None and not include_empty:
            continue
        a = a or {"temp": None, "wind_kmh": None, "precip": None, "n_temp": 0, "n_wind": 0, "n_precip": 0}
        sc = score_unit(sport, a["temp"], a["wind_kmh"], a["precip"], mode=mode)
        result.append({"code": code, **nm, **a, **sc, "verdict": verdict(sc["score_total"])})
    return result
