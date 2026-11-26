"""Zheng et al. (2023)'s own communities, solved exactly on their agent's plots (docs/paper-exact-vs-rl.md, E2).

Zheng, Lin, Zhao, Wu, Jin & Li, "Spatial planning of urban communities via deep reinforcement learning",
Nature Computational Science 3, 748-762 (2023); code and data `tsinghua-fib-lab/DRL-urban-planning` (MIT).

Their agent both cuts plots and gives them uses. This module keeps the plots their trained agent produced
(`results/hlg.geojson`, `results/dhm.geojson`) and asks only the second question exactly: which use on which
plot maximises their own land-use reward, under their own rules. It is an integer program with exact
linearisations; nothing is approximated except floating point.

Their reward, ported from `urban_planning/envs/plan_client.py` and `city.py` (land-use stage, released
configs: life_circle_weight 4, greenness_weight 1, road_network_weight 0, weight_by_area false):

- life circle = mean over residential plots of the share of the five services (shopping = business,
  working = office, education = school, medical care = large or small hospital, entertainment = recreation)
  whose nearest plot centroid is within 500 m of the plot's centroid, in a straight line,
  plus 0.05 x decentralisation (mean pairwise centroid distance within each service, averaged over services,
  over the grid diagonal);
- greenness = share of residential area within 300 m of a green plot (large green, or leftover land, which
  becomes small green) of at least 2,000 m2;
- reward = 4 x life circle + 1 x greenness.

Their rules on a plot partition: each required service and large green gets exactly its count (the agent
stops at the count), residential reaches at least its share of the community area, a plot takes a use only
if its area is at least that use's minimum (their action mask), and every other plot becomes small green.
Their maximum areas are only slicing targets (their own plans exceed them), and the school/hospital adjacency
rules are off in the released data, so neither is a constraint here.

The integer program:
- x[i, t] binary: plot i takes use t (allowed when area_i >= min_area[t]); one use per plot; counts; ratio.
- z[i, k] <= x[i, res] and <= sum of x[j, t in k] over plots j within 500 m: plot i is residential and served.
- h = efficiency: 5 * sum_i h * x[i, res] <= sum z, with h * x[i, res] linearised exactly (h in [0, 1]).
- w[i, j, k] <= y[i, k], y[j, k] for pairs: decentralisation, exact because counts are fixed.
- greenness: each candidate residential plot is cut into atoms by the 300 m buffers of the plots that could
  be green; an atom counts when its plot is residential and one of its buffers' plots is green;
  g * (residential area) <= covered area, linearised the same way as h.

The data are read without running anything from the source repository: the pickles only hold pandas and
geopandas tables, and `read_init_plan` rebuilds them from inert placeholders (geometry is plain WKB).
"""

from __future__ import annotations

import hashlib
import json
import math
import pickle
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import numpy as np

# Use ids from their urban_planning/envs/city_config.py.
OUTSIDE, FEASIBLE, ROAD, BOUNDARY = 0, 1, 2, 3
RESIDENTIAL, BUSINESS, OFFICE, GREEN_L, GREEN_S, SCHOOL, HOSPITAL_L, HOSPITAL_S, RECREATION = range(4, 13)
USE_NAMES = {RESIDENTIAL: "residential", BUSINESS: "business", OFFICE: "office", GREEN_L: "green_l",
             GREEN_S: "green_s", SCHOOL: "school", HOSPITAL_L: "hospital_l", HOSPITAL_S: "hospital_s",
             RECREATION: "recreation"}
USE_IDS = {name: i for i, name in USE_NAMES.items()}
SERVICES = (("shopping", (BUSINESS,)), ("working", (OFFICE,)), ("education", (SCHOOL,)),
            ("medical care", (HOSPITAL_L, HOSPITAL_S)), ("entertainment", (RECREATION,)))
GREEN = (GREEN_L, GREEN_S)
GREEN_AREA_THRESHOLD = 2000.0
LIFE_CIRCLE_M = 500.0
GREEN_REACH_M = 300.0
DECENTRALISATION_WEIGHT = 0.05
RATIO_EPSILON = 1e-4  # their PlanClient.EPSILON on the residential ratio
ATOM_MIN_M2 = 1e-6
FLOOR_MARGIN = 1e-5  # a count must beat the floor by this share; above HiGHS's 1e-6 feasibility tolerance


# --- reading their files ---------------------------------------------------------------------------------

_ALLOWED_PICKLE_GLOBALS = {
    ("_new_Index", "Index"), ("geopandas.array", "GeometryArray"), ("geopandas.geodataframe", "GeoDataFrame"),
    ("numpy", "ndarray"), ("numpy", "dtype"), ("numpy.core.multiarray", "_reconstruct"),
    ("numpy._core.multiarray", "_reconstruct"), ("pandas._libs.internals", "_unpickle_block"),
    ("pandas.core.indexes.base", "_new_Index"), ("pandas.core.indexes.base", "Index"),
    ("pandas.core.indexes.numeric", "Int64Index"), ("pandas.core.indexes.range", "RangeIndex"),
    ("pandas.core.internals.managers", "BlockManager"), ("pyproj.crs.crs", "CRS"),
}


