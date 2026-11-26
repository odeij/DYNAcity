# Armenia Street, pedestrian-only or EV-only: environmental effects (11 November 2026)

A literature review on what would happen to the environment if one street on the Al Masar
al Akhdar corridor ([green-corridor.md](green-corridor.md)) were closed to cars, either
completely (pedestrian-only) or to everything except electric vehicles (EV-only), in the
short and the long term. The street's own traffic comes from Tari'ak and the counts in
[corridor-data-sources.md](corridor-data-sources.md). Beirut walking data is in
[pedestrian-data-sources.md](pedestrian-data-sources.md).

**Why Armenia Street.** The user did not name a street. Armenia Street (Rue d'Arménie,
Mar Mikhael) is taken here because:
- it is the corridor's most observed ordinary street in Tari'ak;
- it is the only one with recent manual counts;
- it is the street that Sevtsuk et al. (2024) and the halted 2023 Mar Mikhael Piazza
  already study.

The findings carry over to any two-lane local street on the corridor. They do not carry
over to Charles Helou or Corniche Pierre Gemayel. Closing those would be a through-arterial
closure, which is the case where the evidence turns negative (see Displacement).

**How sure each source is.**
- **V**: the number was read in the source.
- **S**: from an abstract or secondary report; check it before citing.
- **D**: derived here.

Several popular figures have no primary source and are marked as such.

## The street today

### Tari'ak speeds, 2015–2019

The figures come from 7,288 probe readings on 11 OSM ways, about 1.3 km within 250 m of
the corridor line. The values are medians of the raw point readings, so they run lower
than the per-road hourly medians in `beirut-traffic.json`.

| | Weekday | Weekend (Sat–Sun) |
|---|---|---|
| 07:00 | 9.4 km/h (208 readings) | 25.2 km/h |
| 09:00 | 10.2 | 22.2 |
| 17:00 | 8.8 (310) | 21.3 |
| 19:00–20:00 | 16.3–16.8 | 18.7–19.1 |
| 23:00 | 11.3 | **7.7** |
| 00:00–01:00 | 20.4–24.0 | **8.8–9.1** |

- The median of all readings is 15.0 km/h. By year: 13.1 (2015), 16.9, 11.4, 15.2,
  20.9 (2019). The 2019 figure rests on only 344 readings.
- Evenings 18:00–24:00 by day: Friday 11.0 km/h, Saturday 13.9, Tuesday 16.4.
- The street is congested at both weekday peaks and, separately, on weekend nights. The
  night congestion is nightlife traffic and valet parking. That pattern matters for both
  scenarios: what fills the street on weekend nights is people, not through-traffic.
- The road model has free-flow speed (the fastest hourly median) at 29.8 km/h. Its slowest
  hour is 18:00, at 15.7 km/h.

### Volume and emissions (derived)

Haddad (2024) counted 307 cars westbound and 277 eastbound at the AM peak, and 292 and 249
at the PM peak.

**Daily traffic and distance driven [D].** The AM peak hour is 6.71% of daily trips (Anas
et al. 2017, Greater Beirut). On that basis Armenia Street carries roughly **8,700 vehicles
a day** in both directions, or about **11,000 vehicle-km a day** over 1.3 km. The 6.71%
share is a Greater Beirut average, and the counts are from about 2023, so treat this as
±30%.

**Tailpipe CO2 [D].** The fleet averages about 19 years old and is 87.6% gasoline
(Baayoun et al. 2019, V). At 9–15 km/h stop-go, cars emit about 200–300 g/km. The street's
own traffic therefore emits about **2–3 t CO2 a day, or 0.8–1.2 kt a year**.
- This is the amount closing the street could remove at most.
- What is actually removed is only the share of traffic that disappears rather than
  detours (see Displacement).
- At the scale of one street, the climate effect is small in either scenario. The local
  effects (air quality at the kerb, noise, heat, safety, space) are what matter.

