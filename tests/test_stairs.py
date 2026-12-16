import json

import numpy as np
import pytest
from shapely.geometry import box

from dynacity.stairs import (
    build_network, candidates_geojson, classify, propose_stairs, ramp_run_m, stair_run_m, write_page,
)
from dynacity.terrain import GroundModel
from dynacity.viewer import utm_to_lonlat

CRS = "EPSG:32636"
X0, Y0 = 733000.0, 3752000.0


def way(way_id, highway, node_ids, xy, **tags):
    geometry = [dict(zip(("lon", "lat"), utm_to_lonlat(X0 + x, Y0 + y, 36, True))) for x, y in xy]
    return {"type": "way", "id": way_id, "nodes": node_ids, "geometry": geometry, "tags": {"highway": highway, **tags}}


def terraced():
    """A street along y=0 and a footway along y=40, joined only by a path 600 m east: close but far.
    A stray footway at y=60 joins nothing (an OSM mapping gap)."""

    street = way(1, "residential", [1, 2, 3], [(0, 0), (100, 0), (600, 0)])
    footway = way(2, "footway", [11, 12, 13], [(0, 40), (100, 40), (600, 40)])
    link = way(3, "path", [3, 13], [(600, 0), (600, 40)])
    stray = way(4, "footway", [21, 22], [(100, 60), (150, 60)])
    return {"elements": [street, footway, link, stray]}


def slope_ground(grade):
    """Ground rising north at `grade` (y=0 at 10 m), 5 m cells over the test area."""

    rows, cols = 60, 160
    y = Y0 + 200 - (np.arange(rows) + 0.5) * 5
    ground = np.repeat((10 + grade * (y - Y0))[:, None], cols, axis=1)
    return GroundModel(CRS, X0 - 100, Y0 + 200, 5.0, ground)


AREA = box(X0 - 50, Y0 - 50, X0 + 650, Y0 + 100)


def test_stair_and_ramp_runs():
    assert stair_run_m(0) == 0
    assert stair_run_m(1.75) == pytest.approx(10 * 0.28)
    # 24 risers: two flights and one landing
    assert stair_run_m(24 * 0.175) == pytest.approx(24 * 0.28 + 1.5)
    assert ramp_run_m(0.75) == pytest.approx(9.0)
    assert ramp_run_m(1.5) == pytest.approx(18 + 1.5)


def test_classify_by_plan_length():
    assert classify(30, 0.3, False) == "level"
    assert classify(30, 2.0, False) == "ramp"
    assert classify(10, 2.0, False) == "stair"
    assert classify(10, 6.0, False) == "stair_turns"
    assert classify(5, 20.0, False) == "too_steep"
    assert classify(30, 2.0, True) == "blocked"


def test_nodes_are_marked_car_or_pedestrian():
    net = build_network(terraced(), AREA, CRS)
    g = net.graph
    at = lambda x, y: int(np.argmin(np.hypot(g.xy[:, 0] - X0 - x, g.xy[:, 1] - Y0 - y)))
    assert net.car[at(100, 0)] and not net.pedestrian[at(100, 0)]
    assert net.pedestrian[at(100, 40)]
    assert net.car[at(600, 0)] and not net.pedestrian[at(600, 0)]  # a junction with a street is a street end


def test_close_but_far_pair_is_found_and_tested():
    net = build_network(terraced(), AREA, CRS)
    found, counts = propose_stairs(net, slope_ground(0.1), AREA, spacing_m=40)
    assert counts["pairs_on_unjoined_osm_ways"] > 0  # the stray footway is left out, not a 2 km detour
    assert found and all(c["pedestrian_xy"][1] == pytest.approx(Y0 + 40) for c in found)
    best = found[0]
    assert best["gap_m"] == pytest.approx(40, abs=0.5)
    assert best["rise_m"] == pytest.approx(4.0, abs=0.1)
    assert best["network_m"] > 3 * best["gap_m"]
    assert best["class"] == "stair"  # 4 m over 40 m: a stair fits, a 1:12 ramp (50.5 m) does not
    assert best["today"] == "route" and not best["heights_uncertain"]


def test_steep_ground_marks_heights_uncertain_and_building_blocks():
    net = build_network(terraced(), AREA, CRS)
    found, _ = propose_stairs(net, slope_ground(0.5), AREA)
    assert found and all(c["heights_uncertain"] for c in found)
    wall = box(X0 - 100, Y0 + 15, X0 + 700, Y0 + 25)
    blocked, _ = propose_stairs(net, slope_ground(0.1), AREA, buildings=[wall])
    assert blocked and all(c["class"] == "blocked" for c in blocked)


