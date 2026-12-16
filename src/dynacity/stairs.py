"""StairWhere first check: can stairs join car streets and pedestrian-only ways along a corridor?

Step 1 of the method in docs/stairwhere-literature-review.md. On the corridor's walking network and the
merged ground (Beirut 001 where it covers, GLO-30 elsewhere, as the viewer uses), find pairs of walkable
nodes, one on a street cars use and one on a pedestrian-only way, that are close in a straight line,
differ in height, and are `ratio` or more times farther apart along the network. Each pair is then tested
on its own plan length: does a step-free ramp fit, a straight stair, a stair with turns, or is it too
steep for anything but a lift? A straight line through a Beirut 001 building outline is blocked.

The planned walkway on the rail bed (the corridor line) counts as a pedestrian-only way, joined to the
network where it crosses a walkable way. Whether the rail bed meets a street at grade there, or passes
over or under it, is not known from the data; `corridor_joins=False` leaves it unjoined.

These are map-based proposals. Ground heights come from 10 m cells (GLO-30 filtered from a surface model,
the Beirut 001 ground on an inferred alignment), so a retaining wall or an embankment narrower than a cell
is smoothed and a height difference can be off by metres. A finer ground (`fine-ground`, e.g. the drone
survey's 25 cm bare earth at 1 m) replaces them where it covers. Every candidate needs a field check of levels,
entrances and land before a stair is placed. Time savings are a later step.
"""

from __future__ import annotations

import base64
import io
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.ops import linemerge, unary_union

from .access import Homes, WalkGraph, _csr, walk_graph
from .terrain import SRC_BLENDED, SRC_FINE, SRC_GLO30, SRC_PACK, GroundModel
from .viewer import _utm_zone, lonlat_to_utm, utm_to_lonlat

SCHEMA = "dynacity-stair-check/1"
# Streets cars use, and ways only people on foot (or bikes) use. Anything else walkable is neither end.
CAR_HIGHWAYS = {"trunk", "trunk_link", "primary", "primary_link", "secondary", "secondary_link", "tertiary",
                "tertiary_link", "unclassified", "residential", "living_street", "service", "road"}
PEDESTRIAN_HIGHWAYS = {"footway", "pedestrian", "path", "steps", "cycleway", "bridleway", "corridor"}
# Stair and ramp geometry: common international code values (riser at most 175-178 mm, going at least
# 280 mm, a landing after at most 12 risers; ramps at 1:12 with a landing every 0.75 m of rise), to be
# checked against the Lebanese building code before any design.
RISER_M = 0.175
TREAD_M = 0.28
RISERS_PER_FLIGHT = 12
LANDING_M = 1.5
RAMP_GRADE = 1 / 12
RAMP_RISE_PER_RUN_M = 0.75
LEVEL_M = 0.5  # below this a plain path joins the two ends
# Ground steeper than this around a link end: a 10 m cell blends a bench, wall or cutting into the slope,
# so the end's height is uncertain by metres (the rail bed cut into the Achrafieh slope is the case).
STEEP_GROUND = 0.2
CLASSES = ("level", "ramp", "stair", "stair_turns", "too_steep", "blocked")
CLASS_NOTES = {
    "level": "under 0.5 m apart in height: a plain path",
    "ramp": "a 1:12 ramp with landings fits the plan length: step-free",
    "stair": "a straight stair with landings fits the plan length",
    "stair_turns": "a stair fits only if it turns back once or more (needs width on site)",
    "too_steep": "too steep for a stair over this length: a lift, or a longer route",
    "blocked": "the straight line crosses a Beirut 001 building",
}


def stair_run_m(rise: float) -> float:
    """Plan length of a stair climbing `rise`, landings included."""

    risers = math.ceil(max(rise, 0.0) / RISER_M)
    if risers == 0:
        return 0.0
    landings = math.ceil(risers / RISERS_PER_FLIGHT) - 1
    return risers * TREAD_M + landings * LANDING_M