## Beirut context that changes the international numbers

**Generators: the background a street closure cannot touch.**
- Beirut has about 9,300–9,400 neighbourhood diesel generators, burning about 747 t of
  fuel a day pre-crisis (Al Aawar et al. 2021, V; LCEC via The National 2026, V).
- Nationally they emitted 6.9–15.7 times the NOx of light-duty vehicles in 2010–2012
  (Baayoun et al. 2019, V).
- Generators alone add about 6–7.5 µg/m³ of PM2.5 at street level (modelled; Al Aawar et
  al. 2021, V).
- In 2022–23, diesel, mainly generators, was the main PAH-linked PM2.5 source at all
  three Beirut sites, at 42–56%. Its share at AUB doubled after 2017 (Al Hallak et al.
  2024, *PLoS ONE*, S).
- After 2019, generators ran 15–20 hours a day instead of about 3 (S). Generator share of
  electricity supply rose from 23% (2018) to 51.5% (2023) (LCEC, V).

**Baseline concentrations.**
- NO2 is well above the WHO guideline: a mean of 53 µg/m³ in 2010, with 93% of residents
  above 40 µg/m³ (Badaro-Saliba et al. 2014, V abstract), and 48.7 µg/m³ in 2018–19
  (non-validated).
- PM2.5 is about 14–23 µg/m³ (Al Hallak et al. 2024).
- Nothing is measured on the corridor itself. The national monitoring network largely
  stopped in 2019.

**Noise.**
- Hamra and Bliss Street intersections measured 62–75 dBA by day (Fooladi 2012, V).
- Residents name motorcycles, traffic and horns as the main sources.
- There are no dB measurements on Armenia Street, where the conflict is about nightlife
  (the governor ordered rooftop venues in Mar Mikhael and Gemmayzeh to stop music in
  January 2023).

**Heat.**
- At night, dense high-rise zones are more than 2 °C warmer than pervious ones
  (Badaro-Saliba et al. 2021, S).
- Green space is "less than 1 m² per inhabitant" in Mar Mikhael (Beirut Urban Lab
  snapshot, V). The often-quoted 0.8 m² has no primary source.

**Transport.**
- Cars make 70–80% of motorised trips in Greater Beirut (World Bank PAD 2018, V; Sevtsuk
  2023, V).
- There is no formal transit on the corridor. The World Bank BRT was approved in 2018 but
  never started (S).
- People leaving the car have few alternatives besides walking and informal vans.

**Electric vehicles.**
- Battery EVs were 66 of 1,470 new cars in October 2025, about 4.5% (BLOMInvest, V).
- The EV stock is a negligible share of a fleet of about 1.5–2 million. Two-wheelers
  number over 1.5 million, most unregistered (S).
- Battery EVs are exempt from import duty; hybrids get 80% off (S; rates differ between
  sources).
- There is no official count of charging points; a dozen or so are public (S).

## Scenario A: pedestrian-only

### Short term (first 1–3 years)

**Air on the street.** Traffic-specific pollutants fall sharply at the kerb:

| Scheme | Result | Source |
|---|---|---|
| Barcelona, Sant Antoni superblock | NO2 −25%, PM10 −17% | Pérez et al. 2025, *BMC Public Health* 25:634, DOI 10.1186/s12889-025-21835-z, V |
| Istanbul Historic Peninsula, ~295 streets pedestrianised from 2010 | NO2 −42% from a baseline of about 86 µg/m³; SO2 −80% | Köse, Karaca & Mangır 2015, EMBARQ/WRI Turkey, V |
| Times Square, NYC | NO2 −41%, NO −63%; PM2.5 barely changed | NYC Health NYCCAS, V |
| Islington LTNs, London (controlled design) | NO2 −5.7% inside | Yang et al. 2022, *Transp. Res. D* 113:103536, DOI 10.1016/j.trd.2022.103536, S |

