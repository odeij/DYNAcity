"""Approximate ground elevation over a snapshot (Copernicus GLO-30).

`fetch_ground_model` reads the Copernicus GLO-30 elevation model over the
snapshot's extent (HTTP range reads of the public cloud-optimised GeoTIFF; no
whole-tile download), turns it into an approximate bare-earth surface, and
resamples it onto a regular grid in the snapshot's UTM CRS. The result is a
small `.npz` kept under `DYNACITY_DATA_ROOT`.

GLO-30 is a *surface* model: in a dense city its 30 m cells mostly sit on
roofs. The ground is approximated by a low percentile over a ~150 m window
(streets, courtyards and open lots pull it down to street level) followed by
light smoothing. That is good enough to tell the seafront from Achrafieh hill,
not to resolve a street-scale depression. Cells at or below sea level in the
source are treated as sea and carry no ground.

Heights are metres above the EGM2008 geoid, as published.

`rasterio` is only needed to fetch (`pip install -e '.[terrain]'`); loading
and sampling a saved model needs numpy alone.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .contracts import UrbanStateSnapshot
from .viewer import _utm_zone, utm_to_lonlat

COPERNICUS_TILE_URL = (
    "https://copernicus-dem-30m.s3.amazonaws.com/"
    "Copernicus_DSM_COG_10_{lat}_00_{lon}_00_DEM/Copernicus_DSM_COG_10_{lat}_00_{lon}_00_DEM.tif"
)
ATTRIBUTION = (
    "Elevation: Copernicus DEM GLO-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH "
    "2014-2018, provided under COPERNICUS by the European Union and ESA."
)
SEA_LEVEL_M = 0.0
# Ground filter: low percentile over a window this wide, then a light blur.
GROUND_WINDOW_M = 150.0
GROUND_PERCENTILE = 10.0
# `GroundModel.provenance` codes.
SRC_NONE, SRC_PACK, SRC_BLENDED, SRC_GLO30, SRC_EXTRAPOLATED, SRC_FINE = 0, 1, 2, 3, 4, 5


@dataclass(frozen=True)
class GroundModel:
    """Approximate ground elevation on a north-up grid in the snapshot CRS.

    `ground[row, col]` is the cell centred at
    (`x0 + (col + 0.5) * cell_m`, `y0 - (row + 0.5) * cell_m`); NaN is sea.
    """

    crs: str
    x0: float
    y0: float
    cell_m: float
    ground: np.ndarray
    source: str = ATTRIBUTION
    # Optional per-cell origin of `ground` (`SRC_*` codes), set by `merge_ground`; not saved.
    provenance: np.ndarray | None = None

    def sample(self, x: np.ndarray | Sequence[float], y: np.ndarray | Sequence[float]) -> np.ndarray:
        """Bilinear ground elevation at snapshot-CRS points; NaN off the grid or at sea."""

        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        col = (x - self.x0) / self.cell_m - 0.5
        row = (self.y0 - y) / self.cell_m - 0.5
        rows, cols = self.ground.shape
        inside = (col >= 0) & (row >= 0) & (col <= cols - 1) & (row <= rows - 1)
        c0 = np.clip(np.floor(col).astype(int), 0, max(cols - 2, 0))
        r0 = np.clip(np.floor(row).astype(int), 0, max(rows - 2, 0))
        fc = np.clip(col - c0, 0.0, 1.0)
        fr = np.clip(row - r0, 0.0, 1.0)
        c1 = np.minimum(c0 + 1, cols - 1)
        r1 = np.minimum(r0 + 1, rows - 1)
        g = self.ground
        value = (
            g[r0, c0] * (1 - fc) * (1 - fr) + g[r0, c1] * fc * (1 - fr)
            + g[r1, c0] * (1 - fc) * fr + g[r1, c1] * fc * fr
        )
        return np.where(inside, value, np.nan)

    def source_at(self, x: np.ndarray | Sequence[float], y: np.ndarray | Sequence[float]) -> np.ndarray:
        """`SRC_*` code of the nearest cell (`SRC_PACK` for a model without provenance, `SRC_NONE` off the grid)."""

        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        rows, cols = self.ground.shape
        c = np.floor((x - self.x0) / self.cell_m).astype(int)
        r = np.floor((self.y0 - y) / self.cell_m).astype(int)
        inside = (c >= 0) & (r >= 0) & (c < cols) & (r < rows)
        grid = self.provenance if self.provenance is not None else np.where(np.isfinite(self.ground), SRC_PACK, SRC_NONE)
        return np.where(inside, grid[np.clip(r, 0, rows - 1), np.clip(c, 0, cols - 1)], SRC_NONE)

    def centres(self, x_min: float, y_min: float, x_max: float, y_max: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Cell centres (x, y) and ground, as 2D north-up arrays, for the cells whose centres lie in the box."""

        rows, cols = self.ground.shape
        c_lo = max(0, math.floor((x_min - self.x0) / self.cell_m))
        c_hi = min(cols, math.ceil((x_max - self.x0) / self.cell_m))
        r_lo = max(0, math.floor((self.y0 - y_max) / self.cell_m))
        r_hi = min(rows, math.ceil((self.y0 - y_min) / self.cell_m))
        if c_lo >= c_hi or r_lo >= r_hi:
            empty = np.zeros((0, 0))
            return empty, empty, empty
        cc, rr = np.meshgrid(np.arange(c_lo, c_hi), np.arange(r_lo, r_hi))
        x = self.x0 + (cc + 0.5) * self.cell_m
        y = self.y0 - (rr + 0.5) * self.cell_m
        return x, y, self.ground[r_lo:r_hi, c_lo:c_hi]

    def save(self, path: str | Path) -> None:
        np.savez_compressed(
            path, crs=self.crs, x0=self.x0, y0=self.y0, cell_m=self.cell_m,
            ground=self.ground.astype(np.float32), source=self.source,
        )

    @classmethod
    def load(cls, path: str | Path) -> GroundModel:
        with np.load(path, allow_pickle=False) as data:
            return cls(
                crs=str(data["crs"]), x0=float(data["x0"]), y0=float(data["y0"]), cell_m=float(data["cell_m"]),
                ground=data["ground"].astype(np.float64), source=str(data["source"]),
            )


