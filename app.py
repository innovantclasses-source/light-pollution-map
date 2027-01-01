import hmac
import time as clock
from datetime import datetime, time, timedelta, timezone

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from lp import analysis, mapview as mv
from lp.community import summarise
from lp.store import get_store, secret

st.set_page_config(page_title="Light Pollution Map of India", page_icon="🌌", layout="wide")

INDIA = "All India"
IST = timezone(timedelta(hours=5, minutes=30))
CLOUDS = ["Clear (0 to 25%)", "Partly cloudy (25 to 50%)", "Cloudy (more than 50%)"]
NELM = {
    "1: almost no stars, only the very brightest object": 1.0,
    "2: a handful of the brightest stars": 2.0,
    "3: main shapes such as Orion, with gaps": 3.0,
    "4: constellations are clear, faint stars missing": 4.0,
    "5: many faint stars, Milky Way barely visible": 5.0,
    "6: very rich sky, Milky Way obvious": 6.0,
}
RULES = dict(min_photos=int(secret("MIN_PHOTOS", 5)), min_people=int(secret("MIN_PEOPLE", 3)),
             min_nights=int(secret("MIN_NIGHTS", 2)))
store = get_store()


@st.cache_data(ttl=60, show_spinner=False)
def approved_rows():
    return store.list("approved", 5000)


@st.cache_data(max_entries=40, show_spinner=False)
def photo(path):
    return store.image(path)


def safe_rows():
    try:
        return approved_rows()
    except Exception as exc:
        st.error(f"Could not read the observation database. {exc}")
        return []


def now_ist():
    return datetime.now(IST).replace(tzinfo=None)


def region_names():
    return [mv.NCR] + sorted(f["properties"]["name"] for f in mv.states())


# ---------------------------------------------------------------- Map tab
def go_to(region):
    st.session_state["goto"] = region


def map_tab():
    ss = st.session_state
    ss.setdefault("region", INDIA)
    ss.setdefault("nonce", 0)
    if "goto" in ss:
        ss["region"] = ss.pop("goto")
        ss["nonce"] += 1
        ss.pop("picked", None)

    c1, c2, c3 = st.columns([2, 2, 2])
    region = c1.selectbox("Region", [INDIA] + region_names(), key="region")
    layer = c2.radio("Layer", ["Satellite night light", "Community sky readings"], horizontal=True)
    year = c3.select_slider("Satellite year", mv.YEARS, value=mv.YEARS[-1],
                            disabled=layer != "Satellite night light")
    idx = mv.YEARS.index(year)
    national = region == INDIA
    if not national:
        st.button("Back to all India", on_click=go_to, args=(INDIA,))
    features = mv.states() if national else mv.areas(region)
    street = False
    if not national and region not in mv.SENSITIVE:
        street = st.checkbox("Show street map underneath (needs internet)", value=False)

    readings = summarise(safe_rows(), **RULES)

    if layer == "Satellite night light":
        table = mv.SAT

        def value_of(p):
            v = p["v"][idx]
            return v, "no data" if v is None else f"{v} nW/cm²/sr ({year})"
        label = "Night light"
    else:
        table = mv.OBS
        label = "Community"

        if national:
            by_state = {}
            for s in mv.states():
                ready = [readings[a["properties"]["id"]]["nelm"] for a in mv.areas(s["properties"]["name"])
                         if readings.get(a["properties"]["id"], {}).get("ready")]
                if ready:
                    by_state[s["properties"]["name"]] = (float(pd.Series(ready).median()), len(ready))

            def value_of(p):
                if p["name"] not in by_state:
                    return None, "no area has enough photos yet"
                v, n = by_state[p["name"]]
                return v, f"faintest star level {v:g} (from {n} area(s))"
        else:
            def value_of(p):
                r = readings.get(p["id"])
                if not r:
                    return None, f"0 of {RULES['min_photos']} photos"
                if not r["ready"]:
                    return None, (f"{r['photos']}/{RULES['min_photos']} photos, {r['people']}/{RULES['min_people']} "
                                  f"people, {r['nights']}/{RULES['min_nights']} nights")
                return r["nelm"], f"faintest star level {r['nelm']:g} from {r['photos']} photos"

    left, right = st.columns([3, 2])
    with left:
        if layer == "Satellite night light":
            st.caption("Satellite night light in nW/cm²/sr. Higher means more upward light.")
        mv.legend(table)
        fmap = mv.draw(features, value_of, table, label, street)
        out = st_folium(fmap, height=620, use_container_width=True,
                        key=f"map-{region}-{ss['nonce']}", returned_objects=["last_active_drawing"])
        clicked = (out or {}).get("last_active_drawing")
        if clicked:
            cid = clicked["properties"]["id"]
            if national:
                match = [f["properties"]["name"] for f in features if f["properties"]["id"] == cid]
                if match:
                    go_to(match[0])
                    st.rerun()
            else:
                ss["picked"] = cid

    with right:
        if national:
            st.subheader("Click a state to zoom in")
            st.caption("A state's colour is the median of its constituencies, so large empty areas "
                       "do not hide bright cities.")
        else:
            st.subheader(region)
        rows = [{"Area": f["properties"]["name"], "Night light": f["properties"]["v"][idx]}
                for f in features if f["properties"]["v"][idx] is not None]
        if rows:
            df = pd.DataFrame(rows).sort_values("Night light", ascending=False).reset_index(drop=True)
            st.write(f"**Satellite ranking, {year}** (brightest first)")
            st.dataframe(df, height=250, width="stretch", hide_index=True)
            st.download_button("Download this table (CSV)", df.to_csv(index=False), f"{mv.slug(region)}-{year}.csv")
        chosen = next((f["properties"] for f in features if f["properties"]["id"] == ss.get("picked")), None)
        if chosen and not national:
            st.write(f"**{chosen['name']}** ({chosen['district']}), satellite trend")
            st.line_chart(pd.DataFrame({"Night light": chosen["v"]}, index=[str(y) for y in mv.YEARS]), height=200)


