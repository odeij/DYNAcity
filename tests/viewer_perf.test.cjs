// Regression tests for Finding 3 (lazy pedestrian meshes) & Finding 4 (idle rAF & static layer cache).
require('./viewer_ground_helper.cjs');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const html = fs.readFileSync(`${__dirname}/../src/dynacity/viewer_template.html`, 'utf8');
const pedSrc = fs.readFileSync(`${__dirname}/../src/dynacity/viewer_pedestrians.js`, 'utf8');
const camSrc = fs.readFileSync(`${__dirname}/../src/dynacity/viewer_camera.js`, 'utf8');

test('watchShadowFrames schedules zero rAFs while idle and starts/stops on movestart/moveend', () => {
  const listeners = {};
  let moving = false;
  let nextId = 1;
  const scheduled = new Map();
  let cancelled = 0;
  let rendered = 0;
  const button = { attrs: {}, title: '', setAttribute(k, v) { this.attrs[k] = v; } };

  const ctx = vm.createContext({
    location: { hash: '' },
    ui: { shadows: true },
    shadowsOn: () => ctx.ui.shadows,
    map: {
      on(ev, fn) { (listeners[ev] ??= []).push(fn); },
      isMoving: () => moving,
    },
    $: () => button,
    render: () => { rendered++; },
    console: { warn() {} },
    requestAnimationFrame: (fn) => { const id = nextId++; scheduled.set(id, fn); return id; },
    cancelAnimationFrame: (id) => { if (scheduled.delete(id)) cancelled++; },
  });

  const block = html.slice(html.indexOf('let shadowAuto ='), html.indexOf('// Seeded per-key randomness'));
  vm.runInContext(block, ctx);
  ctx.watchShadowFrames();

  // Idle at startup: zero rAF callbacks queued.
  assert.equal(scheduled.size, 0, 'no rAF queued when map is idle');

  // When shadows are disabled, movestart queues zero rAFs.
  ctx.ui.shadows = false;
  moving = true;
  listeners.movestart.forEach(fn => fn());
  assert.equal(scheduled.size, 0, 'no rAF queued when shadows are off');
  moving = false;
  listeners.moveend.forEach(fn => fn());

  // With shadows enabled, movestart starts watching and moveend cancels cleanly.
  ctx.ui.shadows = true;
  moving = true;
  listeners.movestart.forEach(fn => fn());
  assert.equal(scheduled.size, 1, 'rAF starts on movestart');
  moving = false;
  listeners.moveend.forEach(fn => fn());
  assert.equal(scheduled.size, 0, 'rAF cancelled on moveend');
  assert.equal(cancelled, 1);

  // 45 slow frames (>50 ms gap) while moving still switch shadows off and stop watching.
  moving = true;
  listeners.movestart.forEach(fn => fn());
  let now = 1000;
  for (let i = 0; i < 47 && scheduled.size > 0; i++) {
    const [id, fn] = [...scheduled.entries()][0];
    scheduled.delete(id);
    now += 80;
    fn(now);
  }
  assert.equal(ctx.ui.shadows, false, 'slow moving frames switch shadows off');
  assert.equal(button.attrs['aria-pressed'], 'false');
  assert.equal(rendered, 1);
  assert.equal(scheduled.size, 0, 'rAF stopped after turning shadows off');
});

