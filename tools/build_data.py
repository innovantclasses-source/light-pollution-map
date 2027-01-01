"""Builds the small map files in data/ from public source files.
You do NOT need to run this to deploy. It is here so the data can be checked and rebuilt.

Usage: python build_data.py SRC_DIR OUT_DIR
SRC_DIR must contain: India_AC.shp (+.dbf .shx), Admin2.shp (+.dbf .shx),
nightlights_datameet-ac_viirs.csv, nightlights_district_viirs.csv
"""
import csv, json, re, statistics, sys
from collections import defaultdict
from pathlib import Path

import shapefile
from shapely.geometry import shape, mapping
from shapely.ops import unary_union
from shapely import make_valid, set_precision

SRC, OUT = Path(sys.argv[1]), Path(sys.argv[2])
YEARS = list(range(2012, 2026))
NCR = {"DELHI": None,
       "HARYANA": {"FARIDABAD", "GURGAON", "GURUGRAM", "SONIPAT", "SONEPAT", "JHAJJAR", "PALWAL", "ROHTAK", "MEWAT"},
       "UTTAR PRADESH": {"GHAZIABAD", "GAUTAM BUDH NAGAR", "GAUTAM BUDDHA NAGAR", "BAGHPAT", "BAGPAT", "HAPUR", "MEERUT"}}

def slug(s): return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

def clean(geom, tol):
    g = make_valid(geom).simplify(tol, preserve_topology=True)
    g = make_valid(set_precision(g, 0.0001))
    if g.geom_type == "GeometryCollection":
        g = unary_union([p for p in g.geoms if p.geom_type.endswith("Polygon")])
    return g

def series(path, key):
    out = defaultdict(lambda: [None] * len(YEARS))
    for r in csv.DictReader(open(path, encoding="utf-8")):
        if r["status"] == "computed" and r["mean"] and int(r["year"]) in YEARS:
            out[key(r)][YEARS.index(int(r["year"]))] = (round(float(r["mean"]), 3), float(r["area_km2"]))
    return out

def write(path, feats):
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")), encoding="utf-8")

def feat(geom, **props): return {"type": "Feature", "properties": props, "geometry": mapping(geom)}

# 1. State outlines
states = {}
rd = shapefile.Reader(str(SRC / "Admin2.shp"), encoding="utf-8", encodingErrors="replace")
for sr in rd.iterShapeRecords():
    states[sr.record["ST_NM"]] = make_valid(shape(sr.shape.__geo_interface__))

# 2. Constituency areas
ac = series(SRC / "nightlights_datameet-ac_viirs.csv", lambda r: r["region_id"])
parts, meta = defaultdict(list), {}
rd = shapefile.Reader(str(SRC / "India_AC.shp"), encoding="utf-8", encodingErrors="replace")
for sr in rd.iterShapeRecords():
    r = sr.record
    rid = f"datameet-ac:{r['ST_CODE']}:{r['AC_NO']}"
    if not sr.shape.points: continue
    parts[rid].append(make_valid(shape(sr.shape.__geo_interface__)))
    meta[rid] = (str(r["AC_NAME"]).strip(), str(r["DIST_NAME"]).replace("*", "").strip() or str(r["ST_NAME"]).strip(), str(r["ST_NAME"]).strip())

areas = defaultdict(list)
ncr = []
for rid, geoms in parts.items():
    g = unary_union(geoms)
    p = g.representative_point()
    state = next((n for n, s in states.items() if s.contains(p)), None) or min(states, key=lambda n: states[n].distance(p))
    name, dist, src_state = meta[rid]
    vals = [v[0] if v else None for v in ac[rid]] if rid in ac else [None] * len(YEARS)
    if rid.endswith(":0"): name = "Unassigned area"
    f = feat(clean(g, 0.002), id=rid, name=name.title(), district=dist.title(), state=state, v=vals)
    areas[state].append(f)
    key = src_state.upper()
    if key in NCR and (NCR[key] is None or dist.upper() in NCR[key]):
        ncr.append(f)

# 3. District table, used where a territory has no assembly constituencies
dist = series(SRC / "nightlights_district_viirs.csv", lambda r: (r["state_name"], r["region_id"]))
def district_value(state, i):
    alias = {"Andaman & Nicobar": "andaman", "Dadra and Nagar Haveli and Daman and Diu": "dadra|daman",
             "Chandigarh": "chandigarh", "Lakshadweep": "lakshadweep"}.get(state)
    if not alias: return None
    vals = [s[i] for (st, _), s in dist.items() if re.search(alias, st.lower()) and s[i]]
    return round(sum(v * a for v, a in vals) / sum(a for _, a in vals), 3) if vals else None

state_feats = []
for name, geom in states.items():
    known = [f for f in areas[name] if any(x is not None for x in f["properties"]["v"])]
    if known:
        vals = []
        for i in range(len(YEARS)):
            xs = [f["properties"]["v"][i] for f in known if f["properties"]["v"][i] is not None]
            vals.append(round(statistics.median(xs), 3) if xs else None)
        method = f"median of {len(known)} constituencies"
    else:
        vals = [district_value(name, i) for i in range(len(YEARS))]
        method = "area-weighted district average"
        areas[name] = [feat(clean(geom, 0.002), id=f"state:{slug(name)}", name=name, district=name, state=name, v=vals)]
    state_feats.append(feat(clean(geom, 0.015), id=slug(name), name=name, v=vals, method=method))
    write(OUT / "areas" / f"{slug(name)}.geojson", areas[name])

write(OUT / "states.geojson", state_feats)
write(OUT / "areas" / "delhi-ncr.geojson", ncr)
print("states", len(state_feats), "ncr areas", len(ncr), "delhi", len(areas["Delhi"]))
for f in state_feats:
    p = f["properties"]
    print(f'{p["name"][:30]:30} {p["v"][-1]!s:8} {p["method"]}')
