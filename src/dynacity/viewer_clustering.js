/* Clusters lens: unsupervised clustering for planning (clustering.py, docs/clustering.md).
 * One layer at a time: road day types (KMeans), 17:00 slow-road hotspots (DBSCAN), data zones
 * (Ward, with the admin zones to compare), bus stop candidates (weighted KMeans) and, when served
 * with --poverty, UN-Habitat's 2020 poverty classes (private). Fetched from /v1/viewer/clustering the
 * first time the lens opens. Map annotations only: never simulation inputs. */
const CLUSTER_LAYERS={day_types:'Road day types',hotspots:'Slow-road hotspots',zones:'Data zones',
  stops:'Bus stop candidates',poverty:'Poverty 2020 (UN-Habitat)'};
const DAY_RGB=[[203,24,29],[241,105,19],[106,81,163],[33,113,181],[35,139,69],[140,81,10]];
const POVERTY_RGB={'None poor':[150,205,140],'Minority poor':[254,224,139],'Half poor/half not poor':[253,174,97],
  'Majority poor':[244,109,67],'All poor':[165,0,38],'Not residential':[190,190,190]};
const ZONE_FEATURE_LABELS={people_per_km2:'Residents per km²',peak_speed_share:'Speed at the slowest hour (share of free)',
  floor_m2_per_m2:'Floor area per m² of ground',free_speed_kmh:'Free-flow speed (km/h)',road_km_per_km2:'Road km per km²',
  major_road_share:'Share of major roads',building_cover:'Building cover',mean_height_m:'Mean building height (m)'};
// Low to high on a light-to-dark ramp (viridis stops), so dense or fast reads dark.
const ZONE_RAMP=[[253,231,37],[122,209,81],[34,168,132],[42,120,142],[65,68,135],[68,1,84]];
const clusterUi={layer:null,zoneFeature:'people_per_km2',admin:false,dayHidden:new Set()};
const clusterData={main:null,poverty:null,loading:false,error:null};
let clusterVersion=0,clusterCache=null;

async function loadClusters() {
  const c=DATA.clustering;
  if(!c||clusterData.main||clusterData.loading)return;
  clusterData.loading=true;renderLegend();
  try {
    const get=async url=>{const r=await fetch(url);if(!r.ok)throw new Error(`HTTP ${r.status}`);return r.json();};
    clusterData.main=await get(c.url);
    if(c.poverty_url)clusterData.poverty=await get(c.poverty_url).catch(()=>null);
    clusterUi.layer??=clusterData.main.layers[0];
  } catch(err) { clusterData.error=String(err.message??err);console.warn('Clusters lens unavailable',err); }
  clusterData.loading=false;clusterVersion++;renderLegend();render();
}
const lerp=(a,b,t)=>a.map((v,i)=>Math.round(v+(b[i]-v)*t));
function rampColour(t) {
  const x=Math.min(Math.max(t,0),1)*(ZONE_RAMP.length-1),i=Math.min(Math.floor(x),ZONE_RAMP.length-2);
  return lerp(ZONE_RAMP[i],ZONE_RAMP[i+1],x-i);
}
// Polygon rings (lon/lat) lifted onto the ground; a MultiPolygon gives one item per part.
const groundRings=(rings,lift)=>rings.map(r=>groundPath(r,lift,25));
function polygonItems(features,kind) {
  const out=[];
  for(const f of features) {
    const g=f.geometry,parts=g.type==='Polygon'?[g.coordinates]:g.type==='MultiPolygon'?g.coordinates:[];
    for(const rings of parts)out.push({clusterKind:kind,p:f.properties,polygon:groundRings(rings,1.2),outline:groundPath(rings[0],1.6,25)});
  }
  return out;
}
// Grounded geometry is rebuilt when the data or the terrain grid arrives, not on every frame.
function clusterGeometry() {
  const m=clusterData.main;
  if(!m)return null;
  if(clusterCache?.main===m&&clusterCache.grid===ground.grid&&clusterCache.poverty===clusterData.poverty)return clusterCache;
  const roads=(m.day_types?.roads??[]).map(r=>({clusterKind:'day',r,path:groundPath(r.path,1.4)}));
  const hotspots=polygonItems(m.hotspots?.features??[],'hotspot');
  const zones=polygonItems(m.zones?.features??[],'zone');
  const admin=polygonItems(m.zones?.admin??[],'admin');
  const stops=(m.stops?.features??[]).map(f=>({clusterKind:'stop',p:f.properties,at:onGround(f.geometry.coordinates,2)}));
  const povertyZones=polygonItems(clusterData.poverty?.features??[],'poverty');
  const labels=hotspots.filter(h=>h.p.hotspot<10).map(h=>{
    const ring=h.outline,n=ring.length;
    return {...h,at:[ring.reduce((s,p)=>s+p[0],0)/n,ring.reduce((s,p)=>s+p[1],0)/n,h.outline[0][2]+4]};
  });
  clusterCache={main:m,grid:ground.grid,poverty:clusterData.poverty,roads,hotspots,zones,admin,stops,povertyZones,labels};
  return clusterCache;
}
// Fewer decimals as numbers grow: 72,126 not 72,126.09; 0.49 stays.
function clusterNum(v) {
  const a=Math.abs(+v);
  return (+v).toLocaleString(undefined,{maximumFractionDigits:a>=100?0:a>=1?1:2});
}