- Istanbul is the closest analogue to Beirut: a Mediterranean climate, an old fleet,
  minibuses, and similar starting levels.
- Expect roughly **−25% to −40% NO2 on the street**, and more for black carbon near the
  kerb.
- Single-monitor designs show the largest falls; controlled designs show smaller ones.
- **PM2.5 will move little.** Generators, dust and regional sources dominate it. Times
  Square saw the same thing.

**Noise.**
- Barcelona's pedestrianised green axes fell 3.1 dB Lden: −4.7 dB by day but only −1.2 dB
  in the evening (Nello-Deakin & Delclòs-Alió 2026, *Cities & Health*, DOI
  10.1080/23748834.2026.2616563, S).
- **On weekend afternoons and evenings, noise went back to pre-scheme levels**, because
  leisure activity filled the space.
- Armenia Street's worst traffic hours are weekend nights (table above). That suggests
  the same outcome there: quieter weekdays and no gain, or worse conflict, on Friday and
  Saturday nights unless venues are managed.
- Strand–Aldwych in London: significant falls in NOx and noise on the closed street, and
  a slight rise on the road that took the traffic (van Soesbergen & Mulligan 2024, *Urban
  Climate*, DOI 10.1016/j.uclim.2024.102231, S).

**Displacement: the main risk.**
- *Cairns, Goodwin et al.* (1998; 2002, *Proc. ICE Municipal Engineer* 151:13–22): about
  70 capacity-reduction cases. Traffic on the treated road fell 41% on average. Less than
  half of it reappeared elsewhere. The overall reduction was a mean of 25% and a median of
  about 14–16%, and 7 cases rose (S, via secondary summary).
- *Thomas & Aldred 2024* (*Case Studies on Transport Policy* 15:101124): 46 London LTNs.
  Boundary roads changed +0.7% on average, but 53% of them rose (S).
- *Bou Sleiman 2023* (CEPREMAP working paper, Paris riverbank closure): ring-road
  congestion probability rose about 15%, and net population-weighted exposure rose. The
  extra burden fell on lower-income areas (S).
- What decides it: displacement is near zero where parallel streets have spare capacity
  and the closure is part of a wider plan. It is negative where a through-route is cut in
  a saturated network.

On the corridor:
- The parallels for Armenia Street are Gouraud, Pasteur and Charles Helou.
- Tari'ak has Charles Helou at 45 km/h and Corniche Pierre Gemayel at 38 km/h at 17:00,
  so there is some spare speed. Gouraud is not in the 250 m buffer.
- Use **11–25% traffic evaporation** as a sensitivity range, not a fixed assumption.
- With a car share of 70–80% and no transit, Beirut probably sits at the low end.

**Local precedent.**
- The Mar Mikhael Piazza / "Green Spine" was a project of the Beirut Urban Lab and the
  municipality at the Gemmayzeh–Armenia–Pasteur junction. It was billed as phase 1 of an
  Achrafieh-to-port green corridor.