def ramp_run_m(rise: float) -> float:
    """Plan length of a 1:12 ramp climbing `rise`, landings included."""

    if rise <= 0:
        return 0.0
    landings = math.ceil(rise / RAMP_RISE_PER_RUN_M) - 1
    return rise / RAMP_GRADE + landings * LANDING_M


def ground_slope(ground: GroundModel, x: np.ndarray, y: np.ndarray, step_m: float = 5.0) -> np.ndarray:
    """Steepest ground slope (rise over run) at each point, by central differences `step_m` apart."""

    x, y = np.asarray(x, float), np.asarray(y, float)
    dx = (ground.sample(x + step_m, y) - ground.sample(x - step_m, y)) / (2 * step_m)
    dy = (ground.sample(x, y + step_m) - ground.sample(x, y - step_m)) / (2 * step_m)
    return np.hypot(dx, dy)


def classify(gap_m: float, rise_m: float, blocked: bool) -> str:
    if blocked:
        return "blocked"
    if rise_m < LEVEL_M:
        return "level"
    if ramp_run_m(rise_m) <= gap_m:
        return "ramp"
    stair = stair_run_m(rise_m)
    if stair <= gap_m:
        return "stair"
    if stair <= 3 * gap_m:
        return "stair_turns"
    return "too_steep"


# -- the network, with each node's kind -------------------------------------------


@dataclass
class StairNetwork:
    graph: WalkGraph
    car: np.ndarray  # node on a street cars use
    pedestrian: np.ndarray  # node on pedestrian-only ways only
    raised: np.ndarray  # node on a bridge or in a tunnel: the ground is not its walking level
    corridor: np.ndarray  # node of the planned rail-bed walkway
    ways: list[dict]  # for the page: {"kind": car|pedestrian|other, "xy": [...]}


def _way_kind(tags: dict) -> str:
    highway = tags.get("highway")
    if highway in PEDESTRIAN_HIGHWAYS or (highway == "service" and tags.get("motor_vehicle") == "no"):
        return "pedestrian"
    if highway in CAR_HIGHWAYS:
        return "car"
    return "other"


def build_network(osm: dict, area, crs: str, *, corridor_lines_xy: list[np.ndarray] | None = None,
                  corridor_joins: bool = True, corridor_step_m: float = 10.0) -> StairNetwork:
    """The walkable network in `area` (see `access.walk_graph`), each node marked car, pedestrian-only or
    raised, plus the corridor line as a planned pedestrian walkway."""

    from scipy.spatial import cKDTree

    graph = walk_graph(osm, area, crs)
    zone, north = _utm_zone(crs)
    tree = cKDTree(graph.xy)
    n = len(graph)
    car, ped_any, raised = np.zeros(n, bool), np.zeros(n, bool), np.zeros(n, bool)
    ways = []
    for element in osm.get("elements", []):
        tags = element.get("tags") or {}
        if element.get("type") != "way" or "highway" not in tags:
            continue
        pts = [lonlat_to_utm(p["lon"], p["lat"], zone, north) for p in element.get("geometry") or [] if p]
        if len(pts) < 2:
            continue
        d, idx = tree.query(np.asarray(pts), distance_upper_bound=0.01)
        idx = idx[np.isfinite(d)]
        if not len(idx):
            continue
        kind = _way_kind(tags)
        if kind == "car":
            car[idx] = True
        elif kind == "pedestrian":
            ped_any[idx] = True
        if tags.get("bridge") not in (None, "no") or tags.get("tunnel") not in (None, "no") \
                or tags.get("layer", "0").lstrip("-").isdigit() and tags.get("layer", "0") != "0":
            raised[idx] = True
        ways.append({"kind": kind, "steps": tags.get("highway") == "steps", "xy": pts})
    corridor = np.zeros(n, bool)
    if corridor_lines_xy:
        graph, added = _add_corridor(graph, corridor_lines_xy, corridor_joins, corridor_step_m)
        k = len(graph) - n
        car, ped_any, raised = (np.concatenate([a, np.zeros(k, bool)]) for a in (car, ped_any, raised))
        corridor = np.concatenate([corridor, np.ones(k, bool)])
        ped_any |= corridor
        car[added] = True  # a join sits on the street it crosses
    return StairNetwork(graph, car, ped_any & ~car, raised, corridor, ways)


