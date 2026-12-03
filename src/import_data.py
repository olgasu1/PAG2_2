"""Import danych do MongoDB: admin_units, stations, measurements.

Uruchomienie:  python src/import_data.py
Skrypt jest idempotentny - przy kazdym uruchomieniu czysci kolekcje i wczytuje je od nowa.
"""
import logging
from collections import defaultdict

import geopandas as gpd
import pandas as pd
import pymongo
from pymongo import UpdateOne
from shapely.geometry import mapping

import config as C

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("import")

ID_CANDIDATES = ["ifcid", "id", "ID", "station_id", "kod", "KOD", "code", "sid"]
NAME_CANDIDATES = ["name", "nazwa", "NAZWA", "Name"]
WOJ_CANDIDATES = ["NAZWA_WOJ", "JPT_NAZWA_", "nazwa", "NAZWA", "name"]
POW_CANDIDATES = ["NAZWA_POW", "JPT_NAZWA_", "nazwa", "NAZWA", "name"]
CODE_CANDIDATES = ["national_c", "JPT_KOD_JE", "KOD_TERYT", "teryt", "kod"]


def pick_column(df, explicit, candidates, what, required=True):
    if explicit:
        if explicit not in df.columns:
            raise SystemExit(f"Kolumna '{explicit}' ({what}) nie istnieje. Dostepne: {list(df.columns)}")
        return explicit
    for c in candidates:
        if c in df.columns:
            log.info("Autodetekcja kolumny %s: %s", what, c)
            return c
    if required:
        raise SystemExit(f"Nie znaleziono kolumny: {what}. Dostepne: {list(df.columns)}. "
                         f"Ustaw ja w config.py / zmiennej srodowiskowej.")
    return None


def norm_id(x):
    s = str(x).strip()
    return s[:-2] if s.endswith(".0") else s


def norm_name(x):
    return str(x).strip().lower()


def load_admin():
    woj = gpd.read_file(C.WOJ_SHP)
    pow_ = gpd.read_file(C.POW_SHP)
    for g, label in ((woj, "woj"), (pow_, "powiaty")):
        if g.crs is None:
            raise SystemExit(f"Brak CRS w pliku {label}. Ustaw recznie (np. EPSG:2180).")
    woj, pow_ = woj.to_crs(4326), pow_.to_crs(4326)
    wn = pick_column(woj, C.WOJ_NAME_FIELD, WOJ_CANDIDATES, "nazwa wojewodztwa")
    wc = pick_column(woj, None, CODE_CANDIDATES, "kod wojewodztwa")
    pn = pick_column(pow_, C.POW_NAME_FIELD, POW_CANDIDATES, "nazwa powiatu")
    pc = pick_column(pow_, C.POW_CODE_FIELD, CODE_CANDIDATES, "kod powiatu")
    woj = woj.rename(columns={wn: "woj_name", wc: "woj_code"})[["woj_name", "woj_code", "geometry"]]
    pow_ = pow_.rename(columns={pn: "pow_name", pc: "pow_code"})[["pow_name", "pow_code", "geometry"]]
    woj["woj_name"] = woj["woj_name"].map(norm_name)
    woj["woj_code"] = woj["woj_code"].astype(str).str.strip()
    pow_["pow_name"] = pow_["pow_name"].map(norm_name)
    pow_["pow_code"] = pow_["pow_code"].astype(str).str.strip()
    # kod powiatu (TERYT) jest unikalny; nazwy powiatow NIE (np. 'bielski' w 2 wojewodztwach)
    if pow_["pow_code"].duplicated().any():
        raise SystemExit("Kody powiatow nie sa unikalne - sprawdz kolumne kodu.")
    return woj, pow_


def load_stations(woj, pow_):
    st = gpd.read_file(C.STATIONS_GEOJSON)
    if st.crs is None:
        st = st.set_crs(4326)
    st = st.to_crs(4326)
    idc = pick_column(st, C.STATION_ID_FIELD, ID_CANDIDATES, "ID stacji")
    nmc = pick_column(st, C.STATION_NAME_FIELD, NAME_CANDIDATES, "nazwa stacji", required=False)
    st["station_id"] = st[idc].map(norm_id)
    st["name"] = st[nmc].astype(str) if nmc else st["station_id"]
    st = st[["station_id", "name", "geometry"]].drop_duplicates("station_id")
    # spatial join: left join, zeby nie zgubic stacji lezacych poza poligonami
    st = gpd.sjoin(st, pow_[["pow_name", "pow_code", "geometry"]], how="left", predicate="within")
    st = st.drop(columns="index_right").drop_duplicates("station_id")
    st = gpd.sjoin(st, woj[["woj_name", "woj_code", "geometry"]], how="left", predicate="within")
    st = st.drop(columns="index_right").drop_duplicates("station_id")
    n_miss = st["pow_name"].isna().sum()
    if n_miss:
        log.warning("%d stacji poza granicami powiatow -> 'nieznany'", n_miss)
    st["pow_name"] = st["pow_name"].fillna("nieznany")
    st["woj_name"] = st["woj_name"].fillna("nieznany")
    st["pow_code"] = st["pow_code"].fillna("")
    st["woj_code"] = st["woj_code"].fillna("")
    return st


