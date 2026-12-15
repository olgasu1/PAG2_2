"""Wspolna konfiguracja. Hosty/porty z zmiennych srodowiskowych (Windows vs WSL)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
IMGW_DIR = RAW / "imgw"          # tu laduja pliki CSV z IMGW

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "pogoda")
REDIS_HOST = os.getenv("REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("REDIS_PORT", "6379"))

# --- Dane IMGW ---
YEAR = int(os.getenv("DATA_YEAR", "2025"))
MONTHS = [3, 4, 5]
# kod parametru IMGW -> nazwa w naszej bazie
PARAMS = {
    "B00300S": "temp",    # temperatura powietrza [C]
    "B00702A": "wind",    # srednia predkosc wiatru 10 min [m/s]
    "B00608S": "precip",  # suma opadu 10 min [mm]
}
# Strefa czasowa znacznikow czasu w CSV (ZWERYFIKUJ w inspect_data.py!)
DATA_TZ = os.getenv("DATA_TZ", "UTC")
LOCAL_TZ = "Europe/Warsaw"

# --- Pliki przestrzenne (z zajec / od prowadzacego) ---
WOJ_SHP = RAW / "woj.shp"
POW_SHP = RAW / "powiaty.shp"
STATIONS_GEOJSON = RAW / "effacility.geojson"

# --- Nazwy kolumn. None = proba autodetekcji; po inspect_data.py wpisz tu wlasciwe ---
STATION_ID_FIELD = os.getenv("STATION_ID_FIELD") or "ifcid"
STATION_NAME_FIELD = os.getenv("STATION_NAME_FIELD") or "name1"
WOJ_NAME_FIELD = os.getenv("WOJ_NAME_FIELD") or None
POW_NAME_FIELD = os.getenv("POW_NAME_FIELD") or None
POW_CODE_FIELD = os.getenv("POW_CODE_FIELD") or None
