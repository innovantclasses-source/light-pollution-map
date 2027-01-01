# Light Pollution Map of India

Streamlit app: satellite night-light map (2012 to 2025) plus a reviewed, crowdsourced night-sky layer.

- Main file: `app.py` (Python 3.13)
- Database setup: `supabase_setup.sql`
- Secrets to add in Streamlit: see `secrets_example.toml`
- `tools/build_data.py` documents how `data/` was built. It is not needed to run the app.

Data: VIIRS annual night lights, Earth Observation Group (CC BY 4.0), constituency averages from
[india-geodata](https://github.com/yashveeeeeeer/india-geodata), outlines from
[DataMeet](https://github.com/datameet/maps) (CC BY 2.5 India).
