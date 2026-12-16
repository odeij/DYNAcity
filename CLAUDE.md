# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

DynaCITY Task 5.1 forecasting engine — Beirut urban-form forecasting from BBED (Beirut Built Environment Database) building-status transitions, optionally enriched with AUB point-cloud morphology. Python package `dynacity-forecasting`, source in `src/dynacity/`. Branch `T5.1_RL` (from `T5.1_Tech`) adds reinforcement learning for flood adaptation of the street network, after Costa et al. (Copenhagen); plan and progress in `docs/rl-flood-transport.md`. The forecasting engine itself stays observational.

## Commands

Setup (lightweight, tested path):
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e '.[dev]'
```
Setup with PDAL/GDAL for real LAS/COPC processing:
```powershell
conda env create -f environment.yml
conda activate dynacity-forecasting
```

Tests (synthetic LAS/BBED fixtures in `tests/conftest.py` — no real data is downloaded or redistributed):
```powershell
pytest
python -m pytest tests/test_bbed_panel.py::test_panel_includes_direct_2018_to_2024_analysis_interval  # single test
```

There is no lint/typecheck command configured in `pyproject.toml`.

CLI entry point `dynacity` (`src/dynacity/cli.py`, registered via `[project.scripts]`) chains the pipeline:
- `dynacity inspect-las <path>` — read LAS header without loading the point cloud
- `dynacity build-copc <in> <out> --dry-run` then without `--dry-run` — LAS → COPC
- `dynacity fetch-bbed --output <path> [--bbox x0 y0 x1 y1]` — pulls only allowlisted `bbed.BBED_FIELDS`
- `dynacity extract-features --las --bbed --output` — point cloud → BBED-building morphology CSV
- `dynacity build-panel --bbed --output [--lidar-features --lidar-year]` — builds the leakage-safe transition panel
- `dynacity summarize-transitions --panel --output [--start-year --target-year]` — descriptive interval summary (default 2018→2024; excluded from the model benchmark)
- `dynacity build-snapshot --bbed --snapshot-id --data-version --output`
- `dynacity fetch-terrain --snapshot --output [--cell-m --traffic --margin-m]` — approximate ground-elevation grid (`.npz`) from Copernicus GLO-30 over the snapshot extent, widened to the road network with `--traffic` (`terrain` extra: rasterio); attached to buildings and drawn as the viewer's relief when served with `--terrain` (on in the default start command)
- `dynacity fetch-relief --output [--bbox W S E N --step]` — raw GLO-30 relief over all of Lebanon (lon/lat `.npz`, int16 decimetres); `serve --relief` makes the relief tiles and a zoom-faded hillshade continue beyond the city grid (`terrain_viewer.ReliefGrid`); the page never downloads it and `groundZ` is unchanged
- `dynacity pack-beirut001 --model --bbed --output [--cell-m]` — Beirut 001 Rhino model (~730 MB) → ~2.6 MB private `.npz` of building outlines, heights above model ground, BBED links, bridge levels and a ground grid (`beirut001_pack.py`, `overlay` extra); served with `serve --beirut001` (loopback only)
- `dynacity build-traffic --snapshot --velocities [--roads --bus-routes] --output` — OSM road graph (Overpass, or a saved Overpass JSON) + Tari'ak hourly median speeds per road (`traffic.py`); served with `--traffic`, hand-placed closures and crashes report cut-off and delayed trips
- `dynacity build-zones --traffic --output [--boundaries --admin-level --grid-m]` — decision zones over the road model (`zones.py`): OSM admin boundaries finest first (Beirut sectors, admin_level 8, then 7), a grid for the rest; road→zone, building→zone and touching pairs, for an adaptation policy. Disruption costs for those roads are in `impact_costs.py` (delay and cut-off trips at the World Bank Beirut value of time, plus van Ginkel road cost tables; every unit value in `Prices` with its source)
- `dynacity build-facilities --output (--bbox w s e n | --snapshot [--margin-m]) [--osm --official-schools]` — key buildings, the public services people go to (`facilities.py`): health, education, safety (police, fire/civil defence, ambulance), government services (municipality, courts, post, `office=government`), welfare (social facilities, childcare, community centres), libraries and other `building=public|civic`. From OSM (fetched, or a saved Overpass `out center` JSON) plus the MEHE public-school list (2017, .csv or .xlsx); a listed school merges into an OSM one only within 80 m and with a shared name word (Latin or Arabic). Served with `--facilities`; `viewer_facilities.js` adds a **Key buildings** lens (hidden without it) where recorded and basemap buildings holding a service take its colour, with markers, labels and per-kind toggles; the default view is unchanged. Never simulation inputs (transition model, traffic demand); `build-access` reads them as service destinations
- `dynacity run-plan --traffic --plan --output [--corridor --hour --seed … --warmup-min --measure-min]` — a street plan (`close_roads`, `close_streets`, `add_lanes`) run headless in SUMO against a paired baseline over seeds (`plan_runs.py`): network totals, per-road speeds and cars, low/median/high across seeds, and a warning when the baseline has not settled. Phase 1 of `docs/simulator-learning-layer.md`
- `dynacity build-access --corridor --network --beirut001 --output [--places … --facilities --bbed --add-parking --add-railbed --railbed-piece-m --sites --size-rules local|none --min-site-m2 USE=M2 --score-service … --alpha --steps --report]` — walking access to the paper's 15-minute services on the corridor, after Zheng et al. 2023 (`access.py`, scipy): homes (Beirut 001 buildings, residents from floor area) and candidate sites (BBED empty/parking, stalled, vacant; with `--add-parking` OSM surface lots; with `--add-railbed` the corridor line in pieces, parks and play only; plus `--sites`, e.g. `datasets/corridor/committed-sites.geojson`) inside the buffer; smallest site per use from Beirut's mapped schools, parks and playgrounds by default (no Lebanese standard was found); services (education and medical care from the key buildings; daily shops, entertainment, offices and parks from saved OSM extracts) out to a 15-minute walk (1,170 m) beyond it; distances along OSM walkable ways (motorways excluded, trunk roads walkable). Writes a `.npz` model and a report: baseline service score at 500 m (the paper) and 15 min, per-service shares, every site's gain per use and a greedy plan; work is reported but not scored. `docs/rl-planning-zheng-2023.md`
- `dynacity score-access --model --plan --output [--alpha]` — one site plan (`{"uses": {"bbed/123": "medical"}}`) scored on a build-access model against its baseline; `AccessModel.score` is the same call in Python (microseconds, for search and RL)
- `dynacity zheng-exact --plan --objectives --init-plan --output [--weights --spread-weights --time-limit --workers --summary]` — experiment E2 of `docs/paper-exact-vs-rl.md`: Zheng et al.'s own communities (their public `results/<c>.geojson`, `objectives_<c>.yaml`, `init_plan_<c>.pickle`), their agent's plan against the exact optimum on its own plots, scored with their own reward ported (`zheng_benchmark.py`; scipy HiGHS, one integer program per residential-plot count). Their pickle is read through inert placeholders, never executed
- `dynacity street-co2 --traffic --street NAME [--corridor --count-vph --count-hour --through-share --evaporation --scenario pedestrian|ev-only --ev-share --charging --fleet] --output` — tailpipe CO2 on a street (COPERT speed curves from EMEP/EEA 2026 at Tari'ak hourly speeds × model volumes, Lebanon's 2012 registered cars by model year, all petrol) and the net change when it is closed to cars or opened to EVs only: through traffic detours between the street's ends, adding its own CO2 and slowing the detour roads on the BPR curve (`emissions.py`; `docs/street-co2.md`). The viewer's roads also carry `traffic.co2` (`emissions.road_co2_view`, added in `cli._traffic_view`): each road's own CO2 a year (what pedestrianising removes, no detours) and the % change from taking one lane each way, drawn by `viewer_co2.js` as a green layer and in the street planner. The page also gets `traffic.streets` (`residents.street_view`): same-name sections within 30 m joined into streets, and with `serve --street-population <HRSL zip>` the residents within 100 m of each; the planner ranks streets to pedestrianise by priority (tonnes × relative density^k), CO₂ or residents, and closes a whole street in one click
- `dynacity stair-check --corridor --network --terrain [--beirut001 --fine-ground] --output [--page --corridor-buffer-m --max-gap-m --min-rise-m --ratio --no-corridor-walkway --no-corridor-joins]` — StairWhere step 1 (`stairs.py`, `docs/stairwhere-corridor-check.md`): close-but-far pairs of a street node and a pedestrian-only node (the rail-bed line counts as a planned walkway, joined where it crosses a way) on the merged ground, each tested for what fits its plan length (level path, 1:12 ramp, stair, stair with turns, too steep, blocked by a Beirut 001 outline); ends on ground steeper than 20% are flagged height-uncertain. `--fine-ground` takes a grid from `dynacity fine-ground --raster --corridor --output [--cell-m --margin-m --z-offset-m]` (`terrain.ground_from_raster`: a bare-earth GeoTIFF, e.g. the drone survey's 25 cm sea-level ground, averaged to 1 m at full resolution) and uses it where it covers, over the 10 m merge (`terrain.overlay_fine_ground`). `--page` writes a local HTML page (relief and contours, corridor long profile with the across-line range, cross-sections); keep it local, it carries Beirut 001 ground
- `dynacity train --panel --output` — runs `temporal_benchmark`, writes the selected `ModelBundle` + a sibling `.metrics.json`
- `dynacity compile-scenario --snapshot --text|--text-file --output [--request-output] [--provider anthropic|gemini --llm-model]` — planner prose → LLM draft → deterministic check (`scenario_compiler.check_draft`) → `ScenarioSpec`; providers in `providers.py` (`llm` extra + `ANTHROPIC_API_KEY`, or `gemini` extra + `GEMINI_API_KEY`)
- `dynacity freeze-evidence --registry --as-of --output` — curated source registry → content-hashed `evidence.EvidenceBundle`; `compile-scenario --evidence` lets levers cite it
- `dynacity forecast --model --request --output`
- `dynacity plan --model --request --output` — `planning.plan`: backcast (least-intensive lever combination meeting KPI targets) + Pareto front, by enumerating/sampling lever settings through `ForecastEngine`
- `dynacity export-viewer --bbed --snapshot [--forecast] --output` — self-contained deck.gl 3D page (`viewer.py` + `viewer_template.html`)
- `dynacity serve --model [--snapshot --bbed --forecast --evidence --terrain --traffic --beirut001 --facilities --corridor] [--host --port]` — FastAPI app via uvicorn; with `--snapshot --bbed` it also serves the live 3D viewer at `/`, `/v1/viewer/scenario`, `/v1/viewer/ask`, and with `--traffic` `/v1/viewer/traffic` (road impact of hand-placed closures/crashes at an hour, no forecast); `--corridor <line.geojson>` (`corridor.py`) cuts every input to a buffer around one corridor, currently Al Masar al Akhdar along the old railway (`docs/green-corridor.md`); with `--traffic` it also serves `/planner`, a simple 2D street-planning page (`planner.py` + `planner_template.html`) that closes, narrows or slows streets and runs the paired SUMO comparison; the viewer's **2D** rail button opens it in place, flattening the 3D camera and buildings into the planner at the same centre and zoom (`viewer_plan2d.js`, `docs/web-street-planning.md`)

## Private data boundary

Raw LAS/COPC files, BBED downloads, features, trained models, and forecast artifacts are gitignored (`data/`, `artifacts/`, `models/`, `*.las`, `*.copc.laz`, `*.joblib`, …) and must live outside the repo:
```powershell
$env:DYNACITY_DATA_ROOT='C:\private\dynacity-data'
$env:DYNACITY_ARTIFACT_ROOT='C:\private\dynacity-artifacts'
```
`config.Settings.validate_private_roots` enforces these roots are not inside the repository. Only fields in `bbed.BBED_FIELDS` are ever fetched (no names/contacts/owner info); BBED outputs retain ODbL attribution metadata.

## Architecture

Data flow: allowlisted BBED snapshot → canonical temporal panel → temporal benchmark → selected transition model → stochastic state rollouts → KPI distributions. Optional point-cloud path runs alongside: LAS header validation → explicit `EPSG:32636` assignment (LAS headers don't embed a CRS; this was established externally via BBED alignment) → COPC conversion → BBED polygon join → morphology table → 2022→2024-only model ablation. The point clouds are photogrammetric (Agisoft Metashape, exported to `.las` via PDAL) rather than laser-scanned LiDAR — confirmed by constant-zero intensity and single-return points in the source files — but the `lidar_*` naming in code/CLI is kept for continuity with the existing panel/API contract. They were acquired after the 2020 port blast, so this modality is forbidden in 2018→2022 training rows — enforced by `panel.assert_no_temporal_leakage`.

**Core model**: buildings move between 8 canonical states (`status.CanonicalState`, mapped from raw BBED labels via `canonicalize_status`) as a discrete-time transition model. `engine.ForecastEngine` repeatedly applies the one-step transition model and Monte Carlo-samples (`uncertainty.py`) to produce p05/p50/p95 KPI bands (`kpis.py`) over 2/4/6-year horizons — uncertainty compounds with each additional step.

**Time-forward validation is load-bearing, not incidental** — it's the repo's stated engineering contribution. `panel.PanelBuilder` builds three intervals: `(2018, 2022)` and `(2022, 2024)` for modeling, plus `(2018, 2024)` as a descriptive-only interval (summarized via `transitions.summarize_interval`, exposed through `summarize-transitions`). `models.temporal_benchmark` filters by *both* `start_year` and `target_year` so the descriptive interval can never leak into train/test. Model selection is a gate: the learned histogram-gradient-boosting candidate replaces the no-change/Markov baselines only if it beats both on macro-F1 *and* multiclass Brier score; otherwise the strongest baseline ships and the negative result is retained rather than hidden. `graph.py` holds an optional, torch-gated GraphSAGE research candidate (install via the `graph` extra) that is not currently wired into `temporal_benchmark`'s candidate set.

**Shared contracts** (`contracts.py`, pydantic models with `extra="forbid"`) are the JSON schema used identically by the CLI, `ForecastEngine`, and the FastAPI `service.py`: `ForecastRequest` (a `UrbanStateSnapshot` + `ScenarioSpec` with `TransitionAdjustment` interventions) in, `ForecastResult` (first-step transitions + KPI bands + `out_of_distribution_score` + warnings) out. Scenario interventions shift target-state log-odds for explicit objects/states and require an `effect_source` + `confidence_grade`; this is sensitivity analysis, not a causal estimator — `ForecastResult.evidence_level` distinguishes `empirical_bau` from `assumption_based_scenario` accordingly.

**Object identity**: each object gets a composite ID from `BULBuildingID` + ArcGIS `OBJECTID` (`bbed.resolved_object_ids`), preserving duplicate building IDs and keeping point-cloud features joinable to BBED subsets extracted from a spatial bounding box.

**Scenario front end** (all optional, all downstream of the engine): `scenario_compiler.py` has an LLM draft a `ScenarioDraft` that deterministic code checks and resolves (scope, effect size from `EFFECT_STRENGTH_LOG_ODDS`, provenance quoted/cited/unsourced) — the model never sets numbers or scope. `evidence.py` freezes citable sources. `planning.py` searches lever combinations for backcasts and Pareto fronts. `traffic.py` keeps a separate street network (OSM roads with lanes + Tari'ak 2015–2019 hourly speeds + CDR 2016–17 AM/PM peak counts per road class, scaled by lanes + OSM bus routes) that hand-placed and typed closures/crashes close or slow (uncalibrated rules); it samples routed trips before and after and loads the detours by incremental assignment with a BPR curve; it never feeds the transition model, and the page only gets per-road aggregates. `viewer.py` renders the 3D page; it must never embed per-object `features`. Only aggregate allowlisted BBED attributes are sent to the LLM.

Full design detail (status taxonomy table, evaluation gate, KPI list, known limitations) lives in `docs/forecasting-engine.md`.


## Typography preference

Never use Courier New, Courier, or the typewriter-style monospaced label treatment shown in Life Dashboard for this user’s repositories. Use clean proportional sans-serif fonts for UI labels, metadata and navigation. Do not reintroduce this look when creating or restyling a repository unless the user explicitly changes this preference.

This user preference takes precedence over older typography guidance in this repository.
