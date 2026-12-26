"""FastAPI boundary for the forecasting engine.

A thin adapter, intentionally. All validation lives in `contracts.py` and all
behaviour in `engine.py`, so the HTTP surface and the CLI cannot drift apart —
the same request JSON produces the same result either way.

`create_app` takes an already-loaded engine rather than a model path so the
model is loaded once at startup, not per request, and so tests can inject an
engine without touching disk.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import gzip
import hashlib
from importlib.resources import files
import json
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import Message, Receive, Scope, Send

from .contracts import EvidenceLevel, ForecastRequest, ForecastResult, UrbanStateSnapshot
from .comparison import compare_forecast
from .engine import ForecastEngine
from .evidence import EvidenceBundle, verify_bundle
from .kpis import DEFAULT_KPIS
from .limits import RequestBudget
from .map_query import ask_map
from .planning import PlanningRequest, PlanningResult, plan
from .providers import DraftProvider, resolve_provider
from .scenario_compiler import CompilationResult, compile_scenario
from .terrain import GroundModel
from .terrain_viewer import TileCache, ViewerTerrain
from .traffic import TrafficModel, road_events, traffic_impact
from .viewer import forecast_summary


class ScenarioCompileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot: UrbanStateSnapshot
    text: str = Field(min_length=1, max_length=4000)
    evidence: EvidenceBundle | None = None


class ViewerScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    # Hour of day (Beirut time) the road impact is measured at.
    hour: int = Field(default=8, ge=0, le=23)


# Road segments one request may close by hand or by prose (a long street is
# 50-100 segments; the Beirut network has about 11,000).
MAX_CLOSED_ROADS = 1000


class PlannerContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Road indices from /v1/planner/roads: the streets selected or changed.
    roads: list[int] = Field(default_factory=list, max_length=5000)


class ViewerTrafficRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Road indices closed by hand, and crash sites, from the page's road list.
    closed: list[int] = Field(default_factory=list, max_length=MAX_CLOSED_ROADS)
    crashes: list[int] = Field(default_factory=list, max_length=20)
    hour: int = Field(default=8, ge=0, le=23)


class ViewerAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=1000)


_GZIP_MIN_SIZE = 1024


@dataclass(frozen=True)
class _Precompressed:
    raw: bytes
    gzipped: bytes | None
    media_type: str
    headers: dict[str, str]


_PEOPLE_MESHES_CACHE: _Precompressed | None = None


def _precompress(
    raw: bytes,
    *,
    media_type: str,
    headers: dict[str, str] | None = None,
) -> _Precompressed:
    gzipped = gzip.compress(raw, compresslevel=6) if len(raw) >= _GZIP_MIN_SIZE else None
    return _Precompressed(
        raw=raw,
        gzipped=gzipped,
        media_type=media_type,
        headers=dict(headers or {}),
    )


def _precompress_json(
    payload: Any,
    *,
    headers: dict[str, str] | None = None,
) -> _Precompressed:
    raw = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        indent=None,
        separators=(",", ":"),
    ).encode("utf-8")
    return _precompress(raw, media_type="application/json", headers=headers)


def _accepts_gzip(headers: Headers) -> bool:
    header = headers.get("accept-encoding", "")
    for part in header.split(","):
        token, *params = (piece.strip().lower() for piece in part.split(";"))
        if token == "gzip":
            for param in params:
                if param.startswith("q="):
                    try:
                        if float(param[2:]) == 0.0:
                            return False
                    except ValueError:
                        pass
            return True
    return False


# Binary or already compressed: gzip costs seconds on a point cloud, on the event
# loop, and saves little or nothing.
_NO_GZIP_TYPES = frozenset({
    "application/gzip", "application/octet-stream", "application/pdf", "application/zip",
    "font/woff", "font/woff2", "text/event-stream",
})


def _skips_gzip(content_type: str) -> bool:
    media_type = content_type.partition(";")[0].strip().lower()
    return media_type in _NO_GZIP_TYPES or (
        media_type.startswith(("image/", "audio/", "video/")) and media_type != "image/svg+xml"
    )


class SelectiveGZipMiddleware:
    """Starlette's GZipMiddleware, for text responses to clients that accept gzip.

    Starlette's own looks for the word "gzip" in Accept-Encoding, so it also
    compresses for `gzip;q=0`, and it compresses every media type. The choice
    needs the response's type, so it is made when the response starts: the
    headers go through Starlette's responder, or straight out.
    """

    def __init__(self, app: Any, minimum_size: int = 500, compresslevel: int = 9) -> None:
        self.app = app
        self.minimum_size = minimum_size
        self.compresslevel = compresslevel

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        skip = False

        async def send_out(message: Message) -> None:
            # Routes that negotiate gzip themselves already name Accept-Encoding.
            if message["type"] == "http.response.start":
                headers = MutableHeaders(raw=message["headers"])
                names = [name.strip() for line in headers.getlist("vary") for name in line.split(",")]
                if names:
                    headers["Vary"] = ", ".join({name.lower(): name for name in names if name}.values())
            await send(message)

        async def app(scope: Scope, receive: Receive, compressed_send: Send) -> None:
            async def choose(message: Message) -> None:
                nonlocal skip
                if message["type"] == "http.response.start":
                    skip = _skips_gzip(Headers(raw=message["headers"]).get("content-type", ""))
                await (send_out if skip else compressed_send)(message)

            await self.app(scope, receive, choose)

        if not _accepts_gzip(Headers(scope=scope)):
            # Starlette then only adds `Vary`, so caches keep the two versions apart.
            scope = {**scope, "headers": [h for h in scope["headers"] if h[0].lower() != b"accept-encoding"]}
        await GZipMiddleware(app, self.minimum_size, self.compresslevel)(scope, receive, send_out)


def _serve_precompressed(request: Request, payload: _Precompressed) -> Response:
    headers = dict(payload.headers)
    headers["Vary"] = "Accept-Encoding"
    if payload.gzipped is not None and _accepts_gzip(request.headers):
        headers["Content-Encoding"] = "gzip"
        return Response(content=payload.gzipped, media_type=payload.media_type, headers=headers)
    return Response(content=payload.raw, media_type=payload.media_type, headers=headers)


def _people_meshes_payload() -> _Precompressed | None:
    global _PEOPLE_MESHES_CACHE
    if _PEOPLE_MESHES_CACHE is None:
        asset = files("dynacity").joinpath("assets/people/meshes.json")
        if not asset.is_file():
            return None
        _PEOPLE_MESHES_CACHE = _precompress(
            asset.read_bytes(),
            media_type="application/json",
            headers={"Cache-Control": "public, max-age=86400"},
        )
    return _PEOPLE_MESHES_CACHE


def _baseline_scope(snapshot_id: str, data_version: str, object_ids: Sequence[str]) -> tuple[str, str, int, str]:
    """Which city a baseline describes: snapshot, data version, and its buildings in order."""

    digest = hashlib.sha256(json.dumps(list(object_ids)).encode("utf-8")).hexdigest()
    return snapshot_id, data_version, len(object_ids), digest


def _baseline_key(horizon_years: int, draws: int, seed: int, kpis: Sequence[str], scope: tuple) -> tuple:
    return horizon_years, draws, seed, tuple(sorted(set(kpis))), scope


def _startup_baseline_key(forecast: ForecastResult) -> tuple | None:
    """The key a saved forecast answers, read from the forecast itself; None if it cannot be told."""

    if (
        forecast.evidence_level != EvidenceLevel.EMPIRICAL_BAU
        or forecast.monte_carlo_draws is None
        or forecast.monte_carlo_seed is None
        or not forecast.kpis
    ):
        return None
    horizon = max(item.year_offset for item in forecast.kpis)
    kpis = {item.kpi for item in forecast.kpis}
    # Every KPI at every two-year step, or a comparison would miss a band.
    if {(k.year_offset, k.kpi) for k in forecast.kpis} != {(y, k) for y in range(2, horizon + 1, 2) for k in kpis}:
        return None
    return _baseline_key(
        horizon, forecast.monte_carlo_draws, forecast.monte_carlo_seed, tuple(kpis),
        _baseline_scope(
            forecast.baseline_snapshot_id, forecast.data_version,
            [item.object_id for item in forecast.first_step_transitions],
        ),
    )


def create_app(
    engine: ForecastEngine,
    scenario_client: Any | None = None,
    *,
    scenario_provider: DraftProvider | None = None,
    viewer_html: str | None = None,
    viewer_snapshot: UrbanStateSnapshot | None = None,
    evidence: EvidenceBundle | None = None,
    viewer_draws: int = 300,
    viewer_forecast: ForecastResult | None = None,
    viewer_ground: GroundModel | None = None,
    viewer_terrain: ViewerTerrain | None = None,
    llm_budget: RequestBudget | None = None,
    viewer_traffic: TrafficModel | None = None,
    point_cloud: Any | None = None,
    beirut001: dict | None = None,
    planner_context: Any | None = None,
    planner_trees: dict | None = None,
    clustering: dict | None = None,
    poverty: dict | None = None,
) -> FastAPI:
    def spend_llm_call() -> None:
        # Checked before any model call; a refused request costs nothing.
        refused = llm_budget.take() if llm_budget is not None else None
        if refused:
            raise HTTPException(status_code=429, detail=refused)

    def provider() -> DraftProvider | None:
        # Resolved per request when none was injected, so a key added after
        # startup is picked up; a missing SDK or key becomes a clear 503.
        if scenario_provider is not None or scenario_client is not None:
            return scenario_provider
        try:
            return resolve_provider()
        except Exception as exc:  # SDKs raise different types for a missing key
            raise HTTPException(
                status_code=503,
                detail=f"no language-model provider configured ({exc}); set GEMINI_API_KEY or ANTHROPIC_API_KEY",
            ) from exc

    def roads_after(hour: int, closed: Sequence[int] = (), crashes: Sequence[int] = ()) -> dict | None:
        # What hand-placed or typed closures and crashes do to the street
        # network; None without a traffic model or with nothing on the roads.
        if viewer_traffic is None or not (closed or crashes):
            return None
        disruption = road_events(viewer_traffic, closed=closed, crashes=crashes)
        # Three trip samples, so the page can show the sampling range (~1 s).
        return traffic_impact(viewer_traffic, disruption, hour=hour, samples=3)

    def road_event_sites(events: list) -> tuple[list[int], list[int]]:
        # A closure shuts every segment of the named street; a crash sits on
        # its busiest segment (most probe readings), since prose names a
        # street, not a spot on it.
        closed: list[int] = []
        crashes: list[int] = []
        for event in events:
            if event.kind == "closure":
                closed.extend(r for r in event.roads if r not in closed)
            elif event.roads and viewer_traffic is not None:
                busiest = max(event.roads, key=lambda r: int(viewer_traffic.readings[r]))
                if busiest not in crashes:
                    crashes.append(busiest)
        return closed[:MAX_CLOSED_ROADS], crashes[:20]

    app = FastAPI(
        title="DynaCITY Urban-Form Forecasting",
        version="0.1.0",
        description=(
            "Probabilistic Beirut urban-state forecasts. Intervention scenarios are "
            "assumption-based and are not causal recommendations."
        ),
    )
    app.add_middleware(SelectiveGZipMiddleware, minimum_size=_GZIP_MIN_SIZE, compresslevel=6)

    # Pre-serialize and pre-gzip immutable multi-MB responses once at startup so
    # repeated loads do zero per-request JSON serialization or compression CPU.
    beirut001_cached = (
        _precompress_json(beirut001, headers={"Cache-Control": "private, no-store"})
        if beirut001 is not None
        else None
    )
    viewer_html_cached = (
        _precompress(viewer_html.encode("utf-8"), media_type="text/html; charset=utf-8")
        if viewer_html is not None
        else None
    )

    # Business-as-usual baselines, keyed by everything they depend on and kept
    # with the model that made them. The startup forecast counts as one only if
    # its own record (seed, draws, KPIs, data version, buildings) says so.
    bau_cache: dict[tuple, tuple[Any, ForecastResult]] = {}

    def baseline_key(request: ForecastRequest) -> tuple:
        snapshot = request.snapshot
        return _baseline_key(
            request.scenario.horizon_years, request.draws, request.seed,
            request.scenario.requested_kpis or DEFAULT_KPIS,
            _baseline_scope(snapshot.snapshot_id, snapshot.data_version, [o.object_id for o in snapshot.objects]),
        )

    if viewer_forecast is not None and viewer_forecast.model_version == engine.bundle.model_version:
        startup_key = _startup_baseline_key(viewer_forecast)
        if startup_key is not None:
            bau_cache[startup_key] = (engine.bundle.forecaster, viewer_forecast)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "model_version": engine.bundle.model_version}

    # Exposes the bundle's provenance — versions, training intervals, and the
    # benchmark metrics of the model that shipped. Published deliberately: a
    # consumer should be able to see how the model scored, including when the
    # learned candidate lost the gate and a baseline is serving.
    @app.get("/v1/models")
    def model_metadata() -> dict:
        return {
            "model_version": engine.bundle.model_version,
            "data_version": engine.bundle.data_version,
            "trained_at": engine.bundle.trained_at,
            "metrics": engine.bundle.metrics,
            "training_intervals": engine.bundle.training_intervals,
        }

    @app.post("/v1/forecast", response_model=ForecastResult)
    def forecast(request: ForecastRequest) -> ForecastResult:
        # The engine raises ValueError for inputs that parse but are not
        # forecastable (empty snapshot, unsupported KPI). That is a semantic
        # problem with the request, so 422 — matching how pydantic already
        # reports schema violations — rather than a 500.
        try:
            return engine.forecast(request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/v1/forecast/compare")
    def forecast_compare(request: ForecastRequest) -> dict:
        try:
            return compare_forecast(engine, request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Searches lever combinations for the Pareto front and the backcast. Work
    # scales with evaluations × draws × objects, bounded by PlanningRequest.
    @app.post("/v1/plan", response_model=PlanningResult)
    def plan_endpoint(request: PlanningRequest) -> PlanningResult:
        try:
            return plan(engine, request)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Compiles planner prose into a ScenarioSpec but never runs it: the caller
    # reviews the returned attempts and issues, then posts the scenario to
    # /v1/forecast. A rejected compile is still a 200 with `scenario: null`,
    # because the audit trail is the useful response.
    @app.post("/v1/scenarios/compile")
    def compile_endpoint(request: ScenarioCompileRequest) -> dict:
        if request.evidence is not None and not verify_bundle(request.evidence):
            raise HTTPException(status_code=422, detail="evidence bundle does not match its content hash")
        spend_llm_call()
        try:
            result: CompilationResult = compile_scenario(
                request.text, request.snapshot, provider=provider(),
                client=scenario_client, evidence=request.evidence,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return result.model_dump(mode="json")

    @app.get("/v1/point-cloud")
    def point_cloud_metadata():
        return {"available": point_cloud is not None,
                "metadata": point_cloud.metadata if point_cloud is not None else None}

    @app.get("/v1/point-cloud/{buffer}")
    def point_cloud_buffer(buffer: str):
        if point_cloud is None or buffer not in {"positions", "colors"}:
            raise HTTPException(status_code=404, detail="Point-cloud buffer unavailable")
        return Response(content=getattr(point_cloud, buffer), media_type="application/octet-stream",
                        headers={"Cache-Control": "private, no-store"})

    # Beirut 001 buildings from a pack (`beirut001_pack.viewer_payload`); the
    # source names no licence, so it is served privately and never cached.
    @app.get("/v1/beirut001")
    def beirut001_status():
        return {"available": beirut001 is not None}

    @app.get("/v1/beirut001/buildings")
    def beirut001_buildings(request: Request) -> Response:
        if beirut001_cached is None:
            raise HTTPException(status_code=404, detail="No Beirut 001 pack loaded")
        return _serve_precompressed(request, beirut001_cached)

    # The Clusters lens (`clustering.viewer_layers`), fetched when the lens is
    # first opened so the page itself stays light.
    @app.get("/v1/viewer/clustering")
    def clustering_layers():
        if clustering is None:
            raise HTTPException(status_code=404, detail="No clustering outputs loaded (serve --clustering)")
        return JSONResponse(clustering, headers={"Cache-Control": "no-cache"})

    # UN-Habitat's 2020 poverty zones: humanitarian use only, so private and never cached.
    @app.get("/v1/viewer/clustering/poverty")
    def clustering_poverty():
        if poverty is None:
            raise HTTPException(status_code=404, detail="No poverty zones loaded (serve --poverty)")
        return JSONResponse(poverty, headers={"Cache-Control": "private, no-store"})

    # Viewer mode: the 3D page is served from the same origin as the API, and
    # scenarios run against the snapshot held here. The browser only ever sends
    # prose, so per-object features never round-trip through the page.
    if viewer_terrain is not None:
        tiles = TileCache(viewer_terrain)
        grid = viewer_terrain.to_bytes()

        # The page's ground sampler and MapLibre's relief read the same grid.
        @app.get("/v1/viewer/terrain.bin", include_in_schema=False)
        def terrain_grid() -> Response:
            return Response(grid, media_type="application/octet-stream", headers={
                "Content-Encoding": "gzip", "Cache-Control": "no-cache"})

        @app.get("/v1/viewer/terrain/{z}/{x}/{y}.png", include_in_schema=False)
        def terrain_tile(z: int, x: int, y: int) -> Response:
            if not 0 <= z <= 20 or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
                raise HTTPException(status_code=404, detail="no such tile")
            return Response(tiles.get(z, x, y), media_type="image/png", headers={"Cache-Control": "no-cache"})

    if viewer_html_cached is not None:
        @app.get("/", response_class=HTMLResponse, include_in_schema=False)
        def viewer_page(request: Request) -> Response:
            return _serve_precompressed(request, viewer_html_cached)

        @app.get("/v1/viewer/assets/people-meshes.json", include_in_schema=False)
        def viewer_people_meshes(request: Request) -> Response:
            asset = _people_meshes_payload()
            if asset is None:
                raise HTTPException(status_code=404, detail="Pedestrian meshes unavailable")
            return _serve_precompressed(request, asset)

    if viewer_snapshot is not None:
        @app.post("/v1/viewer/scenario")
        def viewer_scenario(request: ViewerScenarioRequest) -> dict:
            spend_llm_call()
            try:
                compilation = compile_scenario(
                    request.text, viewer_snapshot, provider=provider(),
                    client=scenario_client, evidence=evidence,
                    road_names=viewer_traffic.name if viewer_traffic is not None else None,
                )
            except RuntimeError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            forecast = None
            baseline = None
            comparison = None
            traffic = None
            if compilation.scenario is not None:
                forecast_req = ForecastRequest(
                    snapshot=viewer_snapshot, scenario=compilation.scenario, draws=viewer_draws
                )
                bau_key = baseline_key(forecast_req)
                forecaster = engine.bundle.forecaster
                made_by, cached_baseline = bau_cache.get(bau_key, (None, None))
                if made_by is not forecaster:
                    cached_baseline = None
                try:
                    compared = compare_forecast(engine, forecast_req, baseline=cached_baseline)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                if cached_baseline is None and engine.bundle.forecaster is forecaster:
                    bau_cache[bau_key] = (forecaster, compared["baseline"])
                forecast = forecast_summary(compared["forecast"])
                baseline = forecast_summary(compared["baseline"])
                comparison = compared["comparison"]
                closed, crashes = road_event_sites(compilation.road_events)
                traffic = roads_after(request.hour, closed, crashes)
            else:
                closed, crashes = [], []
            return {
                "compilation": compilation.model_dump(mode="json"), "forecast": forecast,
                "baseline": baseline, "comparison": comparison,
                "traffic": traffic,
                # Road indices the typed closures and crashes landed on, for the page's road tools.
                "road_events": {"closed": closed, "crashes": crashes},
            }

    # Road impact alone, without re-running the forecast: for the hour slider,
    # and for closures and crashes placed on the roads by hand.
    if viewer_snapshot is not None and viewer_traffic is not None:
        from .traffic_sumo import install_routes
        install_routes(app, viewer_traffic, viewer_snapshot, viewer_ground)

        # The 2D street-planning table (planner.py), on the same SUMO routes.
        from .planner import planner_page, planner_roads
        planner_cache: dict[str, Any] = {}

        @app.get("/planner", response_class=HTMLResponse, include_in_schema=False)
        def planner() -> HTMLResponse:
            # Revalidate every load, so an edited page is never served from a stale browser cache.
            return HTMLResponse(planner_page(context=planner_context is not None),
                                headers={"Cache-Control": "no-cache"})

        @app.get("/v1/planner/roads")
        def planner_road_list(request: Request) -> Response:
            if "roads" not in planner_cache:
                planner_cache["roads"] = _precompress_json(planner_roads(viewer_traffic))
            return _serve_precompressed(request, planner_cache["roads"])

        # Mapped trees (planner.planner_trees); an empty collection without `serve --landscape`.
        @app.get("/v1/planner/trees")
        def planner_tree_list() -> dict:
            return planner_trees or {"type": "FeatureCollection", "features": []}

        # Optional context layers (WorldPop residents, Overture places): only when `serve`
        # was given their files. Without them neither route exists.
        if planner_context is not None:
            @app.get("/v1/planner/context")
            def planner_context_meta() -> dict:
                if "meta" not in planner_cache:
                    planner_cache["meta"] = planner_context.meta()
                return planner_cache["meta"]

            @app.post("/v1/planner/context/summary")
            def planner_context_summary(request: PlannerContextRequest) -> dict:
                return planner_context.summary(request.roads)

        @app.post("/v1/viewer/traffic")
        def viewer_traffic_impact(request: ViewerTrafficRequest) -> dict:
            try:
                return {"traffic": roads_after(request.hour, request.closed, request.crashes)}
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Questions about the map are answered by code from the snapshot and the
    # business-as-usual forecast; the model only turns the question into a
    # checked query (see map_query). A rejected question is still a 200 with
    # `answer: null`, because the audit trail is the useful response.
    if viewer_snapshot is not None and viewer_forecast is not None:
        @app.post("/v1/viewer/ask")
        def viewer_ask(request: ViewerAskRequest) -> dict:
            spend_llm_call()
            try:
                result = ask_map(request.question, viewer_snapshot, viewer_forecast, provider=provider())
            except RuntimeError as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            return result.model_dump(mode="json")

    return app