test('drawFx caches static overlay layer groups and only rebuilds moving layers on animation frames', () => {
  const counts = {
    layers: 0, street: 0, intersection: 0, planning: 0,
    mobility: 0, osmPlace: 0, facility: 0, cluster: 0,
    cars: 0, ped: 0, setProps: 0,
  };
  let now = 1000;
  const state = { zoom: 17, pitch: 45, bearing: 0, centre: [35.5, 33.9] };
  const frameA = { time_s: 1, signals: [['1', 0, 35.5, 33.9, 'r', false]] };
  const frameB = { time_s: 2, signals: [['1', 0, 35.5, 33.9, 'G', false]] };
  let lastLayers = null;

  const ctx = vm.createContext({
    DATA: { buildings: [] },
    beirutOverlay: { active: false },
    ui: { traffic: true, showSignals: true },
    plan2d: { hidden: false },
    plan2dFlatten: (arr) => arr,
    trafficFrames: [frameA],
    deckgl: { setProps: (p) => { counts.setProps++; lastLayers = p.layers; } },
    map: {
      getZoom: () => state.zoom,
      getPitch: () => state.pitch,
      getBearing: () => state.bearing,
      getCenter: () => ({ toArray: () => state.centre }),
      getCanvas: () => ({ clientHeight: 600 }),
    },
    matchMedia: () => ({ matches: false }),
    performance: { now: () => now },
    applyNight: () => {},
    renderGranitePanel: () => {},
    layers: () => { counts.layers++; return ['base']; },
    streetDetailLayers: () => { counts.street++; return ['street']; },
    intersectionDetailLayers: () => { counts.intersection++; return ['intersection']; },
    planningLayers: () => { counts.planning++; return ['planning']; },
    carLayers: () => { counts.cars++; return ['cars']; },
    pedestrianLayers: () => { counts.ped++; return ['ped']; },
    mobilityLayers: () => { counts.mobility++; return ['mobility']; },
    osmPlaceLayers: () => { counts.osmPlace++; return ['osm']; },
    facilityLayers: () => { counts.facility++; return ['facility']; },
    clusterLayers: () => { counts.cluster++; return ['cluster']; },
    osmContextEntries: () => [],
    elevation: (b) => b.h,
    ringBox: () => [0, 0, 0, 0],
    cellKeys: () => ['cell'],
    requestAnimationFrame: () => 1,
    cancelAnimationFrame: () => {},
  });

  vm.runInContext(camSrc, ctx);
  const fxBlock = html.slice(
    html.indexOf('let baseLayers = []'),
    html.indexOf('const ON_TOP =')
  ) + '\n' + html.slice(
    html.indexOf('function rebuildStaticLayers()'),
    html.indexOf('function animate()')
  );
  vm.runInContext(fxBlock, ctx);

  // Initial render builds every group once and preserves exact layer ordering.
  ctx.render();
  assert.deepEqual(
    Array.from(lastLayers),
    ['base', 'street', 'intersection', 'planning', 'cars', 'ped', 'mobility', 'osm', 'facility', 'cluster']
  );
  assert.equal(counts.street, 1);
  assert.equal(counts.osmPlace, 1);

  // 10 animation frames with steady camera & unchanged signal frame:
  // ONLY cars and pedestrians rebuild; all 7 static groups stay at count 1!
  for (let i = 0; i < 10; i++) {
    now += 16;
    ctx.drawFx();
  }
  assert.equal(counts.cars, 11);
  assert.equal(counts.ped, 11);
  assert.equal(counts.layers, 1);
  assert.equal(counts.street, 1);
  assert.equal(counts.intersection, 1);
  assert.equal(counts.planning, 1);
  assert.equal(counts.mobility, 1);
  assert.equal(counts.osmPlace, 1);
  assert.equal(counts.facility, 1);
  assert.equal(counts.cluster, 1);

  // When SUMO advances trafficFrames[0], ONLY the two groups that read it refresh (not osmPlace/facility/cluster).
  ctx.trafficFrames[0] = frameB;
  now += 16;
  ctx.drawFx();
  assert.equal(counts.mobility, 2);
  assert.equal(counts.intersection, 2);
  assert.equal(counts.street, 1);
  assert.equal(counts.planning, 1);
  assert.equal(counts.osmPlace, 1);

  // Junction paint follows the frame's lanes even with the lights hidden, and a steady frame rebuilds nothing.
  ctx.ui.showSignals = false;
  ctx.trafficFrames[0] = { time_s: 3, signals: [] };
  for (let i = 0; i < 5; i++) { now += 16; ctx.drawFx(); }
  assert.equal(counts.intersection, 3);
  assert.equal(counts.street, 1);
  assert.deepEqual(
    Array.from(lastLayers),
    ['base', 'street', 'intersection', 'planning', 'cars', 'ped', 'mobility', 'osm', 'facility', 'cluster']
  );

  // When camera moves past the 90 ms throttle, baseLayers + static overlays refresh together.
  state.zoom = 18.5;
  now += 100;
  ctx.drawFx();
  assert.equal(counts.layers, 2);
  assert.equal(counts.street, 2);
  assert.equal(counts.osmPlace, 2);
  assert.equal(counts.facility, 2);
  assert.equal(counts.cluster, 2);
});

