"""Aplikacja webowa (Streamlit + Folium) – raport pogodowy dla biegaczy i rowerzystow.

Uruchomienie:
    streamlit run src/app.py
"""
from __future__ import annotations

import sys
from datetime import date as date_cls
from pathlib import Path
from typing import Any

import altair as alt
import branca.colormap as cm
import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

_SRC_DIR = Path(__file__).resolve().parent
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

import config as C
from aggregate import (
    find_nearest_stations,
    load_admin_geojson,
    load_all_stations_for_map,
)
from analysis import (
    MAP_LAYERS,
    RedisManager,
    analyze,
    available_date_bounds,
    build_enriched_geojson,
    build_ranking_dataframe,
    compute_descriptive_statistics,
    compute_verdict_breakdown,
    export_csv_bytes,
    export_geojson_bytes,
    export_parquet_bytes,
    get_mongo_db,
    to_wide_dataframe,
)

st.set_page_config(
    page_title="MeteoSport PL – archiwum IMGW (wiosna 2025)",
    layout="wide",
    initial_sidebar_state="collapsed",
)

CUSTOM_CSS = """
<style>
    .block-container {
        padding-top: 1.4rem;
        padding-bottom: 2rem;
        max-width: 1440px;
    }
    header[data-testid="stHeader"] {
        background: transparent;
    }
    .top-bar {
        display: flex;
        justify-content: space-between;
        align-items: baseline;
        border-bottom: 1px solid rgba(148, 163, 184, 0.28);
        padding-bottom: 0.65rem;
        margin-bottom: 1rem;
        flex-wrap: wrap;
        gap: 0.5rem;
    }
    .app-title {
        font-size: 1.45rem;
        font-weight: 650;
        color: var(--text-color);
        letter-spacing: -0.02em;
        margin: 0;
    }
    .app-sub {
        font-size: 0.85rem;
        color: var(--text-color);
        opacity: 0.72;
        margin-top: 0.15rem;
    }
    .db-pill {
        font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        font-size: 0.76rem;
        color: var(--text-color);
        background: var(--secondary-background-color);
        border: 1px solid rgba(148, 163, 184, 0.32);
        padding: 0.25rem 0.65rem;
        border-radius: 4px;
    }
    .db-dot-ok {
        display: inline-block;
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: #22c55e;
        margin-right: 4px;
    }
    .db-dot-warn {
        display: inline-block;
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: #f59e0b;
        margin-right: 4px;
    }
    .stat-grid {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 0.6rem;
        margin-bottom: 0.85rem;
    }
    .stat-box {
        background: var(--secondary-background-color);
        border: 1px solid rgba(148, 163, 184, 0.28);
        border-radius: 6px;
        padding: 0.65rem 0.8rem;
    }
    .stat-label {
        font-size: 0.74rem;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: var(--text-color);
        opacity: 0.7;
        margin-bottom: 0.15rem;
    }
    .stat-val {
        font-size: 1.15rem;
        font-weight: 650;
        color: var(--text-color);
    }
    .stat-hint {
        font-size: 0.76rem;
        color: var(--text-color);
        opacity: 0.72;
        margin-top: 0.1rem;
    }
    .criteria-note {
        font-size: 0.8rem;
        color: var(--text-color);
        background: var(--secondary-background-color);
        border: 1px solid rgba(148, 163, 184, 0.22);
        border-left: 3px solid #14b8a6;
        border-radius: 4px;
        padding: 0.55rem 0.75rem;
        margin-top: 0.6rem;
        line-height: 1.45;
    }
    .section-head {
        font-size: 0.92rem;
        font-weight: 600;
        color: var(--text-color);
        margin: 0.75rem 0 0.4rem 0;
    }
</style>
"""

CITIES: dict[str, tuple[float, float]] = {
    "Warszawa": (52.2297, 21.0122),
    "Kraków": (50.0647, 19.9450),
    "Wrocław": (51.1079, 17.0385),
    "Gdańsk": (54.3520, 18.6466),
    "Poznań": (52.4064, 16.9252),
    "Łódź": (51.7592, 19.4560),
    "Szczecin": (53.4285, 14.5528),
    "Lublin": (51.2465, 22.5684),
    "Białystok": (53.1325, 23.1688),
    "Zakopane": (49.2992, 19.9496),
    "Rzeszów": (50.0412, 21.9991),
    "Olsztyn": (53.7784, 20.4801),
}