def _add_corridor(graph: WalkGraph, lines_xy: list[np.ndarray], joins: bool, step_m: float):
    """Append the corridor lines as a chain of nodes every `step_m`; where a line crosses a network edge,
    a node there is tied to both ends of that edge. Returns the graph and the joining nodes."""

    pairs = np.stack([graph.source, graph.target], 1)
    pairs = pairs[pairs[:, 0] < pairs[:, 1]]
    segments = shapely.linestrings(np.stack([graph.xy[pairs[:, 0]], graph.xy[pairs[:, 1]]], 1))
    seg_tree = shapely.STRtree(segments)
    xy = [graph.xy]
    source, target, length = [graph.source], [graph.target], [graph.length]
    joined: list[int] = []
    base = len(graph)

    def edge(a: int, b: int, d: float) -> None:
        source.append(np.array([a, b]))
        target.append(np.array([b, a]))
        length.append(np.array([d, d]))

    for coords in lines_xy:
        line = LineString(coords)
        stations = {float(s): None for s in np.arange(0.0, line.length, step_m)}
        stations[line.length] = None
        if joins:
            for s in seg_tree.query(line, predicate="intersects"):
                hit = line.intersection(segments[s])
                for p in getattr(hit, "geoms", [hit]):
                    if p.geom_type == "Point":
                        stations[float(line.project(p))] = int(s)
        previous = None
        for at in sorted(stations):
            p = line.interpolate(at)
            node = base
            base += 1
            xy.append(np.array([[p.x, p.y]]))
            if previous is not None:
                edge(previous[0], node, at - previous[1])
            s = stations[at]
            if s is not None:
                a, b = pairs[s]
                for end in (a, b):
                    edge(node, int(end), float(math.dist((p.x, p.y), graph.xy[end])))
                joined.append(node)
            previous = (node, at)
    graph = WalkGraph(np.concatenate(xy), np.concatenate(source).astype(np.int64),
                      np.concatenate(target).astype(np.int64), np.concatenate(length).astype(float))
    return graph, np.asarray(joined, dtype=np.int64)


# -- candidate pairs --------------------------------------------------------------