class _Inert:
    """Stands in for every class a pickle names: it only records its arguments and state."""

    args: tuple = ()
    state: Any = None
    qualname = ""

    def __init__(self, *args, **kwargs):
        self.args = args

    def __setstate__(self, state):
        self.state = state


class _InertUnpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str):
        if (module, name) == ("builtins", "slice"):
            return slice
        if (module, name) not in _ALLOWED_PICKLE_GLOBALS:
            raise pickle.UnpicklingError(f"refusing {module}.{name}: not a plain pandas/geopandas table")
        return type(name, (_Inert,), {"qualname": f"{module}.{name}"})


def _array(stub: _Inert) -> np.ndarray:
    _, shape, dtype, fortran, raw = stub.state
    code = dtype.args[0]
    if code.startswith("O"):
        out = np.empty(len(raw), dtype=object)
        out[:] = raw
        return out.reshape(shape)
    order = dtype.state[1] if dtype.state and dtype.state[1] in "<>" else ""
    return np.frombuffer(raw, dtype=np.dtype(order + code)).reshape(shape, order="F" if fortran else "C")


def read_init_plan(path: str | Path) -> dict[str, np.ndarray]:
    """Columns of their `init_plan*.pickle` GeoDataFrame, with geometry as shapely objects."""
    import shapely

    with open(path, "rb") as handle:
        root = _InertUnpickler(handle).load()
    gdf = root["gdf"] if isinstance(root, dict) else root
    manager = gdf.state["_mgr"]
    blocks, axes = manager.args
    columns = list(_array(axes[0].args[1]["data"]))
    out: dict[str, np.ndarray] = {}
    for block in blocks:
        values, placement, _ = block.args
        if values.qualname.endswith("GeometryArray"):
            data = np.asarray(shapely.from_wkb(list(_array(values.state[0]))), dtype=object)[None, :]
        else:
            data = _array(values)
        for row, column in enumerate(range(*placement.indices(len(columns)))):
            out[columns[column]] = data[row]
    return out


def read_objectives(text: str) -> dict:
    """Their objectives YAML (nested mappings, lists of scalars, numbers), without a YAML library."""
    root: dict = {}
    stack: list[tuple[int, Any]] = [(-1, root)]
    pending: tuple[dict, str] | None = None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        item = line.strip()
        while stack and indent <= stack[-1][0] and not (item.startswith("- ") and isinstance(stack[-1][1], list)
                                                         and indent == stack[-1][0]):
            stack.pop()
        if item.startswith("- "):
            if pending is not None:
                parent, key = pending
                parent[key] = []
                stack.append((indent, parent[key]))
                pending = None
            stack[-1][1].append(_scalar(item[2:].strip()))
            continue
        if pending is not None:
            parent, key = pending
            parent[key] = {}
            stack.append((indent - 1, parent[key]))
            pending = None
        key, _, value = item.partition(":")
        container = stack[-1][1]
        if value.strip():
            container[key.strip()] = _scalar(value.strip())
        else:
            pending = (container, key.strip())
    return root


def _scalar(text: str) -> Any:
    if re.fullmatch(r"[+-]?\d+", text):
        return int(text)
    try:
        return float(text)
    except ValueError:
        return text.strip("'\"")


@dataclass
class Community:
    """Their agent's final plots for one community, with their objectives."""

    name: str
    plot_ids: list[int]
    polygons: list  # shapely polygons, metres
    uses: np.ndarray  # the agent's use per plot
    community_area: float
    grid_diagonal: float
    counts: dict[int, int]
    residential_ratio: float
    min_area: dict[int, float]
    preset: dict[int, int] = field(default_factory=dict)  # plots already in use in their initial plan
    areas: np.ndarray = field(init=False)
    centroids: np.ndarray = field(init=False)

    def __post_init__(self):
        self.areas = np.array([p.area for p in self.polygons])
        self.centroids = np.array([[p.centroid.x, p.centroid.y] for p in self.polygons])

    @property
    def residential_target(self) -> float:
        """Residential area at which their agent stops placing housing (their done test, with its tolerance)."""
        return (self.residential_ratio - RATIO_EPSILON) * self.community_area

    @property
    def residential_open(self) -> bool:
        """Whether their agent places any housing: only while the plots already in use fall short of the share."""
        preset = sum(self.areas[i] for i, u in self.preset.items() if u == RESIDENTIAL)
        return preset < self.residential_target

    def allowed(self, plot: int, use: int) -> bool:
        if plot in self.preset:  # their agent only plans open land; plots already in use keep their use
            return use == self.preset[plot]
        if use == RESIDENTIAL and not self.residential_open:
            return False
        if use not in (RESIDENTIAL, GREEN_S) and self.counts.get(use, 0) == 0:
            return False  # their agent places only the uses its objectives ask for; the rest becomes small green
        return use == GREEN_S or self.areas[plot] >= self.min_area.get(use, 0.0)


