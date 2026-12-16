# StairWhere: can stairs join streets and pedestrian ways along Al Masar al Akhdar?

Step 1 of the method in `docs/stairwhere-literature-review.md`, done before working out how much walking time
stairs would save. `dynacity stair-check` (`src/dynacity/stairs.py`) looks at the corridor's walking network on
the ground model the viewer uses. It finds places where a street cars use and a pedestrian-only way are close in
a straight line but far apart on foot, and tests whether a ramp, a stair or only a lift fits the height
difference between them. It writes a candidates GeoJSON and a self-contained HTML page with three views:

- **Map:** the relief (hillshade over a height tint, 2 m contours), streets, pedestrian-only ways, the corridor,
  Beirut 001 outlines and the candidate links coloured by what fits.
- **Long profile:** the ground under the rail-bed line, the heights of street and pedestrian nodes within 60 m,
  and the range of ground heights across the line.
- **Cross-section:** for each candidate, the ground along the link, both end heights, and the stair drawn at its
  true slope.

```powershell
dynacity stair-check --corridor datasets/corridor/masar-akhdar.geojson `
  --network $O/mobility.json `
  --terrain datasets/terrain/terrain-glo30.npz `
  --beirut001 datasets/beirut001/beirut001-pack.npz `
  --output $env:DYNACITY_ARTIFACT_ROOT/stairwhere/masar-stair-candidates.geojson `
  --page   $env:DYNACITY_ARTIFACT_ROOT/stairwhere/masar-stair-check.html
```

`--network` is any Overpass JSON of `highway=*` ways with node ids and geometry (`mobility.json`, or
`way["highway"](bbox); out body geom;`). Keep the page local: it carries Beirut 001 ground, which has no
named licence. Add `#stair/12` to the page URL to open a candidate directly.

## What it does

1. **Ends.** Walkable nodes inside the corridor buffer (250 m), routed over the network out to 800 m beyond
   it. *Street* nodes touch a way cars use (`residential` up to `trunk`, `service`, `living_street`).
   *Pedestrian-only* nodes touch only `footway`, `pedestrian`, `path`, `steps`, `cycleway` and similar ways.
   Nodes on bridges, in tunnels or on a non-zero `layer` are left out, because ground height is not their
   walking level.
2. **Rail-bed walkway.** The corridor line is added as a planned pedestrian way, with a node every 10 m. It is
   joined to the network wherever it crosses a walkable way. Whether the rail bed meets that street at grade
   or passes over or under it is not known; `--no-corridor-joins` leaves it unjoined.
3. **Pairs.** A street node and a pedestrian node 5–80 m apart, at least 1 m apart in height, whose walk along
   the network is 3 or more times the straight gap. Walks over 2 km count as 2 km.
   - A pedestrian end on an OSM way that is never joined to the network is a mapping gap, not a detour. Those
     pairs are counted and left out.
   - A rail-bed piece that meets no street is kept as `today: "no_route"` and ranked last.
   - One candidate is kept per 40 m, longest walk saved first.
4. **What fits.** Each pair is tested on its straight plan length, using common international code values
   (check them against the Lebanese code):

   | Class | Rule |
   | --- | --- |
   | `level` | under 0.5 m apart: a plain path |
   | `ramp` | a 1:12 ramp with a 1.5 m landing every 0.75 m of rise fits: step-free |
   | `stair` | a straight stair (risers 175 mm, going 280 mm, a 1.5 m landing every 12 risers) fits |
   | `stair_turns` | it fits only if it folds back up to twice (needs width on site) |
   | `too_steep` | not even then: a lift, or a longer route |
   | `blocked` | the straight line crosses a Beirut 001 outline (shrunk by 0.5 m) |

5. **Reported with each candidate.** End heights and where they come from (`beirut001`, `glo30`, `blended`).
   How far the ground strays from the straight slope between the ends. The ground slope at each end
   (`heights_uncertain` above 20%). Residents within 200 m (Beirut 001 floor-area proxy, zero outside its
   coverage). The walk today, and the distance saved.

## First run (16 December 2026)

Inputs: the OSM `highway=*` ways around the corridor, fetched that day; GLO-30 merged with the 10 m Beirut 001
ground, as the viewer merges them.

| | |
| --- | --- |
| Street / pedestrian-only end nodes in the buffer | 1,308 / 694 |
| Close-but-far pairs (≥ 1 m rise, ≥ 3× walk) | 2,036 |
| Pairs left out: pedestrian end on an unjoined OSM way | 171 |
| Candidates after 40 m spacing | 99 |
| Ramp fits / stair fits / stair with turns / too steep | 17 / 22 / 2 / 0 |
| Blocked by a building | 58 |
| Candidates with an end on ground steeper than 20% | 69 |

**The ground model cannot give the rail-bed level on the hillside.** Between about 800 m and 2,400 m along
the line, the corridor runs along the foot of the Achrafieh slope. There the ground under the line climbs
3–6 m for every 10 m across it, and the profile under the line swings between 15 m and 60 m. A railway
cannot do that (adhesion lines stay near 2–3%). At both flat ends the ground is 13–17 m, which fits a graded
bed. The bed is a bench a few metres wide cut into the slope. A 10 m cell blends it into the hillside, so the
heights at its end of a link are too high, by up to tens of metres. The page shows this as the shaded
across-line band and flags those candidates. No rail-bed level is invented to fill the gap.

What does hold now: the candidates near the flat ends (low rises, where ramps fit), and the list of places where
a street and a pedestrian way are close but far apart on foot. The list does not depend on heights.

## Next: a ground fine enough for the bench

Any of these would resolve it. The command takes each as `--beirut001` or `--terrain` unchanged:

- Rebuild the Beirut 001 pack with a finer ground grid from the source model:
  `dynacity pack-beirut001 --model beirut001.3dm --bbed ... --cell-m 2 --output beirut001-pack-2m.npz`,
  if the model's ground mesh draws the cutting.
- A ground grid from the AUB point clouds where they cover the corridor (photogrammetric, centimetre-level).
- Spot heights of the rail bed from a site visit at a few stations, to check either of the above.

Then rerun `stair-check`. After that comes step 3 of the method: walking time with climbing, and access gains
for everyone and on a step-free network.

## Limits

- Pairs are straight lines between existing network nodes. A real stair may start partway along a way, or
  follow a lane between buildings.
- `blocked` uses Beirut 001 outlines only (2020). Walls, fences and private land are not mapped.
- OSM sidewalks drawn as separate footways count as pedestrian-only ways. Pairs with their own street are
  removed by the 3× rule, because they are joined at every crossing.
- Residents near a candidate are a floor-area proxy and are zero outside Beirut 001 coverage. They are shown
  for context and not used in the ranking.
