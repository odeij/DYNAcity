"""Urban-form KPI definitions used by every forecast rollout.

Reduces one realised city — a state per building — to the aggregate indicators
planners actually ask about. Called once per Monte Carlo draw per step, so the
spread of each KPI across draws becomes its uncertainty band.

Two conventions hold throughout:

- Geometry is static. Only the *state* changes across a rollout; footprint,
  floors, and height stay as observed. A demolished building keeps its recorded
  footprint and simply stops counting toward built metrics.
- Nothing is imputed. Buildings with no recorded height are excluded from the
  height quantiles rather than filled in, so those KPIs describe the measured
  subset and are not diluted by invented values.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from .contracts import UrbanObjectState
from .status import CanonicalState


DEFAULT_KPIS = (
    "completed_count",
    "active_construction_count",
    "stalled_count",
    "vacant_count",
    "demolished_count",
    "empty_or_parking_area_m2",
    "estimated_gross_floor_area_m2",
    "height_p50_m",
    "height_p90_m",
    "built_land_fraction",
)

KPI_UNITS = {
    "completed_count": "buildings",
    "active_construction_count": "buildings",
    "stalled_count": "buildings",
    "vacant_count": "buildings",
    "demolished_count": "buildings",
    "empty_or_parking_area_m2": "m2",
    "estimated_gross_floor_area_m2": "m2",
    "height_p50_m": "m",
    "height_p90_m": "m",
    "built_land_fraction": "ratio",
}


_STABLE = CanonicalState.STABLE_BUILT.value
_ACTIVE = CanonicalState.ACTIVE_CONSTRUCTION.value
_STALLED = CanonicalState.STALLED_OR_CANCELLED.value
_VACANT = CanonicalState.VACANT_OR_EVICTED.value
_DEMOLISHED = CanonicalState.DEMOLISHED.value
_EMPTY = CanonicalState.EMPTY_OR_PARKING.value

_STATE_ORDER = [state.value for state in CanonicalState]
_IDX_STABLE = _STATE_ORDER.index(_STABLE)
_IDX_ACTIVE = _STATE_ORDER.index(_ACTIVE)
_IDX_STALLED = _STATE_ORDER.index(_STALLED)
_IDX_VACANT = _STATE_ORDER.index(_VACANT)
_IDX_DEMOLISHED = _STATE_ORDER.index(_DEMOLISHED)
_IDX_EMPTY = _STATE_ORDER.index(_EMPTY)
_BUILT_LUT = np.asarray(
    [state not in (_EMPTY, _DEMOLISHED, CanonicalState.UNKNOWN.value) for state in _STATE_ORDER],
    dtype=bool,
)
_BUILT_CONTIGUOUS = bool(np.all(_BUILT_LUT[:5]) and not np.any(_BUILT_LUT[5:]))


@dataclass(frozen=True)
class KpiGeometry:
    """Static per-object geometry precomputed once for batched rollout KPIs."""

    areas: np.ndarray
    floors: np.ndarray
    heights: np.ndarray
    area_floors: np.ndarray
    total_area: float
    sorted_height_idx: np.ndarray
    sorted_heights: np.ndarray


def prepare_kpi_geometry(objects: Sequence[UrbanObjectState]) -> KpiGeometry:
    areas = np.asarray([item.footprint_area_m2 for item in objects], dtype=np.float64)
    floors = np.asarray(
        [item.floors if item.floors is not None else 0.0 for item in objects],
        dtype=np.float64,
    )
    heights = np.asarray(
        [item.height_m if item.height_m is not None else np.nan for item in objects],
        dtype=np.float64,
    )
    valid = np.flatnonzero(~np.isnan(heights))
    if len(valid):
        order = valid[np.argsort(heights[valid], kind="mergesort")]
        sorted_heights = heights[order]
    else:
        order = valid
        sorted_heights = np.empty(0, dtype=np.float64)
    return KpiGeometry(
        areas=areas,
        floors=floors,
        heights=heights,
        area_floors=areas * floors,
        total_area=float(areas.sum()),
        sorted_height_idx=order,
        sorted_heights=sorted_heights,
    )


def _quantiles_from_sorted_mask(
    cs: np.ndarray,
    counts: np.ndarray,
    sorted_heights: np.ndarray,
    q: float,
) -> np.ndarray:
    """Exact linear quantiles per draw from a pre-sorted height mask's row cumsums."""

    out = np.zeros(len(counts), dtype=np.float64)
    nonempty = np.flatnonzero(counts > 0)
    if len(nonempty) == 0:
        return out
    n = counts[nonempty]
    pos = q * (n - 1)
    lo = np.floor(pos).astype(np.int32)
    hi = np.ceil(pos).astype(np.int32)
    frac = pos - lo
    lo_vals = np.empty(len(nonempty), dtype=np.float64)
    hi_vals = np.empty(len(nonempty), dtype=np.float64)
    for idx, draw_idx in enumerate(nonempty):
        row = cs[draw_idx]
        lo_j = int(row.searchsorted(lo[idx] + 1, side="left"))
        lo_vals[idx] = sorted_heights[lo_j]
        if hi[idx] == lo[idx]:
            hi_vals[idx] = sorted_heights[lo_j]
        else:
            hi_j = int(row.searchsorted(hi[idx] + 1, side="left"))
            hi_vals[idx] = sorted_heights[hi_j]
    diff = hi_vals - lo_vals
    vals = lo_vals + diff * frac
    vals = np.where(frac >= 0.5, hi_vals - diff * (1.0 - frac), vals)
    out[nonempty] = vals
    return out