def merge_ground(
    primary: GroundModel, fallback: GroundModel, *, blend_m: float = 60.0, offset_window_m: float = 150.0,
    extrapolate_m: float = 0.0, regional_offset: bool = True,
) -> GroundModel:
    """`primary` where it is known, `fallback` (shifted onto it) everywhere else.

    The result lies on `primary`'s cell lattice over the union of both extents. Primary samples are
    kept untouched. Elsewhere the fallback is used plus an offset: right at the seam it is the local
    primary-minus-fallback difference (so the surfaces meet without a step), fading over `blend_m`
    into a regional offset, the smoothed difference over primary cells within `offset_window_m` of the
    seam. Cells where the fallback is NaN (sea, or no coverage) stay NaN, except that with
    `extrapolate_m` > 0 the grid grows by that margin and cells beyond *both* extents take the nearest
    known value. `provenance` records which source each cell came from. With `regional_offset=False` the
    seam difference fades to zero over `blend_m` instead (the fallback is left as it is beyond the band:
    for two models on the same vertical datum).
    """

    from scipy import ndimage

    if primary.crs != fallback.crs:
        raise ValueError(f"ground models differ in CRS: {primary.crs} vs {fallback.crs}")
    cell = primary.cell_m
    p_rows, p_cols = primary.ground.shape
    f_rows, f_cols = fallback.ground.shape
    margin = int(math.ceil(max(extrapolate_m, 0.0) / cell))
    west = min(primary.x0, fallback.x0)
    east = max(primary.x0 + p_cols * cell, fallback.x0 + f_cols * fallback.cell_m)
    north = max(primary.y0, fallback.y0)
    south = min(primary.y0 - p_rows * cell, fallback.y0 - f_rows * fallback.cell_m)
    c_lo = math.floor((west - primary.x0) / cell) - margin
    c_hi = math.ceil((east - primary.x0) / cell) + margin
    r_lo = math.floor((primary.y0 - north) / cell) - margin
    r_hi = math.ceil((primary.y0 - south) / cell) + margin
    rows, cols = r_hi - r_lo, c_hi - c_lo
    x0, y0 = primary.x0 + c_lo * cell, primary.y0 - r_lo * cell

    base = np.full((rows, cols), np.nan)
    base[-r_lo:-r_lo + p_rows, -c_lo:-c_lo + p_cols] = primary.ground
    xx, yy = np.meshgrid(x0 + (np.arange(cols) + 0.5) * cell, y0 - (np.arange(rows) + 0.5) * cell)
    est = fallback.sample(xx.ravel(), yy.ravel()).reshape(rows, cols)
    known = np.isfinite(base)
    have = np.isfinite(est)

    # Seam: known cells next to a cell the primary does not know.
    seam = known & ~ndimage.binary_erosion(known, structure=np.ones((3, 3), bool), border_value=1) & have
    dist, nearest = ndimage.distance_transform_edt(~seam, sampling=cell, return_indices=True)
    if seam.any():
        diff = np.where(seam, base - est, 0.0)
        local = diff[tuple(nearest)]
        # Regional offset: smoothed difference over the primary cells in a band along the seam.
        band = known & have & (ndimage.distance_transform_edt(known, sampling=cell) <= offset_window_m)
        sigma = max(offset_window_m / 2.0 / cell, 1.0)
        num = ndimage.gaussian_filter(np.where(band, base - est, 0.0), sigma)
        den = ndimage.gaussian_filter(band.astype(float), sigma)
        smooth = np.where(den > 1e-3, num / np.maximum(den, 1e-3), np.nan)
        ok = np.isfinite(smooth)
        if not regional_offset:
            regional = np.zeros(base.shape)
        elif ok.any():
            regional = smooth[tuple(ndimage.distance_transform_edt(~ok, return_indices=True)[1])]
        else:
            regional = np.full(base.shape, float(np.median((base - est)[band])) if band.any() else 0.0)
        # Weight ramps 0 -> 1 with distance from the seam.
        dist_known = ndimage.distance_transform_edt(~known, sampling=cell)
        weight = np.clip(dist_known / max(blend_m, cell), 0.0, 1.0)
        offset = (1 - weight) * local + weight * regional
    else:  # nothing in common: nothing to anchor to
        weight = np.ones(base.shape)
        offset = np.zeros(base.shape)

    merged = np.where(known, base, np.where(have, est + offset, np.nan))
    prov = np.full(base.shape, SRC_NONE, dtype=np.uint8)
    prov[~known & have] = np.where(weight[~known & have] < 1.0, SRC_BLENDED, SRC_GLO30)
    prov[known] = SRC_PACK

    if margin:
        # Beyond both extents only: nearest known value, never into the sea inside the fallback's extent.
        inside_f = (xx >= fallback.x0) & (xx <= fallback.x0 + f_cols * fallback.cell_m)             & (yy <= fallback.y0) & (yy >= fallback.y0 - f_rows * fallback.cell_m)
        inside_p = np.zeros(base.shape, bool)
        inside_p[-r_lo:-r_lo + p_rows, -c_lo:-c_lo + p_cols] = True
        outside = ~inside_f & ~inside_p
        valid = np.isfinite(merged)
        if valid.any():
            d, idx = ndimage.distance_transform_edt(~valid, sampling=cell, return_indices=True)
            fill = outside & ~valid & (d <= extrapolate_m)
            merged = np.where(fill, merged[tuple(idx)], merged)
            prov[fill] = SRC_EXTRAPOLATED

    source = (primary.source + " Gaps filled from: " + fallback.source
              + " Approximate filtered surface model offset onto the primary ground; not surveyed.")
    return GroundModel(primary.crs, float(x0), float(y0), cell, merged, source, prov)


