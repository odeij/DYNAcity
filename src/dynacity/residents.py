"""Streets as the page ranks them, and how many people live along each.

A street is the connected run of road sections sharing one name, so two unrelated roads that happen
to share a name stay apart. Highways and their ramps are never streets here: they cannot be
pedestrianised (`CAR_ONLY_CLASSES` in viewer_pedestrians.js). Residents come from Meta/CIESIN HRSL
2020 (30 m cells, people per cell, CC BY): a cell counts for a street when its centre is within
`radius_m` of any of the street's sections, and once only, however many sections it is near.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from .traffic import TrafficModel

CAR_ONLY_CLASSES = {"motorway", "motorway_link", "trunk", "trunk_link"}
HRSL_SOURCE = ("Meta/CIESIN High Resolution Settlement Layer 2020, Lebanon, general population "
               "(30 m, CC BY 4.0)")


def street_groups(model: TrafficModel, join_m: float = 30.0) -> list[list[int]]:
    """Named, non-highway road sections joined into streets: same name and within `join_m` of each other.

    Distance rather than shared junctions, so the two carriageways of a divided street are one street.
    """

    import shapely

    names = model.name or [""] * len(model)
    eligible = [i for i in range(len(model)) if names[i] and model.highway[i] not in CAR_ONLY_CLASSES]
    parent = {i: i for i in eligible}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    lines = [shapely.LineString(model.geometry[i]) for i in eligible]
    a, b = shapely.STRtree(lines).query(lines, predicate="dwithin", distance=join_m)
    for p, q in zip(a.tolist(), b.tolist()):
        i, j = eligible[p], eligible[q]
        if i < j and names[i] == names[j]:
            parent[find(i)] = find(j)
    groups: dict[int, list[int]] = {}
    for i in parent:
        groups.setdefault(find(i), []).append(i)
    return sorted(groups.values(), key=lambda g: g[0])


def population_cells(path: str | Path, model: TrafficModel, margin_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Centres (in the model's CRS) and people of the raster cells around the road network.

    `path` is the GeoTIFF or the zip it is published in.
    """

    import rasterio
    from pyproj import Transformer
    from rasterio.windows import from_bounds

    path = Path(path)
    uri = str(path)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            inner = next(n for n in z.namelist() if n.lower().endswith((".tif", ".tiff")))
        uri = f"zip://{path.as_posix()}!{inner}"
    xy = np.concatenate([np.asarray(line, float) for line in model.geometry])
    (x0, y0), (x1, y1) = xy.min(0) - margin_m, xy.max(0) + margin_m
    with rasterio.open(uri) as src:
        to_src = Transformer.from_crs(model.crs, src.crs, always_xy=True)
        lon, lat = to_src.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
        window = from_bounds(min(lon), min(lat), max(lon), max(lat), src.transform).round_offsets().round_lengths()
        people = src.read(1, window=window, boundless=True, fill_value=0).astype(float)
        if src.nodata is not None and not np.isnan(src.nodata):
            people[people == src.nodata] = 0
        transform = src.window_transform(window)
        rows, cols = np.nonzero(np.nan_to_num(people) > 0)
        cx, cy = rasterio.transform.xy(transform, rows, cols)
        back = Transformer.from_crs(src.crs, model.crs, always_xy=True)
        x, y = back.transform(np.asarray(cx), np.asarray(cy))
    return np.column_stack([x, y]), people[rows, cols]


def street_view(model: TrafficModel, population: str | Path | None = None, radius_m: float = 100.0) -> dict[str, Any]:
    """Streets for the page, with residents within `radius_m` and residents per hectare of that band."""

    groups = street_groups(model)
    street = [-1] * len(model)
    for k, roads in enumerate(groups):
        for i in roads:
            street[i] = k
    streets: list[dict[str, Any]] = [{"name": model.name[g[0]], "roads": g} for g in groups]
    view: dict[str, Any] = {"street": street, "streets": streets}
    if population is None:
        return view

    import shapely
    from shapely.ops import unary_union

    centres, people = population_cells(population, model, radius_m + 100)
    lines = [shapely.LineString(line) for line in model.geometry]
    tree = shapely.STRtree(shapely.points(centres))
    road_ix, cell_ix = tree.query(lines, predicate="dwithin", distance=radius_m)
    near: dict[int, list[int]] = {}
    for r, c in zip(road_ix.tolist(), cell_ix.tolist()):
        near.setdefault(r, []).append(c)
    for s in streets:
        cells = np.unique(np.concatenate([np.asarray(near.get(i, []), int) for i in s["roads"]]))
        area_ha = unary_union([lines[i].buffer(radius_m) for i in s["roads"]]).area / 1e4
        residents = float(people[cells].sum()) if len(cells) else 0.0
        s["residents"] = int(round(residents))
        s["per_ha"] = round(residents / area_ha, 1) if area_ha > 0 else 0.0
    view["residents"] = {"radius_m": radius_m, "source": HRSL_SOURCE}
    return view