def compute_kpis_batch(
    objects: Sequence[UrbanObjectState],
    state_matrix: np.ndarray,
    requested_kpis: Sequence[str] = DEFAULT_KPIS,
    *,
    geometry: KpiGeometry | None = None,
) -> dict[str, np.ndarray]:
    """Vectorised KPI computation across all Monte Carlo draws simultaneously.

    `state_matrix` has integer CanonicalState indices (`0..len(CanonicalState)-1`)
    of shape `(draws, len(objects))`. Returns `{kpi: float64 array of shape (draws,)}`
    for every KPI in `requested_kpis`.
    """

    requested = set(requested_kpis)
    draws = state_matrix.shape[0]
    geom = geometry if geometry is not None else prepare_kpi_geometry(objects)
    out: dict[str, np.ndarray] = {}

    if "completed_count" in requested:
        out["completed_count"] = np.count_nonzero(state_matrix == _IDX_STABLE, axis=1).astype(np.float64)
    if "active_construction_count" in requested:
        out["active_construction_count"] = np.count_nonzero(state_matrix == _IDX_ACTIVE, axis=1).astype(np.float64)
    if "stalled_count" in requested:
        out["stalled_count"] = np.count_nonzero(state_matrix == _IDX_STALLED, axis=1).astype(np.float64)
    if "vacant_count" in requested:
        out["vacant_count"] = np.count_nonzero(state_matrix == _IDX_VACANT, axis=1).astype(np.float64)
    if "demolished_count" in requested:
        out["demolished_count"] = np.count_nonzero(state_matrix == _IDX_DEMOLISHED, axis=1).astype(np.float64)
    if "empty_or_parking_area_m2" in requested:
        out["empty_or_parking_area_m2"] = (state_matrix == _IDX_EMPTY).astype(np.float64) @ geom.areas

    need_gfa = "estimated_gross_floor_area_m2" in requested
    need_frac = "built_land_fraction" in requested
    need_p50 = "height_p50_m" in requested
    need_p90 = "height_p90_m" in requested
    if need_gfa or need_frac or need_p50 or need_p90:
        built = (state_matrix < 5) if _BUILT_CONTIGUOUS else _BUILT_LUT[state_matrix]
        if need_gfa or need_frac:
            built_f64 = built.astype(np.float64)
            if need_gfa:
                out["estimated_gross_floor_area_m2"] = built_f64 @ geom.area_floors
            if need_frac:
                if geom.total_area:
                    # The matrix product and `areas.sum()` add in different orders, so
                    # a fully built draw can land one ulp off 1.0 and miss a `>= 1`
                    # target. Nothing unbuilt with any area means exactly 1.0.
                    fraction = np.minimum((built_f64 @ geom.areas) / geom.total_area, 1.0)
                    fraction[(built | (geom.areas == 0)).all(axis=1)] = 1.0
                    out["built_land_fraction"] = fraction
                else:
                    out["built_land_fraction"] = np.zeros(draws, dtype=np.float64)
        if need_p50 or need_p90:
            if len(geom.sorted_height_idx) == 0:
                if need_p50:
                    out["height_p50_m"] = np.zeros(draws, dtype=np.float64)
                if need_p90:
                    out["height_p90_m"] = np.zeros(draws, dtype=np.float64)
            else:
                built_h = built[:, geom.sorted_height_idx]
                cs = np.cumsum(built_h, axis=1, dtype=np.int32)
                counts = cs[:, -1]
                if need_p50:
                    out["height_p50_m"] = _quantiles_from_sorted_mask(cs, counts, geom.sorted_heights, 0.50)
                if need_p90:
                    out["height_p90_m"] = _quantiles_from_sorted_mask(cs, counts, geom.sorted_heights, 0.90)
    return out


