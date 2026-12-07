# Maps on a real basemap (brief §6, "visualisation cartographique avancée")

**Status: decided 2026-12-02 (D29), before any of these maps was drawn.** The user chose option (c): the maps of the report on a real background (streets, the Thames) from an external map source, with the station layers proposed as option (b).

**Amendment, 2026-12-02 (after looking): the source is OpenStreetMap, not CARTO.** The first download from CARTO returned "200 OK", but every tile was a placeholder image reading "API KEY REQUIRED": CARTO's basemaps now need a key. Those 35 tiles were not used or committed. The source is now OpenStreetMap's standard tiles, `https://tile.openstreetmap.org/{z}/{x}/{y}.png`. They are downloaded once, one request at a time, with an identifying User-Agent, as the OpenStreetMap tile usage policy asks, and credited "© OpenStreetMap contributors". That style is colourful, so the maps draw the tiles at 55% opacity over white; the tile files themselves are not changed. Every other choice below stands; where it names CARTO, read OpenStreetMap.

**Amendment, 2026-12-07 (user's request, after looking): grey basemap, larger dots.** The user could not tell the station colours apart on the colourful OpenStreetMap background, especially on the level-3 map. The station colours were already Okabe–Ito; the tiles are now converted to grey (luminance) when drawn, at 45% opacity, and station dots are larger (size 18, thin dark outline). The tile files are not changed.

## Basemap

- **Source:** CARTO "light_all" (Positron) raster tiles, `https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png`, built on OpenStreetMap data. A pale map with street and place names, so coloured station dots stay readable on top.
- **Attribution on every map:** "© OpenStreetMap contributors © CARTO".
- **Zoom 13.** At zoom 13 the stations' extent is about 6 × 5 tiles (about 1,500 × 1,300 pixels): streets are visible, and the download stays near 30 small files.
- **Extent:** every tile that touches the BikePoint coordinates of the trip stations, plus a margin of 0.01° on each side.
- **Kept as downloaded:** `src/basemap.py` saves each tile unchanged in `data/external/basemap/carto_light_all_z13_<UTC>/`, with `manifest.csv` (URL, size, SHA-256, download time). The manifest is recorded in `data/external/SOURCES.csv`. The maps stage reads only tiles whose bytes match the manifest, and only a manifest recorded in `SOURCES.csv`. A later download goes into a new folder; nothing is replaced.
- **Projection:** Web Mercator, the tiles' own projection. Station longitude and latitude are projected to it; the tiles are not resampled. A 2 km scale bar is drawn for latitude 51.5°.
- **No new Python package.** Tile arithmetic and stitching use numpy and matplotlib only.

## Maps (`src/maps.py`)

The same 791 stations with BikePoint coordinates on every map. The 14 without coordinates are left out, and each map says so.

1. **k-means clusters** (Section 2.3), Okabe–Ito colours as in the other figures.
2. **SBM blocks, K = 3** (Section 3.2).
3. **Sending vs receiving.** Colour = log(departures / arrivals) on a diverging purple–orange scale (`PuOr`), symmetric, clipped at the 98th percentile of the absolute value. Dot area grows with the square root of departures.
4. **Anomalies** (Section 2.4). All stations in light grey. Stations in any §3.4 top 10 are drawn on top, one colour per indicator. **Part-year stations** are ringed in black. A station is part-year when its first trip is on or after 1 February 2025 or its last trip is on or before 30 November 2025.
5. **SBM level 3** (Section 3.2). Blocks with at least 10 stations in Okabe–Ito colours. Blocks with fewer than 10 stations are drawn as black crosses, with each station's name.

Inputs: `data/interim/bikepoint_stations.csv`, `data/interim/clusters.csv`, the latest `profiles` run (`station_facts.csv`, `anomalies.csv`), the latest main and fixed-K `sbm` runs (`blocks.csv`). Outputs: `output/runs/maps/<UTC>/map_*.png` and `.pdf`, plus `run.json`.