def propose_stairs(net: StairNetwork, ground: GroundModel, ends_area, *, buildings: list | None = None,
                   homes: Homes | None = None, max_gap_m: float = 80.0, min_gap_m: float = 5.0,
                   ratio: float = 3.0, min_rise_m: float = 1.0, spacing_m: float = 40.0,
                   network_limit_m: float = 2000.0, residents_within_m: float = 200.0,
                   profile_step_m: float = 2.0) -> tuple[list[dict], dict]:
    """Close-but-far car/pedestrian pairs with their height difference and what fits between them.

    One candidate per `spacing_m`, longest walk saved first; walks over `network_limit_m` count as that
    long. A pedestrian end with no route at all to its street end is either an OSM way never joined to the
    network (left out and counted: a mapping gap, not a detour) or a piece of the rail-bed walkway that
    meets no street (kept as `today="no_route"`, ranked after the routed ones). Returns the candidates and
    counts for the summary."""

    from scipy.sparse.csgraph import connected_components, dijkstra
    from scipy.spatial import cKDTree

    graph = net.graph
    z = ground.sample(graph.xy[:, 0], graph.xy[:, 1])
    inside = shapely.contains_xy(ends_area, graph.xy[:, 0], graph.xy[:, 1])
    usable = inside & np.isfinite(z) & ~net.raised
    car_idx = np.flatnonzero(usable & net.car)
    ped_idx = np.flatnonzero(usable & net.pedestrian)
    counts: dict[str, Any] = {"car_nodes": int(len(car_idx)), "pedestrian_nodes": int(len(ped_idx)),
                              "raised_nodes_left_out": int((inside & net.raised).sum())}
    if not len(car_idx) or not len(ped_idx):
        return [], counts
    found = cKDTree(graph.xy[ped_idx]).query_ball_point(graph.xy[car_idx], max_gap_m)
    pairs = np.array([(c, ped_idx[j]) for c, js in zip(car_idx, found) for j in js], dtype=np.int64).reshape(-1, 2)
    gap = np.linalg.norm(graph.xy[pairs[:, 0]] - graph.xy[pairs[:, 1]], axis=1)
    rise = np.abs(z[pairs[:, 0]] - z[pairs[:, 1]])
    keep = (gap >= min_gap_m) & (rise >= min_rise_m)
    counts["pairs_within_gap"] = int(len(pairs))
    pairs, gap, rise = pairs[keep], gap[keep], rise[keep]
    counts["pairs_with_rise"] = int(len(pairs))
    if not len(pairs):
        return [], counts
    matrix = _csr(graph.source, graph.target, graph.length, len(graph))
    _, component = connected_components(matrix, directed=False)
    joined = component[pairs[:, 0]] == component[pairs[:, 1]]
    fragment = ~joined & ~net.corridor[pairs[:, 1]]
    counts["pairs_on_unjoined_osm_ways"] = int(fragment.sum())
    pairs, gap, rise, joined = pairs[~fragment], gap[~fragment], rise[~fragment], joined[~fragment]
    # route from whichever side has fewer distinct nodes
    side = 0 if len(np.unique(pairs[:, 0])) <= len(np.unique(pairs[:, 1])) else 1
    sources = np.unique(pairs[:, side])
    src = np.searchsorted(sources, pairs[:, side])
    network = np.full(len(pairs), np.inf)
    for start in range(0, len(sources), 256):
        block = sources[start:start + 256]
        d = dijkstra(matrix, directed=True, indices=block, limit=network_limit_m)
        sel = (src >= start) & (src < start + len(block))
        network[sel] = d[src[sel] - start, pairs[sel, 1 - side]]
    far = network > ratio * gap
    counts["close_but_far_pairs"] = int(far.sum())
    pairs, gap, rise, network, joined = pairs[far], gap[far], rise[far], network[far], joined[far]
    saved = np.minimum(network, network_limit_m) - gap
    order = np.lexsort((gap, -saved, ~joined))
    chosen: list[int] = []
    mids = (graph.xy[pairs[:, 0]] + graph.xy[pairs[:, 1]]) / 2
    for j in order:
        if all(math.dist(mids[j], mids[k]) >= spacing_m for k in chosen):
            chosen.append(int(j))
    outlines = [b.buffer(-0.5) for b in buildings or []]
    outlines = [b for b in outlines if not b.is_empty]
    btree = shapely.STRtree(outlines) if outlines else None
    home_tree = cKDTree(homes.xy) if homes is not None and len(homes.xy) else None
    src_names = {SRC_PACK: "beirut001", SRC_BLENDED: "blended", SRC_GLO30: "glo30", SRC_FINE: "fine"}
    out = []
    for rank, j in enumerate(chosen):
        a, b = (int(v) for v in pairs[j])
        line = LineString([graph.xy[a], graph.xy[b]])
        hits = btree.query(line, predicate="intersects") if btree is not None else []
        steps = max(2, int(math.ceil(gap[j] / profile_step_m)) + 1)
        t = np.linspace(0, 1, steps)
        px = graph.xy[a, 0] + t * (graph.xy[b, 0] - graph.xy[a, 0])
        py = graph.xy[a, 1] + t * (graph.xy[b, 1] - graph.xy[a, 1])
        profile = ground.sample(px, py)
        straight = z[a] + t * (z[b] - z[a])
        hump = float(np.nanmax(np.abs(profile - straight))) if np.isfinite(profile).any() else None
        residents = (float(homes.residents[home_tree.query_ball_point(mids[j], residents_within_m)].sum())
                     if home_tree is not None else None)
        source = {src_names.get(int(s), "other") for s in ground.source_at([graph.xy[a, 0], graph.xy[b, 0]],
                                                                         [graph.xy[a, 1], graph.xy[b, 1]])}
        kind = classify(float(gap[j]), float(rise[j]), len(hits) > 0)
        slopes = ground_slope(ground, [graph.xy[a, 0], graph.xy[b, 0]], [graph.xy[a, 1], graph.xy[b, 1]])
        out.append({
            "id": f"stair/{rank}", "a": a, "b": b, "class": kind,
            "car_xy": graph.xy[a].tolist(), "pedestrian_xy": graph.xy[b].tolist(),
            "pedestrian_on": "corridor" if net.corridor[b] else "osm",
            "gap_m": round(float(gap[j]), 1), "car_z_m": round(float(z[a]), 1), "pedestrian_z_m": round(float(z[b]), 1),
            "rise_m": round(float(rise[j]), 1), "grade": round(float(rise[j] / gap[j]), 3),
            "stair_run_m": round(stair_run_m(float(rise[j])), 1), "ramp_run_m": round(ramp_run_m(float(rise[j])), 1),
            "network_m": None if not math.isfinite(network[j]) else round(float(network[j]), 1),
            "today": "route" if math.isfinite(network[j]) else "over_limit" if joined[j] else "no_route",
            "saved_at_least_m": round(float(saved[j]), 1), "residents_nearby": None if residents is None else round(residents),
            "ground_departs_m": None if hump is None else round(hump, 1),
            "car_ground_slope": round(float(slopes[0]), 2), "pedestrian_ground_slope": round(float(slopes[1]), 2),
            "heights_uncertain": bool(np.nanmax(slopes) > STEEP_GROUND),
            "buildings_crossed": len(hits), "ground_source": "+".join(sorted(source)),
            "profile_z": [None if not math.isfinite(v) else round(float(v), 2) for v in profile],
        })
    counts["candidates"] = len(out)
    counts["by_class"] = {c: sum(1 for o in out if o["class"] == c) for c in CLASSES}
    counts["heights_uncertain"] = sum(1 for o in out if o["heights_uncertain"])
    return out, counts