def test_corridor_walkway_joins_where_it_crosses(tmp_path):
    # a walkway on a bench at y=30 that meets only the footway, at its east end
    corridor = [np.array([(X0, Y0 + 30), (X0 + 300, Y0 + 30), (X0 + 320, Y0 + 60)])]
    net = build_network(terraced(), AREA, CRS, corridor_lines_xy=corridor)
    assert net.corridor.sum() > 5
    found, counts = propose_stairs(net, slope_ground(0.1), AREA, min_rise_m=0.5)
    on_corridor = [c for c in found if c["pedestrian_on"] == "corridor"]
    assert counts["close_but_far_pairs"] >= len(found)
    collection = candidates_geojson(found, CRS, {"corridor": "test"})
    assert collection["features"][0]["geometry"]["type"] == "LineString"
    assert "profile_z" not in collection["features"][0]["properties"]
    page = tmp_path / "stairs.html"
    write_page(page, net=net, ground=slope_ground(0.1), candidates=found, counts=counts, lines_xy=corridor,
               ends_area=AREA, buildings=[], meta={"corridor": "test"})
    text = page.read_text(encoding="utf-8")
    assert "/*__DATA__*/null" not in text
    data = json.loads(text.split("const D = ", 1)[1].split(";\nconst NS", 1)[0])
    assert len(data["candidates"]) == len(found) and data["profiles"]
    # joined where it crosses the footway, so its pairs are routed, not "no route"
    assert on_corridor and all(c["today"] == "route" for c in on_corridor)
    unjoined = build_network(terraced(), AREA, CRS, corridor_lines_xy=corridor, corridor_joins=False)
    alone, _ = propose_stairs(unjoined, slope_ground(0.1), AREA, min_rise_m=0.5, spacing_m=5)
    assert any(c["today"] == "no_route" for c in alone if c["pedestrian_on"] == "corridor")


def test_overlay_fine_ground_keeps_fine_cells_and_reports_datum_gap():
    from dynacity.terrain import SRC_BLENDED, SRC_FINE, SRC_GLO30, overlay_fine_ground

    coarse = slope_ground(0.05)  # 5 m cells, x X0-100..X0+700, y Y0-100..Y0+200
    coarse = GroundModel(coarse.crs, coarse.x0, coarse.y0, coarse.cell_m, coarse.ground,
                         provenance=np.full(coarse.ground.shape, SRC_GLO30, np.uint8))
    # 1 m fine ground over x X0..X0+200, y Y0..Y0+100: the same slope but 2 m lower, a 3 m bench at y 40-50
    rows, cols = 100, 200
    y = Y0 + 100 - (np.arange(rows) + 0.5)
    fine = np.repeat((8 + 0.05 * (y - Y0))[:, None], cols, axis=1)
    fine[(y > Y0 + 40) & (y < Y0 + 50)] -= 3.0
    fine[:5, :5] = np.nan  # a hole the coarse model fills
    fine_model = GroundModel(CRS, X0, Y0 + 100, 1.0, fine)
    merged, gap = overlay_fine_ground(fine_model, coarse, (X0 - 50, Y0 - 50, X0 + 400, Y0 + 150))

    assert merged.cell_m == 1.0
    assert gap == pytest.approx(2.0, abs=0.5)  # the median ignores the narrow bench
    # fine cells untouched: the bench survives at full depth
    assert merged.sample([X0 + 100], [Y0 + 45])[0] == pytest.approx(8 + 0.05 * 45 - 3.0, abs=0.01)
    assert merged.source_at([X0 + 100], [Y0 + 45])[0] == SRC_FINE
    # beyond the blend band: the coarse ground unchanged, its provenance kept
    assert merged.source_at([X0 + 350], [Y0 + 45])[0] == SRC_GLO30
    assert merged.sample([X0 + 350], [Y0 + 45])[0] == pytest.approx(10 + 0.05 * 45, abs=0.05)
    # at the seam the coarse ground meets the fine one
    assert merged.sample([X0 + 201], [Y0 + 20])[0] == pytest.approx(8 + 0.05 * 20, abs=0.3)
    # the hole is filled near the seam
    assert merged.source_at([X0 + 2], [Y0 + 98])[0] == SRC_BLENDED
    assert np.isfinite(merged.sample([X0 + 2], [Y0 + 98])[0])


def test_ground_from_raster_averages_at_full_resolution(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin

    from dynacity.terrain import ground_from_raster

    # 0.25 m pixels over 40 m x 20 m: height = x offset (m), NaN in one corner
    cols, rows = 160, 80
    xs = (np.arange(cols) + 0.5) * 0.25
    z = np.repeat(xs[None, :], rows, axis=0).astype(np.float32)
    z[:8, :8] = np.nan
    path = tmp_path / "ground.tif"
    with rasterio.open(path, "w", driver="GTiff", width=cols, height=rows, count=1, dtype="float32", crs=CRS,
                       transform=from_origin(X0, Y0 + 20, 0.25, 0.25), nodata=np.nan) as dst:
        dst.write(z, 1)
    g = ground_from_raster(path, (X0 - 10, Y0 - 10, X0 + 30, Y0 + 30), cell_m=1.0, z_offset_m=-1.0)

    assert (g.x0, g.y0, g.cell_m) == (X0, Y0 + 20, 1.0)
    assert g.ground.shape == (20, 30)  # clipped to the box's east edge at X0+30
    assert g.ground[10, 5] == pytest.approx(5.5 - 1.0, abs=1e-4)  # mean of the cell's 16 pixels
    assert np.isnan(g.ground[0, 0])  # all its pixels were NaN
    assert np.isfinite(g.ground[0, 2])
