"""Unsupervised clustering for street and district planning (scikit-learn).

Four uses, each on data the repo already holds:

- `traffic_day_types`: KMeans on each measured road's day, its 24 hourly
  Tari'ak median speeds divided by its free-flow speed, so roads group by
  *when* and *how much* they slow down, not by how fast they are.
- `congestion_hotspots`: DBSCAN over points spaced along slow roads, so
  connected stretches of slow road become one hotspot, ranked by the
  vehicle-hours they lose (background flows, uncalibrated).
- `data_zones`: Ward clustering of grid cells, each joined only to its
  neighbours, into contiguous zones of similar streets and buildings. They
  come out as a `ZoneMap`, the same file `build-zones` writes, so whatever
  reads zones can read them.
- `stop_candidates`: weighted KMeans over the homes farther than a short walk
  from every OSM bus route, snapped to the nearest road a bus can use.

Clustering always finds groups, wanted or not, so every result carries a
check: a silhouette score and a rerun agreement for the day types, how much
of the day types road class alone explains, and how much of the cells'
variation the data zones capture next to the admin sectors.

Limits, stated once: speeds are 2014-2019 probe medians, and only roads with
`MIN_ROAD_READINGS` of their own are clustered (the rest borrow their class's
day). Residents are Meta / CIESIN's 2020 30 m population grid where given
(`population_points`), else floor area / 100 m2 (the UNA proxy), which
counts only Beirut 001 buildings and so misses the suburbs. Walking distance is
straight-line. OSM bus routes are volunteered and incomplete, and there is no
measured travel demand, so stop candidates show where people live far from a
mapped route, not where riders would come from.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from shapely import points as shapely_points
from shapely.geometry import LineString, MultiPolygon, Polygon, box, mapping
from shapely.ops import unary_union
from shapely.strtree import STRtree

from .traffic import TrafficModel
from .viewer import _utm_zone, lonlat_to_utm, utm_to_lonlat
from .zones import ATTRIBUTION as ZONE_ATTRIBUTION
from .zones import ZoneMap, Zone, _adjacency, _polygonal

# About ten probe readings per hour of the day: enough that most of a road's
# 24 hourly medians are its own rather than its class's.
MIN_ROAD_READINGS = 240
# Classes a bus can stop on (not motorways, not residential lanes).
BUS_CLASSES = frozenset({"trunk", "primary", "secondary", "tertiary", "trunk_link", "primary_link",
                         "secondary_link", "tertiary_link", "unclassified"})
MAJOR_CLASSES = frozenset({"motorway", "trunk", "primary", "secondary", "motorway_link", "trunk_link",
                           "primary_link", "secondary_link"})
M2_PER_RESIDENT = 100.0
MORNING, EVENING = range(7, 10), range(16, 20)


# --------------------------------------------------------------------------- day types


@dataclass
class DayTypes:
    k: int
    roads: np.ndarray  # indices of the clustered (measured) roads
    labels: np.ndarray  # cluster of each of `roads`; 0 is the deepest slowdown
    centers: np.ndarray  # [k, 24] share of free-flow speed by hour
    silhouette: dict[int, float]
    stability_ari: float
    class_ami: float
    clusters: list[dict[str, Any]] = field(default_factory=list)

    def road_cluster(self, n_roads: int) -> np.ndarray:
        out = np.full(n_roads, -1, dtype=np.int64)
        out[self.roads] = self.labels
        return out


def speed_shares(model: TrafficModel) -> np.ndarray:
    """[road, hour] speed as a share of the road's free-flow speed (1 = free)."""

    free = np.where(model.free_kmh > 0, model.free_kmh, 1.0)
    return np.clip(model.speed_kmh / free[:, None], 0.0, 1.0)