def load_community(plan_geojson: str | Path, objectives_yaml: str | Path, init_plan: str | Path) -> Community:
    """Their published final plan (its plots and uses), objectives and initial plan (for the community area)."""
    from shapely.geometry import shape

    objectives = read_objectives(Path(objectives_yaml).read_text(encoding="utf-8"))
    collection = json.loads(Path(plan_geojson).read_text(encoding="utf-8"))
    ids, polygons, uses = [], [], []
    for feature in collection["features"]:
        props = feature["properties"]
        if not props.get("existence") or props.get("type") not in USE_NAMES:
            continue
        geometry = shape(feature["geometry"])
        if geometry.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        ids.append(int(props["id"]))
        polygons.append(geometry)
        uses.append(int(props["type"]))
    init = read_init_plan(init_plan)
    # Plots already in use in their initial plan (homes, and some services and green) are not the agent's
    # to plan; each appears unchanged in the final plan.
    preset: dict[int, int] = {}
    for kind, geometry, exists in zip(init["type"], init["geometry"], init["existence"]):
        if not exists or int(kind) not in USE_NAMES or geometry.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        hits = [i for i, p in enumerate(polygons) if p.symmetric_difference(geometry).area < 1.0]
        if len(hits) != 1 or uses[hits[0]] != int(kind):
            raise ValueError(f"an initial {USE_NAMES[int(kind)]} plot does not appear unchanged in {plan_geojson}")
        preset[hits[0]] = int(kind)
    community_area = float(sum(g.area for g, t, e in zip(init["geometry"], init["type"], init["existence"])
                               if e and t != OUTSIDE and g.geom_type in ("Polygon", "MultiPolygon")))
    info = objectives["community"]
    cell = float(info.get("cell_edge_length", 1))
    if cell != 1:
        raise ValueError("only cell_edge_length 1 (metre coordinates) is supported, as in the released data")
    goals = objectives["objectives"]
    return Community(
        name=str(info["name"]), plot_ids=ids, polygons=polygons, uses=np.array(uses),
        community_area=community_area, grid_diagonal=math.hypot(info["grid_cols"], info["grid_rows"]),
        counts={USE_IDS[k]: int(v) for k, v in goals.get("count", {}).items()},
        residential_ratio=float(goals.get("ratio", {}).get("residential", 0.0)),
        min_area={USE_IDS[k]: float(v) for k, v in objectives["constraints"]["min_area"].items()}, preset=preset)


# --- their reward, ported ----------------------------------------------------------------------------------

def evaluate(c: Community, uses: Iterable[int], life_circle_weight: float = 4.0,
             greenness_weight: float = 1.0, spread_weight: float = DECENTRALISATION_WEIGHT) -> dict:
    """Their land-use reward for one use per plot, as `get_life_circle_reward` and `get_greenness_reward`."""
    from shapely.ops import unary_union

    uses = np.asarray(list(uses))
    res = np.flatnonzero(uses == RESIDENTIAL)
    distances, spreads, shares = [], [], {}
    for name, members in SERVICES:
        where = np.flatnonzero(np.isin(uses, members))
        if len(where) == 0:
            continue
        d = np.linalg.norm(c.centroids[res][:, None, :] - c.centroids[where][None, :, :], axis=2).min(axis=1)
        distances.append(d)
        if len(where) > 1:
            pair = np.linalg.norm(c.centroids[where][:, None, :] - c.centroids[where][None, :, :], axis=2)
            spreads.append(float(np.mean(pair[pair > 0])))
    within = np.column_stack(distances) <= LIFE_CIRCLE_M if distances else np.zeros((len(res), 0), bool)
    per_home = within.sum(axis=1) / max(within.shape[1], 1)
    efficiency = float(per_home.mean()) if len(res) else 0.0
    decentralisation = float(np.mean(spreads)) / c.grid_diagonal if spreads else 0.0
    present = [name for name, members in SERVICES if np.isin(uses, members).any()]
    for j, name in enumerate(present):
        shares[name] = float(within[:, j].mean()) if len(res) else 0.0
    life_circle = efficiency + spread_weight * decentralisation
    green = [c.polygons[i] for i in np.flatnonzero(np.isin(uses, GREEN)) if c.areas[i] >= GREEN_AREA_THRESHOLD]
    residential = unary_union([c.polygons[i] for i in res])
    cover = unary_union([g.buffer(GREEN_REACH_M) for g in green]) if green else None
    greenness = float(cover.intersection(residential).area / residential.area) if cover is not None and len(res) \
        else 0.0
    area_weighted = float(np.average(per_home, weights=c.areas[res])) if len(res) else 0.0
    return {
        "reward": life_circle_weight * life_circle + greenness_weight * greenness,
        "life_circle": life_circle, "efficiency": efficiency, "decentralisation": decentralisation,
        "greenness": greenness, "services_within_500m": shares, "efficiency_area_weighted": area_weighted,
        "residential_plots": int(len(res)), "residential_share": float(c.areas[res].sum() / c.community_area),
        "use_counts": {USE_NAMES[u]: int((uses == u).sum()) for u in USE_NAMES},
    }