SCORE_PALETTE = ["#c0392b", "#e67e22", "#f4d03f", "#a9dfbf", "#27ae60", "#1e8449"]


@st.cache_resource
def init_connections():
    db = get_mongo_db(timeout_ms=3500)
    redis_mgr = RedisManager(host=C.REDIS_HOST, port=C.REDIS_PORT, ttl=3600)
    return db, redis_mgr


def check_db_state(db) -> tuple[bool, str, dict[str, int]]:
    try:
        db.client.admin.command("ping")
    except Exception as exc:
        return (
            False,
            f"Nie udało się połączyć z MongoDB ({C.MONGO_URI}): {exc}",
            {},
        )

    counts = {
        "admin_units": db.admin_units.count_documents({}),
        "stations": db.stations.count_documents({}),
        "daily_stats": db.daily_stats.count_documents({}),
    }
    if counts["admin_units"] == 0 or counts["stations"] == 0:
        return (
            False,
            "Kolekcje w MongoDB są puste. Najpierw uruchom import danych (`python src/import_data.py`), "
            "a potem wylicz statystyki dobowe (`python src/daily_stats.py`).",
            counts,
        )
    if counts["daily_stats"] == 0:
        return (
            False,
            "Brak wyliczonej kolekcji `daily_stats` (podział dzień/noc). Uruchom `python src/daily_stats.py`.",
            counts,
        )
    return True, "OK", counts


def make_choropleth(
    enriched_geojson: dict[str, Any],
    layer_key: str,
    level: str,
    stations_overlay: list[dict[str, Any]] | None = None,
    compact: bool = False,
) -> folium.Map:
    m = folium.Map(
        location=[52.08, 19.20],
        zoom_start=6 if not compact else 5,
        tiles="OpenStreetMap",
        control_scale=not compact,
    )

    layer_info = MAP_LAYERS[layer_key]
    cmap = cm.LinearColormap(
        colors=SCORE_PALETTE,
        vmin=0.0,
        vmax=1.0,
        caption=f"{layer_info['short']} (0.0 = złe, 1.0 = b. dobre)",
    )
    if not compact:
        cmap.add_to(m)

    border_w = 0.65 if level == "powiat" else 1.4

    def style_fn(feat):
        val = feat["properties"].get(layer_key)
        fill = "#94a3b8" if val is None else cmap(max(0.0, min(1.0, float(val))))
        return {
            "fillColor": fill,
            "color": "#1e293b",
            "weight": border_w,
            "fillOpacity": 0.62,
        }

    def highlight_fn(_feat):
        return {
            "weight": 2.2,
            "color": "#0f172a",
            "fillOpacity": 0.84,
        }

    unit_title = "Powiat:" if level == "powiat" else "Województwo:"
    tooltip = folium.GeoJsonTooltip(
        fields=[
            "label",
            "temp_str",
            "wind_str",
            "precip_str",
            "score_total_str",
            "source_desc",
        ],
        aliases=[
            unit_title,
            "Średnia temp.:",
            "Wiatr:",
            "Opady:",
            "Ocena ogólna:",
            "Dane:",
        ],
        localize=True,
        sticky=True,
        style=(
            "background-color: #ffffff; "
            "color: #0f172a; "
            "font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; "
            "font-size: 12px; "
            "padding: 8px 10px; "
            "border: 1px solid #cbd5e1; "
            "border-radius: 4px; "
            "box-shadow: 0 2px 6px rgba(15,23,42,0.12);"
        ),
    )

    folium.GeoJson(
        enriched_geojson,
        name=layer_info["short"],
        style_function=style_fn,
        highlight_function=highlight_fn,
        tooltip=tooltip,
    ).add_to(m)

    if stations_overlay:
        fg = folium.FeatureGroup(name="Stacje IMGW")
        for s in stations_overlay:
            folium.CircleMarker(
                location=[s["lat"], s["lon"]],
                radius=3,
                color="#1e3a8a",
                weight=1,
                fill=True,
                fill_color="#2563eb",
                fill_opacity=0.85,
                tooltip=f"{s['name']} [{s['station_id']}] ({s['params']})",
            ).add_to(fg)
        fg.add_to(m)

    if not compact:
        legend_box = """
        <div style="
            position: fixed;
            bottom: 22px;
            left: 18px;
            z-index: 9999;
            background: rgba(255,255,255,0.95);
            border: 1px solid #cbd5e1;
            border-radius: 4px;
            padding: 8px 11px;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
            font-size: 11.5px;
            color: #1e293b;
            line-height: 1.55;
        ">
            <div style="font-weight:600; margin-bottom:3px; color:#0f172a;">Klasy warunków</div>
            <div><span style="display:inline-block;width:10px;height:10px;background:#1e8449;margin-right:6px;"></span>0.90 – 1.00 bardzo dobre</div>
            <div><span style="display:inline-block;width:10px;height:10px;background:#27ae60;margin-right:6px;"></span>0.60 – 0.89 dobre</div>
            <div><span style="display:inline-block;width:10px;height:10px;background:#f4d03f;margin-right:6px;"></span>0.40 – 0.59 średnie</div>
            <div><span style="display:inline-block;width:10px;height:10px;background:#e67e22;margin-right:6px;"></span>0.20 – 0.39 słabe</div>
            <div><span style="display:inline-block;width:10px;height:10px;background:#c0392b;margin-right:6px;"></span>0.00 – 0.19 złe</div>
        </div>
        """
        m.get_root().html.add_child(folium.Element(legend_box))

    return m


