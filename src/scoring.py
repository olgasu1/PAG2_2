"""Ocena warunkow pogodowych dla aktywnosci sportowych (funkcje trapezowe + weto deszczowe)."""
import math

NEG = float("-inf")   # brak lewego zbocza: im mniej, tym lepiej

SPORTS = {
    "bieganie": {
        "label": "Bieganie",
        "temp": (-5, 7, 12, 25),         # optimum 7-12 C
        "wind": (15.0, 25.0),            # km/h: 0 km/h = 1.0, > 15 km/h = zle (< 0.20), >= 25 km/h = 0.0
        "precip": (NEG, NEG, 0.2, 2.4),  # mm w okresie: do 0.2 (lub 0.5 przy temp > 12 C) pelna, zero od 2.4 mm
    },
    "rower": {
        "label": "Jazda na rowerze",
        "temp": (3, 18, 23, 35),         # optimum 18-23 C
        "wind": (15.0, 25.0),            # km/h: 0 km/h = 1.0, > 15 km/h = zle (< 0.20), >= 25 km/h = 0.0
        "precip": (NEG, NEG, 0.0, 2.5),  # mm w okresie: brak opadow (0.0 mm) pelna, zero od 2.5 mm
    },
}

DEFAULT_WEIGHTS = {"precip": 0.40, "temp": 0.35, "wind": 0.25}
PARAMS = ("temp", "wind", "precip")


def _round_or_none(val, ndigits=4):
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    return round(float(val), ndigits)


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


def combine(scores, mode="weighted", weights=None):
    """Laczenie ocen czastkowych z priorytetem (wetem) opadow:
    - mode='min'      - najslabszy parametr decyduje
    - mode='weighted' - srednia wazona przemnozona przez mnoznik opadowy (score_precip),
                        dzieki czemu wiekszy deszcz automatycznie obniza wynik do 'zle' (< 0.20)
                        i nie jest 'wyrownywany' przez dobra temperature czy slaby wiatr.
    """
    vals = {p: scores.get(p) for p in PARAMS}
    if any(v is None for v in vals.values()):
        return None
    if mode == "min":
        return min(vals.values())
    w = weights or DEFAULT_WEIGHTS
    base = sum(w[p] * vals[p] for p in PARAMS) / sum(w[p] for p in PARAMS)
    return base * vals["precip"]


def verdict(score):
    if score is None:
        return "brak danych"
    if score >= 0.9:
        return "bardzo dobre"
    if score >= 0.6:
        return "dobre"
    if score >= 0.4:
        return "srednie"
    if score >= 0.2:
        return "slabe"
    return "zle"


def wind_score(wind_kmh, bad_threshold=15.0, zero_threshold=25.0):
    """Ocena wiatru: im mniejszy wiatr, tym lepiej (0 km/h = 1.00).
    Od 0 do bad_threshold (15 km/h) ocena spada plynnie do 0.20.
    Powyzej bad_threshold spada ponizej 0.20 (klasa 'zle') az do 0.00 przy zero_threshold.
    """
    if wind_kmh is None or (isinstance(wind_kmh, float) and math.isnan(wind_kmh)):
        return None
    w = max(0.0, float(wind_kmh))
    if w <= bad_threshold:
        return 1.0 - 0.80 * (w / bad_threshold)
    if w < zero_threshold:
        return 0.20 * (zero_threshold - w) / (zero_threshold - bad_threshold)
    return 0.0


def score_unit(sport, temp, wind_kmh, precip, mode="weighted", weights=None):
    cfg = SPORTS[sport]
    s_temp = trapezoid(temp, *cfg["temp"])
    s_wind = wind_score(wind_kmh, *cfg["wind"])

    # Dla biegania przy wyzszej temperaturze (> 12 C) lekka mzawka do 0.5 mm nie obniza oceny
    if sport == "bieganie" and temp is not None and not (isinstance(temp, float) and math.isnan(temp)) and temp > 12.0:
        s_precip = trapezoid(precip, NEG, NEG, 0.5, 2.4)
    else:
        s_precip = trapezoid(precip, *cfg["precip"])

    s = {"temp": s_temp, "wind": s_wind, "precip": s_precip}
    total = combine(s, mode=mode, weights=weights)

    return {
        "score_temp": _round_or_none(s_temp),
        "score_wind": _round_or_none(s_wind),
        "score_precip": _round_or_none(s_precip),
        "score_total": _round_or_none(total),
        "verdict": verdict(total),
        "verdict_temp": verdict(s_temp),
        "verdict_wind": verdict(s_wind),
        "verdict_precip": verdict(s_precip),
    }