def check_rules(c: Community, uses: Iterable[int]) -> list[str]:
    """Their rules that a plan on these plots breaks (empty when it is a valid plan)."""
    uses = np.asarray(list(uses))
    problems = []
    for use, count in c.counts.items():
        if int((uses == use).sum()) != count:
            problems.append(f"{USE_NAMES[use]}: {int((uses == use).sum())} plots, {count} required")
    share = c.areas[uses == RESIDENTIAL].sum() / c.community_area
    if share - c.residential_ratio < -RATIO_EPSILON:
        problems.append(f"residential share {share:.4f} under {c.residential_ratio}")
    new = [i for i in np.flatnonzero(uses == RESIDENTIAL) if i not in c.preset]
    if new and c.areas[uses == RESIDENTIAL].sum() - max(c.areas[i] for i in new) >= c.residential_target:
        problems.append("more housing than their agent places: it stops once the residential share is reached")
    for i, use in enumerate(uses):
        if c.allowed(i, int(use)):
            continue
        if i in c.preset:
            problems.append(f"plot {c.plot_ids[i]}: {USE_NAMES[int(use)]}, but it is "
                            f"{USE_NAMES[c.preset[i]]} in their initial plan")
        elif int(use) == RESIDENTIAL and not c.residential_open:
            problems.append(f"plot {c.plot_ids[i]}: new housing, but the initial plan already meets the share")
        else:
            problems.append(f"plot {c.plot_ids[i]}: {USE_NAMES[int(use)]} on {c.areas[i]:.0f} m2, "
                            f"minimum {c.min_area.get(int(use), 0.0):.0f}")
    return problems


# --- the integer program -----------------------------------------------------------------------------------

def green_atoms(c: Community) -> dict[int, list[tuple[float, frozenset[int]]]]:
    """For each plot that could be residential: its area cut by the 300 m buffers of plots that could be green.

    Returns (area, plots whose buffer covers it) per piece, merged by the set of plots, uncovered area dropped.
    """
    from shapely import prepared

    can_green = [j for j in range(len(c.polygons)) if c.areas[j] >= GREEN_AREA_THRESHOLD]
    buffers = {j: c.polygons[j].buffer(GREEN_REACH_M) for j in can_green}
    out = {}
    for i in range(len(c.polygons)):
        if not c.allowed(i, RESIDENTIAL):
            continue
        plot = c.polygons[i]
        pieces = [(plot, frozenset())]
        for j in can_green:
            b = buffers[j]
            if not b.intersects(plot):
                continue
            pb = prepared.prep(b)
            split = []
            for geom, members in pieces:
                if pb.contains(geom):
                    split.append((geom, members | {j}))
                    continue
                if not pb.intersects(geom):
                    split.append((geom, members))
                    continue
                inside, outside = geom.intersection(b), geom.difference(b)
                if inside.area > ATOM_MIN_M2:
                    split.append((inside, members | {j}))
                if outside.area > ATOM_MIN_M2:
                    split.append((outside, members))
            pieces = split
        merged: dict[frozenset[int], float] = {}
        for geom, members in pieces:
            if members:
                merged[members] = merged.get(members, 0.0) + geom.area
        out[i] = [(area, members) for members, area in merged.items()]
    return out


class _Builder:
    def __init__(self):
        self.lb, self.ub, self.integer, self.cost = [], [], [], []
        self.rows, self.cols, self.vals, self.lo, self.hi = [], [], [], [], []
        self.n_rows = 0

    def var(self, lb=0.0, ub=1.0, integer=False, cost=0.0) -> int:
        self.lb.append(lb)
        self.ub.append(ub)
        self.integer.append(1 if integer else 0)
        self.cost.append(cost)
        return len(self.lb) - 1

    def row(self, terms: Iterable[tuple[int, float]], lo=-np.inf, hi=np.inf) -> None:
        for col, val in terms:
            self.rows.append(self.n_rows)
            self.cols.append(col)
            self.vals.append(val)
        self.lo.append(lo)
        self.hi.append(hi)
        self.n_rows += 1


