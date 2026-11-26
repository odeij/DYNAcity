"""Tailpipe CO2 street by street, and how much a street closed to cars, or open to electric cars only, removes.

A road's CO2 in an hour is its vehicles × length × a CO2 factor read at its
Tari'ak median speed for that hour (`traffic.TrafficModel.speed_kmh`). The
factor is the fleet's energy use per km from the COPERT speed curves of the
EMEP/EEA guidebook (2023, update 2026; chapter 1.A.3.b.i-iv, Appendix 4, hot
emissions, medium passenger cars) times each fuel's CO2 per MJ. Volumes are
`traffic.background_flow`, which can be rescaled on the street to a measured
count.

Closing a street (`street_co2_change`) removes its traffic. The vehicles that
still make the trip (all but the `evaporation` share) drive the quickest way
round, between the street's two ends, at that hour. On the roads of the detour,
the extra vehicles add their own CO2 and slow the traffic already there along
the BPR curve of `traffic.py`, which changes everyone's factor. An EV-only
street keeps a share of its traffic as electric cars, charged from a chosen
source.

Only the `through_share` of the street's cars detour; the rest start or end on
it and are taken to park at its edge. At 1, the default, every car is through
traffic, which overstates the detour. The fleet is Lebanon's registered cars
by model year (2012); the count and the factors for charging are assumptions,
each named where it is set. Cold starts, air
conditioning and non-exhaust emissions are left out. The result says what a
closure does to CO2 on the roads involved; it is not a citywide inventory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

import numpy as np

from .traffic import (
    BPR_ALPHA,
    BPR_BETA,
    TrafficModel,
    _directed,
    _turn_graph,
    background_flow,
    capacity_of,
    estimated_flow,
    lane_counts,
    road_events,
)

# kg CO2 per kg of fuel, petrol and diesel alike ([CH1.86]x, no oxygenates):
# EMEP/EEA guidebook 2023 (update 2026), 1.A.3.b.i-iv, table of fuel H:C ratios.
CO2_PER_KG_FUEL = 3.169
# Net calorific values, MJ/kg: the same chapter, Table 3-28.
CALORIFIC_MJ_PER_KG = {"petrol": 43.774, "diesel": 42.695}
DIESEL_DENSITY_KG_PER_L = 0.840  # Table 3-28
G_CO2_PER_MJ = {fuel: 1000.0 * CO2_PER_KG_FUEL / mj for fuel, mj in CALORIFIC_MJ_PER_KG.items()}
FUEL_OF = {"petrol": "petrol", "petrol hybrid": "petrol", "diesel": "diesel", "battery electric": None}
MJ_PER_KWH = 3.6

# g CO2 per kWh put into an electric car, by where it comes from. Direct
# emissions only, without network or charger losses.
CHARGING_G_PER_KWH = {
    # Neighbourhood diesel generator: 3.7 kWh per litre (the assumption of
    # Baayoun et al. 2019, Atmos. Env. 215:116871) and the factors above.
    "generator": round(1000.0 * CO2_PER_KG_FUEL * DIESEL_DENSITY_KG_PER_L / 3.7),
    # Lebanon's grid, 2024 (Ember via Our World in Data): EDL's oil plants
    # plus solar and hydro; it leaves out most private generation.
    "edl": 390,
    "solar": 0,
}

# Share of a closed street's traffic that disappears instead of detouring
# (Cairns, Goodwin et al. 1998/2002: median about 11-16%, mean 25%).
EVAPORATION = (0.0, 0.11, 0.25)
# Junctions back from (or on from) a street end the detour may start (or end).
DETOUR_REACH = 4


@dataclass(frozen=True)
class EnergyCurve:
    """COPERT energy use (MJ/km) against average speed, EMEP/EEA Appendix 4.

    MJ/km = (a v² + b v + g + d / v) / (e v² + z v + h) × (1 − reduction), with
    v held within [vmin, vmax] km/h.
    """

    vmin: float
    vmax: float
    coefficients: tuple[float, float, float, float, float, float, float]
    reduction: float = 0.0

    def mj_per_km(self, speed_kmh: np.ndarray | float) -> np.ndarray:
        a, b, g, d, e, z, h = self.coefficients
        v = np.clip(np.asarray(speed_kmh, dtype=np.float64), self.vmin, self.vmax)
        return (a * v * v + b * v + g + d / v) / (e * v * v + z * v + h) * (1.0 - self.reduction)


# Medium passenger cars (1.4-2.0 l), hot emissions, Appendix 4 (2026),
# copied from the workbook rows: Euro 3 and Euro 4 petrol are the PFI rows,
# diesel Euro 3 and 4 the DPF rows. Later Euro steps share the Euro 4 row.
CURVES: dict[tuple[str, str], EnergyCurve] = {
    ("petrol", "pre-ECE"): EnergyCurve(10, 130, (9.33654111883668e-05, -0.00970584049842998, 0.356130532631836, 5.9258687669742, 1.90143561932433e-05, -0.00205901420468321, 0.128834354070069)),
    ("petrol", "ECE 15/00-01"): EnergyCurve(10, 130, (0.00049073412762696, -0.0514270669939315, 2.02708307360325, 45.0616243067173, 9.21087283340718e-05, -0.00945192469870795, 0.870500302898458)),
    ("petrol", "ECE 15/02-03"): EnergyCurve(10, 130, (0.000864048885953153, -0.0740019447228434, 4.24575204840501, 42.5570699228767, 3.99056698651384e-05, 0.00867770622091518, 0.983470092037001)),
    ("petrol", "ECE 15/04"): EnergyCurve(10, 130, (0.00010662938472977, -0.020717311806819, 1.0158060308382, 30.5297675541905, 4.44298464261712e-05, -0.010944162375904, 0.789437657520567)),
    ("petrol", "Euro 1"): EnergyCurve(5, 130, (6.5067985077951e-13, 0.00477791641200956, 2.75285249612306, 3.71076118214219e-09, -0.000169595987136174, 0.0281188886259688, 0.31523417777454)),
    ("petrol", "Euro 2"): EnergyCurve(5, 130, (3.78782017631973e-05, 0.0241208667719312, 3.06910365202207, 9.68244408909831e-11, -0.000184182230078974, 0.0438272582533741, 0.202175883754873)),
    ("petrol", "Euro 3"): EnergyCurve(5, 130, (0.000124778166360806, 0.00327781155376568, 2.80654871542247, 3.19976312856638e-09, -0.000124358977848931, 0.0283573917312884, 0.295389497480235)),
    ("petrol", "Euro 4+"): EnergyCurve(5, 130, (0.000131723006778538, 0.0054859592952839, 2.6191950512566, 1.72774612390592e-09, -8.50415012699799e-05, 0.023584384067406, 0.344297577833879), 0.23196729231897276),
    ("diesel", "conventional"): EnergyCurve(10, 130, (0.0091414900384217, -1.36077608857653, 77.3690009401841, 1.52297309312271e-11, -2.48386094718775e-16, -6.81417393765553e-16, 15.293677811758)),
    ("diesel", "Euro 1"): EnergyCurve(10, 130, (0.00104175364749935, -0.0206281221529099, 15.9129604003612, 1.81829216606398e-10, -0.000816765330899403, 0.173401598642991, 2.57654678520054)),
    ("diesel", "Euro 2"): EnergyCurve(10, 130, (0.00183059173742394, -0.0902829066077024, 19.7264835081915, 8.76879214605114e-11, -0.000548943002377513, 0.161759535612697, 3.24818344604577)),
    ("diesel", "Euro 3"): EnergyCurve(10, 130, (-0.00129911063069031, 0.221624989207713, 16.4359146120605, 5.66298857668099e-09, -0.00184467928314896, 0.292347275962134, 2.37716402519569)),
    ("diesel", "Euro 4+"): EnergyCurve(10, 130, (-0.00129911063069031, 0.221624989207713, 16.4359146120605, 5.66298857668099e-09, -0.00184467928314896, 0.292347275962134, 2.37716402519569), 0.08086995278390967),
    ("petrol hybrid", "Euro 4+"): EnergyCurve(10, 130, (0.0320603, -0.362552, 280.762, -1048.41, -0.0245709, 5.91088, -6.26792), 0.015696746130169),
    # Without auxiliaries such as air conditioning (chapter text), so low in a Beirut summer.
    ("battery electric", "Euro 6+"): EnergyCurve(5, 130, (3635688.10191646, 156481167.6213405, 9870603965.439905, 1638783153.2615104, -15905.98759371512, 4431187.310044907, 20232179.2116574), 0.995817022394976),
}

# Lebanon's passenger cars (private and public) by model year, from the
# Ministry of Interior's 2012 registry (MoE/UNDP/GEF 2015, National GHG
# Inventory Report for the Transport Sector, Figure 2): <1980 15.7%, 1981-85
# 9.6%, 1986-90 12.6%, 1991-95 11.6%, 1996-2000 15.3%, 2001-05 19.6%,
# 2006-12 15.5%. Model years go to the Euro step in force in the EU that year
# (1972-80 ECE 15/00-02, 1981-84 15/03, 1985-92 15/04, 1993-96 Euro 1, 1997-2000
# Euro 2, 2001-05 Euro 3, 2006- Euro 4), splitting a five-year bin by its
# years; cars from Japan or the US are treated as if they met those limits.
# All petrol: Law 341/2001 and Decree 7858/2002 banned diesel cars from
# 15 June 2002. It is the fleet of the Tari'ak years; there is no public age
# breakdown after 2012, and the 2024 BTR finds no data on hybrids or EVs.
# Cars only: motorcycles (5.3% of registered vehicles in 2012), vans and
# lorries are left out. Override with `--fleet`.
LEBANON_FLEET: tuple[tuple[str, str, float], ...] = (
    ("petrol", "ECE 15/00-01", 15.7),
    ("petrol", "ECE 15/02-03", 9.6),
    ("petrol", "ECE 15/04", 12.6 + 11.6 * 2 / 5),
    ("petrol", "Euro 1", 11.6 * 3 / 5 + 15.3 / 5),
    ("petrol", "Euro 2", 15.3 * 4 / 5),
    ("petrol", "Euro 3", 19.6),
    ("petrol", "Euro 4+", 15.5),
)
ELECTRIC_FLEET: tuple[tuple[str, str, float], ...] = (("battery electric", "Euro 6+", 1.0),)


def check_fleet(fleet: Sequence[tuple[str, str, float]]) -> tuple[tuple[str, str, float], ...]:
    """The fleet with shares summing to 1; every (fuel, step) must have a curve."""

    rows = tuple((str(f), str(s), float(x)) for f, s, x in fleet)
    missing = [(f, s) for f, s, _ in rows if (f, s) not in CURVES]
    if missing:
        raise ValueError(f"no energy curve for {missing[0]}; known: {sorted(CURVES)}")
    total = sum(x for *_, x in rows)
    if total <= 0 or any(x < 0 for *_, x in rows):
        raise ValueError("fleet shares must be non-negative and not all zero")
    return tuple((f, s, x / total) for f, s, x in rows)


def kg_co2_per_km(speed_kmh: np.ndarray | float, fleet: Sequence[tuple[str, str, float]] = LEBANON_FLEET,
                  charging_g_per_kwh: float = CHARGING_G_PER_KWH["generator"]) -> np.ndarray:
    """Fleet-average tailpipe CO2 (kg per vehicle-km) at each speed; electric cars at their charging source."""

    out = np.zeros(np.shape(speed_kmh))
    for fuel, step, share in check_fleet(fleet):
        mj = CURVES[(fuel, step)].mj_per_km(speed_kmh)
        g_per_mj = G_CO2_PER_MJ[FUEL_OF[fuel]] if FUEL_OF[fuel] else charging_g_per_kwh / MJ_PER_KWH
        out = out + share * mj * g_per_mj / 1000.0
    return out


def street_roads(model: TrafficModel, names: Sequence[str], area: Any = None) -> list[int]:
    """Roads whose OSM name contains any of `names` (any case), optionally only those touching `area` (UTM)."""

    wanted = [n.casefold() for n in names if n.strip()]
    found = [i for i, name in enumerate(model.name or [""] * len(model))
             if name and any(w in name.casefold() for w in wanted)]
    if area is not None:
        from shapely.geometry import LineString
        found = [i for i in found if LineString(model.geometry[i]).intersects(area)]
    return found


def _directions(model: TrafficModel) -> np.ndarray:
    return np.where(model.oneway == 0, 2.0, 1.0)


@dataclass(frozen=True)
class StreetPart:
    """One connected stretch of the street: its roads, its two ends, and the
    share of its length open from `a` to `b` and from `b` to `a`."""

    roads: tuple[int, ...]
    a: int
    b: int
    open_ab: float
    open_ba: float
    length_m: float


def street_parts(model: TrafficModel, roads: Sequence[int]) -> list[StreetPart]:
    """Split the street into connected stretches and find each one's two ends.

    The ends are the two junctions of the stretch farthest apart where other
    roads join it, so traffic can go round; a stretch no other road joins at
    two places has nowhere to detour between and is left out.
    """

    roads = list(dict.fromkeys(int(i) for i in roads))
    street = set(roads)
    touching: dict[int, list[int]] = {}
    for i in roads:
        for node in (int(model.u[i]), int(model.v[i])):
            touching.setdefault(node, []).append(i)
    joined = {int(n) for i in range(len(model)) if i not in street for n in (model.u[i], model.v[i])}
    seen: set[int] = set()
    parts = []
    for first in roads:
        if first in seen:
            continue
        group, stack = [], [first]
        seen.add(first)
        while stack:
            i = stack.pop()
            group.append(i)
            for node in (int(model.u[i]), int(model.v[i])):
                for j in touching[node]:
                    if j not in seen:
                        seen.add(j)
                        stack.append(j)
        nodes = {n for i in group for n in (int(model.u[i]), int(model.v[i]))}
        ends = [n for n in nodes if n in joined]
        if len(ends) < 2:
            continue
        xy = {}
        for i in group:
            xy[int(model.u[i])], xy[int(model.v[i])] = model.geometry[i][0], model.geometry[i][-1]
        a, b = max(((p, q) for p in ends for q in ends if p < q),
                   key=lambda pq: np.hypot(xy[pq[0]][0] - xy[pq[1]][0], xy[pq[0]][1] - xy[pq[1]][1]))
        # Walk the street from a to b to learn which way each road is drawn.
        previous: dict[int, tuple[int, int] | None] = {a: None}
        queue = [a]
        while queue:
            node = queue.pop(0)
            for i in touching[node]:
                if i not in group:
                    continue
                other = int(model.v[i]) if int(model.u[i]) == node else int(model.u[i])
                if other not in previous:
                    previous[other] = (node, i)
                    queue.append(other)
        if b not in previous:
            continue
        length = open_ab = open_ba = 0.0
        node = b
        while previous[node] is not None:
            parent, i = previous[node]
            drawn_forward = int(model.u[i]) == parent  # a→b runs along the drawing
            ab_ok = model.oneway[i] >= 0 if drawn_forward else model.oneway[i] <= 0
            ba_ok = model.oneway[i] <= 0 if drawn_forward else model.oneway[i] >= 0
            length += model.length_m[i]
            open_ab += model.length_m[i] * ab_ok
            open_ba += model.length_m[i] * ba_ok
            node = parent
        parts.append(StreetPart(tuple(group), a, b, open_ab / length, open_ba / length, float(length)))
    return parts


@dataclass
class ClosureSettings:
    """What happens to the street and the vehicles that used it."""

    # Share of the street's vehicles let through: 0 closes it to cars; the
    # current share of electric cars makes it EV-only.
    admitted_share: float = 0.0
    admitted_fleet: tuple[tuple[str, str, float], ...] = ELECTRIC_FLEET
    evaporation: tuple[float, ...] = EVAPORATION
    # Share of the street's vehicles driving its whole length; the rest start
    # or end on it (residents, visitors, deliveries) and are taken to park at
    # its edge instead, with no detour. 1 is the worst case.
    through_share: float = 1.0
    fleet: tuple[tuple[str, str, float], ...] = LEBANON_FLEET
    charging_g_per_kwh: float = CHARGING_G_PER_KWH["generator"]
    # A measured count on the street, vehicles per hour per direction, at
    # `count_hour`: the street's modelled day is rescaled to it.
    count_vph: float | None = None
    count_hour: int = 8
    hours: tuple[int, ...] = tuple(range(24))
    notes: list[str] = field(default_factory=list)


def _detour(graph: Any, turns: tuple, nodes: int, origin: int, target: int, street: set[int]) -> list[int] | None:
    """Roads of the quickest way from the roads leading into `origin` to the roads leading out of `target`.

    Cars reach the street on some road into its end and leave the other end
    on some road out of it, so the detour runs between those roads (which the
    cars drive anyway, so they are not part of it). Where those roads lead
    nowhere else, as a one-way street that only feeds this one, the search
    reaches up to `DETOUR_REACH` junctions further back or on, where drivers
    would turn off instead. A street end that no other road leads into, or
    out of, is a trip end itself. None when there is no way round.
    """

    from scipy.sparse.csgraph import dijkstra

    road, start, end = turns
    base = 2 * nodes
    off_street = ~np.isin(road, list(street))
    near_origin, near_target = {origin}, {target}
    for _ in range(DETOUR_REACH + 1):
        into = np.flatnonzero(np.isin(end, list(near_origin)) & off_street)
        out_of = np.flatnonzero(np.isin(start, list(near_target)) & off_street)
        sources = [base + d for d in into] or [origin]
        targets = [base + d for d in out_of] or [nodes + target]
        dist, pred, src = dijkstra(graph, indices=sources, min_only=True, return_predecessors=True)
        best = min(targets, key=lambda v: dist[v])
        if np.isfinite(dist[best]):
            roads, vertex = [], int(pred[best])
            while vertex >= 0 and vertex != src[best]:
                if vertex >= base:
                    roads.append(int(road[vertex - base]))
                vertex = int(pred[vertex])
            return roads
        near_origin |= {int(n) for n in start[into]}
        near_target |= {int(n) for n in end[out_of]}
    return None


def _bpr_factor(flow: np.ndarray, change: np.ndarray, cap: np.ndarray, ceiling: np.ndarray) -> np.ndarray:
    usual = 1.0 + BPR_ALPHA * (flow / cap) ** BPR_BETA
    return np.minimum(usual / (1.0 + BPR_ALPHA * (np.maximum(flow + change, 0.0) / cap) ** BPR_BETA), ceiling)


def street_co2_change(model: TrafficModel, roads: Sequence[int], settings: ClosureSettings | None = None) -> dict[str, Any]:
    """CO2 on a street and on its detours, before and after it is closed to all but `admitted_share` of its cars.

    Per hour: the street's baseline CO2; the admitted cars' CO2 (electric, so
    from charging); and the detours' CO2 change for each evaporation share.
    Totals are for a day of the model's typical (weekday-shaped) hours; the
    year is 365 such days.
    """

    s = settings or ClosureSettings()
    fleet = check_fleet(s.fleet)
    roads = sorted(set(int(i) for i in roads))
    if not roads:
        raise ValueError("no roads on that street")
    parts = street_parts(model, roads)
    if not parts:
        raise ValueError("the street has no two ends to detour between")
    on_street = np.zeros(len(model), dtype=bool)
    on_street[roads] = True
    flow = background_flow(model).copy()
    km = model.length_m / 1000.0
    lengths = model.length_m[roads]
    scale = 1.0
    if s.count_vph is not None:
        modelled = float((flow[roads, s.count_hour % 24] * lengths).sum() / lengths.sum())
        scale = s.count_vph / max(modelled, 1e-9)
        flow[roads] *= scale
    cap = np.maximum(capacity_of(model), 1.0)
    ceiling = model.free_kmh[:, None] / np.maximum(model.speed_kmh, 1.0)
    closed = road_events(model, closed=roads)
    turns = _turn_graph(model)[:3]
    dirs = _directions(model)

    per_hour = []
    for hour in s.hours:
        h = hour % 24
        speed = model.speed_kmh[:, h]
        factor = kg_co2_per_km(speed, fleet)
        base_street = float((flow[roads, h] * dirs[roads] * km[roads] * factor[roads]).sum())
        # The admitted cars run on a street the others have left.
        admitted = s.admitted_share * flow[roads, h]
        relief = _bpr_factor(flow[roads, h], admitted - flow[roads, h], cap[roads], ceiling[roads, h])
        admitted_kg = float((admitted * dirs[roads] * km[roads]
                             * kg_co2_per_km(speed[roads] * relief, s.admitted_fleet, s.charging_g_per_kwh)).sum())
        graph, _ = _directed(model, h, closed)
        extra = np.zeros(len(model))  # vehicles/h added per road before evaporation
        detour_km, no_way = 0.0, 0.0
        for part in parts:
            vph = float((flow[list(part.roads), h] * model.length_m[list(part.roads)]).sum() / part.length_m)
            for origin, target, open_share in ((part.a, part.b, part.open_ab), (part.b, part.a, part.open_ba)):
                moved = vph * open_share * (1.0 - s.admitted_share) * s.through_share
                if moved <= 0:
                    continue
                path = _detour(graph, turns, model.node_count, origin, target, set(roads))
                if path is None:
                    no_way += moved
                    continue
                np.add.at(extra, path, moved)
                detour_km = max(detour_km, float(model.length_m[path].sum()) / 1000.0)
        evaporated, slowed = {}, {}
        touched = np.flatnonzero(extra > 0)
        for e in s.evaporation:
            add = extra[touched] * (1.0 - e)
            jam = _bpr_factor(flow[touched, h], add, cap[touched], ceiling[touched, h])
            jammed = kg_co2_per_km(speed[touched] * jam, fleet)
            # The detouring cars' own CO2, and what slowing everyone else adds.
            own = add * jammed * km[touched]
            others = flow[touched, h] * (jammed - factor[touched]) * km[touched]
            evaporated[e], slowed[e] = float((own + others).sum()), float(others.sum())
        per_hour.append({
            "hour": h,
            "street_vph": round(float((flow[roads, h] * lengths).sum() / lengths.sum()), 1),
            "street_kmh": round(float((speed[roads] * lengths).sum() / lengths.sum()), 1),
            "g_per_km": round(float((factor[roads] * lengths).sum() / lengths.sum()) * 1000.0, 1),
            "street_kg": base_street,
            "admitted_kg": admitted_kg,
            "detour_kg": evaporated,
            "slowing_kg": slowed,
            "no_detour_vph": no_way,
            "longest_detour_km": round(detour_km, 2),
        })

    def total(get) -> float:
        return float(sum(get(r) for r in per_hour))

    street = total(lambda r: r["street_kg"])
    admitted = total(lambda r: r["admitted_kg"])
    scenarios = []
    for e in s.evaporation:
        detour = total(lambda r: r["detour_kg"][e])
        net = admitted + detour - street
        scenarios.append({
            "evaporation": e,
            # CO2 no longer emitted on the street (its baseline less the admitted cars').
            "street_kg_per_day": round(street - admitted, 1),
            # CO2 added on the detour roads, of which `slowing` is the extra
            # from slowing the traffic already there.
            "detour_kg_per_day": round(detour, 1),
            "slowing_kg_per_day": round(total(lambda r: r["slowing_kg"][e]), 1),
            "net_change_kg_per_day": round(net, 1),
            "net_change_t_per_year": round(net * 365 / 1000.0, 1),
            # Net CO2 change as a share of what the street emitted.
            "net_change_pct_of_street": round(100.0 * net / street, 1) if street > 0 else None,
        })
    if scale != 1.0:
        s.notes.append(f"street volumes rescaled ×{scale:.2f} to {s.count_vph:g} vehicles/h per direction at "
                       f"{s.count_hour:02d}:00; other roads keep the model's volumes")
    if any(r["no_detour_vph"] > 0 for r in per_hour):
        s.notes.append("some directions have no way round once the street is closed; those vehicles are left out")
    return {
        "street": sorted({model.name[i] for i in roads if model.name}),
        "roads": len(roads),
        "km": round(float(lengths.sum()) / 1000.0, 2),
        "parts": len(parts),
        "admitted_share": s.admitted_share,
        "through_share": s.through_share,
        "charging_g_per_kwh": s.charging_g_per_kwh,
        "fleet": [list(row) for row in fleet],
        "baseline_kg_per_day": round(street, 1),
        "baseline_t_per_year": round(street * 365 / 1000.0, 1),
        "scenarios": scenarios,
        "hours": [
            {**{k: v for k, v in r.items()
                if k not in ("street_kg", "admitted_kg", "detour_kg", "slowing_kg", "no_detour_vph")},
             "street_kg": round(r["street_kg"], 2), "admitted_kg": round(r["admitted_kg"], 2),
             "detour_kg": {str(e): round(v, 2) for e, v in r["detour_kg"].items()},
             "slowing_kg": {str(e): round(v, 2) for e, v in r["slowing_kg"].items()},
             "no_detour_vph": round(r["no_detour_vph"], 1)}
            for r in per_hour
        ],
        "notes": s.notes,
        "assumptions": (
            "Tailpipe CO2 only, hot running (COPERT, EMEP/EEA 2026, medium passenger cars), at Tari'ak 2014-2019 "
            "median speeds; Lebanon's 2012 registered cars by model year, all petrol; model volumes (CDR 2016-17 counts by class, or assumed shares "
            "of capacity) unless a count is given. The through share of the street's vehicles detours by the "
            "quickest way between the street's ends, the rest park at its edge; evaporated trips are not made at all."
        ),
    }


# Bands for the page's green layer: tonnes of CO2 a year per km of road.
CO2_BANDS_T_PER_KM = (500, 1000, 2000, 4000)


def road_co2(model: TrafficModel, fleet: Sequence[tuple[str, str, float]] = LEBANON_FLEET) -> dict[str, np.ndarray]:
    """Per road, the tailpipe CO2 a year its traffic emits, and the change if one lane each way is taken away.

    `t_per_year` is what pedestrianising the road removes when its cars are
    taken to vanish rather than drive round (no detours). `lane_pct` is the
    change in the road's own CO2 when one lane in each direction goes: the cars
    beyond the remaining lanes' capacity are dropped, again with no detour, and
    those left slow down along the BPR curve. NaN where only one lane is left
    to give (the page's planner does not offer it there).
    """

    fleet = check_fleet(fleet)
    flow = background_flow(model)
    speed = model.speed_kmh
    km = model.length_m / 1000.0
    dirs = _directions(model)
    per_hour = flow * kg_co2_per_km(speed, fleet)
    kg_day = per_hour.sum(axis=1) * dirs * km

    lanes = lane_counts(model).astype(np.float64)
    cap = np.maximum(capacity_of(model), 1.0)[:, None]
    kept = np.where(lanes > 1, (lanes - 1) / lanes, np.nan)[:, None]
    narrow = cap * kept
    left = np.minimum(flow, narrow)
    slower = (1.0 + BPR_ALPHA * (flow / cap) ** BPR_BETA) / (1.0 + BPR_ALPHA * (left / narrow) ** BPR_BETA)
    after = (left * kg_co2_per_km(speed * slower, fleet)).sum(axis=1) * dirs * km
    with np.errstate(invalid="ignore", divide="ignore"):
        lane_pct = np.where(lanes > 1, 100.0 * (after / kg_day - 1.0), np.nan)
    return {"t_per_year": kg_day * 365.0 / 1000.0, "lane_pct": lane_pct}


def road_co2_view(model: TrafficModel) -> dict[str, Any]:
    """`road_co2` for the 3D page, aligned with its road list."""

    out = road_co2(model)
    counted = np.isfinite(estimated_flow(model)[:, 0]) if model.class_hour_readings else np.zeros(len(model), bool)
    return {
        "t_per_year": [round(float(x), 1) for x in out["t_per_year"]],
        "lane_pct": [None if not np.isfinite(x) else round(float(x), 1) for x in out["lane_pct"]],
        # Roads of a class the CDR survey counted; elsewhere volumes are assumed.
        "counted": [bool(x) for x in counted],
        "bands_t_per_km": list(CO2_BANDS_T_PER_KM),
        "method": (
            "Tailpipe CO2 of the road's own traffic for a year (365 typical days): model volumes × COPERT energy "
            "curves (EMEP/EEA 2026) at Tari'ak 2014-2019 hourly speeds, for Lebanon's 2012 registered cars by model "
            "year, all petrol. Pedestrianising removes all of it; cars are taken to vanish, not detour. Taking a lane "
            "each way drops the cars above the remaining capacity (no detour) and slows the rest (BPR curve). "
            "CH4, N2O, cold starts, air conditioning, motorcycles, vans and buses are left out."
        ),
    }


def ev_share_curve(model: TrafficModel, roads: Sequence[int], shares: Sequence[float],
                   settings: ClosureSettings | None = None) -> list[dict[str, Any]]:
    """An EV-only street's net CO2 change as electric cars become a larger share of the traffic that wants to use it."""

    base = settings or ClosureSettings()
    out = []
    for share in shares:
        run = street_co2_change(model, roads, ClosureSettings(**{**base.__dict__, "admitted_share": float(share),
                                                                   "notes": []}))
        out.append({"ev_share": share, "scenarios": run["scenarios"]})
    return out
