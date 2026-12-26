import json

import numpy as np
import pytest

from dynacity import clustering as C
from dynacity.cli import main
from dynacity.traffic import TrafficModel
from dynacity.viewer import utm_to_lonlat
from dynacity.zones import ZoneMap

X0, Y0 = 733000.0, 3750000.0


def _model(segments, profiles, highway, *, readings=500, bus_paths=()):
    n = len(segments)
    speed = np.asarray(profiles, dtype=float)
    return TrafficModel(
        crs="EPSG:32636", geometry=[list(map(tuple, s)) for s in segments],
        u=np.arange(n) * 2, v=np.arange(n) * 2 + 1,
        length_m=np.asarray([np.hypot(*np.subtract(s[-1], s[0])) for s in segments]),
        oneway=np.zeros(n), highway=list(highway), way_id=list(range(n)),
        speed_kmh=speed, free_kmh=speed.max(axis=1),
        readings=np.full(n, readings) if np.isscalar(readings) else np.asarray(readings),
        estimated=np.zeros(n, dtype=bool), name=[f"Street {i}" for i in range(n)], lanes=np.ones(n),
        bus_routes=[{"id": 1, "label": "bus 1", "name": "", "operator": "", "mode": "bus", "ways": [],
                     "paths": [[list(utm_to_lonlat(x, y, 36, True)) for x, y in p] for p in bus_paths]}],
    )


def _day(slow_hours, low, rng):
    p = np.full(24, 40.0) + rng.normal(0, 0.5, 24)
    p[list(slow_hours)] = 40.0 * low
    return p


def test_day_types_separate_morning_and_evening_roads_and_skip_unmeasured():
    rng = np.random.default_rng(1)
    segs, prof, cls, reads = [], [], [], []
    for i in range(60):
        morning = i % 2 == 0
        segs.append([(X0 + i * 100, Y0), (X0 + i * 100 + 80, Y0)])
        prof.append(_day(range(7, 10) if morning else range(16, 20), 0.45, rng))
        cls.append("secondary" if i % 3 else "tertiary")  # class unrelated to the day
        reads.append(500)
    segs.append([(X0, Y0 + 500), (X0 + 80, Y0 + 500)])
    prof.append(_day(range(7, 10), 0.4, rng))
    cls.append("secondary")
    reads.append(5)  # too few readings: left out
    model = _model(segs, prof, cls, readings=reads)

    types = C.traffic_day_types(model, k=2, k_range=range(2, 4), reruns=2)
    road_cluster = types.road_cluster(len(model))
    assert road_cluster[-1] == -1
    truth = np.arange(60) % 2
    assert abs(np.corrcoef(road_cluster[:60], truth)[0, 1]) == pytest.approx(1.0)
    assert types.stability_ari == pytest.approx(1.0)
    assert types.class_ami < 0.1
    labels = " | ".join(c["label"] for c in types.clusters)
    assert "morning peak" in labels and "evening peak" in labels
    assert set(types.silhouette) == {2, 3}


def test_hotspots_join_nearby_slow_roads_and_drop_short_isolated_ones():
    rng = np.random.default_rng(2)
    segs, prof = [], []
    for i in range(5):  # a 500 m slow stretch
        segs.append([(X0 + i * 100, Y0), (X0 + (i + 1) * 100, Y0)])
        prof.append(_day(range(7, 10), 0.3, rng))
    for i in range(4):  # a second slow stretch 3 km away
        segs.append([(X0 + 3000, Y0 + i * 100), (X0 + 3000, Y0 + (i + 1) * 100)])
        prof.append(_day(range(7, 10), 0.35, rng))
    segs.append([(X0 + 6000, Y0), (X0 + 6080, Y0)])  # an 80 m slow piece alone
    prof.append(_day(range(7, 10), 0.3, rng))
    segs.append([(X0, Y0 + 2000), (X0 + 500, Y0 + 2000)])  # a fast road
    prof.append(_day(range(7, 10), 0.95, rng))
    model = _model(segs, prof, ["secondary"] * len(segs))

    spots = C.congestion_hotspots(model, hour=8)
    assert C.congestion_hotspots(model, hour=17).hotspots == []
    assert len(spots.hotspots) == 2
    assert sorted(len(d["roads"]) for d in spots.hotspots) == [4, 5]
    assert spots.road_hotspot[9] == -1 and spots.road_hotspot[10] == -1
    assert all(d["vehicle_hours_lost_per_hour"] > 0 for d in spots.hotspots)
    lost = [d["vehicle_hours_lost_per_hour"] for d in spots.hotspots]
    assert lost == sorted(lost, reverse=True)