def candidates_geojson(candidates: list[dict], crs: str, meta: dict) -> dict:
    zone, north = _utm_zone(crs)
    features = []
    for c in candidates:
        coords = [[round(v, 7) for v in utm_to_lonlat(x, y, zone, north)] for x, y in (c["car_xy"], c["pedestrian_xy"])]
        props = {k: v for k, v in c.items() if k not in ("a", "b", "car_xy", "pedestrian_xy", "profile_z")}
        props["note"] = CLASS_NOTES[c["class"]]
        features.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
                         "properties": props})
    return {"type": "FeatureCollection", "schema": SCHEMA, **meta, "features": features}


# -- the page ---------------------------------------------------------------------


def _relief_png(ground: GroundModel, bounds: tuple[float, float, float, float], px_m: float,
                contour_m: float) -> tuple[str, list[float], tuple[float, float]]:
    """Hillshade over a height tint with contour lines, as a base64 PNG; returns it, its extent
    [x0, y0, x1, y1] in metres and the height range."""

    from PIL import Image

    x0, y0, x1, y1 = bounds
    xs = np.arange(x0 + px_m / 2, x1, px_m)
    ys = np.arange(y1 - px_m / 2, y0, -px_m)
    gx, gy = np.meshgrid(xs, ys)
    z = ground.sample(gx.ravel(), gy.ravel()).reshape(gx.shape)
    sea = ~np.isfinite(z)
    zf = np.where(sea, 0.0, z)
    lo, hi = float(np.nanpercentile(z, 1)), float(np.nanpercentile(z, 99))
    dzdy, dzdx = np.gradient(zf, px_m)
    slope = np.arctan(np.hypot(dzdx, dzdy) * 2.0)  # x2 vertical exaggeration for the shade only
    aspect = np.arctan2(-dzdx, dzdy)
    az, alt = math.radians(315), math.radians(45)
    shade = np.clip(np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect), 0, 1)
    u = np.clip((zf - lo) / max(hi - lo, 1e-6), 0, 1)
    stops = np.array([[0.0, 46, 120, 87], [0.35, 168, 196, 120], [0.65, 226, 204, 140], [1.0, 176, 120, 88]])
    rgb = np.stack([np.interp(u, stops[:, 0], stops[:, i]) for i in (1, 2, 3)], -1)
    rgb = rgb * (0.55 + 0.6 * shade[..., None])
    band = np.floor(zf / contour_m)
    edge = np.zeros_like(band, bool)
    edge[:, 1:] |= band[:, 1:] != band[:, :-1]
    edge[1:, :] |= band[1:, :] != band[:-1, :]
    major = np.floor(zf / (contour_m * 5))
    medge = np.zeros_like(edge)
    medge[:, 1:] |= major[:, 1:] != major[:, :-1]
    medge[1:, :] |= major[1:, :] != major[:-1, :]
    rgb[edge] *= 0.72
    rgb[medge] *= 0.55
    rgb[sea] = (170, 198, 222)
    image = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB")
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    extent = [x0, y1 - len(ys) * px_m, x0 + len(xs) * px_m, y1]
    return base64.b64encode(buffer.getvalue()).decode(), extent, (lo, hi)