def make_station_finder_map(
    lat: float,
    lon: float,
    stations: list[dict[str, Any]],
    radius_km: float | None,
) -> folium.Map:
    m = folium.Map(location=[lat, lon], zoom_start=8, tiles="OpenStreetMap", control_scale=True)

    folium.CircleMarker(
        location=[lat, lon],
        radius=7,
        color="#991b1b",
        weight=2,
        fill=True,
        fill_color="#dc2626",
        fill_opacity=0.95,
        tooltip=f"Wybrany punkt ({lat:.4f}, {lon:.4f})",
    ).add_to(m)

    if radius_km and radius_km > 0:
        folium.Circle(
            location=[lat, lon],
            radius=radius_km * 1000.0,
            color="#991b1b",
            weight=1.2,
            fill=True,
            fill_opacity=0.05,
        ).add_to(m)

    for r in stations:
        folium.PolyLine(
            locations=[[lat, lon], [r["lat"], r["lon"]]],
            color="#475569",
            weight=1.3,
            opacity=0.65,
            dash_array="4, 4",
        ).add_to(m)

        t_s = f"{r['temp']:.1f} °C" if r["temp"] is not None else "—"
        w_s = f"{r['wind_kmh']:.1f} km/h" if r["wind_kmh"] is not None else "—"
        p_s = f"{r['precip']:.1f} mm" if r["precip"] is not None else "—"

        folium.CircleMarker(
            location=[r["lat"], r["lon"]],
            radius=5.5,
            color="#1e40af",
            weight=1.5,
            fill=True,
            fill_color="#3b82f6",
            fill_opacity=0.9,
            tooltip=f"#{r['lp']} {r['name']} ({r['distance_km']:.1f} km) | T: {t_s}, W: {w_s}, O: {p_s}",
        ).add_to(m)

    return m