- Work began in March 2023 and was **halted in June 2023** after objections about
  congestion, lost parking and terraces taking over the widened sidewalks (LBCI, V;
  L'Orient Today, S).
- Downtown's securitised car-free zone around Nejmeh Square emptied and was reopened (S).
- Gating a street is not the same as making it walkable.

### Long term (5–20+ years)

**Persistence depends on mode shift.**
- In Waltham Forest, car ownership in the scheme area fell, and the effect grew at every
  survey wave (Aldred, Goodman et al., *Findings*, S).
- Barcelona's mobility-plan health assessment found that the benefit came from people
  driving less, not from the redesign alone (Velásquez et al., *Health & Place*, S):
  - without less car use: NO2 −5.9%, 67 deaths a year avoided;
  - with 25% less car use: NO2 −17.6%, 199 deaths a year avoided.
- One street will not change mode share. A connected network of walkable streets plus
  transit could.

**Health.**
- If built in full, Barcelona's superblock plan would avoid about 667 premature deaths a
  year (95% CI 235–1,098) (Mueller et al. 2020, *Environment International* 134:105132,
  modelled, S). Of these:
  - 291 are from NO2;
  - 163 from noise;
  - 117 from heat;
  - the rest from green space and physical activity.
- Over half the benefit is outside air quality.
- A single street has no measurable mortality effect. Its value is as a link in a
  network.

**Heat and stormwater come from what replaces the asphalt, not from removing cars.**

| Measure | Effect | Source |
|---|---|---|
| 30% tree cover, European cities | −0.4 °C on average, up to −1.3 °C | Iungman et al. 2023, *Lancet* 401:577, DOI 10.1016/S0140-6736(22)02585-5, S |
| Street trees, Cairo | PET −5 to −6 °C in the afternoon | DOI 10.1007/s43621-024-00247-w, S |
| Vegetation on Beirut sidewalks | PET −3.8 °C (modelled) | AUB ENVI-met thesis, S |
| Water, Beirut (Dora) | Air temperature up to −5 °C (modelled) | Fahed et al. 2020, *Sustainable Cities and Society*, S |

- No street-scale before/after study of stormwater or permeable paving was found.
- In summer, shade is what makes a Beirut street walkable at all.

**Economy and society.**
- Effects on local retail are neutral to positive (Volker & Handy 2021, *Transport
  Reviews* 41:401, a review of 23 studies, S).
- The most likely harmful long-term effect is **social, not environmental**:
  - Mar Mikhael is already gentrifying through rent law and ownership (Fawaz, Krijnen &
    El Samad 2018, *City* 22(3):358; verify the DOI, as two versions were seen).
  - 52% of households there are tenants, and about 41% of residents hold old-rent
    contracts (Beirut Urban Lab snapshot 2021, V).
  - Green streets have pushed up rents elsewhere (Anguelovski et al. 2018, *Urban
    Geography*, S).
- **Walking demand would grow strongly.** Sevtsuk et al. (2024, *Cities* 149:104927, DOI
  10.1016/j.cities.2024.104927) modelled the area with counts at 90 locations:
  - About +60% pedestrians on Gouraud and Armenia with tactical measures (30 km/h,
    crossings).
  - Over 2,000 extra pedestrians an hour on Armenia Street in front of Mar Mikhael
    station, if Charles Helou becomes a boulevard with a station park (Community Streets
    report 2023, V).

## Scenario B: EV-only

**In Beirut today, EV-only works as a closure.**
- EVs are a tiny share of the fleet, so an EV-only rule would turn away nearly all of
  Armenia Street's 8,700 vehicles a day.
- In the short term it therefore acts like pedestrianisation for traffic and displacement.
- But the street keeps carriageway, parking and kerbs. It gets none of the space, shade or
  greening, and it keeps the enforcement problem of a street open to some cars.
- As the EV share grows over 10–20 years, traffic returns. The long-term outcome is a
  street with similar volumes, quieter only at low speed, and dirtier than its exhaust
  suggests.

**Air.**
- Oxford's zero-emission zone pilot (from 2022) cut traffic in the zone by about 28%.
  NO2 on its streets fell 12–18%, against 8% city-wide (Oxfordshire County Council 2024,
  V). Most of that came from fewer vehicles, with electric buses and LTNs running at the
  same time.
- London's 2019 ULEZ cut London-wide NO2 by less than 3% in a causal study (Ma, Graham &
  Stettler 2021, *ERL* 16:124001, DOI 10.1088/1748-9326/ac30c1, V).