def crop_ground(ground: GroundModel, x_min: float, y_min: float, x_max: float, y_max: float) -> GroundModel:
    """The cells of `ground` that overlap the box (provenance kept)."""

    rows, cols = ground.ground.shape
    c_lo = max(0, math.floor((x_min - ground.x0) / ground.cell_m))
    c_hi = min(cols, math.ceil((x_max - ground.x0) / ground.cell_m))
    r_lo = max(0, math.floor((ground.y0 - y_max) / ground.cell_m))
    r_hi = min(rows, math.ceil((ground.y0 - y_min) / ground.cell_m))
    if c_lo >= c_hi or r_lo >= r_hi:
        raise ValueError("the box does not overlap the ground model")
    prov = ground.provenance[r_lo:r_hi, c_lo:c_hi] if ground.provenance is not None else None
    return GroundModel(ground.crs, ground.x0 + c_lo * ground.cell_m, ground.y0 - r_lo * ground.cell_m, ground.cell_m,
                       ground.ground[r_lo:r_hi, c_lo:c_hi], ground.source, prov)


def ground_from_raster(path: str | Path, bounds: Sequence[float], *, cell_m: float = 1.0,
                       z_offset_m: float = 0.0, source: str = "") -> GroundModel:
    """A bare-earth GeoTIFF (already ground, e.g. a drone survey's ground grid) averaged onto a north-up grid of
    `cell_m` over `bounds` = (x_min, y_min, x_max, y_max), clipped to the raster. The grid's CRS is the raster's.

    Every output cell is the mean of the source pixels inside it, read at full resolution (the file's overviews are
    ignored: an exact warp, not a pyramid level). Source nodata and NaN stay NaN. `z_offset_m` is added to every
    height, e.g. to move ellipsoidal survey heights to the geoid."""

    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from rasterio.warp import reproject

    with rasterio.open(path, OVERVIEW_LEVEL="NONE") as src:
        left, bottom, right, top = src.bounds
        x0 = math.floor(max(bounds[0], left) / cell_m) * cell_m
        y0 = math.ceil(min(bounds[3], top) / cell_m) * cell_m
        x1 = math.ceil(min(bounds[2], right) / cell_m) * cell_m
        y1 = math.floor(max(bounds[1], bottom) / cell_m) * cell_m
        cols, rows = int(round((x1 - x0) / cell_m)), int(round((y0 - y1) / cell_m))
        if cols <= 0 or rows <= 0:
            raise ValueError(f"{path} does not overlap {tuple(bounds)}")
        out = np.full((rows, cols), np.nan, dtype=np.float32)
        reproject(rasterio.band(src, 1), out, dst_transform=from_origin(x0, y0, cell_m, cell_m), dst_crs=src.crs,
                  src_nodata=src.nodata if src.nodata is not None else np.nan, dst_nodata=np.nan,
                  resampling=Resampling.average, warp_mem_limit=2048)
        crs = src.crs.to_string()
    return GroundModel(crs, float(x0), float(y0), float(cell_m), out.astype(np.float64) + z_offset_m,
                       source or f"Ground grid from {Path(path).name}, averaged to {cell_m:g} m.")