def corridor_profiles(lines_xy: list[np.ndarray], net: StairNetwork, ground: GroundModel, *,
                      step_m: float = 5.0, near_m: float = 60.0, across_m: float = 20.0) -> list[dict]:
    """Ground along each merged corridor line, with the heights of walkable nodes near it (car and
    pedestrian-only, by chainage and side), so it shows where streets sit above or below the rail bed."""

    union = unary_union([LineString(c) for c in lines_xy])
    merged = linemerge(union) if union.geom_type == "MultiLineString" else union
    parts = sorted(getattr(merged, "geoms", [merged]), key=lambda g: -g.length)
    graph = net.graph
    out = []
    for k, line in enumerate(parts):
        if line.length < 100:
            continue
        at = np.arange(0.0, line.length + step_m / 2, step_m)
        pts = shapely.line_interpolate_point(line, at)
        px, py = shapely.get_x(pts), shapely.get_y(pts)
        zs = ground.sample(px, py)
        # ground across the line, `across_m` either side: where it spans many metres the line is on a slope
        # and the cell under it cannot tell a bench or cutting from the hillside
        ahead_pts = shapely.line_interpolate_point(line, np.minimum(at + 1.0, line.length))
        behind_pts = shapely.line_interpolate_point(line, np.maximum(at - 1.0, 0.0))
        tx, ty = shapely.get_x(ahead_pts) - shapely.get_x(behind_pts), shapely.get_y(ahead_pts) - shapely.get_y(behind_pts)
        norm = np.maximum(np.hypot(tx, ty), 1e-9)
        nx, ny = -ty / norm, tx / norm
        offsets = np.linspace(-across_m, across_m, 9)
        across = np.stack([ground.sample(px + o * nx, py + o * ny) for o in offsets])
        z_lo, z_hi = np.nanmin(across, 0), np.nanmax(across, 0)
        candidates = shapely.points(graph.xy)
        near = (shapely.distance(candidates, line) <= near_m) & ~net.corridor & ~net.raised
        idx = np.flatnonzero(near & (net.car | net.pedestrian))
        s = shapely.line_locate_point(line, candidates[idx])
        foot = shapely.line_interpolate_point(line, s)
        # side: sign of the cross product of the line direction and the offset
        ahead = shapely.line_interpolate_point(line, np.minimum(s + 1.0, line.length))
        dx, dy = shapely.get_x(ahead) - shapely.get_x(foot), shapely.get_y(ahead) - shapely.get_y(foot)
        ox, oy = graph.xy[idx, 0] - shapely.get_x(foot), graph.xy[idx, 1] - shapely.get_y(foot)
        side = np.sign(dx * oy - dy * ox)
        offset = np.hypot(ox, oy) * side
        nz = ground.sample(graph.xy[idx, 0], graph.xy[idx, 1])
        good = np.isfinite(nz)
        out.append({
            "name": f"part {k + 1}", "length_m": round(line.length), "s": [round(v, 1) for v in at],
            "z": [None if not math.isfinite(v) else round(float(v), 2) for v in zs],
            "z_lo": [None if not math.isfinite(v) else round(float(v), 1) for v in z_lo],
            "z_hi": [None if not math.isfinite(v) else round(float(v), 1) for v in z_hi],
            "across_m": across_m,
            "xy": [[round(float(x), 1), round(float(y), 1)] for x, y in zip(px[::4], py[::4])],
            "nodes": [[round(float(a), 1), round(float(b), 2), round(float(c), 1), 1 if net.car[i] else 0]
                      for a, b, c, i, g in zip(s, nz, offset, idx, good) if g],
        })
    return out


