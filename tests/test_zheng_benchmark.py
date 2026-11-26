import itertools
import pickle

import numpy as np
import pytest

pytest.importorskip("scipy")
pytest.importorskip("shapely")
from shapely.geometry import box

from dynacity.zheng_benchmark import (BUSINESS, GREEN_L, GREEN_S, HOSPITAL_S, RESIDENTIAL, SCHOOL, Community,
                                      check_rules, evaluate, green_atoms, read_init_plan, read_objectives,
                                      solve_exact)

OBJECTIVES = """\
community:
  name: hlg
  grid_cols: 2160
  grid_rows: 2040
  cell_edge_length: 1
objectives:
  land_use:
    - residential
    - business
  ratio:
    residential: 0.600
  count:
    business: 4
    office: 6
constraints:
  max_area:
    residential: 300000
  min_area:
    residential: 20000
    school: 10000
"""


def test_objectives_reader_handles_their_layout():
    o = read_objectives(OBJECTIVES)
    assert o["community"] == {"name": "hlg", "grid_cols": 2160, "grid_rows": 2040, "cell_edge_length": 1}
    assert o["objectives"]["land_use"] == ["residential", "business"]
    assert o["objectives"]["ratio"] == {"residential": 0.6}
    assert o["objectives"]["count"] == {"business": 4, "office": 6}
    assert o["constraints"] == {"max_area": {"residential": 300000}, "min_area": {"residential": 20000, "school": 10000}}


def test_init_plan_reader_refuses_anything_but_tables(tmp_path):
    class Evil:
        def __reduce__(self):
            import os
            return (os.system, ("echo should not run",))

    path = tmp_path / "evil.pickle"
    path.write_bytes(pickle.dumps({"gdf": Evil()}))
    with pytest.raises(pickle.UnpicklingError, match="refusing"):
        read_init_plan(path)


def small_community(residential_ratio: float = 0.25) -> Community:
    # Six plots in a 3 x 2 grid with unequal columns, so distances straddle 500 m and green buffers cover
    # parts of plots. The narrow column is too small for a school. Plot 4 is already housing in the initial
    # plan; at a 0.25 share the agent must add exactly one more housing plot, at 0.2 none.
    widths, height = [150.0, 400.0, 400.0], 300.0
    polygons, x0 = [], 0.0
    for w in widths:
        for row in range(2):
            polygons.append(box(x0, row * height, x0 + w, (row + 1) * height))
        x0 += w
    uses = [BUSINESS, GREEN_L, SCHOOL, HOSPITAL_S, RESIDENTIAL, RESIDENTIAL if residential_ratio > 0.21 else GREEN_S]
    return Community(name="small", plot_ids=list(range(6)), polygons=polygons, uses=np.array(uses),
                     community_area=sum(p.area for p in polygons), grid_diagonal=1000.0,
                     counts={BUSINESS: 1, SCHOOL: 1, GREEN_L: 1, HOSPITAL_S: 1}, residential_ratio=residential_ratio,
                     min_area={RESIDENTIAL: 20_000.0, SCHOOL: 100_000.0, BUSINESS: 0.0, GREEN_L: 0.0,
                               HOSPITAL_S: 0.0}, preset={4: RESIDENTIAL})


def every_valid_plan(c: Community):
    P = len(c.polygons)
    singles = [BUSINESS, SCHOOL, GREEN_L, HOSPITAL_S]
    for chosen in itertools.permutations(range(P), len(singles)):
        rest = [i for i in range(P) if i not in chosen]
        for fill in itertools.product([RESIDENTIAL, GREEN_S], repeat=len(rest)):
            uses = np.full(P, GREEN_S)
            uses[list(chosen)] = singles
            uses[rest] = fill
            if not check_rules(c, uses):
                yield uses


@pytest.mark.parametrize("ratio", [0.25, 0.2])
@pytest.mark.parametrize("weights", [(4.0, 1.0, 0.05), (4.0, 1.0, 0.0), (1.0, 0.0, 0.05), (0.0, 1.0, 0.05),
                                     (1.0, 3.0, 0.5)])