- **Non-exhaust particles stay.**
  - Tyre, road and brake wear and resuspension are already 60% of road-traffic PM2.5 and
    73% of PM10 (AQEG 2019, S).
  - A light EV emits 11–13% less PM2.5 than an ICE car. A heavy long-range EV emits 3–8%
    more (OECD 2020, S).
  - Overall change in traffic PM is "modest" (Beddows & Harrison 2021, *Atmos. Env.*
    244:117886, DOI 10.1016/j.atmosenv.2020.117886, S). EV PM10 is higher than ICE on
    all road types without regenerative braking (Liu et al. 2021, *J. Haz. Mat.* 420:126626,
    S).
- Oslo, with a very high EV share, still names road wear as its largest PM10 source.

**Noise.**
- EVs are 4–5 dB quieter at 10–15 km/h. The difference is not significant at 30 km/h.
  A 100% EV fleet lowers noise by only 0.6 dB at 30 km/h (Danish Road Directorate 2015,
  V).
- Above about 20 km/h, tyre noise dominates (Empa; Forum Acusticum 2025, S).
- EU and UNECE rules (UN R138) require an alert sound of at least 50 dB(A) at 10 km/h and
  56 dB(A) at 20 km/h. This gives back much of the low-speed gain.
- At Armenia Street's 9–20 km/h, expect **about 1–3 dB**. Pedestrianisation removes the
  traffic noise source altogether.
- Motorcycles are the noise source Beirut residents name most. An EV-only rule removes
  them only if it is enforced on two-wheelers.

**CO2, and why Beirut is different.**
- EVs beat petrol cars wherever electricity is below about 700–1,100 gCO2/kWh, depending
  on how efficient the two cars are (Knobloch et al. 2020, *Nature Sustainability* 3:437,
  DOI 10.1038/s41893-020-0488-7, V).
- On a 692 g/kWh oil-and-gas grid the EV is about 25% better; parity comes at 991 g/kWh
  (Alghamdi 2026, *WEVJ* 17:415, DOI 10.3390/wevj17080415, V).
- Lebanon's official grid series (Ember) shows 390 g/kWh in 2024. But it covers EDL and
  solar, not the generators that supply about half of Beirut's electricity.

What a Beirut charge actually emits [D]:

| Charged from | gCO2/kWh | EV gCO2/km |
|---|---|---|
| Neighbourhood diesel generator | ~720–900 (2.68 kg/L ÷ 3.0–3.7 kWh/L) | 140–180 |
| EDL oil-fired supply | ~650, before network losses (~40%) | ~130 |
| Rooftop solar | — | ~10 |
| *Old gasoline car, for comparison* | | *200–230; more in stop-go* |

- **Generator charging gives a modest CO2 cut; solar charging gives a large one.**
- Mansour & Haddad (2017, *Energy Policy* 107:167, DOI 10.1016/j.enpol.2017.04.031, S)
  conclude that EVs pay off in Lebanon only with clean power.
- **Air pollution moves, it is not removed.** Elsewhere, EVs gain partly because power
  plants are far from people. In Beirut the "power plant" is a generator in the same
  street, at street level or on a roof (Ji et al. 2012; Tessum et al. 2014 on why this
  matters, S). An EV charged in Mar Mikhael at night moves NOx and PM from the tailpipe to
  the generator on the next block.

**Long term.**
- EV-only keeps congestion, crash exposure, parking demand and the street as a barrier.
- Each extra 1,000 lb of vehicle weight raises the risk of killing others by about 47%
  (Anderson & Auffhammer 2014, *Rev. Econ. Stud.* 81:535, S). But battery EVs were no
  more likely than ICE cars to hit pedestrians in British data (Wadud 2025, S).
- Electrification alone does not reach climate targets without less car use (Milovanoff
  et al. 2020, *Nature Climate Change* 10:1102, DOI 10.1038/s41558-020-00921-7, S).
- Battery production adds about 61–106 kgCO2e per kWh, about 4–6 t for a 60 kWh pack
  (IVL 2019, S).
- **Equity.** With EVs at 4.5% of new sales in a crisis economy, an EV-only street admits
  the wealthy. It shuts out the service taxis, vans and motorcycles that serve Karantina
  and Bourj Hammoud (ICCT 2023 on zero-emission zones and equity, S).

