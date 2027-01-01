"""Map data loading, colour classes and Folium drawing."""
import json
from pathlib import Path

import folium
import streamlit as st

DATA = Path(__file__).resolve().parent.parent / "data"
YEARS = list(range(2012, 2026))
NCR = "Delhi and neighbouring districts"
SENSITIVE = {"Jammu & Kashmir", "Ladakh", "Arunachal Pradesh", "Himachal Pradesh", "Sikkim", "Uttarakhand"}

# Satellite radiance classes (nW/cm2/sr). Our own bands, NOT the Bortle scale.
SAT = [(0.5, "#16235a", "below 0.5"), (1, "#1f5f8b", "0.5 to 1"), (3, "#2a9d8f", "1 to 3"),
       (10, "#8ab17d", "3 to 10"), (25, "#e9c46a", "10 to 25"), (40, "#f4a261", "25 to 40"),
       (55, "#d62828", "40 to 55"), (float("inf"), "#6a040f", "55 or more")]
# Community classes: median faintest-star magnitude reported by observers (higher = darker sky)
OBS = [(2.5, "#d62828", "Very poor (below 2.5)"), (3.5, "#f4a261", "Poor (2.5 to 3.4)"),
       (4.5, "#e9c46a", "Fair (3.5 to 4.4)"), (5.5, "#2a9d8f", "Good (4.5 to 5.4)"),
       (float("inf"), "#16235a", "Very good (5.5 or more)")]
NODATA = "#8a8a8a"


def slug(name):
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


@st.cache_data
def load(relpath):
    return json.loads((DATA / relpath).read_text(encoding="utf-8"))


def states():
    return load("states.geojson")["features"]


def areas(region):
    file = "delhi-ncr" if region == NCR else slug(region)
    return load(f"areas/{file}.geojson")["features"]


def classify(value, table):
    if value is None:
        return NODATA, "No data"
    for upper, colour, label in table:
        if value < upper:
            return colour, label


def legend(table):
    chips = "".join(
        f'<span style="display:inline-block;margin-right:14px;white-space:nowrap">'
        f'<span style="display:inline-block;width:12px;height:12px;background:{c};margin-right:5px"></span>{l}</span>'
        for _, c, l in table + [(None, NODATA, "No data")])
    st.markdown(chips, unsafe_allow_html=True)


def _bounds(features):
    xs, ys = [], []

    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for part in c:
                walk(part)

    for f in features:
        walk(f["geometry"]["coordinates"])
    return [[min(ys), min(xs)], [max(ys), max(xs)]]


def draw(features, value_of, table, value_label, street_map=False):
    """features: GeoJSON features. value_of(properties) -> (value or None, text for tooltip)."""
    shaped = []
    for f in features:
        value, text = value_of(f["properties"])
        colour, label = classify(value, table)
        shaped.append({"type": "Feature", "geometry": f["geometry"], "properties": {
            "id": f["properties"]["id"], "name": f["properties"]["name"],
            "reading": text, "level": label, "colour": colour}})
    # No background tiles by default: third-party tiles draw some borders differently.
    m = folium.Map(tiles="CartoDB positron" if street_map else None, zoom_control=True, zoom_snap=0.25)
    folium.GeoJson(
        {"type": "FeatureCollection", "features": shaped},
        style_function=lambda f: {"fillColor": f["properties"]["colour"], "color": "#ffffff",
                                  "weight": 0.7, "fillOpacity": 0.55 if street_map else 0.92},
        highlight_function=lambda f: {"weight": 3, "color": "#000000"},
        tooltip=folium.GeoJsonTooltip(fields=["name", "level", "reading"],
                                      aliases=["Area", "Level", value_label]),
    ).add_to(m)
    m.fit_bounds(_bounds(features))
    return m
