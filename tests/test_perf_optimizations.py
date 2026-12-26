"""Golden-output parity and performance regression tests for Findings 1-3."""

from __future__ import annotations

import gzip
import json
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from types import SimpleNamespace
from importlib.resources import files
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra

import dynacity.traffic as traffic_module
from dynacity.comparison import compare_forecast
from dynacity.contracts import (
    ForecastRequest,
    ForecastResult,
    KpiEstimate,
    ObjectTransitionForecast,
    ScenarioSpec,
    TransitionAdjustment,
    UrbanObjectState,
    UrbanStateSnapshot,
)
from dynacity.engine import ForecastEngine
from dynacity.kpis import DEFAULT_KPIS, KPI_UNITS, compute_kpis, compute_kpis_batch
from dynacity.models import (
    LABELS,
    GradientBoostingForecaster,
    MarkovForecaster,
    ModelBundle,
    NoChangeForecaster,
)
from dynacity.planning import KpiObjective, KpiTarget, LeverOption, PlanningRequest, plan
from dynacity.service import create_app
from dynacity.snapshot import snapshot_from_bbed
from dynacity.status import CanonicalState
from dynacity.terrain_viewer import ViewerTerrain
from dynacity.traffic import (
    ASSIGNMENT_ITERATIONS,
    BPR_ALPHA,
    BPR_BETA,
    DELAYED_MIN,
    RoadDisruption,
    TrafficModel,
    _directed,
    _junction_graph,
    _path_roads,
    _turn_graph,
    background_flow,
    capacity_of,
    estimated_flow,
    road_events,
    traffic_impact,
)
from dynacity.uncertainty import sample_categorical
from dynacity.viewer import build_viewer_payload, render_viewer

from test_models_engine_api import engine_fixture, synthetic_panel
from test_scenario_compiler import FakeClient, draft
from test_terrain_viewer import hill


REPO_ROOT = Path(__file__).resolve().parents[1]
BEIRUT_TRAFFIC = REPO_ROOT / "datasets" / "traffic" / "beirut-traffic-20261024.json"
BEIRUT_SNAPSHOT = REPO_ROOT / "datasets" / "buildings" / "snapshot-2024-located.json"
BEIRUT_PANEL = REPO_ROOT / "datasets" / "buildings" / "bbed-transition-panel.csv"