def residential_count_range(c: Community) -> range:
    """Numbers of residential plots a valid plan can have on these plots."""
    fixed = [i for i, u in c.preset.items() if u == RESIDENTIAL]
    if not c.residential_open:
        return range(len(fixed), len(fixed) + 1)
    new = sorted((c.areas[i] for i in range(len(c.polygons)) if i not in c.preset and c.allowed(i, RESIDENTIAL)),
                 reverse=True)
    need = c.residential_target - sum(c.areas[i] for i in fixed)
    low = next((k for k in range(len(new) + 1) if sum(new[:k]) >= need), len(new) + 1)
    others = sum(c.counts.values()) - sum(1 for u in c.preset.values() if u != RESIDENTIAL)
    high = min(len(new), len(c.polygons) - len(c.preset) - others)
    return range(len(fixed) + max(low, 1), len(fixed) + high + 1)


def solve_exact(c: Community, life_circle_weight: float = 4.0, greenness_weight: float = 1.0, *,
                spread_weight: float = DECENTRALISATION_WEIGHT, fixed: Iterable[int] | None = None,
                atoms: dict | None = None, time_limit: float = 3600.0, mip_rel_gap: float = 1e-6,
                floor: float | None = None, workers: int = 1, incumbent: Iterable[int] | None = None) -> dict:
    """The best use per plot for their reward under their rules (scipy HiGHS), proven optimal when it says so.

    The life-circle term averages over residential plots, so one integer program is solved per number of
    residential plots R, where that average is linear. Each program must beat a floor: the best plan found
    so far when run one after another, or `floor` (say, the agent's own reward) when run in parallel. A
    count that cannot beat the floor ends as infeasible. `spread_weight` is their 0.05 on decentralisation;
    0 drops it. With `fixed`, the uses are fixed and the program only evaluates them: a check that it
    reproduces `evaluate` exactly. `time_limit` is per count.

    `bound` is a proven upper bound on the optimum whenever every count ran; it equals the objective (to
    `mip_rel_gap`) when `proven_optimal`. `incumbent` (one use per plot) starts as the best plan and raises
    the floor to its reward; it is returned when nothing beats it.
    """
    from concurrent.futures import ProcessPoolExecutor

    started = time.perf_counter()
    atoms = green_atoms(c) if atoms is None else atoms
    fixed = None if fixed is None else list(fixed)
    if fixed is not None:
        counts = [int((np.asarray(fixed) == RESIDENTIAL).sum())]
    else:
        span = list(residential_count_range(c))
        start = int((c.uses == RESIDENTIAL).sum())
        counts = sorted(span, key=lambda r: abs(r - start))  # near the agent's count first: a good floor early
    args = (c, life_circle_weight, greenness_weight, spread_weight)
    tolerance = max(mip_rel_gap, FLOOR_MARGIN)

    def count_bound(lifted: float | None, result: dict) -> float:
        if result["status"] == 0:
            return result["objective"] * (1 + mip_rel_gap)
        if result["status"] == 2:  # infeasible: nothing with this R beats the floor (or no valid plan at all)
            return -np.inf if lifted is None else lifted
        return result["bound"] if result.get("bound") is not None else np.inf  # time limit: its own bound

    def solve_all(todo: list[int], lifted: float | None) -> dict[int, tuple[float | None, dict]]:
        if workers > 1 and len(todo) > 1:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                futures = {R: pool.submit(_solve_count, *args, R, atoms, fixed, lifted, time_limit, mip_rel_gap)
                           for R in todo}
                return {R: (lifted, f.result()) for R, f in futures.items()}
        done, best_value = {}, None if lifted is None else lifted / (1 + FLOOR_MARGIN)
        for R in todo:
            level = None if best_value is None else best_value * (1 + FLOOR_MARGIN)
            result = _solve_count(*args, R, atoms, fixed, level, time_limit, mip_rel_gap)
            done[R] = (level, result)
            if result["objective"] is not None and (best_value is None or result["objective"] > best_value):
                best_value = result["objective"]
        return done

    def better(best: dict | None, records) -> dict | None:
        for _, r in records.values():
            if r["objective"] is not None and (best is None or r["objective"] > best["objective"]):
                best = r
        return best

    # A known plan (say, the optimum without the spread bonus) starts as the best plan and raises the floor.
    best = None
    if incumbent is not None and fixed is None:
        incumbent = [int(u) for u in incumbent]
        if check_rules(c, incumbent):
            raise ValueError(f"incumbent breaks their rules: {check_rules(c, incumbent)[:3]}")
        value = evaluate(c, incumbent, life_circle_weight, greenness_weight, spread_weight)["reward"]
        best = {"status": "incumbent", "objective": value, "uses": incumbent, "size": None,
                "residential_plots": incumbent.count(RESIDENTIAL)}
        floor = value if floor is None else max(floor, value)

    # Pass 1: every count, above the floor. Pass 2: the counts whose bound still exceeds the best plan, now
    # required to beat that plan, which is usually a much quicker proof that nothing does. Every plan and
    # every bound from either pass stays valid, so each count keeps its smaller bound.
    first = solve_all(counts, None if floor is None else floor * (1 + FLOOR_MARGIN))
    best = better(best, first)
    second: dict[int, tuple[float | None, dict]] = {}
    if best is not None and fixed is None:
        open_counts = [R for R in counts if count_bound(*first[R]) > best["objective"] * (1 + tolerance)]
        if open_counts:
            second = solve_all(open_counts, best["objective"] * (1 + FLOOR_MARGIN))
            best = better(best, second)
    bound, per_count = -np.inf, []
    for R in counts:
        entry = {k: v for k, v in first[R][1].items() if k != "uses"}
        count_best = count_bound(*first[R])
        if R in second:
            entry["second_pass"] = {k: v for k, v in second[R][1].items() if k != "uses"}
            count_best = min(count_best, count_bound(*second[R]))
        entry["count_bound"] = None if not np.isfinite(count_best) else float(count_best)
        per_count.append(entry)
        bound = max(bound, count_best)
    # Proven when no count can beat the best plan by more than the solver's gap or the floor margin.
    proven = best is not None and np.isfinite(bound) and bound <= best["objective"] * (1 + tolerance)
    out = {
        "proven_optimal": bool(proven),
        "proof_tolerance": tolerance,
        "objective": None if best is None else best["objective"],
        "bound": None if not np.isfinite(bound) else float(bound),
        "residential_plots": None if best is None else best["residential_plots"],
        "best_from": None if best is None else ("incumbent" if best["status"] == "incumbent" else "search"),
        "spread_weight": spread_weight,
        "per_residential_count": per_count,
        "size": None if best is None else best["size"],
        "solve_seconds": round(time.perf_counter() - started, 3),
    }
    if best is not None:
        out["uses"] = best["uses"]
    return out


