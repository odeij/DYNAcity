"""Scenario-conditioned probabilistic rollout engine.

Turns a one-step transition model into a multi-year forecast with uncertainty
bands. The mechanism is deliberately simple:

    for each 2-year step:
        predict P(next state) for every object, in every Monte Carlo draw
        apply any scenario interventions active at this step
        sample a concrete state per object per draw
        compute KPIs for each draw's sampled city

Two properties follow from that loop and are the reason the design is worth
stating explicitly:

- Uncertainty compounds honestly. Step 2 predicts from step 1's *sampled*
  state, not from the true state or from a probability-weighted average, so
  early-step error propagates instead of being averaged away. Wider bands at
  6 years than at 2 years are the model being truthful about horizon, not a
  defect.
- Interventions are sensitivity analysis, never causal claims. They shift
  target-state log-odds by an amount the caller supplies; the engine has no way
  to verify that number. Any result carrying interventions is stamped
  `assumption_based_scenario` and warned about.

The one non-sampled output is `first_step_transitions` — the raw, unsampled
probabilities from step 1, exposed so callers can audit the model directly
without the Monte Carlo layer in between.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import threading
from typing import Any

import numpy as np
import pandas as pd

from .contracts import (
    EvidenceLevel,
    ForecastRequest,
    ForecastResult,
    KpiEstimate,
    ObjectTransitionForecast,
    TransitionAdjustment,
    UrbanObjectState,
    UrbanStateSnapshot,
)
from .kpis import DEFAULT_KPIS, KPI_UNITS, KpiGeometry, compute_kpis_batch, prepare_kpi_geometry
from .models import (
    LABELS,
    GradientBoostingForecaster,
    MarkovForecaster,
    ModelBundle,
    NoChangeForecaster,
)
from .status import CanonicalState
from .uncertainty import apply_log_odds_adjustment


_CANONICAL_STATES = tuple(CanonicalState)
_LABEL_TO_INDEX = {label: index for index, label in enumerate(LABELS)}
_LABELS_ARRAY = np.asarray(LABELS, dtype=object)
_NUM_STATES = len(LABELS)
_SNAPSHOT_CACHE_LIMIT = 4


@dataclass
class _PreparedSnapshot:
    """Per-(snapshot, forecaster) rollout state and cached transition tensor."""

    # The model the tables below came from. Holding it also keeps its `id` from
    # being reused while this entry is cached under it.
    forecaster: Any
    objects: list[UrbanObjectState]
    id_to_index: dict[str, int]
    initial_idx: np.ndarray
    ood: float
    kpi_geometry: KpiGeometry
    state_only_matrix: np.ndarray | None = None
    state_only_cdf: np.ndarray | None = None
    initial_state_cols: tuple[np.ndarray, ...] | None = None
    base_frame: pd.DataFrame | None = None
    gb_prepared: Any = None
    trans_table: np.ndarray | None = None
    computed: np.ndarray | None = None
    all_computed: bool = False


def _snapshot_signature(snapshot: UrbanStateSnapshot) -> tuple:
    """Content signature for safely caching covariate transition tables across calls."""

    return (
        snapshot.snapshot_id,
        snapshot.data_version,
        len(snapshot.objects),
        tuple(
            (
                item.object_id,
                item.parcel_id,
                item.state.value,
                item.sector,
                item.building_use,
                item.footprint_area_m2,
                item.floors,
                item.height_m,
                tuple(sorted(item.features.items())) if item.features else (),
            )
            for item in snapshot.objects
        ),
    )


def _is_state_only_forecaster(forecaster: Any) -> bool:
    return (
        (isinstance(forecaster, MarkovForecaster) and type(forecaster).predict_proba is MarkovForecaster.predict_proba)
        or (isinstance(forecaster, NoChangeForecaster) and type(forecaster).predict_proba is NoChangeForecaster.predict_proba)
    )


def _object_mask(intervention: TransitionAdjustment, prepared: _PreparedSnapshot) -> np.ndarray | None:
    if not intervention.object_ids:
        return None
    mask = np.zeros(len(prepared.objects), dtype=bool)
    lookup = prepared.id_to_index
    indices = [lookup[oid] for oid in intervention.object_ids if oid in lookup]
    if indices:
        mask[indices] = True
    return mask


def _state_mask(intervention: TransitionAdjustment) -> np.ndarray:
    if not intervention.eligible_from_states:
        return np.ones(_NUM_STATES, dtype=bool)
    mask = np.zeros(_NUM_STATES, dtype=bool)
    for state in intervention.eligible_from_states:
        mask[_LABEL_TO_INDEX[state.value]] = True
    return mask


class ForecastEngine:
    def __init__(self, bundle: ModelBundle):
        self.bundle = bundle
        self._snapshot_cache: OrderedDict[tuple, _PreparedSnapshot] = OrderedDict()
        # Requests run in a thread pool: without it, an entry evicted between
        # `get` and `move_to_end` raises KeyError.
        self._snapshot_cache_lock = threading.Lock()

    @staticmethod
    def _frame(objects: list[UrbanObjectState], states: list[str], interval: int = 2) -> pd.DataFrame:
        """Rebuild the panel's column layout from API snapshot objects.

        The forecaster was fitted on `panel.PanelBuilder` output, so inference
        input must present the same column names and meanings. This is the
        adapter between the two shapes — the API's nested `features` dict is
        flattened back out to the flat columns the model expects.

        `interval` is fixed at 2 because that is the step size the rollout
        advances by; multi-year horizons come from repeated steps, never from
        asking the model for a longer interval directly.
        """

        rows = []
        for item, state in zip(objects, states, strict=True):
            row = {
                "object_id": item.object_id,
                "parcel_id": item.parcel_id,
                "current_state": state,
                "sector": item.sector,
                "building_use": item.building_use,
                "interval_years": interval,
                "footprint_area_m2": item.footprint_area_m2,
                "floors": item.floors,
                "height_m": item.height_m,
                "years_since_permit": item.features.get("years_since_permit"),
                "years_since_completion": item.features.get("years_since_completion"),
                "permit_known": item.features.get("permit_known", 0),
                "completion_known": item.features.get("completion_known", 0),
                "lidar_available": item.features.get("lidar_available", 0),
            }
            for key, value in item.features.items():
                if key.startswith("lidar_"):
                    row[key] = value
            rows.append(row)
        return pd.DataFrame(rows)

    @staticmethod
    def _apply_interventions(
        probabilities: np.ndarray,
        request: ForecastRequest,
        *,
        step: int,
        object_ids: np.ndarray,
        current_states: np.ndarray,
    ) -> np.ndarray:
        """Shift target-state log-odds for the rows an intervention applies to.

        Each intervention is scoped two ways, and both must match: by explicit
        `object_ids` (empty = all objects) and by `eligible_from_states`
        (empty = any state). An empty scope means "everything", so an
        under-specified intervention is broad rather than inert.

        Adjustments are applied in list order and compose multiplicatively in
        odds space, so two interventions targeting the same state at the same
        step stack. Working in log-odds rather than on probabilities directly is
        what keeps the row normalised and bounded — a large delta saturates
        toward certainty instead of pushing past 1.
        """

        adjusted = probabilities
        for intervention in request.scenario.interventions:
            if intervention.active_step != step:
                continue
            object_mask = np.ones(len(object_ids), dtype=bool)
            if intervention.object_ids:
                object_mask = np.isin(object_ids, intervention.object_ids)
            state_mask = np.ones(len(current_states), dtype=bool)
            if intervention.eligible_from_states:
                eligible = [state.value for state in intervention.eligible_from_states]
                state_mask = np.isin(current_states, eligible)
            adjusted = apply_log_odds_adjustment(
                adjusted,
                LABELS.index(intervention.target_state.value),
                intervention.log_odds_delta,
                object_mask & state_mask,
            )
        return adjusted

    @staticmethod
    def _ood_score(objects: list[UrbanObjectState]) -> float:
        """Crude out-of-distribution signal in [0, 1]; higher = trust it less.

        Deliberately a coverage heuristic, not a learned density estimate: it
        measures how much of the input the model is effectively guessing about
        (unknown states, absent geometry) rather than how far the input sits
        from the training manifold. The 0.6/0.4 split weights unknown status
        above missing geometry because status is the model's primary predictor.

        An empty input scores 1.0 — maximally untrustworthy — though `forecast`
        rejects that case before this is reached. A learned score is listed as
        future work in docs/forecasting-engine.md.
        """

        if not objects:
            return 1.0
        unknown = np.mean([item.state == CanonicalState.UNKNOWN for item in objects])
        missing_geometry = np.mean(
            [item.floors is None and item.height_m is None for item in objects]
        )
        return float(np.clip(0.6 * unknown + 0.4 * missing_geometry, 0.0, 1.0))

    def prepare(self, snapshot: UrbanStateSnapshot) -> _PreparedSnapshot:
        """Precompute reusable rollout metadata and transition storage for a snapshot."""

        objects = snapshot.objects
        if not objects:
            raise ValueError("forecast snapshot contains no urban objects")
        forecaster = self.bundle.forecaster
        if _is_state_only_forecaster(forecaster):
            mat = forecaster.transition_matrix(interval=2)
            cdf = np.cumsum(mat, axis=1)
            cdf[:, -1] = 1.0
            id_to_index = {item.object_id: idx for idx, item in enumerate(objects)}
            initial_idx = np.fromiter(
                (_LABEL_TO_INDEX[item.state.value] for item in objects),
                dtype=np.uint8,
                count=len(objects),
            )
            initial_state_cols = tuple(np.flatnonzero(initial_idx == s) for s in range(_NUM_STATES))
            return _PreparedSnapshot(
                forecaster=forecaster,
                objects=objects,
                id_to_index=id_to_index,
                initial_idx=initial_idx,
                ood=self._ood_score(objects),
                kpi_geometry=prepare_kpi_geometry(objects),
                state_only_matrix=mat,
                state_only_cdf=np.ascontiguousarray(cdf),
                initial_state_cols=initial_state_cols,
            )

        # Keyed by model as well as content, so swapping `bundle` never serves the
        # previous model's transitions.
        key = (id(forecaster), _snapshot_signature(snapshot))
        with self._snapshot_cache_lock:
            cached = self._snapshot_cache.get(key)
            if cached is not None:
                self._snapshot_cache.move_to_end(key)
                return cached

        initial_states = [item.state.value for item in objects]
        base = self._frame(objects, initial_states)
        id_to_index = {item.object_id: idx for idx, item in enumerate(objects)}
        initial_idx = np.fromiter(
            (_LABEL_TO_INDEX[state] for state in initial_states),
            dtype=np.uint8,
            count=len(objects),
        )
        gb_prepared = None
        if (
            isinstance(forecaster, GradientBoostingForecaster)
            and type(forecaster).predict_proba is GradientBoostingForecaster.predict_proba
        ):
            gb_prepared = forecaster.prepare_base_features(base)
        prepared = _PreparedSnapshot(
            forecaster=forecaster,
            objects=objects,
            id_to_index=id_to_index,
            initial_idx=initial_idx,
            ood=self._ood_score(objects),
            kpi_geometry=prepare_kpi_geometry(objects),
            base_frame=base,
            gb_prepared=gb_prepared,
            trans_table=np.zeros((len(objects), _NUM_STATES, _NUM_STATES), dtype=np.float64),
            computed=np.zeros((len(objects), _NUM_STATES), dtype=bool),
        )
        # Built outside the lock, so a slow build never blocks other snapshots.
        with self._snapshot_cache_lock:
            self._snapshot_cache[key] = prepared
            self._snapshot_cache.move_to_end(key)
            while len(self._snapshot_cache) > _SNAPSHOT_CACHE_LIMIT:
                self._snapshot_cache.popitem(last=False)
        return prepared

    def _ensure_pairs(self, prepared: _PreparedSnapshot, need: np.ndarray) -> None:
        """Lazily fill uncomputed (object, state) transition rows in `prepared.trans_table`."""

        if prepared.all_computed:
            return
        missing = need & ~prepared.computed
        miss_obj, miss_state = np.nonzero(missing)
        if len(miss_obj) == 0:
            return
        forecaster = prepared.forecaster
        if prepared.gb_prepared is not None:
            probs = forecaster.predict_proba_pairs(prepared.gb_prepared, miss_obj, miss_state)
        else:
            batch = prepared.base_frame.iloc[miss_obj].copy()
            batch["current_state"] = _LABELS_ARRAY[miss_state]
            probs = forecaster.predict_proba(batch).reindex(columns=LABELS).to_numpy()
        prepared.trans_table[miss_obj, miss_state] = probs
        prepared.computed[miss_obj, miss_state] = True
        if bool(prepared.computed.all()):
            prepared.all_computed = True

    def _rollout(
        self,
        request: ForecastRequest,
        prepared: _PreparedSnapshot,
        *,
        include_transitions: bool = True,
    ) -> tuple[np.ndarray | None, list[KpiEstimate]]:
        objects = prepared.objects
        object_count = len(objects)
        requested_kpis = request.scenario.requested_kpis or list(DEFAULT_KPIS)
        unknown_kpis = sorted(set(requested_kpis) - set(DEFAULT_KPIS))
        if unknown_kpis:
            raise ValueError(f"unsupported KPIs: {unknown_kpis}")

        step_interventions: dict[int, list[TransitionAdjustment]] = {}
        for intervention in request.scenario.interventions:
            step_interventions.setdefault(intervention.active_step, []).append(intervention)

        obj_arange = np.arange(object_count, dtype=np.intp)
        step1_ivs = step_interventions.get(1, ())
        step1_state_only_cdf: np.ndarray | None = None
        if prepared.state_only_matrix is not None:
            if not step1_ivs:
                first = prepared.state_only_matrix[prepared.initial_idx]
                step1_state_only_cdf = prepared.state_only_cdf
            elif all(not iv.object_ids for iv in step1_ivs):
                mat1 = prepared.state_only_matrix
                for iv in step1_ivs:
                    mat1 = apply_log_odds_adjustment(
                        mat1,
                        _LABEL_TO_INDEX[iv.target_state.value],
                        iv.log_odds_delta,
                        _state_mask(iv),
                    )
                first = mat1[prepared.initial_idx]
                cdf1 = np.cumsum(mat1, axis=1)
                cdf1[:, -1] = 1.0
                step1_state_only_cdf = np.ascontiguousarray(cdf1)
            else:
                first = prepared.state_only_matrix[prepared.initial_idx]
                for intervention in step1_ivs:
                    obj_mask = _object_mask(intervention, prepared)
                    st_mask = _state_mask(intervention)[prepared.initial_idx]
                    mask = st_mask if obj_mask is None else (obj_mask & st_mask)
                    first = apply_log_odds_adjustment(
                        first,
                        _LABEL_TO_INDEX[intervention.target_state.value],
                        intervention.log_odds_delta,
                        mask,
                    )
        else:
            need1 = np.zeros((object_count, _NUM_STATES), dtype=bool)
            need1[obj_arange, prepared.initial_idx] = True
            self._ensure_pairs(prepared, need1)
            first = prepared.trans_table[obj_arange, prepared.initial_idx]
            if step1_ivs:
                for intervention in step1_ivs:
                    obj_mask = _object_mask(intervention, prepared)
                    st_mask = _state_mask(intervention)[prepared.initial_idx]
                    mask = st_mask if obj_mask is None else (obj_mask & st_mask)
                    first = apply_log_odds_adjustment(
                        first,
                        _LABEL_TO_INDEX[intervention.target_state.value],
                        intervention.log_odds_delta,
                        mask,
                    )

        # Seeded from the request so a given (snapshot, scenario, seed) triple
        # reproduces byte-identical bands — required for the result to be
        # citable.
        rng = np.random.default_rng(request.seed)
        draws = request.draws
        sampled_kpis: dict[tuple[int, str], np.ndarray] = {}
        obj_offset: np.ndarray | None = None
        state_matrix: np.ndarray | None = None
        thresh_buf: np.ndarray | None = None
        cmp_buf: np.ndarray | None = None

        # horizon_years // 2 steps: the model was fitted on 2-year transitions,
        # so a 6-year horizon is three applications rather than one long jump.
        for step in range(1, request.scenario.horizon_years // 2 + 1):
            # Preserve exact RNG draw order: one rng.random(draws * object_count)
            # call per step, reshaped row-major to (draws, object_count).
            u = rng.random(draws * object_count).reshape(draws, object_count)
            next_states = np.empty((draws, object_count), dtype=np.uint8)
            if step == 1:
                # Reuse step 1's already computed & adjusted probabilities.
                if step1_state_only_cdf is not None and prepared.initial_state_cols is not None:
                    for s, cols in enumerate(prepared.initial_state_cols):
                        if len(cols):
                            next_states[:, cols] = step1_state_only_cdf[s].searchsorted(u[:, cols], side="left")
                else:
                    next_states.fill(0)
                    first_cdf = np.cumsum(first, axis=1)
                    first_cdf[:, -1] = 1.0
                    first_cdf_T = np.ascontiguousarray(first_cdf.T)
                    if cmp_buf is None:
                        cmp_buf = np.empty((draws, object_count), dtype=bool)
                    for k in range(_NUM_STATES - 1):
                        np.greater(u, first_cdf_T[k], out=cmp_buf)
                        np.add(next_states, cmp_buf, out=next_states)
            else:
                ivs = step_interventions.get(step, ())
                if prepared.state_only_matrix is not None and all(not iv.object_ids for iv in ivs):
                    if not ivs:
                        cdf = prepared.state_only_cdf
                    else:
                        mat = prepared.state_only_matrix
                        for iv in ivs:
                            mat = apply_log_odds_adjustment(
                                mat,
                                _LABEL_TO_INDEX[iv.target_state.value],
                                iv.log_odds_delta,
                                _state_mask(iv),
                            )
                        cdf = np.cumsum(mat, axis=1)
                        cdf[:, -1] = 1.0
                    for s in range(_NUM_STATES):
                        mask = state_matrix == s
                        if np.any(mask):
                            next_states[mask] = cdf[s].searchsorted(u[mask], side="left")
                else:
                    need: np.ndarray | None
                    if prepared.state_only_matrix is not None:
                        step_table = np.broadcast_to(
                            prepared.state_only_matrix,
                            (object_count, _NUM_STATES, _NUM_STATES),
                        ).copy()
                        need = None
                    else:
                        need = np.zeros((object_count, _NUM_STATES), dtype=bool)
                        need[obj_arange, state_matrix] = True
                        self._ensure_pairs(prepared, need)
                        step_table = prepared.trans_table
                    if ivs:
                        if step_table is prepared.trans_table:
                            step_table = step_table.copy()
                        for iv in ivs:
                            obj_mask = _object_mask(iv, prepared)
                            st_mask = _state_mask(iv)
                            if obj_mask is None:
                                mask2d = np.broadcast_to(st_mask, (object_count, _NUM_STATES))
                            else:
                                mask2d = obj_mask[:, None] & st_mask[None, :]
                            if need is not None:
                                mask2d = mask2d & need
                            step_table = apply_log_odds_adjustment(
                                step_table,
                                _LABEL_TO_INDEX[iv.target_state.value],
                                iv.log_odds_delta,
                                mask2d,
                            )
                    step_cdf = np.cumsum(step_table, axis=2)
                    step_cdf[:, :, -1] = 1.0
                    flat_cdf_T = np.ascontiguousarray(
                        step_cdf.reshape(object_count * _NUM_STATES, _NUM_STATES).T
                    )
                    if obj_offset is None:
                        obj_offset = (np.arange(object_count, dtype=np.int32) * _NUM_STATES)[None, :]
                    flat_idx = obj_offset + state_matrix
                    next_states.fill(0)
                    if thresh_buf is None:
                        thresh_buf = np.empty((draws, object_count), dtype=np.float64)
                    if cmp_buf is None:
                        cmp_buf = np.empty((draws, object_count), dtype=bool)
                    for k in range(_NUM_STATES - 1):
                        np.take(flat_cdf_T[k], flat_idx, out=thresh_buf)
                        np.greater(u, thresh_buf, out=cmp_buf)
                        np.add(next_states, cmp_buf, out=next_states)

            state_matrix = next_states
            # KPIs are computed per draw, vectorised across all draws at once,
            # so the spread across draws is the actual KPI distribution.
            step_kpis = compute_kpis_batch(
                objects,
                state_matrix,
                requested_kpis,
                geometry=prepared.kpi_geometry,
            )
            year_offset = step * 2
            for kpi in requested_kpis:
                sampled_kpis[(year_offset, kpi)] = step_kpis[kpi]

        # Empirical quantiles across draws — no distributional assumption is
        # made, so the bands can be asymmetric where the underlying KPI is.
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
        return (first if include_transitions else None), estimates

    def forecast(
        self,
        request: ForecastRequest,
        *,
        _prepared: _PreparedSnapshot | None = None,
    ) -> ForecastResult:
        """Roll the transition model forward and summarise the KPI distribution.

        Returns both the audited first step (exact probabilities) and the
        sampled horizon (p05/p50/p95 bands per KPI per 2-year offset).
        """

        prepared = _prepared if _prepared is not None else self.prepare(request.snapshot)
        first, estimates = self._rollout(request, prepared, include_transitions=True)
        first_rows = first.tolist()
        transitions = [
            ObjectTransitionForecast.model_construct(
                object_id=item.object_id,
                probabilities=dict(zip(_CANONICAL_STATES, row, strict=True)),
            )
            for item, row in zip(prepared.objects, first_rows, strict=True)
        ]

        # Warnings travel with the result rather than being logged, so a caller
        # reading only the JSON still sees the caveats that apply to it.
        warnings = []
        if request.scenario.interventions:
            warnings.append(
                "Intervention effects are versioned assumptions, not causal estimates."
            )
        if request.scenario.horizon_years > 2:
            warnings.append("Multi-step uncertainty compounds beyond the observed two-year interval.")
        ood = prepared.ood
        if ood >= 0.4:
            warnings.append("Input has substantial missing or unknown core morphology data.")
        return ForecastResult(
            scenario_id=request.scenario.scenario_id,
            baseline_snapshot_id=request.snapshot.snapshot_id,
            model_version=self.bundle.model_version,
            data_version=request.snapshot.data_version,
            # The presence of any intervention downgrades the entire result's
            # evidence level. There is no partial credit: once a
            # caller-supplied effect size is in the rollout, the output is a
            # what-if, not an empirical projection.
            evidence_level=(
                EvidenceLevel.ASSUMPTION_BASED_SCENARIO
                if request.scenario.interventions
                else EvidenceLevel.EMPIRICAL_BAU
            ),
            first_step_transitions=transitions,
            kpis=estimates,
            out_of_distribution_score=ood,
            warnings=warnings,
            evidence_bundle_id=request.scenario.evidence_bundle_id,
            baseline_as_of=request.snapshot.as_of,
            training_intervals=self.bundle.training_intervals,
            monte_carlo_draws=request.draws,
            monte_carlo_seed=request.seed,
        )

