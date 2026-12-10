import math

NEG = float("-inf")   # brak lewego zbocza: im mniej, tym lepiej

SPORTS = {
    "bieganie": {
        "label": "Bieganie",
        "temp": (-5, 7, 12, 25),         # optimum 7-12 C
        "wind": (NEG, NEG, 12, 35),      # km/h: pelna ocena do 12, zero od 35
        "precip": (NEG, NEG, 0.2, 5.0),  # mm w okresie: do 0.2 (mzawka) pelna, zero od 5 mm
    },
    "rower": {
        "label": "Jazda na rowerze",
        "temp": (3, 18, 23, 35),         # optimum 18-23 C
        "wind": (NEG, NEG, 15, 40),      # km/h: pelna ocena do 15, zero od 40
        "precip": (NEG, NEG, 0.2, 5.0),
    },
}

DEFAULT_WEIGHTS = {"temp": 0.4, "wind": 0.3, "precip": 0.3}
PARAMS = ("temp", "wind", "precip")


def trapezoid(x, a, b, c, d):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    if x < b:
        return 0.0 if x <= a else (x - a) / (b - a)
    if x <= c:
        return 1.0
    if x < d:
        return (d - x) / (d - c)
    return 0.0


def combine(scores, mode="min", weights=None):
    """OPCJE:
    mode='min'      - najslabszy parametr decyduje (ulewa nie 'wyrownuje sie' dobra temperatura)
    mode='weighted' - srednia wazona"""
    vals = {p: scores.get(p) for p in PARAMS}
    if any(v is None for v in vals.values()):
        return None
    if mode == "min":
        return min(vals.values())
    w = weights or DEFAULT_WEIGHTS
    return sum(w[p] * vals[p] for p in PARAMS) / sum(w[p] for p in PARAMS)


def score_unit(sport, temp, wind_kmh, precip, mode="min", weights=None):
    cfg = SPORTS[sport]
    s = {
        "temp": trapezoid(temp, *cfg["temp"]),
        "wind": trapezoid(wind_kmh, *cfg["wind"]),
        "precip": trapezoid(precip, *cfg["precip"]),
    }
    return {"score_temp": s["temp"], "score_wind": s["wind"], "score_precip": s["precip"],
            "score_total": combine(s, mode, weights)}


def verdict(score):
    if score is None:
        return "brak danych"
    if score >= 0.8:
        return "bardzo dobre"
    if score >= 0.6:
        return "dobre"
    if score >= 0.4:
        return "srednie"
    if score >= 0.2:
        return "slabe"
    return "zle"
