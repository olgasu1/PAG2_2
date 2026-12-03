"""Pobiera archiwalne dane telemetryczne IMGW (marzec-maj) i wypakowuje tylko potrzebne parametry.

Zrodlo: https://danepubliczne.imgw.pl/datastore/getfiledown/Arch/Telemetria/Meteo/{ROK}/Meteo_{ROK}-{MM}.zip
Uruchomienie:  python src/download_data.py
"""
import io
import zipfile

import requests

from config import IMGW_DIR, MONTHS, PARAMS, YEAR

BASE = "https://danepubliczne.imgw.pl/datastore/getfiledown/Arch/Telemetria/Meteo"


def main():
    IMGW_DIR.mkdir(parents=True, exist_ok=True)
    for m in MONTHS:
        url = f"{BASE}/{YEAR}/Meteo_{YEAR}-{m:02d}.zip"
        print(f"Pobieram {url} ...")
        r = requests.get(url, timeout=600)
        r.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            for name in zf.namelist():
                if any(name.startswith(code) for code in PARAMS):
                    zf.extract(name, IMGW_DIR)
                    print("  wypakowano", name)
    print("Gotowe. Pliki w", IMGW_DIR)


if __name__ == "__main__":
    main()