def overlay_fine_ground(fine: GroundModel, coarse: GroundModel, bounds: Sequence[float], *,
                        blend_m: float = 60.0) -> tuple[GroundModel, float]:
    """`fine` where it has a value, `coarse` elsewhere, on `fine`'s lattice over `bounds`.

    `coarse` (e.g. the Beirut 001 / GLO-30 merge) is cut to `bounds` first, so a 1 m lattice stays small. Where it
    fills in, it meets `fine` at the seam and the difference fades out over `blend_m`; beyond that it is unchanged
    (both are taken to be on the same vertical datum: check the returned gap). Cells keep their origin in
    `provenance`: `SRC_FINE`, `SRC_BLENDED` near the seam, and the coarse model's own codes beyond it. Also returns
    the median coarse-minus-fine height over the cells both cover, as a check that the two share a vertical datum
    (it is reported, never applied)."""

    coarse = crop_ground(coarse, *bounds)
    fine = crop_ground(fine, *bounds)
    rows, cols = fine.ground.shape
    step = max(1, int(round(coarse.cell_m / fine.cell_m)))
    rr, cc = np.mgrid[step // 2:rows:step, step // 2:cols:step]
    fz = fine.ground[rr, cc].ravel()
    cz = coarse.sample(fine.x0 + (cc.ravel() + 0.5) * fine.cell_m, fine.y0 - (rr.ravel() + 0.5) * fine.cell_m)
    both = np.isfinite(fz) & np.isfinite(cz)
    datum_gap = float(np.median(cz[both] - fz[both])) if both.any() else float("nan")

    merged = merge_ground(fine, coarse, blend_m=blend_m, regional_offset=False)
    m_rows, m_cols = merged.ground.shape
    yy, xx = np.meshgrid(merged.y0 - (np.arange(m_rows) + 0.5) * merged.cell_m,
                         merged.x0 + (np.arange(m_cols) + 0.5) * merged.cell_m, indexing="ij")
    under = coarse.source_at(xx.ravel(), yy.ravel()).reshape(m_rows, m_cols)
    prov = np.where(merged.provenance == SRC_PACK, SRC_FINE,
                    np.where(merged.provenance == SRC_GLO30, under, merged.provenance)).astype(np.uint8)
    source = fine.source + " Elsewhere: " + coarse.source
    return GroundModel(merged.crs, merged.x0, merged.y0, merged.cell_m, merged.ground, source, prov), datum_gap


def attach_ground_elevation(snapshot: UrbanStateSnapshot, ground: GroundModel) -> UrbanStateSnapshot:
    """A copy of the snapshot with `ground_elevation_m` set wherever a centroid lands on land."""

    if ground.crs != snapshot.crs:
        raise ValueError(f"ground model is in {ground.crs}, snapshot in {snapshot.crs}")
    located = [i for i, o in enumerate(snapshot.objects) if o.centroid_x_m is not None and o.centroid_y_m is not None]
    heights = ground.sample(
        [snapshot.objects[i].centroid_x_m for i in located], [snapshot.objects[i].centroid_y_m for i in located]
    )
    objects = list(snapshot.objects)
    for i, h in zip(located, heights, strict=True):
        objects[i] = objects[i].model_copy(update={"ground_elevation_m": None if np.isnan(h) else round(float(h), 2)})
    return snapshot.model_copy(update={"objects": objects})


def ground_from_surface(surface: np.ndarray, cell_m: float) -> np.ndarray:
    """Approximate bare earth from a surface model on a regular grid; sea (≤ 0 m) becomes NaN."""

    from scipy import ndimage

    sea = ~np.isfinite(surface) | (surface <= SEA_LEVEL_M)
    # Sea gets +inf so a coastal window's low percentile comes from land.
    land = np.where(sea, np.inf, surface)
    size = max(3, int(round(GROUND_WINDOW_M / cell_m)) | 1)
    low = ndimage.percentile_filter(land, GROUND_PERCENTILE, size=size, mode="nearest")
    low = np.where(np.isfinite(low), low, np.nan)
    # Normalised blur over land only, so the sea does not drag the coast down.
    weight = ndimage.gaussian_filter((~sea & np.isfinite(low)).astype(float), 1.0)
    blurred = ndimage.gaussian_filter(np.nan_to_num(np.where(sea, 0.0, low)), 1.0)
    ground = np.where(weight > 1e-6, blurred / np.maximum(weight, 1e-6), np.nan)
    return np.where(sea, np.nan, np.maximum(ground, SEA_LEVEL_M + 0.1))


def fetch_ground_model(
    snapshot: UrbanStateSnapshot,
    *,
    cell_m: float = 10.0,
    margin_m: float = 1500.0,
    extra_points: Sequence[Sequence[float]] = (),
) -> GroundModel:
    """Copernicus GLO-30 over the snapshot's buildings (plus a margin) → `GroundModel`.

    `extra_points` (x, y in the snapshot CRS, e.g. road vertices) widen the extent so
    everything drawn on the ground has real ground under it, not the grid's edge.
    """

    import rasterio
    from rasterio.windows import Window, from_bounds

    zone, north = _utm_zone(snapshot.crs)
    xs = [o.centroid_x_m for o in snapshot.objects if o.centroid_x_m is not None]
    ys = [o.centroid_y_m for o in snapshot.objects if o.centroid_y_m is not None]
    if xs:
        xs += [float(p[0]) for p in extra_points]
        ys += [float(p[1]) for p in extra_points]
    if not xs:
        raise ValueError("snapshot has no building centroids to size the terrain grid")
    x0, x1 = math.floor(min(xs) - margin_m), math.ceil(max(xs) + margin_m)
    y0, y1 = math.floor(min(ys) - margin_m), math.ceil(max(ys) + margin_m)
    cols, rows = int((x1 - x0) / cell_m), int((y1 - y0) / cell_m)
    xc = x0 + (np.arange(cols) + 0.5) * cell_m
    yc = y1 - (np.arange(rows) + 0.5) * cell_m

    # Geographic position of every target cell centre.
    lon = np.empty((rows, cols))
    lat = np.empty((rows, cols))
    for r, y in enumerate(yc):
        for c, x in enumerate(xc):
            lon[r, c], lat[r, c] = utm_to_lonlat(float(x), float(y), zone, north)

    lon_lo, lon_hi, lat_lo, lat_hi = lon.min(), lon.max(), lat.min(), lat.max()
    if math.floor(lon_lo) != math.floor(lon_hi) or math.floor(lat_lo) != math.floor(lat_hi):
        raise ValueError("snapshot extent crosses a 1° Copernicus tile boundary; not supported yet")
    url = COPERNICUS_TILE_URL.format(lat=_hemi(math.floor(lat_lo), "N", "S", 2), lon=_hemi(math.floor(lon_lo), "E", "W", 3))
    pad = 0.003  # ~300 m, so the ground filter has context at the edges
    with rasterio.open(url) as src:
        window = from_bounds(lon_lo - pad, lat_lo - pad, lon_hi + pad, lat_hi + pad, src.transform)
        window = window.round_offsets().round_lengths()
        window = Window(window.col_off, window.row_off, window.width + 1, window.height + 1)
        surface = src.read(1, window=window, boundless=True, fill_value=np.nan).astype(np.float64)
        transform = src.window_transform(window)
    # Filter on the source grid, where one cell is ~30 m (narrower east-west).
    src_cell_m = abs(transform.e) * 111_320.0
    ground_src = ground_from_surface(surface, src_cell_m)

    # Bilinear resample onto the UTM grid (pixel-is-area: centres at +0.5).
    col = (lon - transform.c) / transform.a - 0.5
    row = (lat - transform.f) / transform.e - 0.5
    src_model = GroundModel(crs="source", x0=-0.5, y0=0.5, cell_m=1.0, ground=ground_src)
    ground = src_model.sample(col, -row).reshape(rows, cols)
    return GroundModel(crs=snapshot.crs, x0=float(x0), y0=float(y1), cell_m=cell_m, ground=ground)


# All of Lebanon (35.10-36.62 E, 33.05-34.69 N) with a few km to spare.
LEBANON_BBOX = (35.0, 33.0, 36.75, 34.75)


def fetch_relief(bbox: Sequence[float] = LEBANON_BBOX, *, step: int = 1):
    """Raw Copernicus GLO-30 over a lon/lat box → `terrain_viewer.ReliefGrid` for the basemap's relief tiles.

    Unlike `fetch_ground_model` this keeps the surface model as published (no bare-earth filter, which would
    shave mountain ridges): it is scenery beyond the city, where roofs and canopy are lost in the relief.
    `step` > 1 averages step x step source cells (2 gives ~60 m). Sea and voids become 0 m.
    """

    import rasterio
    from rasterio.enums import Resampling
    from rasterio.windows import from_bounds

    from .terrain_viewer import ReliefGrid

    west, south, east, north = (float(v) for v in bbox)
    cell = step / 3600.0
    cols, rows = int(round((east - west) / cell)), int(round((north - south) / cell))
    dm = np.zeros((rows, cols), dtype=np.int16)
    for lat in range(math.floor(south), math.ceil(north)):
        for lon in range(math.floor(west), math.ceil(east)):
            url = COPERNICUS_TILE_URL.format(lat=_hemi(lat, "N", "S", 2), lon=_hemi(lon, "E", "W", 3))
            lo_w, lo_e = max(west, lon), min(east, lon + 1)
            la_s, la_n = max(south, lat), min(north, lat + 1)
            c0, c1 = int(round((lo_w - west) / cell)), int(round((lo_e - west) / cell))
            r0, r1 = int(round((north - la_n) / cell)), int(round((north - la_s) / cell))
            if c1 <= c0 or r1 <= r0:
                continue
            with rasterio.open(url) as src:
                window = from_bounds(lo_w, la_s, lo_e, la_n, src.transform).round_offsets().round_lengths()
                block = src.read(1, window=window, out_shape=(r1 - r0, c1 - c0), boundless=True, fill_value=0,
                                 resampling=Resampling.average if step > 1 else Resampling.nearest)
            block = np.where(np.isfinite(block) & (block > SEA_LEVEL_M), block, 0.0)
            dm[r0:r1, c0:c1] = np.clip(np.rint(block * 10.0), 0, 32767).astype(np.int16)
            print(f"  {url.rsplit('/', 1)[-1]}: {r1 - r0}x{c1 - c0} cells, max {float(block.max()):.0f} m")
    # Cell centres: the first row/column sits half a cell inside the box.
    return ReliefGrid(west=west + cell / 2, north=north - cell / 2, cell_deg=cell, dm=dm,
                      source=ATTRIBUTION + " Raw surface model (not bare earth) beyond the city; approximate.")


def _hemi(value: int, positive: str, negative: str, width: int) -> str:
    return f"{positive if value >= 0 else negative}{abs(value):0{width}d}"