def traffic_day_types(model: TrafficModel, *, k: int | None = 4, k_range: range = range(2, 9),
                      min_readings: int = MIN_ROAD_READINGS, seed: int = 0, reruns: int = 5) -> DayTypes:
    """Group measured roads by the shape of their day (KMeans on speed shares).

    Silhouette scores are reported for every k in `k_range`; with `k` None
    the best of them is used. On Beirut they are low (0.1-0.2, best at 2):
    road days form a continuum more than natural groups, so the default of 4
    is chosen for use (morning, evening and midday slowdowns come apart) and
    its rerun agreement is reported with it.
    """

    from sklearn.cluster import KMeans
    from sklearn.metrics import adjusted_mutual_info_score, adjusted_rand_score, silhouette_score

    roads = np.flatnonzero(np.asarray(model.readings) >= min_readings)
    if len(roads) < 3 * max(k or 0, 2):
        raise ValueError(f"only {len(roads)} roads have {min_readings} readings; too few to cluster")
    x = speed_shares(model)[roads]
    sample = min(len(x), 4000)

    def fit(n: int, state: int) -> Any:
        return KMeans(n_clusters=n, n_init=10, random_state=state).fit(x)

    silhouette: dict[int, float] = {}
    fits: dict[int, Any] = {}
    for n in [n for n in sorted(set(k_range) | ({k} if k else set())) if 2 <= n < len(roads)]:
        fits[n] = fit(n, seed)
        silhouette[n] = round(float(silhouette_score(x, fits[n].labels_, sample_size=sample, random_state=seed)), 3)
    chosen = k or max(silhouette, key=silhouette.get)
    best = fits[chosen]
    # Renumber so cluster 0 is the deepest slowdown.
    order = np.argsort(best.cluster_centers_.min(axis=1))
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    labels = rank[best.labels_]
    centers = best.cluster_centers_[order]
    stability = float(np.mean([adjusted_rand_score(labels, fit(chosen, seed + 1 + r).labels_)
                               for r in range(reruns)])) if reruns else float("nan")
    classes = np.asarray(model.highway)[roads]
    class_ami = float(adjusted_mutual_info_score(classes, labels))

    clusters = []
    for c in range(chosen):
        member = roads[labels == c]
        km = float(model.length_m[member].sum() / 1000)
        profile = centers[c]
        slow_h = int(np.argmin(profile))
        names, counts = np.unique(np.asarray(model.highway)[member], return_counts=True)
        top = [f"{n} {round(100 * v / counts.sum())}%" for n, v in sorted(zip(names, counts), key=lambda t: -t[1])[:3]]
        clusters.append({
            "cluster": c,
            "label": _day_label(profile),
            "roads": int(len(member)), "km": round(km, 1),
            "slowest_hour": slow_h, "slowest_share": round(float(profile[slow_h]), 3),
            "morning_share": round(float(profile[list(MORNING)].mean()), 3),
            "evening_share": round(float(profile[list(EVENING)].mean()), 3),
            "night_share": round(float(profile[[1, 2, 3, 4]].mean()), 3),
            "road_classes": top,
            "profile": [round(float(v), 3) for v in profile],
        })
    return DayTypes(chosen, roads, labels, centers, silhouette, round(stability, 3), round(class_ami, 3), clusters)


def _day_label(profile: np.ndarray) -> str:
    slow_h = int(np.argmin(profile))
    low = float(profile[slow_h])
    day = float(profile[7:21].mean())
    if low > 0.85:
        return "free-flowing all day"
    am, pm = float(profile[list(MORNING)].mean()), float(profile[list(EVENING)].mean())
    midday = float(profile[11:15].mean())
    if midday < min(am, pm) - 0.03:
        shape = "midday peak"
    elif am < pm - 0.08:
        shape = "morning peak"
    elif pm < am - 0.08:
        shape = "evening peak"
    else:
        shape = "two peaks"
    return f"{shape}, slowest {slow_h:02d}:00 at {round(100 * low)}% of free speed"


# --------------------------------------------------------------------------- hotspots


@dataclass
class Hotspots:
    hour: int | None
    below: float
    road_hotspot: np.ndarray  # per road: hotspot index or -1
    hotspots: list[dict[str, Any]]
    areas: list[Polygon | MultiPolygon]


def congestion_hotspots(model: TrafficModel, *, hour: int | None = 17, below: float = 0.5,
                        eps_m: float = 40.0, min_m: float = 300.0, step_m: float = 20.0,
                        min_readings: int = MIN_ROAD_READINGS) -> Hotspots:
    """Connected stretches of slow road (DBSCAN on points along them).

    A road is slow when its speed at `hour` is under `below` of free flow.
    17:00 by default, the hour most measured roads are slowest. With `hour`
    None each road is taken at its own slowest hour, which joins roads that
    are slow at different times and, in Beirut, chains much of the network
    into a few hotspots tens of kilometres long. Points every `step_m` along slow
    roads carry their spacing as weight; a point is a core when about
    `eps_m` of slow road lies within `eps_m` of it, which any continuing road
    gives, so slow roads within `eps_m` of each other chain into one
    hotspot (across a junction, between the two carriageways of an avenue).
    Hotspots shorter than `min_m` in all are dropped.
    """

    from sklearn.cluster import DBSCAN

    from .traffic import background_flow

    shares = speed_shares(model)
    at = np.argmin(shares, axis=1) if hour is None else np.full(len(model), int(hour))
    share = shares[np.arange(len(model)), at]
    measured = np.asarray(model.readings) >= min_readings
    slow = np.flatnonzero(measured & (share < below))
    road_hotspot = np.full(len(model), -1, dtype=np.int64)
    if not len(slow):
        return Hotspots(hour, below, road_hotspot, [], [])

    xy, owner, weight = [], [], []
    for i in slow:
        line = LineString(model.geometry[i])
        n = max(1, math.ceil(line.length / step_m))
        for t in (np.arange(n) + 0.5) / n:
            p = line.interpolate(t, normalized=True)
            xy.append((p.x, p.y))
            owner.append(i)
            weight.append(line.length / n)
    xy, owner, weight = np.asarray(xy), np.asarray(owner), np.asarray(weight)
    labels = DBSCAN(eps=eps_m, min_samples=max(1, int(eps_m))).fit(xy, sample_weight=weight).labels_
    for g in set(labels.tolist()) - {-1}:
        if weight[labels == g].sum() < min_m:
            labels[labels == g] = -1

    for i in slow:
        hit = labels[owner == i]
        hit = hit[hit >= 0]
        if len(hit):
            road_hotspot[i] = int(np.bincount(hit).argmax())

    flow = background_flow(model)
    speed = model.speed_kmh[np.arange(len(model)), at]
    km = model.length_m / 1000
    # Vehicle-hours lost per hour at the slow hour: flow × (time now - free time).
    lost = np.nan_to_num(flow[np.arange(len(model)), at]) * km * (1 / speed - 1 / model.free_kmh)

    found = []
    for h in sorted(set(road_hotspot[road_hotspot >= 0].tolist())):
        member = np.flatnonzero(road_hotspot == h)
        pts = xy[np.isin(owner, member)]
        area = _polygonal(unary_union([LineString(model.geometry[i]) for i in member]).buffer(eps_m / 3))
        names = {}
        for i in member:
            if model.name and model.name[i]:
                names[model.name[i]] = names.get(model.name[i], 0.0) + float(km[i])
        hours = np.bincount(at[member], weights=km[member], minlength=24)
        found.append({
            "roads": member.tolist(), "km": round(float(km[member].sum()), 2),
            "share_of_free_speed": round(float(np.average(share[member], weights=km[member])), 3),
            "slow_hour": int(np.argmax(hours)),
            "vehicle_hours_lost_per_hour": round(float(lost[member].sum()), 1),
            "streets": [n for n, _ in sorted(names.items(), key=lambda t: -t[1])[:4]],
            "_area": area, "_old": h,
        })
    # Rank by vehicle-hours lost; hotspot 0 is the worst.
    found.sort(key=lambda d: -d["vehicle_hours_lost_per_hour"])
    renumber = {}
    for new, d in enumerate(found):
        d["hotspot"] = new
        renumber[d.pop("_old")] = new
    road_hotspot = np.asarray([renumber.get(int(h), -1) for h in road_hotspot], dtype=np.int64)
    areas = [d.pop("_area") for d in found]
    return Hotspots(hour, below, road_hotspot, found, areas)