## Side by side

| Effect on the street | Pedestrian-only | EV-only (Beirut 2026) | EV-only, long term (high EV share) |
|---|---|---|---|
| Traffic on the street | ~−100% | ~−95% (few EVs) | returns towards today |
| NO2, black carbon at the kerb | −25 to −40% (S/V) | similar while traffic is filtered | exhaust gone; volumes back |
| PM2.5 / PM10 | small fall; generators and dust dominate | small fall | about unchanged (non-exhaust) |
| Noise | −3 to −5 dB by day; little gain on weekend nights | −1 to −3 dB at ≤20 km/h; AVAS | same |
| CO2 | street's 0.8–1.2 kt/yr, minus detours, × evaporation | same while filtered | −20 to −40% per km on generator or EDL power; large on solar |
| Heat, stormwater | only if trees, shade and de-paving go in | none | none |
| Displacement to Gouraud, Pasteur, Charles Helou | the main risk; 11–25% evaporates | same | small |
| Social | gentrification, nightlife conflict | favours EV owners; excludes service taxis and vans | same |

**Bottom line.**
- Pedestrianisation is the stronger environmental option, provided it comes with:
  - shade trees and permeable paving;
  - management of venues and weekend-night noise;
  - measures for the displaced traffic;
  - protection for old-rent tenants.
- EV-only gives a little of the air and noise benefit and none of the space, heat or
  health benefit. In Beirut it adds the generator problem. It fits best as an access rule
  inside a pedestrian street, for example EV deliveries and residents only, not as an
  alternative to one.

## What DynaCITY can test

**CO2 is now built in:** `dynacity street-co2` ([street-co2.md](street-co2.md)). For
Armenia Street, a closure lowers net CO2 only if fewer than about 42–57% of its cars are
through traffic.

- **Displacement.**
  - Run `dynacity run-plan --corridor` with `close_streets: ["Armenia Street", "Rue de
    l'Arménie"]`.
  - Run it at 08:00, 17:00 and a weekend 23:00, against the paired baseline.
  - Read off speeds and cars on Gouraud, Pasteur, Charles Helou and Pierre Gemayel.
  - SUMO has no evaporation, so all traffic detours. That is the upper bound; scale it by
    0.75–0.89 for the 11–25% range.
- **Emissions per road.** SUMO's HBEFA emission classes give NOx, PM and CO2 per road for
  baseline and closure. The EV-only case is the same run with an EV vehicle class at a
  chosen fleet share, plus non-exhaust factors from OECD 2020 and Liu et al. 2021 (SUMO
  covers exhaust only).
- **Charging-source scenarios.** Generator, EDL and solar, using the table above.
- **Pedestrian flow.** Sevtsuk et al.'s counts and UNA model are the calibration source
  (ask the authors for the network).

## Gaps

- **Measurements on the corridor.** There are no NO2, PM or dB measurements on the
  corridor. A before/after campaign with passive NO2 tubes (as in Istanbul) on Armenia,
  Gouraud and Pasteur would be cheap and would be the first such study in an Arab city.
  None was found.
- **Electricity emission factors.** No official Lebanese grid or generator factor exists;
  the values above are derived.
- **Traffic.** Tari'ak covers 2015–2019, before the 2019 crisis and the fuel-subsidy
  removal, so today's volumes may be lower. No post-2023 counts exist.
- **Precedents.** There is no evaluation of Beirut's car-free days (Hamra, Gemmayzeh,
  Armenia Street in May 2015) or of the post-blast reconstruction of Gemmayzeh.
- **Unconfirmed figures.** Several figures could not be traced to a primary source: the
  0.8 m² of green space per person, Pontevedra's −70% CO2, Ljubljana's −70% black carbon,
  Cheonggyecheon's −45% traffic, and the Korfali & Massoud 2003 dB values.