def _solve_count(c: Community, life_circle_weight: float, greenness_weight: float, spread_weight: float, R: int,
                 atoms: dict, fixed: list[int] | None, floor: float | None, time_limit: float,
                 mip_rel_gap: float) -> dict:
    """One integer program with exactly R residential plots; `floor`: the objective must exceed it."""
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import csr_matrix

    started = time.perf_counter()
    P = len(c.polygons)
    uses = list(USE_NAMES)
    b = _Builder()
    x = {(i, u): b.var(integer=True) for i in range(P) for u in uses if c.allowed(i, u)}
    if fixed is not None:
        for (i, u), col in x.items():
            b.lb[col] = b.ub[col] = 1.0 if fixed[i] == u else 0.0
    for i in range(P):
        b.row([(x[i, u], 1.0) for u in uses if (i, u) in x], 1.0, 1.0)
    for use, count in c.counts.items():
        b.row([(x[i, use], 1.0) for i in range(P) if (i, use) in x], count, count)
    res_plots = [i for i in range(P) if (i, RESIDENTIAL) in x]
    b.row([(x[i, RESIDENTIAL], c.areas[i]) for i in res_plots],
          (c.residential_ratio - RATIO_EPSILON) * c.community_area, np.inf)
    b.row([(x[i, RESIDENTIAL], 1.0) for i in res_plots], R, R)
    new_res = [i for i in res_plots if i not in c.preset]
    if new_res:
        # Their agent stops once the share is reached, so without its last (here: largest) new housing plot the
        # plan must fall short: total - area of a chosen new plot m < target, with m among the new plots.
        last = {i: b.var(integer=True) for i in new_res}
        b.row([(last[i], 1.0) for i in new_res], 1.0, 1.0)
        for i in new_res:
            b.row([(last[i], 1.0), (x[i, RESIDENTIAL], -1.0)], hi=0.0)
        b.row([(x[i, RESIDENTIAL], c.areas[i]) for i in res_plots] + [(last[i], -c.areas[i]) for i in new_res],
              hi=c.residential_target - 1e-3)

    def y_terms(j, members):
        return [(x[j, u], 1.0) for u in members if (j, u) in x]

    # Efficiency with R fixed: (served plot-service pairs) / (number of services * R).
    dist = np.linalg.norm(c.centroids[:, None, :] - c.centroids[None, :, :], axis=2)
    services = [(name, members) for name, members in SERVICES if sum(c.counts.get(u, 0) for u in members) > 0]
    served_cost = -life_circle_weight / (len(services) * R)
    for i in res_plots:
        for _, members in services:
            near = [j for j in range(P) if j != i and dist[i, j] <= LIFE_CIRCLE_M and y_terms(j, members)]
            if not near:
                continue
            z = b.var(cost=served_cost)
            b.row([(z, 1.0), (x[i, RESIDENTIAL], -1.0)], hi=0.0)
            b.row([(z, 1.0)] + [(col, -v) for j in near for col, v in y_terms(j, members)], hi=0.0)

    # Decentralisation: mean pairwise centroid distance per service, counts fixed, so it is linear in pairs.
    spread_services = [(name, members, sum(c.counts.get(u, 0) for u in members)) for name, members in services
                       if sum(c.counts.get(u, 0) for u in members) > 1] if spread_weight > 0 else []
    pair_count = 0
    for _, members, n in spread_services:
        hosts = [j for j in range(P) if y_terms(j, members)]
        scale = spread_weight * life_circle_weight / (len(spread_services) * (n * (n - 1) / 2)
                                                                 * c.grid_diagonal)
        pairs_of: dict[int, list[tuple[int, float]]] = {i: [] for i in hosts}
        for a_i, i in enumerate(hosts):
            for j in hosts[a_i + 1:]:
                w = b.var(cost=-scale * dist[i, j])
                pair_count += 1
                pairs_of[i].append((w, dist[i, j]))
                pairs_of[j].append((w, dist[i, j]))
                b.row([(w, 1.0)] + [(col, -v) for col, v in y_terms(i, members)], hi=0.0)
                b.row([(w, 1.0)] + [(col, -v) for col, v in y_terms(j, members)], hi=0.0)
        # Valid and much tighter: a chosen plot pairs with exactly n - 1 others (an unchosen one with none),
        # so its pairs add up to at most its n - 1 longest distances.
        for i in hosts:
            y_i = y_terms(i, members)
            longest = sum(sorted((d for _, d in pairs_of[i]), reverse=True)[:n - 1])
            b.row([(w, 1.0) for w, _ in pairs_of[i]] + [(col, -(n - 1) * v) for col, v in y_i], hi=0.0)
            b.row([(w, d) for w, d in pairs_of[i]] + [(col, -longest * v) for col, v in y_i], hi=0.0)

    # Greenness: g * residential area <= residential area within 300 m of a green plot of 2,000 m2 or more.
    g = b.var(cost=-greenness_weight)
    covered_terms, atom_count = [], 0
    for i, pieces in atoms.items():
        if i not in res_plots:
            continue
        for area, members in pieces:
            greens = [(x[j, u], 1.0) for j in members for u in GREEN if (j, u) in x]
            if not greens:
                continue
            a = b.var()
            atom_count += 1
            covered_terms.append((a, -area))
            b.row([(a, 1.0), (x[i, RESIDENTIAL], -1.0)], hi=0.0)
            b.row([(a, 1.0)] + [(col, -v) for col, v in greens], hi=0.0)
    v_terms = []
    for i in res_plots:
        v = b.var()
        v_terms.append((v, c.areas[i]))
        b.row([(g, 1.0), (v, -1.0), (x[i, RESIDENTIAL], 1.0)], hi=1.0)  # v >= g - (1 - r)
        b.row([(v, 1.0), (g, -1.0)], hi=0.0)
        b.row([(v, 1.0), (x[i, RESIDENTIAL], -1.0)], hi=0.0)
    b.row(v_terms + covered_terms, hi=0.0)
    if floor is not None:  # only plans that beat the best so far
        b.row([(col, cost) for col, cost in enumerate(b.cost) if cost], hi=-floor)

    n = len(b.lb)
    A = csr_matrix((b.vals, (b.rows, b.cols)), shape=(b.n_rows, n))
    built = time.perf_counter()
    result = milp(c=np.array(b.cost), constraints=LinearConstraint(A, np.array(b.lo), np.array(b.hi)),
                  integrality=np.array(b.integer), bounds=Bounds(np.array(b.lb), np.array(b.ub)),
                  options={"time_limit": time_limit, "mip_rel_gap": mip_rel_gap, "disp": False})
    out = {
        "status": int(result.status), "message": str(result.message), "residential_plots": R,
        "objective": None if result.x is None else float(-result.fun),
        "mip_gap": None if getattr(result, "mip_gap", None) is None else float(result.mip_gap),
        "bound": None if getattr(result, "mip_dual_bound", None) is None else float(-result.mip_dual_bound),
        "size": {"binary": len(x), "continuous": n - len(x), "constraints": b.n_rows, "service_pairs": pair_count,
                 "green_atoms": atom_count},
        "build_seconds": round(built - started, 3), "solve_seconds": round(time.perf_counter() - built, 3),
    }
    if result.x is not None:
        plan = np.full(P, GREEN_S)
        for (i, u), col in x.items():
            if result.x[col] > 0.5:
                plan[i] = u
        out["uses"] = plan.tolist()
    return out


