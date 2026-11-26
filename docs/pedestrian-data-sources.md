# Pedestrian and accessibility data found on the web (10 November 2026)

A web search for what a pedestrian version of the Copenhagen framework
([rl-flood-transport.md](rl-flood-transport.md)) would need on the Al Masar al Akhdar
corridor: a walking network with accessibility attributes, who walks (age, disability),
where they walk to, pedestrian counts, crashes, heat and shade, accessibility standards
and the cost of measures. It adds to [corridor-data-sources.md](corridor-data-sources.md)
and [mobility-data-readiness.md](mobility-data-readiness.md).

The files are in the private data root, never in Git:
`C:\private\dynacity-data\web-sources-20261110\pedestrian\{population,destinations,osm}\`,
with a `sources.json` (URL, retrieval date, SHA-256, licence, description).

## Downloaded

| File | What it gives | Licence |
|---|---|---|
| Meta/CIESIN HRSL 2020, total, 60+ and under-5 (30 m GeoTIFFs, zipped) | Where older people and small children live, for profile-weighted accessibility | CC BY |
| MEHE public and UNRWA schools (May 2017) | 1,404 schools with coordinates; no private schools | CC0 |
| MoPH secondary health care centres (May 2017) | Hospitals; not opened yet | CC0 |
| HOT OSM exports, health and education (OSM state 2 Nov 2026) | Clinics, pharmacies, doctors, private schools, kindergartens | ODbL |
| Overpass extract around the corridor (10 Nov 2026) | Pedestrian ways, crossings, signals, bus stops, daily destinations | ODbL |

The Meta layers need `rasterio` to clip; it is not installed in `.venv` (it comes with the
`terrain` extra).

## What OSM says about walking on the corridor

Box 33.8716–33.9018 N, 35.5204–35.5362 E (the corridor line plus about 300 m):

- 1,138 road ways; **none** carries a `sidewalk` or `width` tag; 85 carry `lit`.
- 104 `highway=pedestrian` ways, 87 `steps`, 26 `footway`, 18 `path`, 7 `living_street`;
  1 way tagged `footway=sidewalk`.
- 47 crossing nodes (50 ways or nodes with a `crossing=*` type), 14 signal nodes,
  no `kerb`, no `wheelchair`, 4 `tactile_paving`, 8 `incline`.
- 29 bus stops; 22 pharmacies, 23 + 2 bakeries, 39 convenience shops, 14 supermarkets,
  13 greengrocers, 9 schools, 3 hospitals, 3 clinics or doctors, 8 parks, 1 playground.

So OSM gives the destinations and the stairs, but nothing about sidewalks or kerbs. The
steps matter: the corridor runs below Achrafieh, and a wheelchair profile must treat them
as barriers. Missing tags do not mean missing sidewalks.

## Leads that are not downloadable

| Source | What it has | How to get it |
|---|---|---|
| Sevtsuk et al. 2024, *Pedestrian-oriented development in Beirut*, Cities 149 ([DSpace](https://dspace.mit.edu/handle/1721.1/156355), CC BY-NC-ND) | MIT City Form Lab + AUB (Abou-Zeid) pedestrian network of central Beirut, Karantina and Mar Mikhael to Raouche: wide arteries as paired sidewalks with crosswalks, unwalkable highway removed; counts at AM, lunch and PM peaks to calibrate a UNA flow model; three design scenarios | The PDF is open, but DSpace returned HTTP 429 on 10 Nov; download it by hand. Ask the authors for the network and counts. This is the closest thing to a calibrated Beirut pedestrian model. |
| MIT–AUB sidewalk study ([L'Orient Today](https://today.lorientlejour.com/article/1312987/sidewalk-struggles-beirut-streets-pose-challenge-to-pedestrians.html)) | About 20% of street length in the study area has permanently obstructed sidewalks | Unpublished working paper; ask the same team |
| [Beirut Community Streets catalog](https://media.voog.com/0000/0036/2451/files/BeirutCommunityStreets_catalog_Venice2023.pdf) (Venice 2023) | Modelled flows by peak for Karantina, Mar Mikhael, Gemmayzeh (labelled uncalibrated), count sites | Public PDF, not read yet |
| AUB [Walkability in AUB's Neighborhood](https://scholarworks.aub.edu.lb/items/6b068c29-e48b-4304-aee4-c2a1581b0bd3/full) (2013) | GIS shapefiles, KMZ, survey | AUB ScholarWorks; Ras Beirut, off the corridor, but a template |
| Beirut Urban Observatory (Beirut Urban Lab) | Geolocated post-blast data built on BBED | Ask the Lab |
| UNDP / CatalyticAction [Karantina street-use survey](https://undp.org/node/34501) | 15 street locations, users by gender and time of day, one year after the blast | Report; ask for tables |
| ACTED / Beirut Urban Lab urban snapshots ([Mar Mikhael](https://www.acted.org/wp-content/uploads/2021/08/urban-snapshot-mar-mikhael-2021-06-02-final.pdf), [Geitawi](https://www.acted.org/wp-content/uploads/2021/08/urban-snapshot-geitawi-2021-06-02-final.pdf), [Karm el Zeitoun](https://www.acted.org/wp-content/uploads/2021/08/urban-snapshot-karm-el-zeitoun-2021-06-02-final-1.pdf)) | Neighbourhood profiles on the corridor | Public PDFs, not read yet |
| [Inclusive Street Guidelines](https://lebanesestudies.com/wp-content/uploads/2022/06/Inclusive-Street-Guidelines-Towards-Improving-Pedestrian-Paths.pdf) (Centre for Lebanese Studies, 2022) | Local dimensions for ramps and pedestrian paths | Public PDF, not read yet; source for barrier thresholds |
| Law 220/2000 and Decree 7194/2011 | The legal accessibility standard | Technical text not found online; Official Gazette or Ministry of Social Affairs |
| ISF pedestrian crashes 2016–2023 ([AUB data visualisation](https://sites.aub.edu.lb/datavisualization/tag/isf)); [AUB road accidents 1996–2015](https://scholarworks.aub.edu.lb/items/13cc2104-99f9-413d-9850-9e830d118e02) | Crashes by district, not by point | Ask ISF or YASA for locations; ISF counts only cases that reach court |
| [Lebanese Bus Routes](https://lebanesedevelopers.github.io/Lebanese-Bus-Routes) (GitHub); Bus Map Project | Bus and van routes and some stops | GitHub repo for files; Bus Map Project has no export |
| [Greater Beirut LST dataset](https://data.mendeley.com/datasets/rmygt6vk8f/1) (Mendeley); Badaro-Saliba et al. 2021 | Land surface temperature against urban form | Mendeley; for heat as a stressor; shade can be computed from the building heights here |
| CAS LFHLCS 2018–19 | 4% of residents report a disability (national, via [UNICEF](https://www.unicef.org/lebanon/media/8341/file/Lebanon%20Situational%20Analysis%20report%20EN%20.pdf)) | Governorate tables in the CAS report or the [ILO study](https://www.ilo.org/publications/living-disabilities-lebanon); not found yet |
| UNOPS RFQ/2025/55755, *Mobility and Accessibility Enhancement for Streets in Beirut* (Geitawi, "Beirut Mobility Trail", Damascus, Cola), Jan 2025 | A bill of quantities would give local unit costs for sidewalks, ramps, crossings | Vendor login on UNGM; or ask UNOPS or the municipality |

HeiGIT's [Lebanon accessibility indicators](https://data.humdata.org/dataset/lebanon-accessibility-indicators)
(HDX, 2026) are car isochrones to schools and hospitals, so they were not downloaded.

## Not found

- Any open sidewalk inventory (width, kerb height, ramps, obstructions) for the corridor.
- A walking mode share for Beirut from a travel survey. Secondary sources say walking is
  about half of short trips and half of trips in Greater Beirut are under 5 km; neither
  is a survey figure.
- Point locations of pedestrian crashes.
- Local unit costs for ramps, raised crossings, sidewalk works or shade trees.
- Mapillary coverage on the corridor (the API needs a token; not checked).

These still need fieldwork or a request: the sidewalk and crossing audit, pedestrian
counts at corridor screenlines, and kerb heights and widths from the AUB point clouds.