# ---------------------------------------------------------------- Submit tab
def submit_tab():
    st.subheader("Submit an observation")
    st.markdown("**How to take a useful sky photo:** no Moon, clear sky, after 7 pm. Stand safely away from "
                "lamps, point straight up, use night mode or a long exposure, and upload the original file. "
                "Messaging apps strip the camera details. Never go anywhere unsafe to take a photo.")
    kind_label = st.radio("What is in the photo?", ["Night sky (counts towards the map)",
                                                    "Skyline (gallery only)"], horizontal=True)
    kind = "sky" if kind_label.startswith("Night") else "skyline"
    region = st.selectbox("State or region", region_names(), index=0, key="s_region")
    options = {f"{f['properties']['name']} ({f['properties']['district']})": f["properties"]
               for f in mv.areas(region)}
    area_label = st.selectbox("Area", sorted(options), key="s_area")

    with st.form("obs", clear_on_submit=False):
        upload = st.file_uploader("Photo (JPG or PNG, up to 15 MB)", type=["jpg", "jpeg", "png"])
        observer = st.text_input("Nickname (do not use your full name)", max_chars=30)
        a, b = st.columns(2)
        day = a.date_input("Date observed (used if the photo has no date)", now_ist().date(), max_value=now_ist().date())
        at = b.time_input("Time observed (used if the photo has no time)", time(21, 0))
        cloud = st.selectbox("Cloud cover", CLOUDS)
        moon = st.checkbox("The Moon was visible")
        nelm = st.selectbox("What could you see with your own eyes, after 10 minutes in the dark?", list(NELM))
        consent = st.checkbox("I took this photo, it shows no people or private homes, and I agree to it being "
                              "shown publicly. If I am under 18, a parent or teacher has agreed.")
        send = st.form_submit_button("Submit for review", type="primary")

    if not send:
        return
    if not upload or not observer.strip() or not consent:
        st.warning("Please add a photo, a nickname and tick the consent box.")
        return
    if st.session_state.get("sent", 0) >= 20:
        st.warning("Submission limit reached for this visit.")
        return
    try:
        img, exif = analysis.open_photo(upload.getvalue())
        observed = exif["taken"] or datetime.combine(day, at)
        result = analysis.measure(img, exif)
        reasons = analysis.problems(kind, result, observed, cloud, moon, now_ist() + timedelta(minutes=10))
        area = options[area_label]
        if len(store.list("pending", 300)) >= 300:
            st.warning("The review queue is full. Please try again later.")
            return
        store.add({
            "region_state": area["state"], "area_id": area["id"], "area_name": area["name"],
            "observer": observer.strip(), "observed_at": observed.isoformat(timespec="seconds"), "kind": kind,
            "cloud": cloud, "moon": int(moon), "nelm": NELM[nelm], "stars": result["stars"],
            "bg_index": result["bg_index"], "exposure": exif["exposure"], "iso": exif["iso"],
            "fnumber": exif["fnumber"], "photo_hash": analysis.fingerprint(img),
            "counts": int(kind == "sky" and not reasons), "reasons": " ".join(reasons),
        }, analysis.clean_jpeg(img))
    except ValueError as exc:
        st.error(str(exc))
        return
    except Exception as exc:
        st.error(f"The photo could not be saved. {exc}")
        return
    st.session_state["sent"] = st.session_state.get("sent", 0) + 1
    st.success("Saved. It will appear after a reviewer approves it.")
    x, y, z = st.columns(3)
    x.metric("Star-like points found", result["stars"])
    y.metric("Frame usable as sky", f"{result['sky_fraction']:.0%}")
    z.metric("Background index", "n/a" if result["bg_index"] is None else result["bg_index"])
    st.caption("The point count can include noise and misses faint stars. The background index is not calibrated. "
               "Compare it only between photos from the same phone and settings.")
    if kind == "sky" and reasons:
        st.info("This photo can be shown in the gallery but will not change the map: " + " ".join(reasons))