function zoneRange(feature) {
  const v=(clusterData.main?.zones?.features??[]).map(f=>f.properties[feature]).filter(Number.isFinite).sort((a,b)=>a-b);
  if(!v.length)return [0,1];
  return [v[Math.floor(v.length*.05)],v[Math.floor(v.length*.95)]];
}
function zoneColour(p) {
  const f=clusterUi.zoneFeature,v=p[f];
  if(!Number.isFinite(v))return [200,200,200];
  const [lo,hi]=zoneRange(f);
  return rampColour(hi>lo?(v-lo)/(hi-lo):.5);
}
function clusterLayers() {
  if(!DATA.clustering||ui.satellite||ui.lens!=='clusters')return [];
  const g=clusterGeometry();
  if(!g)return [];
  const out=[],v=clusterVersion;
  if(clusterUi.layer==='day_types') {
    const shown=g.roads.filter(d=>!clusterUi.dayHidden.has(d.r.cluster));
    out.push(new deck.PathLayer({id:'cluster-day-types',data:shown,getPath:d=>d.path,getColor:d=>[...DAY_RGB[d.r.cluster%DAY_RGB.length],235],
      getWidth:4,widthUnits:'pixels',widthMinPixels:2,capRounded:true,jointRounded:true,pickable:true,parameters:ON_TOP,updateTriggers:{getColor:v}}));
  } else if(clusterUi.layer==='hotspots') {
    out.push(new deck.PolygonLayer({id:'cluster-hotspots',data:g.hotspots,getPolygon:d=>d.polygon,
      getFillColor:d=>d.p.hotspot<5?[178,24,43,150]:[244,165,130,130],stroked:false,pickable:true,parameters:ON_TOP}),
      new deck.PathLayer({id:'cluster-hotspot-edges',data:g.hotspots,getPath:d=>d.outline,getColor:d=>d.p.hotspot<5?[120,10,25,255]:[214,96,77,230],
      getWidth:1.5,widthUnits:'pixels',pickable:false,parameters:ON_TOP}),
      new deck.TextLayer({id:'cluster-hotspot-ranks',data:g.labels,getPosition:d=>d.at,getText:d=>String(d.p.hotspot+1),getSize:13,sizeUnits:'pixels',
      fontFamily:'Arial, sans-serif',fontWeight:700,getColor:[255,255,255,255],background:true,getBackgroundColor:[120,10,25,235],
      backgroundPadding:[4,2],billboard:true,pickable:true,parameters:ON_TOP}));
  } else if(clusterUi.layer==='zones') {
    out.push(new deck.PolygonLayer({id:'cluster-zones',data:g.zones,getPolygon:d=>d.polygon,getFillColor:d=>[...zoneColour(d.p),120],
      stroked:false,pickable:true,parameters:ON_TOP,updateTriggers:{getFillColor:[clusterUi.zoneFeature,v]}}),
      new deck.PathLayer({id:'cluster-zone-edges',data:g.zones,getPath:d=>d.outline,getColor:[255,255,255,230],getWidth:1.5,widthUnits:'pixels',
      pickable:false,parameters:ON_TOP}));
    if(clusterUi.admin&&g.admin.length)out.push(new deck.PathLayer({id:'cluster-admin-edges',data:g.admin,getPath:d=>d.outline,
      getColor:[15,15,15,235],getWidth:2.5,widthUnits:'pixels',pickable:false,parameters:ON_TOP}));
  } else if(clusterUi.layer==='stops') {
    if(DATA.traffic?.bus_routes?.length) {
      const lines=DATA.traffic.bus_routes.flatMap(bus=>bus.paths.map(path=>({path})));
      out.push(new deck.PathLayer({id:'cluster-bus-routes',data:lines,getPath:d=>d.path,getColor:[46,150,70,210],getWidth:3,
        widthUnits:'pixels',pickable:false,parameters:ON_TOP}));
    }
    const reach=clusterData.main.stops?.walk_m??400;
    out.push(new deck.ScatterplotLayer({id:'cluster-stop-reach',data:g.stops,getPosition:d=>d.at,getRadius:reach,radiusUnits:'meters',
      getFillColor:[203,24,29,35],stroked:true,getLineColor:[203,24,29,230],lineWidthUnits:'pixels',getLineWidth:2,pickable:false,parameters:ON_TOP}),
      new deck.ScatterplotLayer({id:'cluster-stops',data:g.stops,getPosition:d=>d.at,getRadius:7,radiusUnits:'pixels',getFillColor:[203,24,29,255],
      stroked:true,getLineColor:[255,255,255,255],lineWidthUnits:'pixels',getLineWidth:2,pickable:true,parameters:ON_TOP}));
  } else if(clusterUi.layer==='poverty'&&g.povertyZones.length) {
    out.push(new deck.PolygonLayer({id:'cluster-poverty',data:g.povertyZones,getPolygon:d=>d.polygon,
      getFillColor:d=>[...(POVERTY_RGB[d.p.class]??[255,255,255]),140],stroked:false,pickable:true,parameters:ON_TOP}),
      new deck.PathLayer({id:'cluster-poverty-edges',data:g.povertyZones,getPath:d=>d.outline,getColor:[70,70,70,200],getWidth:1,
      widthUnits:'pixels',pickable:false,parameters:ON_TOP}));
  }
  return out;
}
const clusterPct=x=>`${Math.round(100*x)}%`;
const clusterHour=h=>`${String(h).padStart(2,'0')}:00`;
function clusterTip(o) {
  const m=clusterData.main;
  if(o.clusterKind==='day') {
    const c=m.day_types.clusters.find(c=>c.cluster===o.r.cluster);
    return `<div class="h">${esc(o.r.street||'Unnamed road')}</div><div class="s">${esc(o.r.highway)} · day type ${c.cluster+1}: ${esc(c.label)}</div>
      <div class="s">Type average: ${clusterPct(c.morning_share)} of free speed 07–10, ${clusterPct(c.evening_share)} 16–20.</div>
      <div class="s">Tari'ak probe medians, 2014–2019.</div>`;
  }
  if(o.clusterKind==='hotspot') {
    const p=o.p;
    return `<div class="h">Hotspot ${p.hotspot+1}: ${esc((p.streets??[]).slice(0,2).join(', ')||'unnamed roads')}</div>
      <div class="s">${p.km} km of road at ${clusterPct(p.share_of_free_speed)} of free speed at ${clusterHour(p.slow_hour)}</div>
      <div class="s">About ${Math.round(p.vehicle_hours_lost_per_hour).toLocaleString()} vehicle-hours lost per hour (uncalibrated flows)</div>`;
  }
  if(o.clusterKind==='zone') {
    const p=o.p,rows=Object.entries(ZONE_FEATURE_LABELS).filter(([k])=>Number.isFinite(p[k]));
    const fmtv=(k,v)=>k.endsWith('share')||k==='building_cover'?clusterPct(v):k==='people_per_km2'?Math.round(v).toLocaleString():(+v).toFixed(1);
    return `<div class="h">Data zone ${esc(p.zone_id.replace('data:',''))}</div><div class="s">${p.cells} cells of 250 m · ${p.area_km2} km²</div>
      ${rows.map(([k,l])=>`<div class="s">${esc(l)}: ${fmtv(k,p[k])}</div>`).join('')}`;
  }
  if(o.clusterKind==='stop') {
    const p=o.p;
    return `<div class="h">Stop candidate ${p.stop+1}${p.street?`: ${esc(p.street)}`:''}</div>
      <div class="s">${p.residents_within_walk.toLocaleString()} residents beyond every mapped route come within ${clusterData.main.stops.walk_m} m</div>
      <div class="s">${esc(p.road_class)} road · ${p.metres_to_nearest_route?.toLocaleString()??'?'} m from the nearest mapped route</div>`;
  }
  if(o.clusterKind==='poverty') {
    const p=o.p;
    return `<div class="h">${esc(p.class)}</div><div class="s">${esc(p.cadastre)} · ${esc(p.district)} · zone ${esc(p.zone)}</div>
      <div class="s">UN-Habitat, 2020 post-blast assessment. Humanitarian use only.</div>`;
  }
  return '';
}
function clustersLegend() {
  if(!DATA.clustering)return '';
  if(clusterData.loading)return '<h2>Clusters</h2><div class="sub">Loading the clustering layers…</div>';
  if(clusterData.error)return `<h2>Clusters</h2><div class="note">Could not load the layers: ${esc(clusterData.error)}</div>`;
  const m=clusterData.main;
  if(!m)return '<h2>Clusters</h2>';
  const avail=[...m.layers,...(clusterData.poverty?['poverty']:[])];
  const pick=avail.map(k=>`<label class="legend-row toggle plain"><input type="radio" name="cluster-layer" data-cluster-layer="${k}"${clusterUi.layer===k?' checked':''}><span>${esc(CLUSTER_LAYERS[k])}</span></label>`).join('');
  let body='';
  if(clusterUi.layer==='day_types') {
    const d=m.day_types;
    body=d.clusters.map(c=>`<label class="legend-row toggle"><input type="checkbox" data-cluster-day="${c.cluster}"${clusterUi.dayHidden.has(c.cluster)?'':' checked'}><span class="sw" style="background:rgb(${DAY_RGB[c.cluster%DAY_RGB.length].join(',')})"></span><span>${esc(c.label.split(',')[0])}, slowest ${clusterHour(c.slowest_hour)} (${clusterPct(c.slowest_share)})</span><span class="n">${c.km} km</span></label>`).join('')+
      `<div class="note">KMeans on each measured road's 24 hourly speeds as a share of its free-flow speed (${d.roads.length.toLocaleString()} roads with their own readings). Silhouette ${d.silhouette}: road days form a continuum more than natural groups; the 4 types are stable across reruns (agreement ${d.rerun_ari}), and road class explains little of them (${d.class_ami}).</div>`;
  } else if(clusterUi.layer==='hotspots') {
    const h=m.hotspots,top=h.features.slice(0,5).map(f=>f.properties);
    body=`<div class="legend-row"><span class="sw" style="background:rgb(178,24,43)"></span><span>Top 5 by vehicle-hours lost</span></div><div class="legend-row"><span class="sw" style="background:rgb(244,165,130)"></span><span>Other hotspots</span><span class="n">${h.features.length-5}</span></div>`+
      top.map(p=>`<div class="legend-row"><span class="n">${p.hotspot+1}</span><span>${esc((p.streets??[]).slice(0,2).join(', ')||'unnamed')}</span><span class="n">${p.km} km</span></div>`).join('')+
      `<div class="note">Measured roads under ${clusterPct(h.below)} of free speed at ${clusterHour(h.hour)}, joined by DBSCAN when within 40 m; at least 300 m each. Vehicle-hours use the model's uncalibrated background flows.</div>`;
  } else if(clusterUi.layer==='zones') {
    const z=m.zones,[lo,hi]=zoneRange(clusterUi.zoneFeature);
    const options=z.features_used.filter(k=>ZONE_FEATURE_LABELS[k]).map(k=>`<option value="${k}"${clusterUi.zoneFeature===k?' selected':''}>${esc(ZONE_FEATURE_LABELS[k])}</option>`).join('');
    const cmp=z.comparison??{};
    body=`<label class="legend-row" style="grid-template-columns:auto minmax(0,1fr)"><span style="white-space:nowrap">Colour by</span><select data-cluster-zone-feature style="width:100%;min-width:0">${options}</select></label>
      <div class="ramp" style="background:linear-gradient(90deg,${ZONE_RAMP.map(c=>`rgb(${c.join(',')})`).join(',')})"></div>
      <div class="ramp-labels"><span>${clusterNum(lo)}</span><span>${clusterNum(hi)}</span></div>
      ${z.admin.length?`<label class="legend-row toggle plain"><input type="checkbox" data-cluster-admin${clusterUi.admin?' checked':''}><span>Admin zone outlines (black) to compare</span><span class="n">${z.admin.length}</span></label>`:''}
      <div class="note">${z.features.length} contiguous zones of 250 m cells, merged by Ward linkage on ${z.features_used.length} features. They explain ${clusterPct(cmp.explained_by_data_zones??z.explained)} of the variation between cells${cmp.explained_by_compared_zones!=null?`; the admin zones explain ${clusterPct(cmp.explained_by_compared_zones)}. Ward maximises that score, so the data zones win it by design`:''}. ${z.single_cell_zones} zones are a single cell.${Object.keys(z.dropped_features??{}).length?` Left out as the same everywhere: ${esc(Object.keys(z.dropped_features).join(', '))}.`:''}</div>`;
  } else if(clusterUi.layer==='stops') {
    const s=m.stops;
    body=`<div class="legend-row"><span class="sw dot" style="background:rgb(203,24,29)"></span><span>Stop candidate, ${s.walk_m} m reach</span><span class="n">${s.features.length}</span></div>
      <div class="legend-row"><span class="sw" style="background:rgb(46,150,70)"></span><span>Mapped bus routes (OSM)</span></div>
      <div class="note">${clusterPct(s.near_a_route/s.residents)} of ${s.residents.toLocaleString()} residents live within ${s.walk_m} m of a mapped route; these stops bring ${s.newly_within_walk.toLocaleString()} of the other ${(s.residents-s.near_a_route).toLocaleString()} within reach.${s.beyond_the_road_model?` ${s.beyond_the_road_model.toLocaleString()} more live beyond the road model and are left out.`:''} Straight-line walk; coverage gaps, not ridership. ${esc(s.source)}</div>`;
  } else if(clusterUi.layer==='poverty') {
    const p=clusterData.poverty,counts={};
    for(const f of p.features)counts[f.properties.class]=(counts[f.properties.class]??0)+1;
    body=p.classes.map(c=>`<div class="legend-row"><span class="sw" style="background:rgb(${POVERTY_RGB[c].join(',')})"></span><span>${esc(c)}</span><span class="n">${counts[c]??0}</span></div>`).join('')+
      `<div class="note">${esc(p.source)}. ${esc(p.limits)} <b>${esc(p.licence)}</b></div>`;
  }
  return `<h2>Clusters</h2><div class="sub">Unsupervised clustering for planning; one layer at a time</div>${pick}<div class="legend-group">${esc(CLUSTER_LAYERS[clusterUi.layer]??'')}</div>${body}`;
}
// Legend controls; true when the event was one of this lens's.
function clusterLegendChange(e) {
  const t=e.target,d=t.dataset??{};
  if(d.clusterLayer!=null)clusterUi.layer=d.clusterLayer;
  else if(d.clusterDay!=null){const c=+d.clusterDay;if(t.checked)clusterUi.dayHidden.delete(c);else clusterUi.dayHidden.add(c);}
  else if(d.clusterZoneFeature!=null)clusterUi.zoneFeature=t.value;
  else if(d.clusterAdmin!=null)clusterUi.admin=t.checked;
  else return false;
  clusterVersion++;renderLegend();render();
  return true;
}