# --- the benchmark -----------------------------------------------------------------------------------------

def _sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_benchmark(plan_geojson: str | Path, objectives_yaml: str | Path, init_plan: str | Path,
                  weights: Iterable[tuple[float, float]] = ((4.0, 1.0),),
                  spread_weights: Iterable[float] = (0.0, DECENTRALISATION_WEIGHT), time_limit: float = 3600.0,
                  workers: int = 1, start_from: Iterable[dict[str, str]] = ()) -> dict:
    """Their agent's plan against the exact optimum on its own plots.

    For each (life circle, greenness) weighting and each spread weight (0, which leaves the two measures the
    paper reports; and theirs, 0.05). Every plan found so far, and every plan in `start_from` (plot id ->
    use name, as the `uses` of an earlier run), is a candidate starting plan: the best of them under the
    current weights, or the agent's plan if better, is the floor every count must beat.
    """
    c = load_community(plan_geojson, objectives_yaml, init_plan)
    started = time.perf_counter()
    atoms = green_atoms(c)
    atoms_seconds = time.perf_counter() - started
    agent_problems = check_rules(c, c.uses)
    out: dict[str, Any] = {
        "community": c.name,
        "inputs": {"plan": str(plan_geojson), "plan_sha256": _sha256(plan_geojson),
                   "objectives": str(objectives_yaml), "objectives_sha256": _sha256(objectives_yaml),
                   "init_plan": str(init_plan), "init_plan_sha256": _sha256(init_plan)},
        "plots": len(c.polygons), "community_area_m2": c.community_area,
        "plot_area_m2": float(c.areas.sum()), "plot_overlap_m2": _overlap(c),
        "residential_counts": [residential_count_range(c).start, residential_count_range(c).stop - 1],
        "agent_plan_rule_problems": agent_problems, "green_atoms_seconds": round(atoms_seconds, 3),
        "time_limit_per_count_s": time_limit, "workers": workers, "runs": [],
    }
    index = {str(pid): i for i, pid in enumerate(c.plot_ids)}
    known: list[list[int]] = []
    for plan in start_from:
        uses = [GREEN_S] * len(c.plot_ids)
        for pid, name in plan.items():
            uses[index[str(pid)]] = USE_IDS[name]
        known.append(uses)
    for lw, gw in weights:
        for sw in spread_weights:
            agent = evaluate(c, c.uses, lw, gw, sw)
            check = None if agent_problems else solve_exact(c, lw, gw, spread_weight=sw, fixed=c.uses, atoms=atoms)
            valid = [u for u in known if not check_rules(c, u)]
            start = max(valid, key=lambda u: evaluate(c, u, lw, gw, sw)["reward"]) if valid else None
            if start is not None and evaluate(c, start, lw, gw, sw)["reward"] <= agent["reward"]:
                start = None
            exact = solve_exact(c, lw, gw, spread_weight=sw, atoms=atoms, time_limit=time_limit,
                                floor=agent["reward"], workers=workers, incumbent=start)
            if "uses" in exact:
                known.append(list(exact["uses"]))
            run: dict[str, Any] = {"life_circle_weight": lw, "greenness_weight": gw, "spread_weight": sw,
                                   "agent": agent,
                                   "program_on_agent_plan": None if check is None else check.get("objective"),
                                   "exact": {k: v for k, v in exact.items() if k != "uses"}}
            if "uses" in exact:
                scored = evaluate(c, exact["uses"], lw, gw, sw)
                run["exact"]["evaluated"] = scored
                run["exact"]["rule_problems"] = check_rules(c, exact["uses"])
                run["exact"]["uses"] = {str(pid): USE_NAMES[u] for pid, u in zip(c.plot_ids, exact["uses"])}
                run["exact"]["plots_changed"] = int((np.asarray(exact["uses"]) != c.uses).sum())
                # The agent's shortfall: at least against the best plan found, at most against the bound.
                run["agent_short_by"] = (scored["reward"] - agent["reward"]) / scored["reward"]
                if exact["bound"] is not None:
                    run["agent_short_by_at_most"] = (exact["bound"] - agent["reward"]) / exact["bound"]
            else:
                run["agent_short_by"] = 0.0  # nothing beats the agent's plan
            out["runs"].append(run)
    return out


def _overlap(c: Community) -> float:
    from shapely.ops import unary_union

    return float(c.areas.sum() - unary_union(c.polygons).area)


def summary_table(results: list[dict]) -> str:
    lines = ["| Community | Weights (life circle, green, spread) | Agent reward | Best plan | Upper bound | "
             "Agent short by | Proven | Plots changed | Solve (s) |", "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        for run in r["runs"]:
            exact = run["exact"]
            best = exact.get("evaluated", {}).get("reward", run["agent"]["reward"])
            bound = "" if exact["bound"] is None else f"{exact['bound']:.4f}"
            short = f"{100 * run['agent_short_by']:.1f}%"
            if not exact["proven_optimal"] and "agent_short_by_at_most" in run:
                short += f" to {100 * run['agent_short_by_at_most']:.1f}%"
            lines.append(
                f"| {r['community']} | {run['life_circle_weight']:g}, {run['greenness_weight']:g}, "
                f"{run['spread_weight']:g} | {run['agent']['reward']:.4f} | {best:.4f} | {bound} | {short} | "
                f"{'yes' if exact['proven_optimal'] else 'no'} | {exact.get('plots_changed', '')} | "
                f"{exact['solve_seconds']} |")
    return "\n".join(lines) + "\n"