def _grid_model():
    rng = np.random.default_rng(3)
    segs, prof, cls = [], [], []
    for gx in range(8):
        for gy in range(4):
            x, y = X0 + gx * 250 + 20, Y0 + gy * 250 + 125
            segs.append([(x, y), (x + 200, y)])
            fast = gx < 4
            prof.append(_day(range(7, 10), 0.9 if fast else 0.35, rng) * (2 if fast else 1))
            cls.append("trunk" if fast else "residential")
    return _model(segs, prof, cls)


def test_data_zones_are_contiguous_split_unlike_halves_and_save_as_a_zone_map(tmp_path):
    model = _grid_model()
    result, comparison = C.data_zones(model, None, n_zones=2, cell_m=250.0)
    assert comparison is None
    assert len(result.zones) == 2
    assert all(p["parts"] == 1 for p in result.profiles)
    left = result.zones.road_zone[[i for i in range(32) if i // 4 < 4]]
    right = result.zones.road_zone[[i for i in range(32) if i // 4 >= 4]]
    assert len(set(left)) == 1 and len(set(right)) == 1 and left[0] != right[0]
    assert result.explained > 0.9
    path = tmp_path / "zones.json"
    result.zones.save(path)
    loaded = ZoneMap.load(path)
    loaded.check(model)
    assert loaded.adjacency == [(0, 1)]

    # Scored against a map that cuts across the halves, the data zones explain more.
    _, against = C.data_zones(model, None, n_zones=2, cell_m=250.0, compare=_rows_map(model))
    assert against["explained_by_data_zones"] > against["explained_by_compared_zones"]


def _rows_map(model):
    from shapely.geometry import box

    from dynacity.zones import Zone

    zones = [Zone("rows:0", "", "test", box(X0 - 100, Y0 - 100, X0 + 2100, Y0 + 500)),
             Zone("rows:1", "", "test", box(X0 - 100, Y0 + 500, X0 + 2100, Y0 + 1100))]
    return ZoneMap(crs=model.crs, zones=zones, road_zone=np.zeros(len(model), np.int64), adjacency=[(0, 1)])


def test_stop_candidates_reach_homes_far_from_the_route_and_sit_on_a_bus_road():
    rng = np.random.default_rng(4)
    route = [(X0, Y0), (X0 + 2000, Y0)]
    segs = [route, [(X0, Y0 + 1500), (X0 + 2000, Y0 + 1500)], [(X0, Y0 + 3000), (X0 + 2000, Y0 + 3000)]]
    model = _model(segs, [_day(range(7, 10), 0.6, rng)] * 3, ["primary", "tertiary", "residential"],
                   bus_paths=[route])
    near = np.column_stack([rng.uniform(X0, X0 + 2000, 50), rng.uniform(Y0 - 200, Y0 + 200, 50)])
    far = np.column_stack([rng.normal(X0 + 1000, 60, 40), rng.normal(Y0 + 1400, 60, 40)])
    homes = np.vstack([near, far])
    residents = np.full(len(homes), 10.0)

    stops = C.stop_candidates(model, homes, residents, walk_m=400.0, cover=0.9)
    assert stops.served == 500 and stops.residents == 900
    assert stops.covered >= 0.9 * 400
    best = stops.stops[0]
    assert best["road"] == 1 and best["road_class"] == "tertiary"  # not the residential lane
    assert best["metres_to_nearest_route"] == pytest.approx(1500, abs=1)


def test_cli_writes_reports_and_geojson(tmp_path):
    model = _grid_model()
    traffic = tmp_path / "traffic.json"
    model.save(traffic)
    out, geo = tmp_path / "types.json", tmp_path / "types.geojson"
    main(["cluster-traffic", "--traffic", str(traffic), "--k", "2", "--min-readings", "10",
          "--output", str(out), "--geojson", str(geo)])
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["k"] == 2 and len(report["road_cluster"]) == len(model)
    assert len(json.loads(geo.read_text(encoding="utf-8"))["features"]) == len(model)

    zones = tmp_path / "zones.json"
    main(["build-data-zones", "--traffic", str(traffic), "--zones", "2", "--output", str(zones)])
    ZoneMap.load(zones).check(model)
    assert json.loads((tmp_path / "zones.report.json").read_text(encoding="utf-8"))["cells"] == 32


def test_data_zones_give_no_zone_to_a_cut_off_fragment_but_still_place_its_road():
    model = _grid_model()
    rng = np.random.default_rng(5)
    far = _model([[(X0 + 5000, Y0 + 125), (X0 + 5100, Y0 + 125)]], [_day(range(7, 10), 0.5, rng)], ["trunk"])
    joined = _model(model.geometry + far.geometry, np.vstack([model.speed_kmh, far.speed_kmh]),
                    model.highway + far.highway)
    result, _ = C.data_zones(joined, None, n_zones=2, cell_m=250.0)
    assert len(result.zones) == 2 and len(result.cells) == 32
    assert result.zones.road_zone[-1] >= 0


def test_population_raster_feeds_stops_and_homes_beyond_the_roads_are_left_out(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin

    from dynacity.viewer import utm_to_lonlat as to_lonlat

    rng = np.random.default_rng(6)
    route = [(X0, Y0), (X0 + 2000, Y0)]
    segs = [route, [(X0, Y0 + 1500), (X0 + 2000, Y0 + 1500)]]
    model = _model(segs, [_day(range(7, 10), 0.6, rng)] * 2, ["primary", "tertiary"], bus_paths=[route])

    lon, lat = to_lonlat(X0 + 1000, Y0 + 1500, 36, True)
    step = 0.0003
    grid = np.full((40, 40), np.nan)
    grid[18:22, 18:22] = 50.0  # about 20 x 20 m around the far road
    path = tmp_path / "people.tif"
    with rasterio.open(path, "w", driver="GTiff", height=40, width=40, count=1, dtype="float64",
                       crs="EPSG:4326", transform=from_origin(lon - 20 * step, lat + 20 * step, step, step),
                       nodata=np.nan) as dst:
        dst.write(grid, 1)
    xy, people = C.population_points(str(path), model.crs)
    assert people.sum() == pytest.approx(800.0)
    assert np.hypot(*(xy.mean(axis=0) - (X0 + 1000, Y0 + 1500))) < 30

    homes = np.vstack([xy, [[X0 + 1000, Y0 + 5000]]])  # one home 3.5 km from any road
    residents = np.append(people, 1000.0)
    stops = C.stop_candidates(model, homes, residents, cover=0.9)
    assert stops.beyond_roads == 1000 and stops.residents == 800 and stops.served == 0
    assert stops.covered == 800 and stops.stops[0]["road"] == 1


def _shapefile(tmp_path, polygons, classes):
    """A minimal polygon shapefile (.shp + .dbf) in lon/lat, as UN-Habitat's is laid out."""
    import struct

    records = b""
    for i, ring in enumerate(polygons, start=1):
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        content = struct.pack("<i4d2i", 5, min(xs), min(ys), max(xs), max(ys), 1, len(ring)) + struct.pack("<i", 0)
        content += b"".join(struct.pack("<2d", x, y) for x, y in ring)
        records += struct.pack(">2i", i, len(content) // 2) + content
    header = struct.pack(">i5i i", 9994, 0, 0, 0, 0, 0, (100 + len(records)) // 2)
    header += struct.pack("<2i4d4d", 1000, 5, 35.4, 33.8, 35.6, 33.95, 0, 0, 0, 0)
    (tmp_path / "zones.shp").write_bytes(header + records)
    fields = [("Cadaster_1", 20), ("UN_Habit_1", 40)]
    head_len, rec_len = 32 + 32 * len(fields) + 1, 1 + sum(w for _, w in fields)
    dbf = struct.pack("<B3BIHH20x", 3, 126, 9, 30, len(classes), head_len, rec_len)
    for name, width in fields:
        dbf += name.encode().ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([width, 0]) + b"\0" * 14
    dbf += b"\r"
    for klass in classes:
        dbf += b" " + "Mdaouar".encode().ljust(20) + klass.encode("utf-8").ljust(40)
    (tmp_path / "zones.dbf").write_bytes(dbf + b"\x1a")
    return tmp_path / "zones.shp"


def test_poverty_zones_read_utf8_classes_without_a_gis_library(tmp_path):
    ring = [(35.50, 33.88), (35.51, 33.88), (35.51, 33.89), (35.50, 33.88)]
    shifted = [(x + 0.02, y) for x, y in ring]
    path = _shapefile(tmp_path, [ring, shifted], ["All poor", "Half poor/half not poor"])
    zones = C.poverty_zones(path)
    assert [f["properties"]["class"] for f in zones["features"]] == ["All poor", "Half poor/half not poor"]
    assert [f["properties"]["rank"] for f in zones["features"]] == [4, 2]
    assert zones["features"][0]["geometry"]["coordinates"][0][0] == [35.5, 33.88]
    assert "humanitarian" in zones["licence"].lower()


def test_viewer_layers_bundle_the_outputs_and_the_service_serves_them(tmp_path):
    from fastapi.testclient import TestClient

    from dynacity.service import create_app
    from test_models_engine_api import engine_fixture

    model = _grid_model()
    traffic = tmp_path / "traffic.json"
    model.save(traffic)
    out = tmp_path / "clustering"
    main(["cluster-traffic", "--traffic", str(traffic), "--k", "2", "--min-readings", "10",
          "--output", str(out / "day-types.json"), "--geojson", str(out / "day-types.geojson")])
    main(["build-data-zones", "--traffic", str(traffic), "--zones", "2", "--output", str(out / "zones-data.json"),
          "--geojson", str(out / "zones-data.geojson")])
    layers = C.viewer_layers(out)
    assert layers["layers"] == ["day_types", "zones"]
    assert len(layers["day_types"]["roads"]) == len(model) and len(layers["day_types"]["clusters"]) == 2
    lon, lat = layers["day_types"]["roads"][0]["path"][0]
    assert 35.4 < lon < 35.7 and 33.8 < lat < 34.0
    assert len(layers["zones"]["features"]) == 2 and layers["zones"]["admin"] == []
    with pytest.raises(FileNotFoundError):
        C.viewer_layers(tmp_path / "missing")

    ring = [(35.50, 33.88), (35.51, 33.88), (35.51, 33.89), (35.50, 33.88)]
    poverty = C.poverty_zones(_shapefile(tmp_path, [ring], ["None poor"]))
    client = TestClient(create_app(engine_fixture(), clustering=layers, poverty=poverty))
    response = client.get("/v1/viewer/clustering")
    assert response.json()["layers"] == ["day_types", "zones"] and response.headers["cache-control"] == "no-cache"
    private = client.get("/v1/viewer/clustering/poverty")
    assert private.json()["features"][0]["properties"]["class"] == "None poor"
    assert private.headers["cache-control"] == "private, no-store"
    bare = TestClient(create_app(engine_fixture()))
    assert bare.get("/v1/viewer/clustering").status_code == 404
    assert bare.get("/v1/viewer/clustering/poverty").status_code == 404


def test_viewer_source_text_hides_local_paths():
    from dynacity.clustering import _public_source

    assert _public_source("C:/private/data/pop.tif: Meta / CIESIN 2020 population, 30 m (CC BY)") == (
        "Meta / CIESIN 2020 population, 30 m (CC BY)")
    assert _public_source("Beirut 001 floor area: residents at 35 m2 each") == (
        "Beirut 001 floor area: residents at 35 m2 each")