function peopleFixture(respond) {
  class Layer { constructor(p) { Object.assign(this, p); } }
  const tri = Buffer.from(new Int16Array([0, 0, 0, 100, 0, 0, 0, 100, 1000]).buffer).toString('base64');
  const meshPayload = {
    frames_per_cycle: 1,
    cycle_s: 1,
    people: [{ name: 'p', sex: 'f', vertices: 3, colors: Buffer.from([200, 150, 100, 200, 150, 100, 200, 150, 100]).toString('base64'), frames: [tri] }],
  };
  const fetched = [], warnings = [];
  const counts = { renders: 0 };
  const ctx = vm.createContext({
    IMPORTED_PEOPLE: null,
    DATA: {
      api: true,
      traffic: { roads: [{ name: 'St', cls: 'secondary', width_m: 12, lanes: 2, path: [[35.5, 33.9], [35.501, 33.9]], speed: Array(24).fill(40) }] },
      pedestrians: { segments: [{ path: [[35.5, 33.9, 0], [35.501, 33.9, 0]], people: 2, offset_m: 5, ped_per_hour_pm: 100, road_index: 0 }] },
    },
    ui: { traffic: false, roadTool: null, closedRoads: new Set(), crashes: new Set(), crashSites: new Map(), planning: new Map(), selectedRoad: null, planSearch: '' },
    calm: { matches: false },
    roadHeightAt: () => 0,
    metresBetween: (a, b) => Math.hypot((a[0] - b[0]) * 92500, (a[1] - b[1]) * 111320),
    deck: { PathLayer: Layer, SimpleMeshLayer: Layer, ScatterplotLayer: Layer },
    mesh: () => ({}),
    MATERIAL: {},
    trafficView: () => null,
    $: () => null,
    render: () => { counts.renders++; },
    animate: () => {},
    renderTraffic: () => {},
    prepareCars: () => {},
    requestTraffic: () => {},
    esc: (x) => String(x),
    isDark: () => false,
    nightLevel: () => 0,
    closeTrafficSession: () => {},
    focusRoads: () => {},
    SOFT: {},
    ON_TOP: {},
    offsetRoadPath: (p) => p,
    atob: (s) => Buffer.from(s, 'base64').toString('binary'),
    console: { warn: (...a) => warnings.push(a) },
    fetch: async (url) => {
      fetched.push(url);
      return respond(fetched.length, meshPayload);
    },
  });
  vm.runInContext(pedSrc, ctx);
  return { ctx, fetched, warnings, counts, run: (code) => vm.runInContext(code, ctx) };
}

test('setPeople lazy-fetches pedestrian meshes once in serve mode (api=true) when IMPORTED_PEOPLE is null', async () => {
  const { ctx, fetched, counts } = peopleFixture((_, payload) => ({ ok: true, json: async () => payload }));

  assert.equal(vm.runInContext('peopleModels()', ctx), null);
  assert.equal(fetched.length, 0);

  // First click turns people on and fetches /v1/viewer/assets/people-meshes.json.
  ctx.setPeople(true);
  assert.deepEqual(fetched, ['/v1/viewer/assets/people-meshes.json']);
  await new Promise((r) => setImmediate(r));
  assert.equal(vm.runInContext('peopleModels().people.length', ctx), 1);
  assert.ok(counts.renders >= 2, 're-renders once meshes arrive');

  // Turning off and back on does not re-fetch.
  ctx.setPeople(false);
  ctx.setPeople(true);
  assert.equal(fetched.length, 1);
});

test('an HTTP error loading the meshes is reported and retried on the next toggle', async () => {
  const { ctx, fetched, warnings, run } = peopleFixture((call, payload) => (call === 1
    ? { ok: false, status: 503, json: async () => ({ detail: 'busy' }) }
    : { ok: true, status: 200, json: async () => payload }));
  ctx.setPeople(true);
  await new Promise((r) => setImmediate(r));
  assert.equal(run('peopleModels()'), null);
  assert.equal(warnings.length, 1);
  assert.match(String(warnings[0][1]), /HTTP 503/);
  ctx.setPeople(false);
  ctx.setPeople(true);
  await new Promise((r) => setImmediate(r));
  assert.equal(fetched.length, 2);
  assert.equal(run('peopleModels().people.length'), 1);
});

test('the fallback walkers and PeopleLayer never share a deck.gl layer id', async () => {
  // deck.gl moves state between layers of consecutive renders that have the same id, whatever their class.
  const { ctx, run } = peopleFixture((_, payload) => ({ ok: true, json: async () => payload }));
  const walkers = () => run('pedestrianLayers(0)').filter((l) => /^pedestrian-walkers/.test(l.id));
  ctx.setPeople(true);
  const fallback = walkers();
  await new Promise((r) => setImmediate(r));
  const people = walkers();
  assert.equal(fallback.length, 1);
  assert.equal(people.length, 1);
  assert.equal(run('PeopleLayer').prototype.isPrototypeOf(fallback[0]), false);
  assert.equal(run('PeopleLayer').prototype.isPrototypeOf(people[0]), true);
  assert.equal(fallback[0].id, 'pedestrian-walkers-fallback');
  assert.notEqual(fallback[0].id, people[0].id);
});
