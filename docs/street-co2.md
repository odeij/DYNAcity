# Street CO2: what closing a street to cars removes, net of detours

`dynacity street-co2` (`src/dynacity/emissions.py`) estimates the tailpipe CO2 on one street from the
Tari'ak speeds and OSM roads already in the traffic model, and how much of it a closure removes once the
displaced cars have driven round. It covers both scenarios in
[armenia-street-closure-impacts.md](armenia-street-closure-impacts.md): pedestrian-only and EV-only.

```sh
dynacity street-co2 --traffic C:/private/dynacity-data/traffic/beirut-traffic.json \
  --street Armenia --street Arménie \
  --corridor C:/private/dynacity-data/corridor/masar-akhdar.geojson \
  --count-vph 292 --count-hour 8 --through-share 0.5 \
  [--scenario ev-only --ev-share 0.01 --charging generator|edl|solar|<g/kWh>] \
  --output C:/private/dynacity-artifacts/co2/armenia.json
```

## How it works

**1. CO2 per vehicle-km at each road's Tari'ak speed.** The model uses the COPERT
average-speed energy curves from the EMEP/EEA guidebook (2023, update 2026). These are
chapter 1.A.3.b.i-iv, Appendix 4, the hot-emission curves for medium passenger cars:

MJ/km = (αv² + βv + γ + δ/v) / (εv² + ζv + η) × (1 − RF)

- **Petrol and diesel cars:** energy use is turned into CO2 with 3.169 kg CO2 per kg of
  fuel and calorific values of 43.774 MJ/kg (petrol) and 42.695 MJ/kg (diesel), from the
  same chapter. That gives 72.4 g/MJ for petrol and 74.2 g/MJ for diesel.
- **Electric cars:** CO2 comes from what charges them:
  - neighbourhood generator: 719 g/kWh (3.7 kWh per litre, the assumption of Baayoun et
    al. 2019);
  - EDL grid: 390 g/kWh (Ember, 2024, which leaves out most private generation);
  - solar: 0 g/kWh.
