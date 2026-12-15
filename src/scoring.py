"""Ocena warunkow pogodowych dla aktywnosci sportowych (funkcje trapezowe + weto deszczowe)."""
import math

NEG = float("-inf")   # brak lewego zbocza: im mniej, tym lepiej

SPORTS = {
    "bieganie": {
        "label": "Bieganie",
        "temp": (-5, 7, 12, 25),         # optimum 7-12 C
        "wind": (NEG, NEG, 12, 35),      # km/h: pelna ocena do 12, zero od 35
        "precip": (NEG, NEG, 0.2, 2.4),  # mm w okresie: do 0.2 (lub 0.5 przy temp > 12 C) pelna, zero od 2.4 mm
    },
    "rower": {
        "label": "Jazda na rowerze",
        "temp": (3, 18, 23, 35),         # optimum 18-23 C
        "wind": (NEG, NEG, 15, 40),      # km/h: pelna ocena do 15, zero od 40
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


def score_unit(sport, temp, wind_kmh, precip, mode="weighted", weights=None):
    cfg = SPORTS[sport]
    s_temp = trapezoid(temp, *cfg["temp"])
    s_wind = trapezoid(wind_kmh, *cfg["wind"])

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