# One-entry cache keyed on the object list's identity: external callers that
# invoke compute_kpis in a loop over the same list reuse static geometry arrays.
_geometry_cache: tuple[object, tuple[np.ndarray, np.ndarray, np.ndarray]] | None = None


def _geometry(objects: Sequence[UrbanObjectState]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    global _geometry_cache
    if _geometry_cache is not None and _geometry_cache[0] is objects and len(_geometry_cache[1][0]) == len(objects):
        return _geometry_cache[1]
    areas = np.asarray([item.footprint_area_m2 for item in objects], dtype=np.float64)
    floors = np.asarray(
        [item.floors if item.floors is not None else 0.0 for item in objects],
        dtype=np.float64,
    )
    heights = np.asarray(
        [item.height_m if item.height_m is not None else np.nan for item in objects],
        dtype=np.float64,
    )
    _geometry_cache = (objects, (areas, floors, heights))
    return areas, floors, heights


def compute_kpis(
    objects: Sequence[UrbanObjectState],
    states: Sequence[str | CanonicalState],
) -> dict[str, float]:
    """Aggregate one realised assignment of states over the object set.

    `states` is positionally aligned with `objects` — element i is the state
    building i holds in this particular draw. Every value is returned as a float
    (including the counts) so the caller can take quantiles across draws without
    dtype juggling.
    """

    # Called once per draw per step, so the comparisons are vectorised and the
    # static geometry arrays are built once per object list.
    state_values = np.asarray([str(state) for state in states] if not isinstance(states, np.ndarray) else states.astype(str))
    areas, floors, heights = _geometry(objects)
    stable = state_values == _STABLE
    active = state_values == _ACTIVE
    stalled = state_values == _STALLED
    vacant = state_values == _VACANT
    demolished = state_values == _DEMOLISHED
    empty = state_values == _EMPTY
    # "Built" is defined by exclusion — anything not empty, demolished, or
    # unknown counts as standing. Excluding unknown is the conservative choice:
    # a building whose state could not be determined is left out of built-area
    # totals rather than assumed to be standing.
    built = ~(empty | demolished | (state_values == "unknown"))
    known_heights = heights[built & ~np.isnan(heights)]
    total_area = float(areas.sum())
    return {
        "completed_count": float(stable.sum()),
        "active_construction_count": float(active.sum()),
        "stalled_count": float(stalled.sum()),
        "vacant_count": float(vacant.sum()),
        "demolished_count": float(demolished.sum()),
        "empty_or_parking_area_m2": float(areas[empty].sum()),
        # footprint × floors — an estimate, not a survey measurement. Buildings
        # with no recorded floor count contribute 0 here (see the `floors`
        # coercion above), so this reads as a lower bound.
        "estimated_gross_floor_area_m2": float((areas[built] * floors[built]).sum()),
        # Guarded against an all-unknown-height draw, where np.quantile on an
        # empty array would otherwise raise mid-rollout.
        "height_p50_m": float(np.quantile(known_heights, 0.50)) if len(known_heights) else 0.0,
        "height_p90_m": float(np.quantile(known_heights, 0.90)) if len(known_heights) else 0.0,
        # Denominator is the total footprint of every object in the snapshot,
        # including demolished and empty ones, so this stays comparable across
        # steps as buildings leave the built set.
        "built_land_fraction": float(areas[built].sum() / total_area) if total_area else 0.0,
    }