def _reference_forecast(engine: ForecastEngine, request: ForecastRequest) -> ForecastResult:
    """Reference step-by-step rollout (expanded DataFrames + per-draw compute_kpis)."""

    objects = request.snapshot.objects
    initial_states = [item.state.value for item in objects]
    base = ForecastEngine._frame(objects, initial_states)
    object_ids = base["object_id"].astype(str).to_numpy()
    first = engine.bundle.forecaster.predict_proba(base).reindex(columns=LABELS).to_numpy()
    first = ForecastEngine._apply_interventions(
        first,
        request,
        step=1,
        object_ids=object_ids,
        current_states=np.asarray(initial_states),
    )
    transitions = [
        ObjectTransitionForecast(
            object_id=item.object_id,
            probabilities={
                CanonicalState(label): float(first[row, index])
                for index, label in enumerate(LABELS)
            },
        )
        for row, item in enumerate(objects)
    ]

    rng = np.random.default_rng(request.seed)
    draws = request.draws
    object_count = len(objects)
    state_matrix = np.tile(np.asarray(initial_states, dtype=object), (draws, 1))
    requested_kpis = request.scenario.requested_kpis or list(DEFAULT_KPIS)
    sampled_kpis: dict[tuple[int, str], list[float]] = {}
    tiled_ids = np.tile(object_ids, draws)
    for step in range(1, request.scenario.horizon_years // 2 + 1):
        flat_states = state_matrix.reshape(-1)
        expanded = pd.concat([base] * draws, ignore_index=True)
        expanded["current_state"] = flat_states
        probabilities = (
            engine.bundle.forecaster.predict_proba(expanded).reindex(columns=LABELS).to_numpy()
        )
        probabilities = ForecastEngine._apply_interventions(
            probabilities,
            request,
            step=step,
            object_ids=tiled_ids,
            current_states=flat_states,
        )
        sampled = np.asarray(LABELS, dtype=object)[sample_categorical(probabilities, rng)]
        state_matrix = sampled.reshape(draws, object_count)
        for draw_states in state_matrix:
            values = compute_kpis(objects, draw_states)
            for kpi in requested_kpis:
                sampled_kpis.setdefault((step * 2, kpi), []).append(values[kpi])

    estimates = []
    for (year_offset, kpi), values in sorted(sampled_kpis.items()):
        p05, p50, p95 = np.quantile(values, [0.05, 0.50, 0.95])
        estimates.append(
            KpiEstimate(
                year_offset=year_offset,
                kpi=kpi,
                unit=KPI_UNITS[kpi],
                p05=float(p05),
                p50=float(p50),
                p95=float(p95),
            )
        )
    return ForecastResult(
        scenario_id=request.scenario.scenario_id,
        baseline_snapshot_id=request.snapshot.snapshot_id,
        model_version=engine.bundle.model_version,
        data_version=request.snapshot.data_version,
        evidence_level=(
            "assumption_based_scenario" if request.scenario.interventions else "empirical_bau"
        ),
        first_step_transitions=transitions,
        kpis=estimates,
        out_of_distribution_score=ForecastEngine._ood_score(objects),
        warnings=[],
        evidence_bundle_id=request.scenario.evidence_bundle_id,
        baseline_as_of=request.snapshot.as_of,
        training_intervals=engine.bundle.training_intervals,
        monte_carlo_draws=request.draws,
    )


def _assert_forecast_parity(got: ForecastResult, ref: ForecastResult, tol: float = 1e-12) -> None:
    assert len(got.first_step_transitions) == len(ref.first_step_transitions)
    for g_t, r_t in zip(got.first_step_transitions, ref.first_step_transitions, strict=True):
        assert g_t.object_id == r_t.object_id
        for state, r_val in r_t.probabilities.items():
            assert abs(g_t.probabilities[state] - r_val) < tol
    assert len(got.kpis) == len(ref.kpis)
    for g_k, r_k in zip(got.kpis, ref.kpis, strict=True):
        assert (g_k.year_offset, g_k.kpi, g_k.unit) == (r_k.year_offset, r_k.kpi, r_k.unit)
        assert abs(g_k.p05 - r_k.p05) < tol
        assert abs(g_k.p50 - r_k.p50) < tol
        assert abs(g_k.p95 - r_k.p95) < tol


def _parity_snapshot(count: int = 36) -> UrbanStateSnapshot:
    states = list(CanonicalState)
    objects = []
    for idx in range(count):
        objects.append(
            UrbanObjectState(
                object_id=f"obj-{idx}",
                parcel_id=f"p-{idx // 2}",
                state=states[idx % len(states)],
                footprint_area_m2=80.0 + idx * 12.5,
                floors=None if idx % 7 == 0 else float(1 + idx % 8),
                height_m=None if idx % 5 == 0 else float(6.0 + (idx % 9) * 3.2),
                building_use="Residential" if idx % 2 == 0 else "Commercial",
                sector=f"S{idx % 4}",
                features={
                    "years_since_permit": idx % 10,
                    "permit_known": 1 if idx % 3 else 0,
                    "completion_known": 0,
                    "lidar_available": 0,
                },
            )
        )
    return UrbanStateSnapshot(
        snapshot_id="parity-city",
        as_of=date(2024, 4, 30),
        data_version="synthetic",
        objects=objects,
    )


def _multi_step_interventions(snapshot: UrbanStateSnapshot) -> list[TransitionAdjustment]:
    ids_a = [o.object_id for o in snapshot.objects[:12]]
    ids_b = [o.object_id for o in snapshot.objects[6:20]]
    return [
        TransitionAdjustment(
            intervention_id="s1-scoped",
            object_ids=ids_a,
            eligible_from_states=[CanonicalState.ACTIVE_CONSTRUCTION, CanonicalState.STALLED_OR_CANCELLED],
            target_state=CanonicalState.RENOVATED,
            log_odds_delta=1.75,
            active_step=1,
            effect_source="parity test s1a",
        ),
        TransitionAdjustment(
            intervention_id="s1-stacked",
            object_ids=ids_b,
            eligible_from_states=[],
            target_state=CanonicalState.STABLE_BUILT,
            log_odds_delta=0.85,
            active_step=1,
            effect_source="parity test s1b",
        ),
        TransitionAdjustment(
            intervention_id="s2-global",
            object_ids=[],
            eligible_from_states=[CanonicalState.EMPTY_OR_PARKING, CanonicalState.VACANT_OR_EVICTED],
            target_state=CanonicalState.ACTIVE_CONSTRUCTION,
            log_odds_delta=1.4,
            active_step=2,
            effect_source="parity test s2a",
        ),
        TransitionAdjustment(
            intervention_id="s2-scoped-neg",
            object_ids=ids_a[:8],
            eligible_from_states=[],
            target_state=CanonicalState.DEMOLISHED,
            log_odds_delta=-1.6,
            active_step=2,
            effect_source="parity test s2b",
        ),
        TransitionAdjustment(
            intervention_id="s3-scoped",
            object_ids=ids_b[:10],
            eligible_from_states=[CanonicalState.STABLE_BUILT, CanonicalState.RENOVATED],
            target_state=CanonicalState.VACANT_OR_EVICTED,
            log_odds_delta=1.2,
            active_step=3,
            effect_source="parity test s3",
        ),
    ]


# --- Finding 1: ForecastEngine, Planning, Comparison & BAU cache parity -------


@pytest.mark.parametrize("forecaster_kind", ["markov", "hgb", "no_change"])
@pytest.mark.parametrize("with_interventions", [False, True])
def test_forecast_engine_exact_parity_markov_and_hgb(forecaster_kind: str, with_interventions: bool):
    panel = synthetic_panel()
    if forecaster_kind == "markov":
        forecaster = MarkovForecaster().fit(panel)
    elif forecaster_kind == "hgb":
        forecaster = GradientBoostingForecaster(random_state=42).fit(panel)
    else:
        forecaster = NoChangeForecaster().fit(panel)
    bundle = ModelBundle.create(
        forecaster,
        data_version="synthetic",
        metrics={"macro_f1": 0.5},
        training_intervals=["2018-2022", "2022-2024"],
    )
    engine = ForecastEngine(bundle)
    snapshot = _parity_snapshot()
    interventions = _multi_step_interventions(snapshot) if with_interventions else []
    request = ForecastRequest(
        snapshot=snapshot,
        scenario=ScenarioSpec(
            scenario_id=f"{forecaster_kind}-{'iv' if with_interventions else 'bau'}",
            baseline_snapshot_id=snapshot.snapshot_id,
            horizon_years=6,
            interventions=interventions,
        ),
        draws=60,
        seed=19,
    )
    ref = _reference_forecast(engine, request)
    got = engine.forecast(request)
    _assert_forecast_parity(got, ref, tol=1e-12)
    # Repeat call (warm cache for HGB) stays bit-identical.
    got_warm = engine.forecast(request)
    _assert_forecast_parity(got_warm, ref, tol=1e-12)


def test_hgb_cache_invalidates_when_snapshot_mutates_in_place():
    panel = synthetic_panel()
    hgb = GradientBoostingForecaster(random_state=42).fit(panel)
    engine = ForecastEngine(
        ModelBundle.create(hgb, data_version="synthetic", metrics={}, training_intervals=["2018-2022"])
    )
    snapshot = _parity_snapshot(count=12)
    req = ForecastRequest(
        snapshot=snapshot,
        scenario=ScenarioSpec(scenario_id="mut", baseline_snapshot_id=snapshot.snapshot_id, horizon_years=4),
        draws=50,
        seed=5,
    )
    before = engine.forecast(req)
    _assert_forecast_parity(before, _reference_forecast(engine, req))
    snapshot.objects[0].floors = 42.0
    snapshot.objects[0].height_m = 120.0
    after = engine.forecast(req)
    # Pass a deep copy to _reference_forecast so legacy kpis._geometry_cache
    # (keyed by list identity) recomputes post-mutation geometry too.
    ref_after = _reference_forecast(engine, req.model_copy(deep=True))
    _assert_forecast_parity(after, ref_after)
    assert after.kpis != before.kpis


def test_compare_forecast_accepts_precomputed_baseline_and_service_caches_bau(bbed_collection):
    snapshot = snapshot_from_bbed(
        bbed_collection, snapshot_id="zone", as_of=date(2024, 4, 30), data_version="synthetic"
    )
    engine = engine_fixture()
    bau_result = engine.forecast(
        ForecastRequest(
            snapshot=snapshot,
            scenario=ScenarioSpec(
                scenario_id="business-as-usual",
                baseline_snapshot_id=snapshot.snapshot_id,
                horizon_years=6,
            ),
            draws=50,
            seed=42,
        )
    )
    lever = draft(
        selector={"sectors": ["Test Sector"]},
        eligible_from_states=["stable_built"],
        effect_source="unsourced planner assumption",
    )
    calls = {"count": 0}
    orig_forecast = engine.forecast

    def counted_forecast(req, **kwargs):
        calls["count"] += 1
        return orig_forecast(req, **kwargs)

    engine.forecast = counted_forecast  # type: ignore[method-assign]
    client = TestClient(
        create_app(
            engine,
            scenario_client=FakeClient(lever, lever),
            viewer_snapshot=snapshot,
            viewer_forecast=bau_result,
            viewer_draws=50,
        )
    )
    resp1 = client.post("/v1/viewer/scenario", json={"text": "renovate test sector"})
    assert resp1.status_code == 200
    # Pre-seeded viewer_forecast matched (horizon=6, draws=50, DEFAULT_KPIS, seed=42),
    # so only the scenario forecast ran (1 call, not 2!).
    assert calls["count"] == 1
    resp2 = client.post("/v1/viewer/scenario", json={"text": "renovate test sector"})
    assert resp2.status_code == 200
    assert calls["count"] == 2
    assert resp1.json()["baseline"] == resp2.json()["baseline"]


def test_plan_matches_direct_forecast_kpis_for_hgb():
    panel = synthetic_panel()
    hgb = GradientBoostingForecaster(random_state=42).fit(panel)
    engine = ForecastEngine(
        ModelBundle.create(hgb, data_version="synthetic", metrics={}, training_intervals=["2018-2022"])
    )
    snapshot = _parity_snapshot(count=16)
    ivs = _multi_step_interventions(snapshot)
    req = PlanningRequest(
        snapshot=snapshot,
        horizon_years=4,
        levers=[LeverOption(lever=ivs[0], deltas=[1.0], steps=[1, 2])],
        objectives=[KpiObjective(kpi="completed_count", year_offset=4, direction="maximize")],
        targets=[KpiTarget(kpi="stalled_count", year_offset=4, operator="<=", value=20)],
        draws=50,
        seed=11,
    )
    result = plan(engine, req)
    # Check every candidate's KPIs match direct reference forecast within 1e-12.
    for cand in result.candidates:
        cand_ivs = [
            ivs[0].model_copy(update={"log_odds_delta": s.log_odds_delta, "active_step": s.active_step})
            for s in cand.settings
        ]
        ref = _reference_forecast(
            engine,
            ForecastRequest(
                snapshot=snapshot,
                scenario=ScenarioSpec(
                    scenario_id="ref",
                    baseline_snapshot_id=snapshot.snapshot_id,
                    horizon_years=4,
                    interventions=cand_ivs,
                    requested_kpis=["completed_count", "stalled_count"],
                ),
                draws=50,
                seed=11,
            ),
        )
        for g_k, r_k in zip(cand.kpis, ref.kpis, strict=True):
            assert abs(g_k.p05 - r_k.p05) < 1e-12
            assert abs(g_k.p50 - r_k.p50) < 1e-12
            assert abs(g_k.p95 - r_k.p95) < 1e-12


# --- Finding 2: Contracted turn-graph & traffic_impact parity -----------------


def _ref_directed(model: TrafficModel, hour: int, disruption: RoadDisruption | None):
    """Reference uncontracted line-graph `_directed` from before Finding 2."""

    road, start, end, turn_from, turn_to = _turn_graph(model)
    speed = model.speed_kmh[:, hour % 24].copy()
    keep = np.ones(len(model), dtype=bool)
    if disruption is not None:
        speed *= disruption.speed_factor
        keep &= ~disruption.closed
    seconds = model.length_m / (np.maximum(speed, 1.0) / 3.6)
    nodes, base = model.node_count, 2 * model.node_count
    cost, open_ = np.maximum(seconds[road], 1e-3), keep[road]
    dirs = np.flatnonzero(open_)
    turn = open_[turn_from] & open_[turn_to]
    rows = np.concatenate([start[dirs], base + turn_from[turn], base + dirs])
    cols = np.concatenate([base + dirs, base + turn_to[turn], nodes + end[dirs]])
    vals = np.concatenate([cost[dirs], cost[turn_to[turn]], np.full(len(dirs), 1e-3)])
    size = base + len(road)
    return csr_matrix((vals, (rows, cols)), shape=(size, size)), (road, nodes)


def _ref_path_roads(predecessors: np.ndarray, origin: int, target: int, arcs: tuple) -> list[int]:
    road, nodes = arcs
    roads, vertex = [], nodes + int(target)
    while vertex != origin:
        prev = int(predecessors[vertex])
        if prev < 0:
            return []
        if prev >= 2 * nodes:
            roads.append(int(road[prev - 2 * nodes]))
        vertex = prev
    return roads


def _ref_traffic_impact_one(
    model: TrafficModel,
    disruption: RoadDisruption,
    *,
    hour: int,
    origins: int,
    per_origin: int,
    seed: int,
    congestion: bool,
) -> dict:
    hour = hour % 24
    before, arcs_before = _ref_directed(model, hour, None)
    after, arcs_after = _ref_directed(model, hour, disruption)
    sink = model.node_count
    _, labels = connected_components(_junction_graph(model, hour), directed=True, connection="strong")
    main = np.bincount(labels).argmax()
    weight = np.zeros(model.node_count)
    busy = (model.readings + 1.0) * model.length_m
    np.add.at(weight, model.u, busy)
    np.add.at(weight, model.v, busy)
    weight[labels != main] = 0.0
    rng = np.random.default_rng(seed)
    candidates = np.flatnonzero(weight > 0)
    p = weight[candidates] / weight[candidates].sum()
    starts = rng.choice(candidates, size=min(origins, len(candidates)), replace=False, p=p)
    ends = rng.choice(candidates, size=(len(starts), per_origin), p=p)
    dist_before, pred_before = dijkstra(before, indices=starts, return_predecessors=True)
    dist_after, pred_after = dijkstra(after, indices=starts, return_predecessors=True)

    touched = disruption.closed | (disruption.speed_factor < 0.999)
    trips = []
    load = np.zeros(len(model))
    for k, origin in enumerate(starts):
        for target in ends[k]:
            if target == origin or not np.isfinite(dist_before[k, sink + target]):
                continue
            path = _ref_path_roads(pred_before[k], origin, target, arcs_before)
            np.add.at(load, path, 1)
            trips.append((k, int(origin), int(target), path))

    flow = background_flow(model)[:, hour]
    counted = estimated_flow(model)[:, hour] if model.class_hour_readings else np.full(len(model), np.nan)
    basis = np.isfinite(counted) & (load > 0)
    if not basis.any():
        basis = load > 0
    per_trip = float((flow[basis] * model.length_m[basis]).sum() / max((load[basis] * model.length_m[basis]).sum(), 1e-9))
    cap = np.maximum(capacity_of(model), 1.0)
    usual = 1.0 + BPR_ALPHA * (flow / cap) ** BPR_BETA
    ceiling = model.free_kmh / np.maximum(model.speed_kmh[:, hour], 1.0)

    def jam_of(change):
        return np.minimum(usual / (1.0 + BPR_ALPHA * (np.maximum(flow + change, 0.0) / cap) ** BPR_BETA), ceiling)

    def network(change):
        return _ref_directed(
            model,
            hour,
            RoadDisruption(
                closed=disruption.closed,
                speed_factor=disruption.speed_factor * jam_of(change),
                reason=disruption.reason,
            ),
        )

    rerouted = [t for t in trips if disruption.closed[t[3]].any() and np.isfinite(dist_after[t[0], sink + t[2]])]
    left = np.zeros(len(model))
    for _k, _origin, _target, path in rerouted:
        np.add.at(left, path, per_trip)
    left[disruption.closed] = 0.0
    rows = sorted({t[0] for t in rerouted})
    row_of = {k: j for j, k in enumerate(rows)}

    def assign(graph, arcs):
        out = np.zeros(len(model))
        _, pred = dijkstra(graph, indices=starts[rows], return_predecessors=True)
        for k, origin, target, _path in rerouted:
            np.add.at(out, _ref_path_roads(pred[row_of[k]], origin, target, arcs), per_trip)
        return out

    extra = assign(after, arcs_after) if rerouted else np.zeros(len(model))
    if congestion and rerouted:
        for step in range(2, ASSIGNMENT_ITERATIONS + 1):
            extra += (assign(*network(extra - left)) - extra) / step

    final, arcs_final, dist_final, pred_final = after, arcs_after, dist_after, pred_after
    jam = np.ones(len(model))
    if congestion and rerouted:
        jam = jam_of(extra - left)
        final, arcs_final = network(extra - left)
        dist_final, pred_final = dijkstra(final, indices=starts, return_predecessors=True)

    load_after = np.zeros(len(model))
    delays, spill, cut, affected = [], [], 0, 0
    for k, origin, target, path in trips:
        direct = bool(touched[path].any())
        if direct:
            affected += 1
            if not np.isfinite(dist_final[k, sink + target]):
                cut += 1
                continue
        late = max(0.0, dist_final[k, sink + target] - dist_before[k, sink + target]) / 60.0
        if direct:
            delays.append(late)
        elif late > DELAYED_MIN:
            spill.append(late)
        if direct or late > 0:
            np.add.at(load_after, _ref_path_roads(pred_final[k], origin, target, arcs_final), 1)
        else:
            np.add.at(load_after, path, 1)

    def stats(values):
        arr = np.asarray(values) if values else np.zeros(1)
        return {
            "p50": round(float(np.percentile(arr, 50)), 2),
            "p90": round(float(np.percentile(arr, 90)), 2),
            "mean": round(float(arr.mean()), 2),
        }

    shift = load_after - load
    return {
        "affected": affected,
        "cut_off": cut,
        "delay_min": stats(delays),
        "diverted_vph": int(round(per_trip * len(rerouted), -1)),
        "spillover": {"trips": len(spill), "delay_min": stats(spill)},
        "detour": [[int(i), int(shift[i])] for i in np.flatnonzero(shift > 0)],
    }


def test_contracted_graph_handles_parallel_edges_and_turn_bans():
    # Two parallel roads (0 fast, 1 slow) between nodes 0 and 1, plus a banned turn (0, 1, 2)
    # while (1, 1, 2) is allowed!
    model = TrafficModel(
        crs="EPSG:32636",
        geometry=[[(0, 0), (100, 0)], [(0, 0), (100, 5)], [(100, 0), (200, 0)], [(100, 0), (100, 100)], [(100, 100), (200, 0)]],
        u=np.array([0, 0, 1, 1, 3], dtype=np.int64),
        v=np.array([1, 1, 2, 3, 2], dtype=np.int64),
        length_m=np.array([100.0, 150.0, 100.0, 120.0, 120.0]),
        oneway=np.array([0, 0, 0, 0, 0], dtype=np.int8),
        highway=["primary", "secondary", "primary", "secondary", "secondary"],
        way_id=[1, 2, 3, 4, 5],
        speed_kmh=np.full((5, 24), 36.0),
        free_kmh=np.full(5, 36.0),
        readings=np.full(5, 50, dtype=np.int64),
        estimated=np.zeros(5, dtype=bool),
        turn_bans=[(0, 1, 2)],
    )
    g_opt, a_opt = _directed(model, 8, None)
    g_ref, a_ref = _ref_directed(model, 8, None)
    # 0 -> 2: road 0 is faster to node 1, but (0, 1, 2) is banned, so quickest route uses road 1 -> road 2!
    d_opt, p_opt = dijkstra(g_opt, indices=[0, 1], return_predecessors=True)
    d_ref, p_ref = dijkstra(g_ref, indices=[0, 1], return_predecessors=True)
    assert _path_roads(p_opt[0], 0, 2, a_opt)[::-1] == _ref_path_roads(p_ref[0], 0, 2, a_ref)[::-1] == [1, 2]
    # 0 -> 1 (ending AT the banned via junction itself!): road 0 is fastest and legal!
    assert _path_roads(p_opt[0], 0, 1, a_opt)[::-1] == _ref_path_roads(p_ref[0], 0, 1, a_ref)[::-1] == [0]
    # Starting AT banned node 1 -> 2: road 2 is allowed!
    assert _path_roads(p_opt[1], 1, 2, a_opt)[::-1] == _ref_path_roads(p_ref[1], 1, 2, a_ref)[::-1] == [2]
    # Closing road 1 forces detour 0 -> 3 -> 4!
    dis = road_events(model, closed=[1])
    g_opt2, a_opt2 = _directed(model, 8, dis)
    g_ref2, a_ref2 = _ref_directed(model, 8, dis)
    _, p_opt2 = dijkstra(g_opt2, indices=0, return_predecessors=True)
    _, p_ref2 = dijkstra(g_ref2, indices=0, return_predecessors=True)
    assert _path_roads(p_opt2, 0, 2, a_opt2)[::-1] == _ref_path_roads(p_ref2, 0, 2, a_ref2)[::-1] == [0, 3, 4]


@pytest.mark.skipif(not BEIRUT_TRAFFIC.is_file(), reason="Beirut traffic dataset not present")
def test_beirut_traffic_impact_matches_reference_across_closures_and_turn_bans():
    model = TrafficModel.load(BEIRUT_TRAFFIC)
    # Graph contraction shrinks 29,668 line-graph vertices to ~7,428.
    graph, _ = _directed(model, 8, None)
    assert graph.shape[0] < model.node_count + 2 * len(model.turn_bans) + 10

    ban_adjacent = sorted({int(r) for r, _, _ in model.turn_bans[:5]} | {int(t) for _, _, t in model.turn_bans[5:10]})
    top12_busy = [int(i) for i in np.argsort(-model.readings)[:12]]

    for closed, crashes, hour in [
        (ban_adjacent, [], 8),
        (top12_busy, [top12_busy[0]], 17),
    ]:
        disruption = road_events(model, closed=closed, crashes=crashes)
        got = traffic_impact(model, disruption, hour=hour, samples=3)
        # Warm cache hit must return byte-identical dict.
        got_warm = traffic_impact(model, disruption, hour=hour, samples=3)
        assert got == got_warm

        ref_runs = [
            _ref_traffic_impact_one(model, disruption, hour=hour, origins=100, per_origin=10, seed=k, congestion=True)
            for k in range(3)
        ]
        order = sorted(range(3), key=lambda k: ref_runs[k]["delay_min"]["p50"])
        ref_med = ref_runs[order[1]]
        for key in ("affected", "cut_off", "delay_min", "diverted_vph", "spillover", "detour"):
            assert got[key] == ref_med[key], f"Mismatch on {key} for hour={hour}"


# --- Finding 3: HTTP GZip, pre-compressed caches, terrain.bin & lazy people ---


def test_http_gzip_no_double_gzip_and_lazy_people_meshes(bbed_collection):
    snapshot = snapshot_from_bbed(
        bbed_collection, snapshot_id="zone", as_of=date(2024, 4, 30), data_version="synthetic"
    )
    # Live serve mode (api=True) omits 3.34 MB inline people meshes.
    live_payload = build_viewer_payload(bbed_collection, snapshot, api=True)
    live_payload["pedestrians"] = {"segments": []}
    live_html = render_viewer(live_payload)
    assert "const IMPORTED_PEOPLE = null;" in live_html
    assert "ensurePeopleModels" in live_html

    # Export-viewer offline mode (api=False) keeps meshes embedded inline.
    offline_payload = build_viewer_payload(bbed_collection, snapshot, api=False)
    offline_payload["pedestrians"] = {"segments": []}
    offline_html = render_viewer(offline_payload)
    assert "const IMPORTED_PEOPLE = {" in offline_html
    assert len(offline_html) - len(live_html) > 3_000_000

    # Large synthetic Beirut 001 payload (> 1024 B) + terrain + traffic.
    beirut001_payload = {"buildings": [{"id": f"b{i}", "h": 12.5} for i in range(100)], "matched": 0}
    terrain = ViewerTerrain.from_ground(hill())
    traffic_model = TrafficModel(
        crs="EPSG:32636",
        geometry=[[(733000.0 + i * 50.0, 3750000.0), (733050.0 + i * 50.0, 3750000.0)] for i in range(40)],
        u=np.arange(40, dtype=np.int64),
        v=np.arange(1, 41, dtype=np.int64),
        length_m=np.full(40, 50.0),
        oneway=np.zeros(40, dtype=np.int8),
        highway=["secondary"] * 40,
        way_id=list(range(1, 41)),
        speed_kmh=np.full((40, 24), 30.0),
        free_kmh=np.full(40, 30.0),
        readings=np.full(40, 20, dtype=np.int64),
        estimated=np.zeros(40, dtype=bool),
        name=[f"Street {i}" for i in range(40)],
    )
    app = create_app(
        engine_fixture(),
        viewer_html=live_html,
        viewer_snapshot=snapshot,
        viewer_terrain=terrain,
        viewer_traffic=traffic_model,
        beirut001=beirut001_payload,
    )
    client = TestClient(app)

    # 1. GET / returns gzip and matches live_html exactly.
    r_home = client.get("/", headers={"Accept-Encoding": "gzip"})
    assert r_home.status_code == 200
    assert r_home.headers.get("content-encoding") == "gzip"
    assert r_home.text == live_html
    r_home_plain = client.get("/", headers={"Accept-Encoding": "identity"})
    assert r_home_plain.status_code == 200
    assert "content-encoding" not in r_home_plain.headers
    assert r_home_plain.text == live_html

    # 2. GET /v1/beirut001/buildings returns gzip + private, no-store.
    r_b001 = client.get("/v1/beirut001/buildings", headers={"Accept-Encoding": "gzip"})
    assert r_b001.status_code == 200
    assert r_b001.headers.get("content-encoding") == "gzip"
    assert r_b001.headers.get("cache-control") == "private, no-store"
    assert r_b001.json() == beirut001_payload

    # 3. GET /v1/planner/roads returns gzip and caches cleanly.
    r_roads = client.get("/v1/planner/roads", headers={"Accept-Encoding": "gzip"})
    assert r_roads.status_code == 200
    assert r_roads.headers.get("content-encoding") == "gzip"
    assert r_roads.json()["type"] == "FeatureCollection"
    assert len(r_roads.json()["features"]) == 40
    assert client.get("/v1/planner/roads", headers={"Accept-Encoding": "identity"}).json() == r_roads.json()

    # 4. GET /v1/viewer/assets/people-meshes.json returns pre-gzipped Rocketbox meshes.
    r_people = client.get("/v1/viewer/assets/people-meshes.json", headers={"Accept-Encoding": "gzip"})
    assert r_people.status_code == 200
    assert r_people.headers.get("content-encoding") == "gzip"
    expected_people = json.loads(files("dynacity").joinpath("assets/people/meshes.json").read_text(encoding="utf-8"))
    assert r_people.json() == expected_people

    # 5. GET /v1/viewer/terrain.bin is NOT double-gzipped!
    r_terrain = client.get("/v1/viewer/terrain.bin", headers={"Accept-Encoding": "gzip"})
    assert r_terrain.status_code == 200
    assert r_terrain.headers.get("content-encoding") == "gzip"
    # TestClient decompresses ONE gzip layer; if double-gzipped, this would still start with \x1f\x8b!
    assert not r_terrain.content.startswith(b"\x1f\x8b")
    arr = np.frombuffer(r_terrain.content, dtype="<i2").reshape(terrain.cm.shape)
    assert np.array_equal(arr, terrain.cm)
    # Also verify exact single-gzip wire length via raw ASGI call.
    assert gzip.decompress(terrain.to_bytes()) == r_terrain.content


# --- Review fixes: cache identity, bounds, thread safety, selective gzip ------


def _scenario_calls(bbed_collection, *, forecast_update=None, seed=42, kpis=None, drop_object=False, twice=False, swap=False):
    """Forecasts run by /v1/viewer/scenario when started with a given baseline (1 = it was reused)."""

    snapshot = snapshot_from_bbed(
        bbed_collection, snapshot_id="zone", as_of=date(2024, 4, 30), data_version="synthetic"
    )
    engine = engine_fixture()
    startup = engine.forecast(ForecastRequest(
        snapshot=snapshot,
        scenario=ScenarioSpec(
            scenario_id="business-as-usual", baseline_snapshot_id="zone", horizon_years=6,
            requested_kpis=kpis or [],
        ),
        draws=50, seed=seed,
    ))
    if drop_object:
        forecast_update = {"first_step_transitions": [
            t.model_copy(update={"object_id": f"other-{i}"}) for i, t in enumerate(startup.first_step_transitions)
        ]}
    startup = startup.model_copy(update=forecast_update or {})
    lever = draft(selector={"sectors": ["Test Sector"]}, eligible_from_states=["stable_built"],
                  effect_source="unsourced planner assumption")
    client = TestClient(create_app(
        engine, scenario_client=FakeClient(lever, lever), viewer_snapshot=snapshot,
        viewer_forecast=startup, viewer_draws=50,
    ))
    ran = []
    original = engine.forecast
    engine.forecast = lambda req, **kw: ran.append(req) or original(req, **kw)  # type: ignore[method-assign]
    for _ in range(2 if twice else 1):
        if swap:
            engine.bundle = ModelBundle.create(
                MarkovForecaster().fit(synthetic_panel()), data_version="synthetic", metrics={}, training_intervals=[]
            )
        assert client.post("/v1/viewer/scenario", json={"text": "renovate test sector"}).status_code == 200
    return len(ran)


def test_forecast_records_its_seed():
    snapshot = _parity_snapshot(9)
    request = ForecastRequest(
        snapshot=snapshot, draws=50, seed=7,
        scenario=ScenarioSpec(scenario_id="s", baseline_snapshot_id=snapshot.snapshot_id, horizon_years=2),
    )
    assert engine_fixture().forecast(request).monte_carlo_seed == 7


def test_startup_forecast_is_the_baseline_only_when_everything_matches(bbed_collection):
    assert _scenario_calls(bbed_collection) == 1
    assert _scenario_calls(bbed_collection, seed=7) == 2
    assert _scenario_calls(bbed_collection, kpis=["completed_count"]) == 2
    assert _scenario_calls(bbed_collection, drop_object=True) == 2
    for update in (
        {"data_version": "older-export"},
        {"monte_carlo_seed": None},  # saved before the seed was recorded
        {"monte_carlo_draws": 300},
        {"baseline_snapshot_id": "elsewhere"},
        {"model_version": "another-model"},
    ):
        assert _scenario_calls(bbed_collection, forecast_update=update) == 2, update


def test_service_baseline_is_not_reused_after_the_model_is_replaced(bbed_collection):
    assert _scenario_calls(bbed_collection, twice=True) == 2
    assert _scenario_calls(bbed_collection, twice=True, swap=True) == 4


class _CachedMarkov(MarkovForecaster):
    """A cheap model that skips the state-only fast path, so the engine caches its snapshots."""

    def predict_proba(self, frame):
        return super().predict_proba(frame)


def _engine_of(forecaster) -> ForecastEngine:
    return ForecastEngine(ModelBundle.create(
        forecaster.fit(synthetic_panel()), data_version="synthetic", metrics={}, training_intervals=[]
    ))


def _bau_request(snapshot: UrbanStateSnapshot) -> ForecastRequest:
    return ForecastRequest(
        snapshot=snapshot, draws=50, seed=3,
        scenario=ScenarioSpec(scenario_id="s", baseline_snapshot_id=snapshot.snapshot_id, horizon_years=4),
    )


def test_replacing_the_bundle_never_returns_the_previous_models_forecast():
    engine = _engine_of(GradientBoostingForecaster(random_state=42))
    request = _bau_request(_parity_snapshot(18))
    engine.forecast(request)
    old = engine.prepare(request.snapshot)
    old_forecaster = engine.bundle.forecaster

    engine.bundle = ModelBundle.create(
        _CachedMarkov().fit(synthetic_panel()), data_version="synthetic", metrics={}, training_intervals=[]
    )
    fresh = engine.prepare(request.snapshot)
    assert fresh is not old
    assert fresh.forecaster is engine.bundle.forecaster
    _assert_forecast_parity(engine.forecast(request), _reference_forecast(engine, request))
    # A rollout already under way keeps filling its table from the model it started with.
    old.computed[:] = False
    old.all_computed = False
    engine._ensure_pairs(old, np.ones_like(old.computed))
    again = ForecastEngine(SimpleNamespace(forecaster=old_forecaster)).prepare(request.snapshot)
    engine._ensure_pairs(again, np.ones_like(again.computed))
    assert np.array_equal(old.trans_table, again.trans_table)


def test_prepare_cache_survives_concurrent_eviction():
    class SlowGet(OrderedDict):
        """Lets other threads run between finding an entry and marking it recently used."""

        def get(self, key, default=None):
            value = super().get(key, default)
            time.sleep(0.001)
            return value

    engine = _engine_of(_CachedMarkov())
    engine._snapshot_cache = SlowGet()
    # Six snapshots through a cache of four, so every thread keeps evicting the others' entries.
    snapshots = [_parity_snapshot(9).model_copy(update={"snapshot_id": f"city-{i}"}) for i in range(6)]
    workers = 8
    barrier = threading.Barrier(workers)

    def work(offset: int) -> None:
        barrier.wait()
        for i in range(25):
            snapshot = snapshots[(offset * i + i) % len(snapshots)]
            assert engine.prepare(snapshot).objects is snapshot.objects

    with ThreadPoolExecutor(workers) as pool:
        for job in [pool.submit(work, k) for k in range(workers)]:
            job.result()
    assert len(engine._snapshot_cache) <= 4


def _street_grid(side: int = 12) -> TrafficModel:
    """A small two-way street grid: enough junctions for trips and a detour."""

    links = [(r * side + c, r * side + c + 1) for r in range(side) for c in range(side - 1)]
    links += [(r * side + c, (r + 1) * side + c) for r in range(side - 1) for c in range(side)]
    n = len(links)
    return TrafficModel(
        crs="EPSG:32636",
        geometry=[[(a % side * 100.0, a // side * 100.0), (b % side * 100.0, b // side * 100.0)] for a, b in links],
        u=np.array([a for a, _ in links]), v=np.array([b for _, b in links]),
        length_m=np.full(n, 100.0), oneway=np.zeros(n, dtype=np.int8), highway=["secondary"] * n,
        way_id=list(range(n)), speed_kmh=np.full((n, 24), 30.0), free_kmh=np.full(n, 40.0),
        readings=np.full(n, 20), estimated=np.zeros(n, dtype=bool),
    )


def test_traffic_baseline_cache_is_small_bounded_and_least_recently_used():
    model = _street_grid()
    disruption = road_events(model, closed=[5])
    first = traffic_impact(model, disruption, hour=0, samples=3)
    for hour in range(1, 12):
        traffic_impact(model, disruption, hour=hour, samples=3)
        assert traffic_impact(model, disruption, hour=0, samples=3) == first  # kept warm
    cache = model._graph_cache["baseline"]
    assert len(cache) == traffic_module._BASELINE_CACHE_LIMIT == 24
    hours = {key[0] for key in cache}
    assert 0 in hours and 11 in hours and 1 not in hours

    # One travel time per trip, equal to the distance matrix it replaced, and no matrix kept.
    starts, usual_s, trips, *_ = cache[(0, 100, 10, 0)]
    graph, arcs = _directed(model, 0, None)
    distances = dijkstra(graph, indices=starts)
    assert usual_s.shape == (len(trips),)
    assert usual_s.tolist() == [distances[k, target_vertex] for k, _, _, target_vertex, _ in trips]
    assert all(item.ndim == 1 for item in cache[(0, 100, 10, 0)] if isinstance(item, np.ndarray))

    # An evicted hour is recomputed to the same answer, as is a fresh model.
    assert traffic_impact(replace(model, _graph_cache={}), disruption, hour=1, samples=3) == traffic_impact(
        model, disruption, hour=1, samples=3
    )


def test_traffic_baseline_cache_is_thread_safe(monkeypatch):
    monkeypatch.setattr(traffic_module, "_BASELINE_CACHE_LIMIT", 2)
    model = _street_grid(6)
    expected = {h: traffic_module._baseline_bundle(replace(model, _graph_cache={}), h, 10, 3, 0)[1] for h in range(4)}
    barrier = threading.Barrier(8)

    def work(offset: int) -> None:
        barrier.wait()
        for i in range(40):
            hour = (offset + i) % 4
            assert np.array_equal(traffic_module._baseline_bundle(model, hour, 10, 3, 0)[1], expected[hour])

    interval = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        with ThreadPoolExecutor(8) as pool:
            for job in [pool.submit(work, k) for k in range(8)]:
                job.result()
    finally:
        sys.setswitchinterval(interval)
    assert len(model._graph_cache["baseline"]) <= 2


def test_gzip_skips_binary_honours_q0_and_names_vary_once():
    cloud = SimpleNamespace(metadata={"points": 1}, positions=bytes(200_000), colors=bytes(200_000))
    client = TestClient(create_app(
        engine_fixture(), viewer_html="<html>" + "x" * 5000 + "</html>", point_cloud=cloud,
        clustering={"cells": ["residential"] * 1000}, beirut001={"buildings": ["b"] * 1000},
    ))

    def get(path: str, accept: str):
        response = client.get(path, headers={"Accept-Encoding": accept})
        assert response.status_code == 200
        return response

    for buffer in ("positions", "colors"):
        response = get(f"/v1/point-cloud/{buffer}", "gzip, deflate, br")
        assert "content-encoding" not in response.headers
        assert response.headers["content-length"] == "200000"
        assert response.content == cloud.positions

    # Both the pre-compressed routes and the ones the middleware compresses.
    for path in ("/", "/v1/beirut001/buildings", "/v1/viewer/clustering"):
        zipped = get(path, "gzip, deflate, br")
        assert zipped.headers["content-encoding"] == "gzip"
        assert zipped.headers["vary"] == "Accept-Encoding"
        for accept in ("gzip;q=0", "gzip; q=0.0, br", "identity"):
            plain = get(path, accept)
            assert "content-encoding" not in plain.headers, (path, accept)
            assert plain.headers.get_list("vary") == ["Accept-Encoding"], (path, accept)
            assert plain.content == zipped.content
    # Too small to be worth compressing.
    assert "content-encoding" not in get("/health", "gzip").headers


@pytest.mark.parametrize(("content_type", "skipped"), [
    ("application/octet-stream", True), ("image/png", True), ("image/jpeg", True), ("image/webp", True),
    ("font/woff2", True), ("IMAGE/PNG; x=1", True), ("application/zip", True), ("text/event-stream", True),
    ("image/svg+xml", False), ("application/json", False), ("text/html; charset=utf-8", False), ("", False),
])
def test_gzip_media_types(content_type: str, skipped: bool):
    from dynacity.service import _skips_gzip

    assert _skips_gzip(content_type) is skipped


def test_fully_built_land_fraction_is_exactly_one():
    rng = np.random.default_rng(0)
    built, demolished = list(CanonicalState).index(CanonicalState.STABLE_BUILT), list(CanonicalState).index(CanonicalState.DEMOLISHED)
    off_by_an_ulp = 0
    for count in range(3, 200):
        objects = [
            UrbanObjectState(object_id=str(i), parcel_id=str(i), state="stable_built", footprint_area_m2=float(a))
            for i, a in enumerate(rng.uniform(20.0, 900.0, count))
        ]
        objects.append(UrbanObjectState(object_id="point", parcel_id="point", state="demolished", footprint_area_m2=0.0))
        states = np.full((3, count + 1), built, dtype=np.uint8)
        states[:, -1] = demolished  # no footprint, so it cannot lower the fraction
        states[1, 0] = demolished
        states[2] = demolished
        fraction = compute_kpis_batch(objects, states, ["built_land_fraction"])["built_land_fraction"]
        areas = np.array([o.footprint_area_m2 for o in objects])
        off_by_an_ulp += float((np.ones((3, count + 1)) @ areas)[0] / areas.sum()) != 1.0
        assert fraction[0] == 1.0
        assert fraction[1] == pytest.approx(1.0 - areas[0] / areas.sum(), abs=1e-12)
        assert fraction[1] < 1.0
        assert fraction[2] == 0.0
    # The rounding this guards against does occur in this sample.
    assert off_by_an_ulp > 0
