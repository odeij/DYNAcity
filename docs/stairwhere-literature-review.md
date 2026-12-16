# StairWhere: literature review on public stairs (26 November 2026)

StairWhere asks where a new public stair would most improve walking access in steep parts of
Beirut, where two streets can be close on a map but a long walk apart. It extends the corridor
work on adding walking links ([rl-planning-zheng-2023.md](rl-planning-zheng-2023.md),
`dynacity build-access`) to links that climb.

This review was written in a Claude Code session on 26 November 2026, in three answers: is there
a paper on where to put stairs, do public stairs matter, and what numbers exist. It was recovered
from that session's transcript on 16 December 2026. The sources were not re-checked then.

## 1. Is there a paper on where to put stairs?

No paper was found that chooses where to build public stairs to improve walking access. The parts
exist in separate papers but have not been put together. Beirut, with its steep ground between
Achrafieh, Gemmayzeh and Mar Mikhael and public stairways such as Saint Nicolas, could be where
they are.

| Work | What it does | What it adds over the 2023 link-criticality paper |
|---|---|---|
| **Verma & Ukkusuri 2023**, "A link criticality approach for pedestrian network design to promote walking" (npj Urban Sustainability) | Ranks sidewalk and crossing links missing from an existing network. Adding the top-ranked ones raised walking trips by up to 236% | The starting point |
| **"So close, yet so far: A new method for identification of high-impact missing links in pedestrian networks"** (Computers, Environment and Urban Systems, 2025) | Generates candidate links from the network's own shape: places close in a straight line but far apart along the paths, then scores each by its gain in access to destinations | Needs no list of projects in advance. The closest method to a stair search. The full text could not be opened (403), so its authors and whether it accounts for slope are unknown |
| **Huang & Khalil, "Walkability Optimization: Formulations, Algorithms, and a Case Study of Toronto"** (arXiv 2212.05192, [code](https://github.com/khalil-research/walkability)) | Places amenities on existing parking lots across 31 Toronto neighbourhoods to raise WalkScore | Solved exactly (integer program) and greedily, within 0.7% of the exact answer. Adds amenities, not links |
| **"The inclusive 15-minute city: Walkability analysis with sidewalk networks"** (Barcelona) | Sidewalk walking cost includes slope and sidewalk width | With slope included, the best sites for new services moved to the steep north of the city |
| **Oxford study of lift-only entrances on a Hong Kong hillside** | Models route choice on a 3D walking network | People avoid climbs; new vertical connections changed how well the hillside was connected |
| **Medellín, Comuna 13 outdoor escalators** | A real hillside link: a climb of about 35 minutes dropped to about 6 | Shows the scale of gain, but the evidence is promotional, not an independent study |

## 2. Do public stairs matter?

Only on steep ground, but there they can be among the cheapest large gains in walking access. No
study measures their value worldwide; this rests on local studies and city records.

**Where they matter**

- Hilly cities: Lisbon, Porto, Genoa, Naples, Valparaíso, La Paz, Hong Kong, Wellington,
  San Francisco, Seattle and Pittsburgh. Pittsburgh has about 800 sets of public steps, nearly
  two-thirds in low- or moderate-income areas.
- Self-built hillside settlements (Medellín's comunas, Rio's favelas, hillside La Paz), where
  stairs are often the only network because cars cannot get up.
- Hill villages in the Mediterranean, the Andes and the Himalaya.
- About half of the world's land slopes more than 5.5°, and much recent urban growth has been on
  hillsides. No figure was found for how many city dwellers live on steep ground.

**How much they help**

- On flat or gently sloping ground, very little. In Ostrava and Hradec Králové (Czech Republic),
  with stairs treated as barriers, access to a shop within 400 m stayed the same for about 87–88%
  of residents, because people could walk around them.
- Where slopes force roads into long bends, a lot: the Medellín escalators (above).
- The benefit depends heavily on location. In Pittsburgh, one repaired set of steps leads to a bus
  stop used by fewer than one person a day; steps near the Herron busway stop serve a stop with
  about 200 passengers a day. That is the reason to rank candidate sites rather than build
  everywhere.
- They link people to transit. Pittsburgh's own ranking uses nearness to transit and schools, how
  many people walk to work, poverty and car access.

**Drawbacks**

- They leave out wheelchair users, people with strollers and many older people, often those with
  the worst access already. A stair plan should report the gain for people who cannot use stairs
  alongside the gain for everyone, or pair stairs with a ramp or lift.
- Upkeep costs money. Pittsburgh's repairs were criticised for spending on steps almost no one
  uses. Lighting and safety decide whether people use stairs at all.
- They are also public space. In Medellín, the escalators cut through a stairway that was a
  community gathering place.

## 3. The numbers

No study was found that measures walking access before and after a plain public staircase was
built. What exists: usage counts for stairs, escalators and lifts, a few cable-car studies, and
models of what stairs mean for people who cannot use them.

Grades: **A** peer-reviewed study, **B** official counts, **C** anecdote or promotional.

### Do people use hillside links?

| Case | Number | Grade |
|---|---|---|
| Hong Kong Central–Mid-Levels escalator (800 m, 135 m climb, opened 1993) | About 54,000 trips a day (2005), 85,000 (2010), 78,000 (2016), from Transport Department surveys. Cost HK$240M (about US$31M), plus about HK$12.5M a year to maintain (2014) | B |
| Barcelona, about 100 public escalators plus lifts in hillside neighbourhoods | 20.9M escalator uses and 6.8M lift trips in 2025; €18.4M planned for 2025–2027 | B (City Hall) |
| Bilbao, Zurbarán inclined lift | 510 trips a day in its first month | B (trade press; page not opened) |
| Oviedo, La Losa escalators | Up to 8,000 people a day | C |
| Medellín, Comuna 13 escalators (replaced 357 steps, about 130 m climb) | 5,000–7,500 a day, now largely tourists | C |
| Pittsburgh, about 800 sets of city steps | A set repaired for $1.2M leads to bus stops used by fewer than one person a day. Steps to the Herron busway stop lead to a stop with about 202 passengers a day (counts the stop, not the steps) | B (investigative report) |

A well-placed link can carry tens of thousands of trips a day and a badly placed one almost none.

### Measured effects on travel time and access

| Case | Result | Grade |
|---|---|---|
| La Paz–El Alto cable car (Garsous, Suárez-Alemán & Serebrisky, Transport Policy 2019; 2015 survey) | Commutes 22% shorter than by other modes, about 9 minutes a day, worth US$0.58 per commute; lower-income riders gain more | A, cable car |
| Medellín Metrocable (Cerdá et al., American Journal of Epidemiology 2012) | 25 neighbourhoods with the cable car and new public works against 23 matched ones, 2003–2008. Homicides fell 66% more where it was built (as quoted by a later paper, not checked in the original); a later study found 41–49% more than the citywide drop | A, cable car plus a wider programme |
| Medellín escalators, travel time | A 35-minute climb became about 6 minutes; one worker estimated saving 50 minutes a week | C |
| Barcelona, Carmel escalators out of service | Visits to the local health centre fell 40% (the mayor, 2026, no period or method given) | C, but the only number tying a link to a service |
| Ostrava and Hradec Králové, stairs treated as barriers | Shop access within 400 m unchanged for about 87–88% of residents, so about 12–13% affected; smaller over longer distances | A (from a search summary; the paper was blocked) |
| Seattle (Bolten & Caspi, PLoS ONE 2021) | For a powered-wheelchair user who cannot climb steep slopes, the area reachable on foot is about two-thirds of normal. For manual wheelchairs, over 100 disconnected pieces of network, mostly from missing kerb cuts | A, the cost to people who cannot climb |
| Hong Kong escalator, traffic | No clear drop in road congestion (Transport Department before-and-after study); an audit called it a "white elephant" in 1996 | B |

### What the evidence supports

1. **Strong:** hillside links are used heavily when they connect homes to transit or services
   (Hong Kong, Barcelona), and shorter travel on steep slopes has measurable value (22% and about
   9 minutes a day in La Paz, more for poorer riders).
2. **Weak:** there is no rigorous before-and-after study of plain public stairs. The large gains
   come from motorised links that cost tens of millions. Traffic relief should not be promised;
   Hong Kong did not get any.
3. **The gap:** stairs are cheap, their value depends on where they go, and no method exists for
   choosing the site. That is what a Beirut model would add. Every candidate should be reported
   with two gains, for everyone and for people who cannot use stairs: in Seattle and the Czech
   cities, stairs and slopes cut access for 12–33% of the people or areas studied.

## Proposed method for Beirut

1. **Check first.** On the corridor's walking network and the Beirut 001 ground model, count pairs
   of points under about 80 m apart in a straight line whose walking route is three or more times
   longer and that differ in height, weighted by nearby residents. If few exist, stairs are not
   worth pursuing on this corridor.
2. **Candidate stairs.** Those pairs, leaving out any blocked by Beirut 001 building outlines.
   Existing stairs mapped in OSM (`highway=steps`) are the baseline.
3. **Walking time.** Time per metre climbed (a hiking-speed formula or stair-climbing rates), not
   plain distance. Heights from the Beirut 001 ground grid; GLO-30 (about 30 m) is too coarse.
4. **Score and choose.** Score each stair by its gain in walking access to services, as
   `build-access` scores sites; candidate stairs would enter the way `--add-railbed` adds railbed
   pieces. Pick a set within a budget, greedily or exactly as Huang & Khalil do. No RL is needed.
5. **Two numbers.** The gain for everyone and on a step-free network, where a stair adds nothing
   and a ramp or another link may be needed.

Proposed pilot: the slopes from Gemmayzeh and Mar Mikhael toward Achrafieh. A map-based ranking
needs field checks for entrances, slope and land access before any placement is recommended.

## Sources

Where to put stairs:
- [Link criticality (Verma & Ukkusuri 2023)](https://www.nature.com/articles/s42949-023-00114-z)
- [So close, yet so far (2025)](https://www.sciencedirect.com/science/article/abs/pii/S0198971525000432)
- [Walkability Optimization, Toronto](https://arxiv.org/pdf/2212.05192)
- [Inclusive 15-minute city, sidewalk networks](https://www.researchgate.net/publication/366859607_The_inclusive_15-minute_city_Walkability_analysis_with_sidewalk_networks)
- [Oxford, lift-only entrances / Hong Kong hillside route choice](https://ora.ox.ac.uk/objects/uuid:335d4057-3e31-407e-86c0-a58e7b6938ff/files/rgh93h017k)
- [Gridnberg, slope-aware walking in NYC](https://arxiv.org/html/2607.22523v1)
- [Barrier-free routing (Konstanz)](https://kops.uni-konstanz.de/server/api/core/bitstreams/e81efe8f-60bc-4806-8de3-3cccee64b182/content)
- [Rhoads et al. 2023, sidewalk networks](https://michael.szell.net/downloads/rhoads2023snr.pdf)
- [Generative urban modelling for walkable neighbourhoods](https://www.tandfonline.com/doi/full/10.1080/13574809.2025.2517652)
- [Global Designing Cities Initiative, pedestrian networks](https://globaldesigningcities.org/publication/global-street-design-guide/designing-streets-people/designing-for-pedestrians/pedestrian-networks/)

Relevance and drawbacks:
- [Pittsburgh City Steps](https://www.pittsburghpa.gov/Business-Development/Mobility-and-Infrastructure/Plans/City-Steps)
- [Pittsburgh Citywide Steps Assessment 2018](https://www.pittsburghpa.gov/files/assets/city/v/1/domi/documents/23470_pittsburgh_citywide_steps_assessment.pdf)
- [WTAE on little-used repaired steps](https://www.wtae.com/article/step-restoration-project-pittsburghcity-millions-fix-ones-rarely-used/69239672)
- [Street-level barriers in two Czech cities](https://www.sciencedirect.com/science/article/pii/S0264275125005219)
- [Coimbra walking access to transit](https://www.researchgate.net/publication/276353577_Walking_Accessibility_to_Public_Transport_An_Analysis_Based_on_Microdata_and_GIS)
- [Wheelchair-suitable walking networks (AGILE 2025)](https://agile-giss.copernicus.org/articles/6/23/2025/agile-giss-6-23-2025.pdf)
- [Hillside urban expansion](https://www.sciencedirect.com/science/article/abs/pii/S014362282500270X)
- [Geographic constraints and urban growth](https://www.nature.com/articles/s43247-026-03393-3)
- [Mountain population and urbanisation](https://www.mdpi.com/2073-445X/10/3/255)
- [Hilliness and walking](https://www.geospatialhealth.net/gh/article/download/340/318/902)

Usage and measured effects:
- [Central–Mid-Levels escalator](https://en.wikipedia.org/wiki/Central%E2%80%93Mid-Levels_escalator)
- [EMSD, life cycle of the escalator link](https://www.emsd.gov.hk/filemanager/conferencepaper/en/upload/61/cnfrnc-paper-20150705-09-3.pdf)
- [Barcelona escalators and lifts plan (Ara)](https://en.ara.cat/society/emergency-plan-to-combat-breakdowns-in-elevators-and-escalators-in-barcelona_1_5631288.html)
- [Barcelona mountain-neighbourhood links](https://www.barcelona.cat/infobarcelona/en/new-escalators-and-lifts-in-mountain-neighbourhoods-2_1232884.html)
- [Bilbao inclined lift](https://elevatorworld.com/article/compact-guide-rail-system-on-inclined-elevator-in-spain/)
- [Oviedo La Losa escalators](https://elevatorworld.com/article/escalators-for-la-losa/)
- [Medellín escalators (Schindler)](https://group.schindler.com/en/media/stories/urban-mobility-transforms-medellin-neighborhood.html)
- [Medellín escalators critique (UT Austin)](https://sites.utexas.edu/planningforum/article-2-planning-ambassadors-as-insurgent-spatial-actors-women-and-the-re-territorialization-of-the-public-escalators-in-medellin-colombia/)
- [Medellín escalators impact](https://worldarchitecture.org/architecture-news/czcpf/medell%C3%ADn-made-urban-escalators-famous-but-have-they-had-any-impact.html)
- [Medellín escalators, Reimerink](https://www.researchgate.net/publication/318150429_Planners_and_the_Pride_Factor_The_Case_of_the_Electric_Escalator_in_Medellin_Planners_and_the_Pride_Factor)
- [La Paz cable cars, Transport Policy](https://ideas.repec.org/a/eee/trapol/v75y2019icp171-182.html)
- [La Paz, IDB Spanish version](https://publications.iadb.org/es/metadata/14020/los-telefericos-como-alternativa-de-transporte-urbano-ahorros-de-tiempo-en-el-sistema-de-teleferico)
- [Getting a Lift, IDB](https://publications.iadb.org/en/getting-lift-impact-aerial-cable-cars-la-paz-bolivia)
- [Cerdá et al. 2012](https://pmc.ncbi.nlm.nih.gov/articles/PMC3353133)
- [Canavire-Bacarreza et al.](https://www.cedlas.econo.unlp.edu.ar/wp/wp-content/uploads/canavire_duque_urrego.pdf)
- [Bolten & Caspi 2021](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0248399)