def write_page(path: str | Path, *, net: StairNetwork, ground: GroundModel, candidates: list[dict],
               counts: dict, lines_xy: list[np.ndarray], ends_area, buildings: list, meta: dict,
               px_m: float = 2.5, contour_m: float = 2.0) -> None:
    """A self-contained HTML page: relief map, corridor long profile, candidate cross-sections."""

    pad = 60.0
    bx0, by0, bx1, by1 = ends_area.bounds
    bounds = (bx0 - pad, by0 - pad, bx1 + pad, by1 + pad)
    png, extent, (lo, hi) = _relief_png(ground, bounds, px_m, contour_m)
    box = shapely.box(*bounds)

    def rnd(xy):
        return [[round(float(x), 1), round(float(y), 1)] for x, y in xy]

    ways = [{"k": w["kind"][0], "st": 1 if w["steps"] else 0, "p": rnd(w["xy"])}
            for w in net.ways if LineString(w["xy"]).intersects(box)]
    blds = [rnd(part.exterior.coords) for b in buildings if b.intersects(box) for part in getattr(b, "geoms", [b])]
    data = {
        "schema": SCHEMA, "meta": meta, "counts": counts, "classes": list(CLASSES), "class_notes": CLASS_NOTES,
        "rules": {"riser_m": RISER_M, "tread_m": TREAD_M, "risers_per_flight": RISERS_PER_FLIGHT,
                  "landing_m": LANDING_M, "ramp_grade": RAMP_GRADE, "level_m": LEVEL_M, "steep_ground": STEEP_GROUND},
        "relief": {"png": png, "extent": extent, "z_range": [round(lo, 1), round(hi, 1)], "contour_m": contour_m},
        "area": rnd(ends_area.exterior.coords), "corridor": [rnd(c) for c in lines_xy],
        "ways": ways, "buildings": blds,
        "candidates": [{k: v for k, v in c.items() if k not in ("a", "b")} for c in candidates],
        "profiles": corridor_profiles(lines_xy, net, ground),
    }
    template = (Path(__file__).with_name("stairs_template.html")).read_text(encoding="utf-8")
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("</", "<\\/")
    Path(path).write_text(template.replace("/*__DATA__*/null", payload), encoding="utf-8")