# --------------------------------------------------------------------------- data zones

ZONE_FEATURES = ("road_km_per_km2", "major_road_share", "free_speed_kmh", "peak_speed_share",
                 "floor_m2_per_m2", "building_cover", "mean_height_m")


@dataclass
class ZoneResult:
    zones: ZoneMap
    cell_m: float
    cells: list[Polygon]
    cell_zone: np.ndarray
    features: np.ndarray  # [cell, feature] raw values; NaN columns dropped
    feature_names: list[str]
    explained: float  # share of standardized cell variance between zones
    explained_by_feature: dict[str, float]
    profiles: list[dict[str, Any]]
    dropped_features: list[str] = field(default_factory=list)


def _buildings(pack: Any | None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(xy of representative points, footprint m2, height m) of the Beirut 001 buildings."""

    if pack is None:
        return np.zeros((0, 2)), np.zeros(0), np.zeros(0)
    heights = np.asarray(pack.heights(), dtype=float)
    xy, area, height = [], [], []
    for i, outline in enumerate(pack.buildings):
        h = float(heights[i])
        if not math.isfinite(h) or h < 2.5 or outline.area < 20:
            continue
        p = outline.representative_point()
        xy.append((p.x, p.y))
        area.append(outline.area)
        height.append(h)
    return np.asarray(xy, float).reshape(-1, 2), np.asarray(area), np.asarray(height)


def data_zones(model: TrafficModel, pack: Any | None = None, *, n_zones: int = 30, cell_m: float = 250.0,
               compare: ZoneMap | None = None, min_piece: int = 3,
               population: dict[str, tuple[np.ndarray, np.ndarray]] | None = None,
               ) -> tuple[ZoneResult, dict[str, Any] | None]:
    """Contiguous zones of similar cells (Ward linkage, neighbours only).

    Cells hold roads (length, share of major roads, free-flow speed, the
    length-weighted share of free speed at each road's slowest hour, its
    own speeds or its class's) and, with `pack`, Beirut 001 buildings (floor
    area and footprint per m2 of cell, mean height) and, with `population`
    ({"total": (xy, people), "<group>": (xy, people), ...}, e.g. from
    `population_points`), residents per km2 and each group's share of them.
    Features are standardized, densities log-scaled. With `compare`, the same score is
    computed for that zone map's zones, cells assigned by their centre.
    """

    from scipy.sparse import coo_matrix
    from sklearn.cluster import AgglomerativeClustering

    pts = np.concatenate([np.asarray(line, float) for line in model.geometry])
    (x0, y0), (x1, y1) = pts.min(axis=0) - 50, pts.max(axis=0) + 50
    nx, ny = math.ceil((x1 - x0) / cell_m), math.ceil((y1 - y0) / cell_m)

    def cell_of(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        i = np.clip(((x - x0) // cell_m).astype(int), 0, nx - 1)
        j = np.clip(((y - y0) // cell_m).astype(int), 0, ny - 1)
        return i * ny + j

    n = nx * ny
    mid = np.asarray([LineString(line).interpolate(0.5, normalized=True).coords[0] for line in model.geometry])
    road_cell = cell_of(mid[:, 0], mid[:, 1])
    km = model.length_m / 1000
    shares = speed_shares(model).min(axis=1)
    major = np.isin(np.asarray(model.highway), list(MAJOR_CLASSES))
    road_km = np.bincount(road_cell, weights=km, minlength=n)
    with np.errstate(invalid="ignore", divide="ignore"):
        major_share = np.bincount(road_cell, weights=km * major, minlength=n) / road_km
        free = np.bincount(road_cell, weights=km * model.free_kmh, minlength=n) / road_km
        peak = np.bincount(road_cell, weights=km * shares, minlength=n) / road_km

    bxy, barea, bheight = _buildings(pack)
    has_buildings = len(bxy) > 0
    cell_m2 = cell_m * cell_m
    if has_buildings:
        bcell = cell_of(bxy[:, 0], bxy[:, 1])
        floors = np.maximum(1, np.round(bheight / 3.0))
        floor = np.bincount(bcell, weights=barea * floors, minlength=n) / cell_m2
        cover = np.bincount(bcell, weights=barea, minlength=n) / cell_m2
        count = np.bincount(bcell, minlength=n)
        with np.errstate(invalid="ignore", divide="ignore"):
            height = np.bincount(bcell, weights=bheight, minlength=n) / count
        keep = np.flatnonzero((road_km > 0) | (count > 0))
    else:
        floor = cover = height = np.full(n, np.nan)
        keep = np.flatnonzero(road_km > 0)

    raw = np.column_stack([road_km / (cell_m2 / 1e6), major_share, free, peak, floor, cover, height])[keep]
    names = list(ZONE_FEATURES)
    if not has_buildings:
        raw, names = raw[:, :4], names[:4]
    if population:
        pxy, people = population["total"]
        total = np.bincount(cell_of(pxy[:, 0], pxy[:, 1]), weights=people, minlength=n)
        columns, extra = [total / (cell_m2 / 1e6)], ["people_per_km2"]
        for group, (gxy, gpeople) in population.items():
            if group == "total":
                continue
            with np.errstate(invalid="ignore", divide="ignore"):
                columns.append(np.bincount(cell_of(gxy[:, 0], gxy[:, 1]), weights=gpeople, minlength=n) / total)
            extra.append(f"share_{group}")
        raw = np.column_stack([raw, np.column_stack(columns)[keep]])
        names += extra
    # A cell with buildings but no road has no road speeds (and one without
    # residents no age shares): it gets the column median rather than drop it.
    raw[:, 0] = np.nan_to_num(raw[:, 0])
    for c in range(raw.shape[1]):
        col = raw[:, c]
        col[~np.isfinite(col)] = np.nanmedian(col) if np.isfinite(col).any() else 0.0
    # A feature (nearly) the same in every cell carries nothing; Meta's age
    # and sex layers, for one, are the total times one national share.
    flat = [c for c in range(raw.shape[1]) if np.std(raw[:, c]) <= 1e-3 * max(abs(np.mean(raw[:, c])), 1e-9)]
    dropped = [names[c] for c in flat]
    if flat:
        live = [c for c in range(raw.shape[1]) if c not in flat]
        raw, names = raw[:, live], [names[c] for c in live]
    x = raw.copy()
    for c, name in enumerate(names):
        if name in ("road_km_per_km2", "floor_m2_per_m2", "building_cover", "people_per_km2"):
            x[:, c] = np.log1p(x[:, c])
    x = (x - x.mean(axis=0)) / np.where(x.std(axis=0) > 0, x.std(axis=0), 1.0)

    # Cells that share an edge (diagonal cells touch at a corner only, which
    # would make a zone of two pieces).
    index = np.full(n, -1)
    index[keep] = np.arange(len(keep))
    ci, cj = keep // ny, keep % ny
    rows, cols = [], []
    for di, dj in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        ni, nj = ci + di, cj + dj
        ok = (ni >= 0) & (ni < nx) & (nj >= 0) & (nj < ny)
        other = np.full(len(keep), -1)
        other[ok] = index[ni[ok] * ny + nj[ok]]
        hit = other >= 0
        rows += list(np.flatnonzero(hit))
        cols += list(other[hit])
    connectivity = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(keep), len(keep))).tocsr()
    n_zones = min(n_zones, len(keep))
    # Cells cut off from the rest (across the sea or a gap with no roads or
    # buildings) form separate components; Ward is run on each, zones shared
    # out by cell count, so no zone spans a gap.
    from scipy.sparse.csgraph import connected_components

    parts, part = connected_components(connectivity, directed=False)
    sizes = np.bincount(part, minlength=parts)
    # Fragments under `min_piece` cells (a pier, an airport apron) get no zone
    # of their own; their roads snap to the nearest zone below.
    big = sizes >= min_piece if (sizes >= min_piece).any() else sizes == sizes.max()
    if not big.all():
        kept = big[part]
        keep, x, raw, part = keep[kept], x[kept], raw[kept], part[kept]
        connectivity = connectivity[kept][:, kept]
        parts, part = np.unique(part, return_inverse=True)
        parts = len(parts)
        sizes = np.bincount(part, minlength=parts)
        n_zones = min(n_zones, len(keep))
    quota = np.maximum(1, np.floor(n_zones * sizes / sizes.sum()).astype(int))
    while quota.sum() > n_zones:
        quota[np.argmax(quota)] -= 1
    while quota.sum() < n_zones:
        quota[np.argmax(sizes / quota)] += 1
    labels = np.zeros(len(keep), dtype=np.int64)
    offset = 0
    for g in range(parts):
        member = np.flatnonzero(part == g)
        q = int(min(quota[g], len(member)))
        if q > 1:
            sub = connectivity[member][:, member]
            labels[member] = offset + AgglomerativeClustering(
                n_clusters=q, connectivity=sub, linkage="ward").fit_predict(x[member])
        else:
            labels[member] = offset
        offset += q
    n_zones = offset

    cells = [box(x0 + (c // ny) * cell_m, y0 + (c % ny) * cell_m,
                 x0 + (c // ny + 1) * cell_m, y0 + (c % ny + 1) * cell_m) for c in keep]
    zones = [Zone(f"data:{z}", "", f"data zone (ward over {cell_m:g} m cells)",
                  _polygonal(unary_union([cells[i] for i in np.flatnonzero(labels == z)])))
             for z in range(n_zones)]
    probe = ZoneMap(crs=model.crs, zones=zones, road_zone=np.zeros(0, np.int64), adjacency=[])
    road_zone = probe.locate(mid[:, 0], mid[:, 1], snap_m=math.inf)
    zone_map = ZoneMap(crs=model.crs, zones=zones, road_zone=road_zone, adjacency=_adjacency(zones),
                       source=f"{ZONE_ATTRIBUTION} Data zones from roads (OSM, Tari'ak speeds)"
                              + (" and Beirut 001 buildings." if has_buildings else "."))

    explained, by_feature = _explained(x, labels, names)
    profiles = []
    for z in range(n_zones):
        member = labels == z
        profiles.append({"zone_id": f"data:{z}", "cells": int(member.sum()),
                         "area_km2": round(member.sum() * cell_m2 / 1e6, 3),
                         "parts": len(zones[z].area.geoms) if isinstance(zones[z].area, MultiPolygon) else 1,
                         **{name: round(float(np.mean(raw[member, c])), 3) for c, name in enumerate(names)}})
    result = ZoneResult(zone_map, cell_m, cells, labels, raw, names, explained, by_feature, profiles, dropped)

    comparison = None
    if compare is not None:
        centres = np.asarray([(c.centroid.x, c.centroid.y) for c in cells])
        located = compare.locate(centres[:, 0], centres[:, 1], snap_m=cell_m)
        inside = located >= 0
        theirs, theirs_by = _explained(x[inside], located[inside], names)
        mine, mine_by = _explained(x[inside], labels[inside], names)
        comparison = {
            "zones_compared": len(compare), "data_zones": n_zones, "cells_compared": int(inside.sum()),
            "explained_by_compared_zones": theirs, "explained_by_data_zones": mine,
            "by_feature": {name: {"compared": theirs_by[name], "data": mine_by[name]} for name in names},
            "note": ("Ward merges cells to keep exactly this score high, so the data zones win it by "
                     "construction; the question is by how much, and whether admin lines cut across "
                     "areas that behave alike."),
        }
    return result, comparison


def _explained(x: np.ndarray, labels: np.ndarray, names: list[str]) -> tuple[float, dict[str, float]]:
    """Share of the (standardized) variance that lies between groups: 1 - within / total."""

    total = ((x - x.mean(axis=0)) ** 2).sum(axis=0)
    within = np.zeros(x.shape[1])
    for g in np.unique(labels):
        part = x[labels == g]
        within += ((part - part.mean(axis=0)) ** 2).sum(axis=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        each = np.where(total > 0, 1 - within / total, 0.0)
    overall = float(1 - within.sum() / total.sum()) if total.sum() > 0 else 0.0
    return round(overall, 3), {name: round(float(v), 3) for name, v in zip(names, each)}


# --------------------------------------------------------------------------- population


def population_points(path: str, crs: str, bounds: tuple[float, float, float, float] | None = None,
                      ) -> tuple[np.ndarray, np.ndarray]:
    """(xy in `crs`, people) of the populated cells of a lon/lat population raster.

    Made for Meta / CIESIN's 30 m Lebanon grids (CC BY, HDX), cropped to the
    city; `bounds` (x0, y0, x1, y1 in `crs`) keeps only the cells inside.
    """

    import rasterio
    from rasterio.transform import xy as cell_xy

    zone, north = _utm_zone(crs)
    with rasterio.open(path) as src:
        data = src.read(1).astype(float)
        if src.nodata is not None and np.isfinite(src.nodata):
            data[data == src.nodata] = np.nan
        rows, cols = np.nonzero(np.isfinite(data) & (data > 0))
        lon, lat = cell_xy(src.transform, rows, cols)
    out = np.asarray([lonlat_to_utm(a, b, zone, north) for a, b in zip(lon, lat)], float).reshape(-1, 2)
    people = data[rows, cols]
    if bounds is not None:
        x0, y0, x1, y1 = bounds
        inside = (out[:, 0] >= x0) & (out[:, 0] <= x1) & (out[:, 1] >= y0) & (out[:, 1] <= y1)
        out, people = out[inside], people[inside]
    return out, people


# --------------------------------------------------------------------------- stop candidates


@dataclass
class Stops:
    walk_m: float
    residents: float
    served: float
    covered: float
    stops: list[dict[str, Any]]
    unserved_xy: np.ndarray
    unserved_residents: np.ndarray
    routes: list[LineString]
    beyond_roads: float = 0.0  # residents farther than `reach_m` from every modelled road, left out


def bus_route_lines(model: TrafficModel) -> list[LineString]:
    zone, north = _utm_zone(model.crs)
    lines = []
    for route in model.bus_routes:
        for path in route.get("paths", []):
            xy = [lonlat_to_utm(lon, lat, zone, north) for lon, lat in path]
            if len(xy) >= 2:
                lines.append(LineString(xy))
    return lines


def stop_candidates(model: TrafficModel, homes_xy: np.ndarray, residents: np.ndarray, *, walk_m: float = 400.0,
                    cover: float = 0.8, max_stops: int = 40, seed: int = 0, reach_m: float | None = 300.0) -> Stops:
    """Stops for the homes beyond `walk_m` of every bus route (weighted KMeans).

    The number of stops grows until `cover` of those residents are within
    `walk_m` of a stop (or `max_stops`). Each centre is moved to the nearest
    point of a road in `BUS_CLASSES`, and coverage is counted after that move.
    Homes farther than `reach_m` from every road of the model lie where the
    road model (and so its bus routes) does not reach; they are left out and
    counted in `beyond_roads`.
    """

    from sklearn.cluster import KMeans

    beyond = 0.0
    if reach_m is not None:
        _, road_gap = STRtree([LineString(g) for g in model.geometry]).query_nearest(
            shapely_points(homes_xy[:, 0], homes_xy[:, 1]), return_distance=True, all_matches=False)
        near = road_gap <= reach_m
        beyond = float(residents[~near].sum())
        homes_xy, residents = homes_xy[near], residents[near]
    routes = bus_route_lines(model)
    route_tree = STRtree(routes) if routes else None
    homes = shapely_points(homes_xy[:, 0], homes_xy[:, 1])
    if route_tree is not None:
        _, gap = route_tree.query_nearest(homes, return_distance=True, all_matches=False)
    else:
        gap = np.full(len(homes_xy), np.inf)
    far = gap > walk_m
    uxy, ures = homes_xy[far], residents[far]
    total = float(residents.sum())
    served = total - float(ures.sum())

    bus = [i for i, h in enumerate(model.highway) if h in BUS_CLASSES]
    bus_lines = [LineString(model.geometry[i]) for i in bus]
    tree = STRtree(bus_lines)

    def snapped(centres: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        near = tree.query_nearest(shapely_points(centres[:, 0], centres[:, 1]), all_matches=False)[1]
        out = []
        for c, j in zip(centres, near):
            line = bus_lines[j]
            p = line.interpolate(line.project(shapely_points(c[0], c[1])))
            out.append((p.x, p.y))
        return np.asarray(out), np.asarray([bus[j] for j in near])

    def coverage(stops_xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        d = np.hypot(uxy[:, None, 0] - stops_xy[None, :, 0], uxy[:, None, 1] - stops_xy[None, :, 1])
        nearest = d.argmin(axis=1)
        return nearest, d[np.arange(len(uxy)), nearest] <= walk_m

    best = (np.zeros((0, 2)), np.zeros(0, int), np.zeros(len(uxy), int), np.zeros(len(uxy), bool))
    if len(uxy) and ures.sum() > 0:
        for k in range(1, min(max_stops, len(uxy)) + 1):
            centres = KMeans(n_clusters=k, n_init=5, random_state=seed).fit(uxy, sample_weight=ures).cluster_centers_
            sxy, road = snapped(centres)
            nearest, ok = coverage(sxy)
            best = (sxy, road, nearest, ok)
            if ures[ok].sum() >= cover * ures.sum():
                break
    sxy, road, nearest, ok = best
    zone, north = _utm_zone(model.crs)
    stops = []
    for s in range(len(sxy)):
        mine = ok & (nearest == s)
        route_gap = (float(route_tree.query_nearest(shapely_points(*sxy[s]), return_distance=True,
                                                    all_matches=False)[1][0]) if routes else None)
        lon, lat = utm_to_lonlat(float(sxy[s, 0]), float(sxy[s, 1]), zone, north)
        stops.append({"residents_within_walk": round(float(ures[mine].sum())), "homes": int(mine.sum()),
                      "road": int(road[s]), "street": (model.name[road[s]] if model.name else "") or "",
                      "road_class": model.highway[road[s]],
                      "metres_to_nearest_route": round(route_gap) if route_gap is not None else None,
                      "lon": round(lon, 6), "lat": round(lat, 6), "_xy": sxy[s]})
    stops.sort(key=lambda d: -d["residents_within_walk"])
    for i, d in enumerate(stops):
        d["stop"] = i
    return Stops(walk_m, round(total), round(served), round(float(ures[ok].sum())) if len(ok) else 0,
                 stops, uxy, ures, routes, round(beyond))


# --------------------------------------------------------------------------- GeoJSON


def _lonlat_geometry(geometry: Any, crs: str) -> dict:
    zone, north = _utm_zone(crs)

    def walk(c: Any) -> Any:
        if isinstance(c, (list, tuple)) and c and isinstance(c[0], (int, float)):
            lon, lat = utm_to_lonlat(float(c[0]), float(c[1]), zone, north)
            return [round(lon, 6), round(lat, 6)]
        return [walk(v) for v in c]

    g = mapping(geometry)
    return {"type": g["type"], "coordinates": walk(g["coordinates"])}


def feature_collection(features: list[dict], attribution: str) -> dict:
    return {"type": "FeatureCollection", "attribution": attribution, "features": features}


def day_types_geojson(model: TrafficModel, types: DayTypes) -> dict:
    by_id = {c["cluster"]: c for c in types.clusters}
    feats = []
    for i, c in zip(types.roads, types.labels):
        feats.append({"type": "Feature", "geometry": _lonlat_geometry(LineString(model.geometry[i]), model.crs),
                      "properties": {"road": int(i), "cluster": int(c), "label": by_id[int(c)]["label"],
                                     "highway": model.highway[i], "street": model.name[i] if model.name else ""}})
    return feature_collection(feats, model.source)


def hotspots_geojson(model: TrafficModel, spots: Hotspots) -> dict:
    feats = []
    for d, area in zip(spots.hotspots, spots.areas):
        props = {k: v for k, v in d.items() if not k.startswith("_") and k != "roads"}
        props["road_count"] = len(d["roads"])
        feats.append({"type": "Feature", "geometry": _lonlat_geometry(area, model.crs), "properties": props})
    return feature_collection(feats, model.source)


def zones_geojson(result: ZoneResult) -> dict:
    feats = []
    for zone, profile in zip(result.zones.zones, result.profiles):
        feats.append({"type": "Feature", "geometry": _lonlat_geometry(zone.area, result.zones.crs),
                      "properties": profile})
    return feature_collection(feats, result.zones.source)


def stops_geojson(model: TrafficModel, stops: Stops) -> dict:
    feats = []
    for d in stops.stops:
        props = {k: v for k, v in d.items() if not k.startswith("_")}
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [d["lon"], d["lat"]]},
                      "properties": props})
    return feature_collection(feats, model.source)


# --------------------------------------------------------------------------- viewer


def _read_json(path: Any) -> Any:
    import json
    from pathlib import Path

    return json.loads(Path(path).read_text(encoding="utf-8"))


def _rounded_lonlat(geometry: dict, digits: int = 6) -> dict:
    def walk(c: Any) -> Any:
        if isinstance(c, (list, tuple)) and c and isinstance(c[0], (int, float)):
            return [round(float(c[0]), digits), round(float(c[1]), digits)]
        return [walk(v) for v in c]

    return {"type": geometry["type"], "coordinates": walk(geometry["coordinates"])}


def _public_source(text: str) -> str:
    """Drop a leading local file path ("C:/private/x.tif: Meta ...") so the page names the source only."""
    head, sep, tail = str(text).partition(": ")
    looks_like_path = "/" in head or "\\" in head
    return tail if sep and looks_like_path else str(text)


def viewer_layers(directory: Any) -> dict[str, Any]:
    """The clustering outputs in `directory` as one lon/lat payload for the viewer's Clusters lens.

    Reads what is there, by the names docs/clustering.md uses: day-types,
    hotspots, zones-data-people (else zones-data) with its report, zones-admin
    (a build-zones map, drawn as outlines to compare), and stops-meta (else
    stops). A missing file leaves its layer out.
    """

    from pathlib import Path

    folder = Path(directory)
    if not folder.is_dir():
        raise FileNotFoundError(f"{folder} is not a folder of clustering outputs")
    out: dict[str, Any] = {"schema": "dynacity-clustering-view/1", "layers": []}

    def first(*names: str) -> Path | None:
        return next((folder / n for n in names if (folder / n).exists()), None)

    geo, rep = first("day-types.geojson"), first("day-types.json")
    if geo and rep:
        report = _read_json(rep)
        keep = ("cluster", "label", "roads", "km", "slowest_hour", "slowest_share", "morning_share", "evening_share",
                "profile")
        out["day_types"] = {
            "clusters": [{k: c[k] for k in keep} for c in report["clusters"]],
            "silhouette": report.get("silhouette_by_k", {}).get(str(report["k"])),
            "rerun_ari": report.get("rerun_agreement_ari"), "class_ami": report.get("road_class_ami"),
            "roads": [{"cluster": f["properties"]["cluster"], "street": f["properties"].get("street") or "",
                       "highway": f["properties"].get("highway", ""),
                       "path": _rounded_lonlat(f["geometry"])["coordinates"]} for f in _read_json(geo)["features"]],
        }
        out["layers"].append("day_types")
    geo, rep = first("hotspots.geojson"), first("hotspots.json")
    if geo and rep:
        report = _read_json(rep)
        out["hotspots"] = {
            "hour": report.get("hour"), "below": report.get("below"),
            "features": [{"type": "Feature", "geometry": _rounded_lonlat(f["geometry"]), "properties": f["properties"]}
                         for f in _read_json(geo)["features"]],
        }
        out["layers"].append("hotspots")
    geo = first("zones-data-people.geojson", "zones-data.geojson")
    if geo:
        report_path = geo.with_name(geo.name.replace(".geojson", ".report.json"))
        report = _read_json(report_path) if report_path.exists() else {}
        admin = []
        admin_path = first("zones-admin.json")
        if admin_path:
            zones = ZoneMap.load(admin_path)
            admin = [{"type": "Feature", "geometry": _lonlat_geometry(z.area, zones.crs),
                      "properties": {"zone_id": z.zone_id, "name": z.name, "source": z.source}} for z in zones.zones]
        out["zones"] = {
            "features": [{"type": "Feature", "geometry": _rounded_lonlat(f["geometry"]), "properties": f["properties"]}
                         for f in _read_json(geo)["features"]],
            "admin": admin, "features_used": report.get("features", []),
            "dropped_features": report.get("dropped_features", {}), "explained": report.get("explained"),
            "comparison": {k: v for k, v in (report.get("comparison") or {}).items() if k != "note"},
            "single_cell_zones": report.get("single_cell_zones"),
        }
        out["layers"].append("zones")
    geo = first("stops-meta.geojson", "stops.geojson")
    if geo and geo.with_suffix(".json").exists():
        report = _read_json(geo.with_suffix(".json"))
        out["stops"] = {
            "walk_m": report["walk_m"], "residents": report["residents"],
            "near_a_route": report["residents_near_a_route"], "newly_within_walk": report["residents_newly_within_walk"],
            "beyond_the_road_model": report.get("residents_beyond_the_road_model"), "source": _public_source(report.get("source", "")),
            "features": _read_json(geo)["features"],
        }
        out["layers"].append("stops")
    if not out["layers"]:
        raise FileNotFoundError(f"no clustering outputs in {folder}")
    return out


POVERTY_ORDER = ("None poor", "Minority poor", "Half poor/half not poor", "Majority poor", "All poor", "Not residential")


def poverty_zones(shp_path: Any) -> dict[str, Any]:
    """UN-Habitat's 2020 socio-economic classification of the post-blast zones, as lon/lat GeoJSON.

    Reads the shapefile directly (polygons, WGS84; attributes from the .dbf,
    UTF-8 as its .cpg says), so no GIS library is needed. Licence: humanitarian
    use only; serve it privately and never publish it.
    """

    import struct
    from pathlib import Path

    shp = Path(shp_path)
    raw, table = shp.read_bytes(), shp.with_suffix(".dbf").read_bytes()
    count, header, size = struct.unpack("<IHH", table[4:12])
    fields, offset = [], 32
    while table[offset] != 0x0D:
        fields.append((table[offset:offset + 11].split(b"\0")[0].decode(), table[offset + 16]))
        offset += 32
    rows = []
    for i in range(count):
        record, pos, row = table[header + i * size + 1: header + (i + 1) * size], 0, {}
        for name, width in fields:
            row[name] = record[pos:pos + width].decode("utf-8", "replace").replace("\xa0", " ").strip()
            pos += width
        rows.append(row)
    shapes, pos = [], 100
    while pos < len(raw):
        _, length = struct.unpack(">ii", raw[pos:pos + 8])
        record = raw[pos + 8: pos + 8 + 2 * length]
        pos += 8 + 2 * length
        if struct.unpack("<i", record[:4])[0] != 5:
            shapes.append(None)
            continue
        parts, points = struct.unpack("<ii", record[36:44])
        starts = list(struct.unpack(f"<{parts}i", record[44:44 + 4 * parts])) + [points]
        xy = np.frombuffer(record[44 + 4 * parts: 44 + 4 * parts + 16 * points], dtype="<f8").reshape(-1, 2)
        shapes.append([[[round(float(x), 6), round(float(y), 6)] for x, y in xy[starts[k]:starts[k + 1]]]
                       for k in range(parts)])
    if len(shapes) != len(rows):
        raise ValueError(f"{shp}: {len(shapes)} shapes but {len(rows)} attribute rows")
    klass = next((n for n, _ in fields if n.startswith("UN_Hab")), None)
    if klass is None:
        raise ValueError(f"{shp}: no UN-Habitat class field")
    features = []
    for rings, row in zip(shapes, rows):
        if not rings:
            continue
        label = row[klass]
        features.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": rings},
                         "properties": {"class": label,
                                        "rank": POVERTY_ORDER.index(label) if label in POVERTY_ORDER else -1,
                                        "cadastre": row.get("Cadaster_1", ""), "district": row.get("District_1", ""),
                                        "zone": row.get("zone_numbe", "")}})
    return {"schema": "dynacity-poverty-zones/1", "classes": list(POVERTY_ORDER), "features": features,
            "source": "UN-Habitat, Socio-economic classification of affected zones, 30 Sep 2020 (HDX)",
            "licence": "Humanitarian use only: private viewing; do not publish or redistribute.",
            "limits": "Post-blast operational zones only (about 27 km2), rated in 2020."}
