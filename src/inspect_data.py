"""Szybka inspekcja danych - uruchom PRZED importem i przeczytaj wynik.
Pokazuje: kolumny stacji/powiatow/wojewodztw, CRS, pierwsze wiersze CSV, zakres czasu i wartosci.
"""
import pandas as pd
import geopandas as gpd

from config import IMGW_DIR, POW_SHP, STATIONS_GEOJSON, WOJ_SHP


def show_gdf(path, label):
    gdf = gpd.read_file(path)
    print(f"\n=== {label}: {path.name} ===")
    print("CRS:", gdf.crs, "| liczba obiektow:", len(gdf))
    print("Kolumny:", list(gdf.columns))
    print(gdf.drop(columns="geometry").head(3).to_string())


def show_csv(path):
    print(f"\n=== {path.name} ===")
    with open(path, encoding="utf-8", errors="replace") as f:
        for _ in range(4):
            print(repr(f.readline()))
    df = pd.read_csv(path, sep=";", header=None, nrows=200000, dtype=str)
    print("Liczba kolumn:", df.shape[1])
    print(df.head(3).to_string())
    print("Unikalne stacje (w probce):", df.iloc[:, 0].nunique())
    print("Zakres czasu (w probce):", df.iloc[:, 2].min(), "->", df.iloc[:, 2].max())


if __name__ == "__main__":
    show_gdf(STATIONS_GEOJSON, "STACJE")
    show_gdf(WOJ_SHP, "WOJEWODZTWA")
    show_gdf(POW_SHP, "POWIATY")
    for p in sorted(IMGW_DIR.glob("*.csv"))[:3]:
        show_csv(p)
    print("\nSprawdz: (1) ktora kolumna stacji to ID zgodne z 1. kolumna CSV, "
          "(2) czy czas to UTC czy lokalny, (3) separator dziesietny.")