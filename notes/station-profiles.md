# Station profiles (§3) and descriptive statistics (§2.3)

**Status: approved 2026-11-30.** S1–S8 as proposed, S6 (a) with K from 3 to 12. Written before any profile, PCA, clustering or anomaly score has been computed. What has been computed from `trips_clean` so far: the cleaning counts, the edge list and the SBM (notes/graph-and-sbm.md). Once approved, the choices are fixed for the profile runs; a change after that goes in a new commit that says why.

## What the brief asks

§3.1: « On pourra comparer plusieurs représentations d'une station : profil global, profil journalier moyen, profil horaire moyen, profil semaine/week-end, profil mensuel. »

§3.2: « Appliquer les méthodes de réduction de dimension vues en cours aux profils de stations. On utilisera au moins l'ACP et une méthode non linéaire. » Questions: « Les premières composantes de l'ACP sont-elles interprétables ? ; Les stations se répartissent-elles selon un gradient clair ? ; Observe-t-on des groupes naturels de stations ? ; Les visualisations non linéaires mettent-elles en évidence une structure plus nette que l'ACP ? ; Certaines stations apparaissent-elles comme isolées ou atypiques ? »

§3.3: « Appliquer au moins une méthode de clustering vue en cours aux profils des stations. »

§3.4: « On pourra, par exemple, rechercher : des stations avec un ratio départs/arrivées extrême ; des stations avec une activité très faible ou très forte ; des stations dont le profil horaire est atypique ; des stations très différentes de leur voisinage dans l'espace réduit ; des stations mal représentées par les clusters ; des stations avec une variabilité temporelle inhabituelle. » « Les anomalies identifiées devront être interprétées […] »

Times are as published (London clock time). A departure is dated by its start time, an arrival by its end time. Station ids are the merged ids (R9).

## Choices

### S1. Descriptive statistics (§2.3)

**Proposed:** from `trips_clean`, with figures:
- trips per day over 2025 (one line), trips per month;
- departures by hour of day, weekdays and weekends separately;
- departures by day of week;
- trip duration: median and quartiles, and a histogram of durations up to 2 hours with the count above 2 hours stated;
- round trips: count and share;
- stations: departures per station (sorted, log scale); the 10 busiest stations for departures and for arrivals.

### S2. Which stations

**Proposed:** all 805, so the §4.3 comparison covers the same stations as the SBM. Stations with little activity are kept and show up in S7 (very low activity).

**Other options:** leave out stations with fewer than N departures. I have no source for N.

### S3. Features: one profile vector per station

Built from the §3.1 representations. Shares are within the station, so busy and quiet stations can have the same profile.

| Block (§3.1) | Features | Count |
|---|---|---|
| hourly (« profil horaire moyen ») | share of the station's **weekday** departures in each hour 0–23; same for weekday arrivals | 48 |
| day of week (« profil journalier moyen », « semaine/week-end ») | share of departures on each day Monday–Sunday | 7 |
| monthly (« profil mensuel ») | share of departures in each month January–December | 12 |
| global (« profil global ») | log of total departures; log of departures ÷ arrivals; share of departures that are round trips; median duration of departures in minutes | 4 |

71 features. Median duration, not mean, because long trips are kept (R4 (c)).

**Other options:** add the share of e-bike trips (`bike_model`) to the global block; weekend hourly profiles as a second hourly block.

### S4. Scaling

**Proposed:** each feature standardised (mean 0, standard deviation 1). PCA is then on the correlation matrix. The hourly block has 48 of the 71 features and so carries most of the weight.

**Other options:** weight each block equally (standardised features divided by the square root of the block's size).

### S5. Reduction (§3.2)

**Proposed:**
- PCA on all 71 standardised features: scree plot, correlation circle of PC1–PC2, stations on PC1–PC2. Also PCA on each block alone, for figures only.
- The components kept for clustering and anomalies: the smallest number reaching **80% of the variance**.
- Non-linear: **t-SNE** on those components (perplexity 30, PCA initialisation, seed 42), for visualisation only; the course slide (DR s63) says not to cluster on t-SNE coordinates.

**Other options:** Isomap (10 neighbours) as a second non-linear method, whose coordinates keep a global meaning; kernel PCA.

### S6. Clustering (§3.3) and K

**Decided: (a), with K from 3 to 12.** k-means (k-means++, 50 starts, seed 42) on the kept PCA components. **K is the value from 3 to 12 with the highest mean silhouette** (a tie goes to the smaller K). Ward clustering at the same K as a cross-check (ARI against k-means).

This K is also the K of the fixed-K SBM fit (G7).

**Was put as:**
- (a) silhouette over 2–12, as proposed;
- (b) a Gaussian mixture with K by BIC over 2–12;
- (c) another range or rule.

### S7. Anomalies (§3.4)

One indicator per item of the brief. For each, the **10 most extreme stations** are listed, with their name, departures and cluster. Ten is our own number.

| Brief | Indicator |
|---|---|
| ratio départs/arrivées extrême | \|log(departures ÷ arrivals)\| |
| activité très faible ou très forte | log of total departures, both ends |
| profil horaire atypique | distance of the station's hourly block from the mean hourly profile (standardised) |
| très différentes de leur voisinage dans l'espace réduit | Local Outlier Factor on the kept PCA components, 20 neighbours |
| mal représentées par les clusters | silhouette of the station in its k-means cluster (lowest) |
| variabilité temporelle inhabituelle | coefficient of variation of daily departures over the days the station had any trip |

The interpretation (errors, special stations, tourist stations, edge of network) is yours; I give the facts per station (location from BikePoint when matched, first and last trip date).

### S8. Figures and outputs

`src/describe.py` (S1) and `src/profiles.py` (S3–S7), both env_311, both in `run_all.py` after `bikepoint`. Outputs in `output/runs/<stage>/<UTC>/`; the profile matrix and cluster labels also in `data/interim/` for the §4.3 stage. Maps use the BikePoint coordinates of the 791 matched stations; the 14 without coordinates are listed.