# ---------------------------------------------------------------- Gallery, review, about
def gallery_tab():
    st.subheader("Latest 10 approved photos")
    rows = safe_rows()[:10]
    if not rows:
        st.info("No approved photos yet.")
    cols = st.columns(5)
    for i, r in enumerate(rows):
        with cols[i % 5]:
            data = photo(r["image_path"])
            if data:
                st.image(data, width="stretch")
            st.caption(f"{r['area_name']}, {r['region_state']}  \n{r['observed_at'][:10]} by {r['observer']}")


def login_button():
    """Admin login and logout, shown at the top right of the page."""
    password = secret("ADMIN_PASSWORD")
    if not password:
        return
    if st.session_state.get("is_admin"):
        if st.button("Log out"):
            st.session_state["is_admin"] = False
            st.rerun()
        return
    with st.popover("Admin login"):
        with st.form("admin_login", clear_on_submit=True):
            entered = st.text_input("Admin password", type="password")
            submitted = st.form_submit_button("Log in")
        if submitted:
            if hmac.compare_digest(entered.encode(), str(password).encode()):
                st.session_state["is_admin"] = True
                st.rerun()
            clock.sleep(2)  # slows down password guessing
            st.error("Wrong password.")


def review_tab():
    if not st.session_state.get("is_admin"):
        return
    try:
        pending = store.list("pending", 20)
        published = store.list("approved", 20)
    except Exception as exc:
        st.error(str(exc))
        return

    def act(row, status):
        store.set_status(row, status)
        approved_rows.clear()

    st.subheader(f"Waiting for review ({len(pending)} shown)")
    for r in pending:
        a, b = st.columns([1, 2])
        data = photo(r["image_path"])
        if data:
            a.image(data, width="stretch")
        b.write(f"**{r['area_name']}**, {r['region_state']} · {r['observer']} · {r['observed_at']} · {r['kind']}")
        b.write(f"Level {r['nelm']} · {r['stars']} points · {r['cloud']} · Moon: {'yes' if r['moon'] else 'no'}")
        b.write("Counts towards the map." if r["counts"] else f"Gallery only. {r['reasons']}")
        b.button("Approve", key=f"ok{r['id']}", on_click=act, args=(r, "approved"), type="primary")
        b.button("Reject and delete photo", key=f"no{r['id']}", on_click=act, args=(r, "rejected"))
        st.divider()
    with st.expander("Take down a published photo (latest 20)"):
        for r in published:
            st.write(f"{r['area_name']} · {r['observer']} · {r['observed_at']}")
            st.button("Remove", key=f"rm{r['id']}", on_click=act, args=(r, "rejected"))
    st.download_button("Export approved observations (CSV)", pd.DataFrame(safe_rows()).to_csv(index=False),
                       "observations.csv")


def about_tab():
    st.markdown(f"""
### What the map shows
- **Satellite night light:** yearly average upward light measured from space by the VIIRS sensor, 2012 to 2025,
  averaged over each assembly constituency. It is **not** a measurement of how many stars you can see.
- **Community sky readings:** the median faintest-star level reported by observers. An area is coloured only after
  {RULES['min_photos']} accepted photos from {RULES['min_people']} nicknames on {RULES['min_nights']} nights.
  Nicknames are not verified, so treat readings as indicative.
- Photo analysis is rule-based computer vision, not a trained AI model.

### Limits
- Colour bands are this project's own, not the Bortle scale.
- Constituency outlines are a mixed pre and post delimitation reference set. Some names may be out of date.
- Boundaries are for illustration only and are not an authority on any border.

### Data credits
- VIIRS annual night lights: Earth Observation Group, Payne Institute for Public Policy, Colorado School of Mines
  (CC BY 4.0).
- Constituency averages: [india-geodata](https://github.com/yashveeeeeeer/india-geodata).
- State and constituency outlines: [DataMeet](https://github.com/datameet/maps) (CC BY 2.5 India), simplified.

### Privacy
Photos are re-saved without location or camera metadata and are shown only after review. We store the area you
choose, not your position. Ask the project owner to remove a photo at any time.
""")


title_col, login_col = st.columns([5, 1])
title_col.title("🌌 Light Pollution Map of India")
with login_col:
    login_button()
if not store.persistent:
    st.warning("Demo mode: uploads are kept only temporarily and disappear when the app restarts.")
pages = [("Map", map_tab), ("Submit a photo", submit_tab), ("Gallery", gallery_tab), ("About and data", about_tab)]
if st.session_state.get("is_admin"):
    pages.insert(3, ("Review", review_tab))
for tab, (_, render) in zip(st.tabs([name for name, _ in pages]), pages):
    with tab:
        render()