def main():
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)

    db, redis_mgr = init_connections()
    ready, err_msg, db_counts = check_db_state(db)
    r_stat = redis_mgr.status()

    mongo_dot = "db-dot-ok" if ready else "db-dot-warn"
    redis_dot = "db-dot-ok" if r_stat["connected"] else "db-dot-warn"
    redis_txt = f"Redis {r_stat['keys']} kluczy (H:{r_stat['hits']}/M:{r_stat['misses']})" if r_stat["connected"] else "Redis offline"

    st.markdown(
        f"""
        <div class="top-bar">
            <div>
                <div class="app-title">Warunki pogodowe do biegania i jazdy na rowerze</div>
                <div class="app-sub">Archiwalne dane telemetryczne IMGW-PIB (marzec – maj {C.YEAR}) &bull; agregacja przestrzenna z podziałem na dzień i noc</div>
            </div>
            <div class="db-pill">
                <span class="{mongo_dot}"></span>MongoDB ({db_counts.get('stations', 0)} stacji)
                &nbsp;|&nbsp;
                <span class="{redis_dot}"></span>{redis_txt}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not ready:
        st.error(err_msg)
        st.code(
            "docker compose up -d\n"
            ".\\venv\\Scripts\\python.exe src\\import_data.py\n"
            ".\\venv\\Scripts\\python.exe src\\daily_stats.py",
            language="powershell",
        )
        return

    min_date, max_date = available_date_bounds()
    default_date = date_cls(C.YEAR, 4, 15)
    if not (min_date <= default_date <= max_date):
        default_date = min_date

    # -----------------------------------------------------------------------
    # GÓRNY PASEK STEROWANIA
    # -----------------------------------------------------------------------
    with st.container(border=True):
        ctrl1, ctrl2, ctrl3, ctrl4, ctrl5 = st.columns([1.35, 1.35, 1.05, 1.25, 0.85])

        with ctrl5:
            st.caption("Ustawienia")
            with st.popover("Więcej opcji", width="stretch"):
                mode = st.radio(
                    "Sposób liczenia oceny ogólnej",
                    options=["weighted", "min"],
                    format_func=lambda m: (
                        "Ważona z wetem opadowym"
                        if m == "weighted"
                        else "Minimum (najsłabszy czynnik)"
                    ),
                )
                show_stations = st.checkbox("Pokaż stacje pomiarowe na mapie", value=False)
                if r_stat["connected"]:
                    st.divider()
                    st.caption(f"Pamięć Redis: {r_stat['memory']}")
                    if st.button("Wyczyść pamięć podręczną Redis", width="stretch"):
                        n_del = redis_mgr.clear()
                        st.toast(f"Wyczyszczono cache Redis ({n_del} kluczy)")
                        st.rerun()

        with ctrl1:
            d_picked = st.date_input(
                "Data pomiarów",
                value=default_date,
                min_value=min_date,
                max_value=max_date,
            )
            selected_dates = [d_picked.isoformat()]
            date_label = d_picked.isoformat()

        with ctrl2:
            sport = st.segmented_control(
                "Aktywność",
                options=["bieganie", "rower"],
                default="bieganie",
                required=True,
                format_func=lambda s: "Bieganie" if s == "bieganie" else "Rower",
                width="stretch",
            )

        with ctrl3:
            part = st.segmented_control(
                "Pora doby",
                options=["day", "night"],
                default="day",
                required=True,
                format_func=lambda p: "Dzień" if p == "day" else "Noc",
                width="stretch",
            )

        with ctrl4:
            level = st.segmented_control(
                "Podział terytorialny",
                options=["powiat", "wojewodztwo"],
                default="powiat",
                required=True,
                format_func=lambda lv: "Powiaty" if lv == "powiat" else "Województwa",
                width="stretch",
            )

    # -----------------------------------------------------------------------
    # OBLICZENIA / ODCZYT Z CACHE REDIS
    # -----------------------------------------------------------------------
    rows, from_redis = analyze(
        db=db,
        dates=selected_dates,
        sport=sport,
        part=part,
        level=level,
        mode=mode,
        cache=redis_mgr,
        return_cache_flag=True,
    )
    base_geojson = load_admin_geojson(db, level=level, cache=redis_mgr)
    enriched_geojson = build_enriched_geojson(base_geojson, rows)

    if not rows or all(r["score_total"] is None for r in rows):
        st.warning(f"Brak kompletnych odczytów dla terminu {date_label}. Wybierz inną datę z okresu marzec – maj.")
        return

    nav_map, nav_rank, nav_stations, nav_stats, nav_export = st.tabs([
        "Mapa i przegląd",
        "Rankingi",
        "Wyszukiwarka stacji",
        "Statystyki opisowe",
        "Eksport danych",
    ])

    # =======================================================================
    # 1. MAPA I PRZEGLĄD (UKŁAD DWUKOLUMNOWY: MAPA + PANEL ANALITYCZNY)
    # =======================================================================
    with nav_map:
        layer_key = st.segmented_control(
            "Warstwa kartogramu",
            options=list(MAP_LAYERS.keys()),
            default="score_total",
            required=True,
            format_func=lambda k: MAP_LAYERS[k]["label"],
            width="stretch",
        )

        df_ranked = build_ranking_dataframe(rows, sort_by=layer_key)
        best = df_ranked.iloc[0]
        good_n = int((df_ranked["score_total"] >= 0.6).sum())
        bad_n = int((df_ranked["score_total"] < 0.2).sum())
        own_n = int((df_ranked["source_type"] == "własne").sum())
        near_n = int((df_ranked["source_type"].isin(["najbliższa", "mieszane"])).sum())

        col_map, col_side = st.columns([1.72, 1.0], gap="medium")

        with col_map:
            overlay_pts = load_all_stations_for_map(db) if show_stations else None
            fmap = make_choropleth(
                enriched_geojson=enriched_geojson,
                layer_key=layer_key,
                level=level,
                stations_overlay=overlay_pts,
                compact=False,
            )
            st_folium(
                fmap,
                key=f"map_{level}_{layer_key}_{date_label}_{part}_{sport}_{mode}_{show_stations}",
                height=590,
                use_container_width=True,
                returned_objects=[],
            )
            show_four = st.checkbox("Pokaż porównanie wszystkich 4 warstw obok siebie (siatka 2x2)", value=False)

        with col_side:
            part_pl = "dzień" if part == "day" else "noc"
            sport_pl = "bieganie" if sport == "bieganie" else "rower"
            src_badge = "odczyt z cache Redis" if from_redis else "obliczono z MongoDB"

            st.markdown(
                f"""
                <div class="stat-grid">
                    <div class="stat-box">
                        <div class="stat-label">Najlepszy wynik ({MAP_LAYERS[layer_key]['short'].lower()})</div>
                        <div class="stat-val">{best['name']}</div>
                        <div class="stat-hint">ocena {best[layer_key]:.2f} &bull; {best['verdict']}</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">Warunki dobre i b. dobre</div>
                        <div class="stat-val">{good_n} / {len(df_ranked)}</div>
                        <div class="stat-hint">złe warunki: {bad_n} jedn. ({src_badge})</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">Temperatura i wiatr (śr. krajowa)</div>
                        <div class="stat-val">{df_ranked['temp'].mean():.1f} &deg;C &nbsp;/&nbsp; {df_ranked['wind_kmh'].mean():.1f} km/h</div>
                        <div class="stat-hint">zakres temp.: {df_ranked['temp'].min():.1f} do {df_ranked['temp'].max():.1f} &deg;C</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">Opady (śr. / maks.)</div>
                        <div class="stat-val">{df_ranked['precip'].mean():.2f} mm</div>
                        <div class="stat-hint">maks.: {df_ranked['precip'].max():.1f} mm &bull; stacje własne: {own_n}, najbliższe: {near_n}</div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            mini_cols = {
                "rank": "#",
                "name": "Jednostka",
                "temp": "Temp [°C]",
                "wind_kmh": "Wiatr [km/h]",
                "precip": "Opad [mm]",
                layer_key: "Ocena",
            }
            st.markdown('<div class="section-head">Najlepsze warunki w wybranym terminie</div>', unsafe_allow_html=True)
            st.dataframe(
                df_ranked.head(6)[list(mini_cols.keys())].rename(columns=mini_cols),
                width="stretch",
                hide_index=True,
                height=235,
            )

            st.markdown('<div class="section-head">Najtrudniejsze warunki</div>', unsafe_allow_html=True)
            st.dataframe(
                df_ranked.tail(5).sort_values(by=layer_key, ascending=True)[list(mini_cols.keys())].rename(columns=mini_cols),
                width="stretch",
                hide_index=True,
                height=205,
            )

            if sport == "bieganie":
                crit_text = (
                    f"<b>Kryteria ({sport_pl}, {part_pl}):</b> optimum temp. 7–12 °C, wiatr poniżej 12 km/h, "
                    "brak opadów (przy temp. > 12 °C dopuszczalna mżawka do 0.5 mm). "
                    "Większy opad (≥ 1.9 mm) automatycznie obniża ocenę do kategorii <i>złe</i>."
                )
            else:
                crit_text = (
                    f"<b>Kryteria ({sport_pl}, {part_pl}):</b> optimum temp. 18–23 °C, słaby wiatr 0–15 km/h "
                    "oraz brak opadów (0 mm). Opady ≥ 2.0 mm automatycznie oznaczają warunki <i>złe</i>."
                )
            st.markdown(f'<div class="criteria-note">{crit_text}</div>', unsafe_allow_html=True)

        if show_four:
            st.divider()
            keys_4 = list(MAP_LAYERS.keys())
            g1, g2 = st.columns(2)
            g3, g4 = st.columns(2)
            for container, lk in zip([g1, g2, g3, g4], keys_4):
                with container:
                    st.markdown(f"**{MAP_LAYERS[lk]['label']}**")
                    m_small = make_choropleth(enriched_geojson, lk, level=level, compact=True)
                    st_folium(
                        m_small,
                        key=f"grid4_{lk}_{level}_{date_label}_{part}_{sport}_{mode}",
                        height=340,
                        use_container_width=True,
                        returned_objects=[],
                    )

    # =======================================================================
    # 2. RANKINGI POWIATÓW I WOJEWÓDZTW
    # =======================================================================
    with nav_rank:
        rows_pow = analyze(db, selected_dates, sport, part, "powiat", mode, cache=redis_mgr)
        rows_woj = analyze(db, selected_dates, sport, part, "wojewodztwo", mode, cache=redis_mgr)

        f1, f2, f3 = st.columns([1.6, 1.6, 1.6])
        with f1:
            sort_col = st.selectbox(
                "Kryterium sortowania",
                options=list(MAP_LAYERS.keys()),
                format_func=lambda k: MAP_LAYERS[k]["label"],
            )
        with f2:
            woj_opts = ["Wszystkie"] + sorted({r["parent"] for r in rows_pow if r.get("parent")})
            picked_woj = st.selectbox("Województwo (filtr powiatów)", options=woj_opts)
        with f3:
            q_text = st.text_input("Szukaj powiatu (nazwa / TERYT)", value="")

        col_r_woj, col_r_chart = st.columns([1.15, 1.0], gap="medium")

        with col_r_woj:
            st.markdown("##### Województwa (16)")
            df_w = build_ranking_dataframe(rows_woj, sort_by=sort_col)
            st.dataframe(
                df_w[[
                    "rank", "name", "temp", "wind_kmh", "precip",
                    "score_total", "verdict", "n_stations_total",
                ]].rename(columns={
                    "rank": "#",
                    "name": "Województwo",
                    "temp": "Temp [°C]",
                    "wind_kmh": "Wiatr [km/h]",
                    "precip": "Opad [mm]",
                    "score_total": "Ocena",
                    "verdict": "Klasa",
                    "n_stations_total": "Stacje",
                }),
                width="stretch",
                hide_index=True,
                height=420,
            )

        pow_sub = [
            r for r in rows_pow
            if picked_woj == "Wszystkie" or r.get("parent") == picked_woj
        ]
        df_p = build_ranking_dataframe(pow_sub, sort_by=sort_col)
        if q_text.strip():
            ql = q_text.strip().lower()
            df_p = df_p[
                df_p["label"].str.lower().str.contains(ql, na=False)
                | df_p["code"].str.lower().str.contains(ql, na=False)
            ]

        with col_r_chart:
            st.markdown(f"##### 10 najwyżej ocenionych powiatów ({MAP_LAYERS[sort_col]['short'].lower()})")
            top_slice = df_p.head(10)
            if not top_slice.empty:
                ch = (
                    alt.Chart(top_slice)
                    .mark_bar(color="#0f766e")
                    .encode(
                        x=alt.X(f"{sort_col}:Q", title="Ocena [0–1]", scale=alt.Scale(domain=[0, 1])),
                        y=alt.Y("label:N", sort="-x", title=None),
                        tooltip=[
                            alt.Tooltip("label:N", title="Powiat"),
                            alt.Tooltip("score_total:Q", title="Ocena ogólna", format=".2f"),
                            alt.Tooltip("temp:Q", title="Temp [°C]", format=".1f"),
                            alt.Tooltip("wind_kmh:Q", title="Wiatr [km/h]", format=".1f"),
                            alt.Tooltip("precip:Q", title="Opad [mm]", format=".2f"),
                            alt.Tooltip("source_desc:N", title="Źródło"),
                        ],
                    )
                    .properties(height=420)
                )
                st.altair_chart(ch, width="stretch")

        st.markdown("##### Pełne zestawienie powiatów")
        st.dataframe(
            df_p[[
                "rank", "code", "label", "temp", "wind_kmh", "precip",
                "score_total", "score_temp", "score_wind", "score_precip",
                "verdict", "source_desc",
            ]].rename(columns={
                "rank": "#",
                "code": "TERYT",
                "label": "Powiat (województwo)",
                "temp": "Temp [°C]",
                "wind_kmh": "Wiatr [km/h]",
                "precip": "Opad [mm]",
                "score_total": "Ogółem",
                "score_temp": "Ocena T",
                "score_wind": "Ocena W",
                "score_precip": "Ocena O",
                "verdict": "Klasa",
                "source_desc": "Źródło pomiarów",
            }),
            width="stretch",
            hide_index=True,
        )

    # =======================================================================
    # 3. WYSZUKIWARKA NAJBLIŻSZYCH STACJI IMGW
    # =======================================================================
    with nav_stations:
        if "pt_lat" not in st.session_state:
            st.session_state.pt_lat = 52.2297
            st.session_state.pt_lon = 21.0122

        s1, s2, s3, s4, s5 = st.columns([1.8, 1.2, 1.2, 1.1, 1.3])
        with s1:
            city_sel = st.selectbox("Punkt startowy (miasto lub kliknięcie na mapie)", options=["Własny punkt"] + list(CITIES.keys()))
            if city_sel != "Własny punkt":
                st.session_state.pt_lat, st.session_state.pt_lon = CITIES[city_sel]
        with s2:
            lat_in = st.number_input("Szerokość (lat)", 48.5, 55.2, float(st.session_state.pt_lat), step=0.01, format="%.4f")
        with s3:
            lon_in = st.number_input("Długość (lon)", 13.5, 24.5, float(st.session_state.pt_lon), step=0.01, format="%.4f")
        with s4:
            k_limit = st.number_input("Liczba stacji", min_value=1, max_value=25, value=8, step=1)
        with s5:
            rad_km = st.number_input("Limit odległości [km] (0 = brak)", min_value=0, max_value=400, value=0, step=10)

        st.session_state.pt_lat = lat_in
        st.session_state.pt_lon = lon_in

        near_stations = find_nearest_stations(
            db=db,
            lat=st.session_state.pt_lat,
            lon=st.session_state.pt_lon,
            limit=int(k_limit),
            max_distance_km=float(rad_km) if rad_km > 0 else None,
            date_str=selected_dates[0],
            part=part,
            cache=redis_mgr,
        )

        col_smap, col_stab = st.columns([1.15, 1.0], gap="medium")
        with col_smap:
            smap = make_station_finder_map(
                lat=st.session_state.pt_lat,
                lon=st.session_state.pt_lon,
                stations=near_stations,
                radius_km=float(rad_km) if rad_km > 0 else None,
            )
            clicked = st_folium(
                smap,
                key="station_finder_map",
                height=470,
                use_container_width=True,
                returned_objects=["last_clicked"],
            )
            if clicked and clicked.get("last_clicked"):
                n_lat = round(float(clicked["last_clicked"]["lat"]), 4)
                n_lon = round(float(clicked["last_clicked"]["lng"]), 4)
                if abs(n_lat - st.session_state.pt_lat) > 1e-4 or abs(n_lon - st.session_state.pt_lon) > 1e-4:
                    st.session_state.pt_lat = n_lat
                    st.session_state.pt_lon = n_lon
                    st.rerun()
            st.caption("Kliknij dowolne miejsce na mapie, aby przeliczyć odległości od nowego punktu (zapytanie $near 2dsphere w MongoDB).")

        with col_stab:
            st.markdown(f"##### Stacje najbliżej punktu ({st.session_state.pt_lat:.4f}, {st.session_state.pt_lon:.4f}) — dzień {selected_dates[0]}")
            if near_stations:
                st.dataframe(
                    pd.DataFrame(near_stations)[[
                        "lp", "name", "station_id", "distance_km", "powiat", "params", "temp", "wind_kmh", "precip",
                    ]].rename(columns={
                        "lp": "#",
                        "name": "Stacja",
                        "station_id": "Kod",
                        "distance_km": "Odległość [km]",
                        "powiat": "Powiat",
                        "params": "Parametry",
                        "temp": "Temp [°C]",
                        "wind_kmh": "Wiatr [km/h]",
                        "precip": "Opad [mm]",
                    }),
                    width="stretch",
                    hide_index=True,
                    height=440,
                )
            else:
                st.info("W zadanym promieniu nie znaleziono żadnej stacji z danymi.")

    # =======================================================================
    # 4. STATYSTYKI OPISOWE
    # =======================================================================
    with nav_stats:
        st.markdown("##### Miary statystyczne dla analizowanych jednostek")
        st.dataframe(compute_descriptive_statistics(rows), width="stretch", hide_index=True)

        st1, st2 = st.columns([1.0, 1.45], gap="medium")
        with st1:
            st.markdown("##### Udział klas warunków")
            v_df = compute_verdict_breakdown(rows)
            st.dataframe(v_df.drop(columns=["Kod"]), width="stretch", hide_index=True)

        with st2:
            st.markdown("##### Składowe oceny dla 8 najlepszych jednostek")
            top8 = to_wide_dataframe(rows).head(8)
            if not top8.empty:
                melted = pd.melt(
                    top8,
                    id_vars=["label"],
                    value_vars=["score_total", "score_temp", "score_wind", "score_precip"],
                    var_name="skladowa",
                    value_name="wartosc",
                )
                names_map = {
                    "score_total": "Ogółem",
                    "score_temp": "Temperatura",
                    "score_wind": "Wiatr",
                    "score_precip": "Opady",
                }
                melted["Parametr"] = melted["skladowa"].map(names_map)
                c_melt = (
                    alt.Chart(melted)
                    .mark_bar()
                    .encode(
                        x=alt.X("Parametr:N", title=None, axis=alt.Axis(labelAngle=0)),
                        y=alt.Y("wartosc:Q", title="Ocena", scale=alt.Scale(domain=[0, 1])),
                        color=alt.Color(
                            "Parametr:N",
                            scale=alt.Scale(range=["#0f172a", "#2563eb", "#0d9488", "#d97706"]),
                        ),
                        column=alt.Column("label:N", title=None),
                        tooltip=["label:N", "Parametr:N", alt.Tooltip("wartosc:Q", format=".2f")],
                    )
                    .properties(width=82, height=220)
                )
                st.altair_chart(c_melt)

        st.markdown("##### Rozkład wartości parametrów w kraju")
        hc1, hc2, hc3 = st.columns(3)
        df_raw = pd.DataFrame(rows)
        for container, col_name, title_txt, bar_col in [
            (hc1, "temp", "Temperatura [°C]", "#b91c1c"),
            (hc2, "wind_kmh", "Wiatr [km/h]", "#1d4ed8"),
            (hc3, "precip", "Opady [mm]", "#0f766e"),
        ]:
            with container:
                h_chart = (
                    alt.Chart(df_raw.dropna(subset=[col_name]))
                    .mark_bar(color=bar_col, opacity=0.8)
                    .encode(
                        x=alt.X(f"{col_name}:Q", bin=alt.Bin(maxbins=18), title=title_txt),
                        y=alt.Y("count():Q", title="Liczba jednostek"),
                    )
                    .properties(height=220)
                )
                st.altair_chart(h_chart, width="stretch")

    # =======================================================================
    # 5. EKSPORT DANYCH
    # =======================================================================
    with nav_export:
        st.markdown("##### Pobieranie wyników analizy")
        slug = f"pogoda_{sport}_{level}_{date_label.replace(' – ', '_')}_{part}"
        b1, b2, b3, b4 = st.columns(4)
        with b1:
            st.download_button(
                "Pobierz CSV (tabela szeroka)",
                data=export_csv_bytes(rows, long_format=False),
                file_name=f"{slug}.csv",
                mime="text/csv",
                width="stretch",
            )
        with b2:
            st.download_button(
                "Pobierz CSV (format długi)",
                data=export_csv_bytes(rows, long_format=True),
                file_name=f"{slug}_long.csv",
                mime="text/csv",
                width="stretch",
            )
        with b3:
            st.download_button(
                "Pobierz GeoJSON (z geometrią)",
                data=export_geojson_bytes(base_geojson, rows),
                file_name=f"{slug}.geojson",
                mime="application/geo+json",
                width="stretch",
            )
        with b4:
            st.download_button(
                "Pobierz Parquet",
                data=export_parquet_bytes(rows, long_format=False),
                file_name=f"{slug}.parquet",
                mime="application/octet-stream",
                width="stretch",
            )


if __name__ == "__main__":
    main()