def test_integer_program_matches_brute_force(weights, ratio):
    c = small_community(ratio)
    assert check_rules(c, c.uses) == []
    lw, gw, sw = weights
    best = max(evaluate(c, uses, lw, gw, sw)["reward"] for uses in every_valid_plan(c))
    result = solve_exact(c, lw, gw, spread_weight=sw)
    assert result["proven_optimal"]
    assert result["objective"] == pytest.approx(best, abs=1e-6)
    assert result["bound"] >= best - 1e-6
    assert evaluate(c, result["uses"], lw, gw, sw)["reward"] == pytest.approx(best, abs=1e-6)
    assert check_rules(c, result["uses"]) == []


def test_parallel_counts_with_a_floor_find_the_same_optimum():
    c = small_community()
    plans = list(every_valid_plan(c))
    rewards = sorted(evaluate(c, uses)["reward"] for uses in plans)
    floor = rewards[len(rewards) // 2]  # a valid plan's reward, like the agent's
    result = solve_exact(c, floor=floor, workers=2)
    assert result["proven_optimal"]
    assert result["objective"] == pytest.approx(rewards[-1], abs=1e-6)
    assert any(r["status"] == 2 for r in result["per_residential_count"]) or len(result["per_residential_count"]) == 1


def test_nothing_beats_a_floor_at_the_optimum():
    c = small_community()
    best = max(evaluate(c, uses)["reward"] for uses in every_valid_plan(c))
    result = solve_exact(c, floor=best)
    assert result["objective"] is None and "uses" not in result
    assert best <= result["bound"] <= best * (1 + 2e-5)


def test_integer_program_reproduces_the_reward_of_any_fixed_plan():
    c = small_community()
    atoms = green_atoms(c)
    for uses in list(every_valid_plan(c))[::37]:
        fixed = solve_exact(c, fixed=uses, atoms=atoms)
        assert fixed["objective"] == pytest.approx(evaluate(c, uses)["reward"], abs=1e-6)


def test_rules_follow_their_mask_counts_initial_plan_and_stop():
    c = small_community()
    assert check_rules(c, c.uses) == []
    uses = c.uses.copy()
    uses[0], uses[2] = SCHOOL, BUSINESS  # school on the 45,000 m2 plot, below its 100,000 m2 minimum
    assert any("school" in p for p in check_rules(c, uses))
    uses = c.uses.copy()
    uses[4], uses[5] = GREEN_S, GREEN_S  # the initial housing plot changed, and the share missed
    problems = check_rules(c, uses)
    assert any("plot 4" in p for p in problems) and any("residential share" in p for p in problems)
    uses = c.uses.copy()
    uses[0], uses[1], uses[5] = RESIDENTIAL, RESIDENTIAL, RESIDENTIAL  # needs only one new housing plot
    uses[2], uses[3] = BUSINESS, SCHOOL
    assert any("more housing" in p for p in check_rules(c, uses))
    closed = small_community(0.2)  # the initial housing already meets the share: no new housing at all
    uses = closed.uses.copy()
    uses[5] = RESIDENTIAL
    assert any("plot 5" in p for p in check_rules(closed, uses))


def test_an_incumbent_is_kept_when_nothing_beats_it_and_raises_the_floor():
    c = small_community()
    plans = list(every_valid_plan(c))
    best_plan = max(plans, key=lambda u: evaluate(c, u)["reward"])
    result = solve_exact(c, incumbent=best_plan)
    assert result["proven_optimal"] and result["best_from"] == "incumbent"
    assert list(result["uses"]) == list(best_plan)
    worse = min(plans, key=lambda u: evaluate(c, u)["reward"])
    result = solve_exact(c, incumbent=worse, workers=2)
    assert result["proven_optimal"] and result["best_from"] == "search"
    assert result["objective"] == pytest.approx(evaluate(c, best_plan)["reward"], abs=1e-6)


def test_each_count_keeps_its_smaller_bound_across_passes(monkeypatch):
    import dynacity.zheng_benchmark as zb

    c = small_community()
    real = zb._solve_count
    calls = []

    def fake(*args):
        result = real(*args)
        calls.append(args[-3])  # the floor
        if args[-3] is not None and result["status"] != 0:  # second pass: pretend it ran out of time, no bound
            return {**result, "status": 1, "objective": None, "bound": None}
        return result

    monkeypatch.setattr(zb, "_solve_count", fake)
    result = zb.solve_exact(c)
    best = max(evaluate(c, u)["reward"] for u in every_valid_plan(c))
    assert result["objective"] == pytest.approx(best, abs=1e-6)
    assert result["bound"] is not None  # the first pass's bounds survive a second pass with none