- **Source files:** both downloads, with hashes, are in
  `C:\private\dynacity-data\web-sources-20261111\emissions\`.

**2. The fleet (`LEBANON_FLEET`) is Lebanon's registered passenger cars by model year.**
It comes from the Ministry of Interior's 2012 registry, as published in MoE/UNDP/GEF
(2015), *National GHG Inventory Report and Mitigation Analysis for the Transport Sector*,
Figure 2. The values were read from the rendered page:

| Model year | <1980 | 1981–85 | 1986–90 | 1991–95 | 1996–2000 | 2001–05 | 2006–12 |
|---|---|---|---|---|---|---|---|
| Share of cars | 15.7% | 9.6% | 12.6% | 11.6% | 15.3% | 19.6% | 15.5% |

How the fleet is built:
- **Model years to COPERT steps.** Each model year takes the Euro step in force in the EU
  that year: ECE 15/00-01 up to 1980, 15/02-03 from 1981 to 1984, 15/04 from 1985 to
  1992, then Euro 1 (1993–96), Euro 2 (1997–2000), Euro 3 (2001–05) and Euro 4 (2006
  onwards). A five-year bin is split by its years. Cars from Japan or the US are treated as
  meeting the EU limits of their year.
- **All petrol.** Law 341/2001 and Decree 7858/2002 banned diesel private and public cars
  from 15 June 2002. Eurostat's ENP-South stock (`enps_road_eqs_car`) also lists all 1.96
  million cars of 2022 as petrol.

Limits of this fleet:
- **It is from 2012.** That matches the Tari'ak years (2014–2019), but is older than
  today's fleet.
- **No newer age breakdown is published.** Lebanon's 2024 Biennial Transparency Report
  says there is no disaggregated data on hybrids or EVs.
- **Catalysts.** The same report's Table 6 classes 44% of cars in 2011 as non-catalyst,
  because many owners remove the catalyst (Waked & Afif's survey of 3,000 cars). That
  changes CO, NOx and VOC, not CO2, so it is left out here.
- **Cars only.** Motorcycles (5.3% of registered vehicles in 2012), light vans and trucks
  (9.7%) and buses are left out. Their on-street share on the corridor is not known.

Pass `--fleet` to use another mix. The fleet changes the absolute tonnes much more than
the percentages, because the street and the detour roads share it.

The source files are in `C:\private\dynacity-data\web-sources-20261111\fleet\`, with
`sources.json`.

At Beirut speeds the fleet gives:

| Speed | 5 km/h | 10 | 15 | 20 | 30 | 50 |
|---|---|---|---|---|---|---|
| Lebanese cars (2012 registry), g CO2/km | 464 | 404 | 319 | 271 | 215 | 167 |
| Electric car on a generator, g/km | 220 | 159 | 132 | 118 | 108 | 111 |
| Electric car on EDL, g/km | 119 | 86 | 72 | 64 | 59 | 61 |

**3. Volumes on the street come from `traffic.background_flow`.** Armenia Street is
tertiary, a class with no count, so the model assumes 60% of its capacity. That is about
600–900 vehicles per hour per direction at peak, against Haddad's 2023 count of about 300.
`--count-vph` keeps the hourly shape and rescales it to a measured count. Other roads keep
the model's volumes.

**4. The closure** is computed in these steps:
- **Which roads close:** the street's roads within the corridor buffer.
- **What the street emitted:** its baseline CO2.
- **Which cars detour:** the `--through-share` of the street's cars drive the quickest way
  round, at that hour's Tari'ak speeds and respecting OSM one-ways and turn bans.
  - The detour runs from the roads that lead into one end of the street to the roads that
    leave the other end.
  - Where an end is a dead end or fed only by a one-way street, it starts up to 4
    junctions further back.
  - The remaining cars start or end on the street and are taken to park at its edge.
- **What the detour adds:** the detouring cars' own CO2, plus the extra CO2 of the
  traffic already on those roads as the added volume slows it down. Both are computed on
  the BPR curve in `traffic.py`.
- **Evaporation:** each scenario is run with 0%, 11% and 25% of the displaced trips not
  made at all (Cairns, Goodwin et al.).
- **EV-only:** the electric share of the cars stays on the street, now running faster,
  and only the rest detour. The command also reports the change as that share grows
  (`ev_share_curve`).

The result for each scenario is:
- net change = CO2 the admitted cars emit + CO2 the detour adds − the street's baseline CO2;
- in kg a day, in t a year (365 typical days), and as a % of the street's own CO2.

It takes under a second per run.

## Armenia Street (1.3 km in the corridor buffer, scaled to 292 vehicles/h per direction at 08:00)

The street's own traffic emits about **3.7 t CO2 a day, or 1,360 t a year**. Net change
after closing it to cars, as a % of that:

| Share of cars driving the whole street | 0% of trips gone | 11% gone | 25% gone |
|---|---|---|---|
| 10% | −77 | −80 | −83 |
| 20% | −54 | −59 | −66 |
| 30% | −31 | −39 | −48 |
| 40% | −7 | −18 | −31 |
| 50% | +17 | +3 | −13 |
| 75% | +78 | +58 | +32 |
| 100% | +144 | +115 | +78 |

**Detour length.** The detours are long, 2.9–3.4 km for 1.2 km of street. They go out over
Charles Helou and the port interchange, because the side streets are one-way or
roundabout.

**Where the extra CO2 comes from.** Slowing the traffic already on those roads accounts for
about 8% of the added CO2; the rest is distance.

**Break-even.** The closure lowers net CO2 only if **fewer than about 42–57% of the
street's cars are through traffic**. It is likely that most of Armenia Street's traffic is
going to Mar Mikhael rather than through it: residents, valet parking for the bars, the
night peaks in Tari'ak. That is not measured. **The share of through traffic is the
number to measure**, for example by number-plate matching at both ends for an hour.

**EV-only**, with half the cars as through traffic, 11% of trips gone and generator
charging:

| Electric share of cars | Net change in CO2 |
|---|---|
| 1% (today) | +3% |
| 10% | −3% |
| 25% | −12% |
| 50% | −27% |
| 100% | −57% (−76% on the EDL grid, −100% on solar) |

At today's electric share, EV-only acts as a closure, with the same detours.

## On the map: CO2 removed if pedestrianised, and taking a lane

The viewer has a green layer, and the street planner shows two figures for the selected
section. To find them, open the **Traffic** panel, go to **Street interventions**, and
look under **CO₂ removed if pedestrianised**. Both come from `emissions.road_co2`, sent
with the roads as `traffic.co2` (`viewer_co2.js`).

**Unlike `street-co2`, cars do not detour here: they vanish.** That is the CO2 the street
itself stops emitting, the upper end of what a closure saves.

### Pedestrian-only

- **What is counted.** Each road's own traffic for a year (365 typical days): model
  volumes × the fleet's CO2 per km at the road's Tari'ak speed for each hour.
- **How it is drawn.** One green, light to dark, by tonnes a year per km of road. The
  bands are under 500, 500–1,000, 1,000–2,000, 2,000–4,000 and 4,000 or more.
  - Lines also widen with the band, so colour is never the only cue.
  - Each line sits on a white casing, so the ramp reads the same on the basemap, on
    asphalt and at night. It passes the ordinal checks against white.
- **What the planner shows.** The selected section's tonnes, and the total for every
  section of the same named street.

### Give one lane each way to pavements

This is the planner's existing lane button. Its figure is the % change in that section's
own CO2, computed hour by hour:

- **Capacity:** each direction keeps (n − 1)/n of its capacity.
- **Cars that no longer fit:** the cars above the new capacity are dropped, with no
  detour.
- **Cars that remain:** they slow along the BPR curve
  (time × (1 + 0.15 (V/C)⁴)), which raises their CO2 per km.
- **Net effect:**
  - On busy two-lane roads the cut is about 15–32%.
  - On three- or four-lane roads below capacity it is about +3%. No car is pushed off
    there, and the slower ones emit more.
- **One-lane roads** show "No spare lane", as the planner does.

### What the whole plan saves

Whenever a street is changed, a badge under the lens tabs gives the plan's total. The
planner lists it by street and offers it as a CSV (one row per section, to a tenth of a
tonne, with a total row). The total is the exact sum of the same per-road figures:

- **Pedestrianised sections:** their full CO2. These come from the planner's
  **Pedestrianise** button or the **Make car-free** tool.
- **Sections that gave one lane each way to pavements:** their lane change.

Some things are never counted:
- **Highways.** Motorways, trunk roads and their ramps cannot be pedestrianised, and
  carry no green.
- **Speed limits.**

### Caveats

- **Volumes are the model's.** Armenia Street shows about 2,700 t a year rather than the
  1,360 t from Haddad's count, because the model puts uncounted tertiary streets at 60%
  of capacity at 09:00. The planner flags sections of an uncounted class.
- **What is left out.** CH4, N2O, cold starts, air conditioning, motorcycles, vans and
  buses, as in the `street-co2` command.

## Limits

- **What it counts.** Only tailpipe (or charging) CO2 from hot running cars. Left out:
  - cold starts;
  - air conditioning, which is outside COPERT's electric-car figures;
  - motorcycles, vans and buses;
  - non-exhaust particles;
  - life-cycle emissions.
- **How traffic is routed.**
  - Each direction's detour is the single quickest route, with no assignment over several
    routes.
  - Cars on the street are all-or-nothing through traffic, set by one share.
  - Detours that start upstream also count roads the cars drove anyway.
  - Evaporated trips are taken as not made by car at all.
- **The data behind it.**
  - Speeds are Tari'ak 2014–2019, before the crisis.
  - Volumes on other roads are the model's (CDR 2016–17 counts by class, or assumed
    shares of capacity).
  - A year is 365 weekday-shaped days.
- **What it is for.** Comparing options on the same street, not a CO2 inventory.

## Which streets to pedestrianise first (viewer, 2026-11-12)

The street planner ranks every street that can be pedestrianised (not motorways, trunk roads or
their ramps). The green layer shades each street by its rank, and the top 15 carry their rank number
on the map.

- **A street** is the run of sections sharing one OSM name and lying within 30 m of each other
  (`residents.street_groups`). The two carriageways of a divided street are therefore one street, and
  two unrelated "Street 45"s stay apart. Unnamed sections are shaded at the lowest band and not ranked.
- **Residents** come from Meta/CIESIN HRSL 2020, the general-population 30 m raster
  (`C:\private\dynacity-data\web-sources-20261110\pedestrian\population\lbn_general_2020_geotiff.zip`).
  A cell counts for a street when its centre is within 100 m of any section, and is counted once.
  Density is residents ÷ the area of that 100 m band, in hectares. Pass the zip, or the tif inside it,
  with `serve --street-population`; without it the page ranks by tonnes only.
- **The rankings:**
  - **Priority** (the default): tonnes a year × (residents per ha ÷ the median street's)^k, where
    k is 1, 2 (the default) or 3 (some / strong / very strong).
  - **CO₂ removed:** tonnes a year for the whole street.
  - **Residents:** residents per ha; streets under 100 m go last, because their band is nearly a circle.
- **Close** in the list pedestrianises every section of the street in one change.

The tonnes are the street's own traffic, taken to vanish (no detours), as for the green layer. On a
through route most cars would drive round instead (see the Armenia Street break-even above), so the
ranking favours busy secondary roads more than a detour-aware estimate would.

On the corridor (1,426 roads, 368 streets), median 356 residents per ha, Priority with k = 2:

| # | Street | Class | t CO₂ a year | Residents per ha |
|---|---|---|---|---|
| 1 | Street 92 | secondary | 1,114 | 587 |
| 2 | Joseph Chader | secondary | 2,542 | 353 |
| 3 | Street 1 | secondary | 1,994 | 366 |
| 4 | Hôpital Orthodoxe | tertiary | 959 | 470 |
| 5 | Rue Ahmad Al Asaad | tertiary | 830 | 486 |
| 8 | Armenia Street | tertiary | 2,729 | 250 |
