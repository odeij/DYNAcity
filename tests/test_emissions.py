import numpy as np
import pytest

from dynacity.emissions import (
    CURVES,
    ELECTRIC_FLEET,
    LEBANON_FLEET,
    ClosureSettings,
    check_fleet,
    kg_co2_per_km,
    street_co2_change,
    street_parts,
    street_roads,
)

from test_traffic import model  # noqa: F401  (the 3×3 grid fixture)


def test_energy_curves_match_the_guidebook_workbook():
    # Values the Appendix 4 formula gives in the workbook itself.
    assert CURVES[("petrol", "Euro 1")].mj_per_km(15.0) == pytest.approx(4.04, abs=0.01)
    assert CURVES[("battery electric", "Euro 6+")].mj_per_km(15.0) == pytest.approx(0.66, abs=0.01)
    # Below its lowest speed a curve holds its value there.
    pre = CURVES[("petrol", "pre-ECE")]
    assert pre.mj_per_km(3.0) == pytest.approx(pre.mj_per_km(10.0))


def test_default_fleet_is_the_2012_registry_all_petrol():
    fleet = check_fleet(LEBANON_FLEET)
    assert {fuel for fuel, _, _ in fleet} == {"petrol"}  # diesel cars banned since 2002
    shares = {step: share for _, step, share in fleet}
    # 71% of cars older than 10 years in 2012: everything before Euro 3, give or take a year.
    assert sum(shares[s] for s in ("ECE 15/00-01", "ECE 15/02-03", "ECE 15/04", "Euro 1", "Euro 2")) == pytest.approx(0.65, abs=0.01)


def test_co2_per_km_falls_with_urban_speed_and_is_zero_for_solar_charged_cars():
    per_km = kg_co2_per_km(np.array([10.0, 20.0, 40.0]))
    assert per_km[0] > per_km[1] > per_km[2] > 0.1
    assert kg_co2_per_km(20.0, ELECTRIC_FLEET, charging_g_per_kwh=0.0) == 0.0


def test_street_ends_and_open_directions(model):
    bottom = street_roads(model, ["Saëb Salam"])
    (part,) = street_parts(model, bottom)
    assert part.open_ab == part.open_ba == 1.0
    one_way = street_roads(model, ["gouraud"])
    (part,) = street_parts(model, one_way)
    assert sorted((part.open_ab, part.open_ba)) == [0.0, 1.0]


def test_closing_a_street_moves_its_cars_onto_a_detour(model):
    roads = street_roads(model, ["Saëb Salam"])
    result = street_co2_change(model, roads, ClosureSettings(evaporation=(0.0, 1.0), hours=(8,)))
    kept, gone = result["scenarios"]
    assert result["baseline_kg_per_day"] > 0
    assert kept["detour_kg_per_day"] > 0
    # Every trip gone: the street's CO2 is all removed and nothing is added.
    assert gone["detour_kg_per_day"] == 0
    assert gone["net_change_kg_per_day"] == pytest.approx(-result["baseline_kg_per_day"], abs=0.1)
    assert kept["net_change_kg_per_day"] > gone["net_change_kg_per_day"]


def test_a_count_rescales_the_street_and_through_share_shrinks_the_detour(model):
    roads = street_roads(model, ["Saëb Salam"])
    full = street_co2_change(model, roads, ClosureSettings(count_vph=150, count_hour=8, evaporation=(0.0,), hours=(8,)))
    assert full["hours"][0]["street_vph"] == pytest.approx(150, abs=0.1)
    half = street_co2_change(model, roads, ClosureSettings(count_vph=150, count_hour=8, evaporation=(0.0,), hours=(8,),
                                                           through_share=0.5))
    assert half["scenarios"][0]["detour_kg_per_day"] < full["scenarios"][0]["detour_kg_per_day"]


def test_an_all_electric_solar_charged_street_removes_its_co2(model):
    roads = street_roads(model, ["Saëb Salam"])
    result = street_co2_change(model, roads, ClosureSettings(admitted_share=1.0, charging_g_per_kwh=0.0,
                                                             evaporation=(0.0,), hours=(8,)))
    (row,) = result["scenarios"]
    assert row["detour_kg_per_day"] == 0
    assert row["net_change_pct_of_street"] == -100.0


def test_road_co2_is_each_roads_own_traffic_and_lane_change_needs_a_spare_lane(model):
    from dynacity.emissions import road_co2, road_co2_view
    from dynacity.traffic import lane_counts

    per_road = road_co2(model)
    roads = street_roads(model, ["Saëb Salam"])
    street = street_co2_change(model, roads, ClosureSettings(evaporation=(1.0,)))
    # Pedestrianising with no detours removes exactly the street's own CO2.
    assert per_road["t_per_year"][roads].sum() == pytest.approx(street["baseline_t_per_year"], rel=1e-3)
    lanes = lane_counts(model)
    assert np.isnan(per_road["lane_pct"][lanes == 1]).all()
    assert np.isfinite(per_road["lane_pct"][lanes > 1]).all()
    view = road_co2_view(model)
    assert len(view["t_per_year"]) == len(view["lane_pct"]) == len(model)
    assert all(view["lane_pct"][i] is None for i in np.flatnonzero(lanes == 1))


def test_taking_a_lane_from_a_full_road_drops_cars_and_cuts_its_co2(model):
    from dynacity.emissions import road_co2
    from dynacity.traffic import background_flow, capacity_of, lane_counts

    lanes, flow, cap = lane_counts(model), background_flow(model), capacity_of(model)
    full = [i for i in np.flatnonzero(lanes > 1) if (flow[i] > cap[i] * (lanes[i] - 1) / lanes[i]).any()]
    assert full, "the grid has a multi-lane road busier than one lane less can carry"
    assert (road_co2(model)["lane_pct"][full] < 0).all()