def read_imgw_csv(path, param_name):
    """CSV IMGW: separator ';', brak naglowka. Bierzemy 4 pierwsze kolumny:
    kod stacji; kod parametru; czas; wartosc (przecinek dziesietny)."""
    df = pd.read_csv(path, sep=";", header=None, dtype=str, usecols=[0, 1, 2, 3],
                     names=["station_id", "code", "time", "value"], encoding="utf-8")
    df["station_id"] = df["station_id"].map(norm_id)
    df["value"] = pd.to_numeric(df["value"].str.replace(",", ".", regex=False), errors="coerce")
    t = pd.to_datetime(df["time"], errors="coerce")
    df["time"] = t.dt.tz_localize(C.DATA_TZ, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
    df = df.dropna(subset=["value", "time"])
    df = df.rename(columns={"value": param_name})
    return df[["station_id", "time", param_name]]


def month_frame(month):
    frames = []
    for code, pname in C.PARAMS.items():
        files = list(C.IMGW_DIR.glob(f"{code}_{C.YEAR}_{month:02d}.csv"))
        if not files:
            log.warning("Brak pliku %s dla miesiaca %02d", code, month)
            continue
        f = read_imgw_csv(files[0], pname)
        log.info("  %s: %d wierszy", files[0].name, len(f))
        frames.append(f.groupby(["station_id", "time"], as_index=False)[pname].mean())
    if not frames:
        return None
    out = frames[0]
    for f in frames[1:]:
        out = out.merge(f, on=["station_id", "time"], how="outer")
    return out


def import_measurements(db, known_ids):
    db.measurements.drop()
    # indeks PRZED zapisem: dzien lokalny moze obejmowac dwa miesiace UTC (np. 31.03 22:00 UTC = 01.04 lokalnie)
    db.measurements.create_index([("date", 1), ("station_id", 1)], unique=True)
    station_params = defaultdict(set)
    unmatched = set()
    for m in C.MONTHS:
        log.info("Miesiac %02d/%d", m, C.YEAR)
        df = month_frame(m)
        if df is None:
            continue
        unmatched |= set(df["station_id"].unique()) - known_ids
        df = df[df["station_id"].isin(known_ids)]
        df["date"] = df["time"].dt.tz_convert(C.LOCAL_TZ).dt.strftime("%Y-%m-%d")
        docs = []
        for (sid, date), g in df.groupby(["station_id", "date"]):
            readings = []
            for row in g.sort_values("time").itertuples(index=False):
                r = {"t": row.time.to_pydatetime()}
                for p in C.PARAMS.values():
                    v = getattr(row, p, None)
                    if v is not None and not pd.isna(v):
                        r[p] = float(v)
                        station_params[sid].add(p)
                readings.append(r)
            docs.append(UpdateOne({"station_id": sid, "date": date},
                                  {"$push": {"readings": {"$each": readings}}}, upsert=True))
            if len(docs) >= 2000:
                db.measurements.bulk_write(docs, ordered=False)
                docs = []
        if docs:
            db.measurements.bulk_write(docs, ordered=False)
    log.info("measurements: %d dokumentow (stacja-dzien)", db.measurements.count_documents({}))
    if unmatched:
        log.warning("%d stacji z CSV nie ma w effacility.geojson (np. %s). "
                    "Sprawdz format ID!", len(unmatched), sorted(unmatched)[:5])
    return station_params


def main():
    client = pymongo.MongoClient(C.MONGO_URI, serverSelectionTimeoutMS=5000)
    client.admin.command("ping")
    db = client[C.MONGO_DB]

    woj, pow_ = load_admin()
    stations = load_stations(woj, pow_)

    # admin_units (uproszczona geometria - lżejsza mapa); kluczem jest KOD
    db.admin_units.drop()
    woj_by_code = dict(zip(woj["woj_code"], woj["woj_name"]))
    docs = []
    for r in woj.itertuples():
        docs.append({"type": "wojewodztwo", "name": r.woj_name, "label": r.woj_name,
                     "code": r.woj_code, "parent": None,
                     "geometry": mapping(r.geometry.simplify(0.005))})
    for r in pow_.itertuples():
        parent = woj_by_code.get(r.pow_code[:2], "nieznany")   # 2 pierwsze cyfry TERYT = wojewodztwo
        docs.append({"type": "powiat", "name": r.pow_name, "label": f"{r.pow_name} ({parent})",
                     "code": r.pow_code, "parent": parent,
                     "geometry": mapping(r.geometry.simplify(0.005))})
    db.admin_units.insert_many(docs)
    db.admin_units.create_index([("type", 1), ("code", 1)], unique=True)
    db.admin_units.create_index([("geometry", "2dsphere")])
    log.info("admin_units: %d", len(docs))

    # measurements
    ids = set(stations["station_id"])
    sp = import_measurements(db, ids)

    # stations - tylko te, ktore maja dane pomiarowe (odsiewa wodowskazy itp.)
    db.stations.drop()
    sdocs = [{"station_id": r.station_id, "name": r.name,
              "location": {"type": "Point", "coordinates": [r.geometry.x, r.geometry.y]},
              "powiat": r.pow_name, "powiat_code": r.pow_code,
              "wojewodztwo": r.woj_name, "wojewodztwo_code": r.woj_code,
              "params": sorted(sp[r.station_id])}
             for r in stations.itertuples() if r.station_id in sp]
    if not sdocs:
        raise SystemExit("Zadna stacja z CSV nie pasuje do effacility.geojson - sprawdz format ID!")
    db.stations.insert_many(sdocs)
    db.stations.create_index([("location", "2dsphere")])
    db.stations.create_index("station_id", unique=True)
    db.stations.create_index("powiat_code")
    log.info("stations: %d z danymi (z %d w pliku geojson)", len(sdocs), len(stations))


if __name__ == "__main__":
    main()
    