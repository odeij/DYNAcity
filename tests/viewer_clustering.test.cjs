const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync(`${__dirname}/../src/dynacity/viewer_clustering.js`,'utf8');
const html=fs.readFileSync(`${__dirname}/../src/dynacity/viewer_template.html`,'utf8');
const square=(x,y,r)=>[[x-r,y-r],[x+r,y-r],[x+r,y+r],[x-r,y+r],[x-r,y-r]];
const main={layers:['day_types','hotspots','zones','stops'],
  day_types:{silhouette:.14,rerun_ari:.91,class_ami:.14,
    clusters:[{cluster:0,label:'midday peak, slowest 14:00 at 40% of free speed',roads:1,km:.5,slowest_hour:14,slowest_share:.4,morning_share:.5,evening_share:.45,profile:[]},
              {cluster:1,label:'morning peak, slowest 08:00 at 46% of free speed',roads:1,km:.7,slowest_hour:8,slowest_share:.46,morning_share:.48,evening_share:.63,profile:[]}],
    roads:[{cluster:0,street:'Sea Road',highway:'trunk',path:[[35.5,33.9],[35.501,33.9]]},{cluster:1,street:'',highway:'tertiary',path:[[35.5,33.91],[35.501,33.91]]}]},
  hotspots:{hour:17,below:.5,features:[{type:'Feature',geometry:{type:'Polygon',coordinates:[square(35.5,33.9,.001)]},
    properties:{hotspot:0,km:6.1,share_of_free_speed:.3,slow_hour:17,vehicle_hours_lost_per_hour:959.3,streets:['Charles Helou Avenue']}}]},
  zones:{features_used:['road_km_per_km2','people_per_km2'],dropped_features:{share_elderly_60_plus:'the same in every cell'},explained:.84,
    comparison:{explained_by_compared_zones:.56,explained_by_data_zones:.84},single_cell_zones:0,
    features:[{type:'Feature',geometry:{type:'MultiPolygon',coordinates:[[square(35.5,33.9,.002)],[square(35.51,33.9,.002)]]},properties:{zone_id:'data:0',cells:2,area_km2:.125,people_per_km2:1000,road_km_per_km2:10}},
              {type:'Feature',geometry:{type:'Polygon',coordinates:[square(35.52,33.9,.002)]},properties:{zone_id:'data:1',cells:1,area_km2:.0625,people_per_km2:30000,road_km_per_km2:20}}],
    admin:[{type:'Feature',geometry:{type:'Polygon',coordinates:[square(35.51,33.9,.01)]},properties:{zone_id:'osm:r1'}}]},
  stops:{walk_m:400,residents:1000,near_a_route:780,newly_within_walk:150,beyond_the_road_model:50,source:'Meta',
    features:[{type:'Feature',geometry:{type:'Point',coordinates:[35.5,33.85]},properties:{stop:0,residents_within_walk:150,street:'Haret Hraik Street',road_class:'tertiary',metres_to_nearest_route:574}}]}};
const poverty={classes:['None poor','Minority poor','Half poor/half not poor','Majority poor','All poor','Not residential'],
  source:'UN-Habitat',licence:'Humanitarian use only: private viewing; do not publish or redistribute.',limits:'Post-blast zones only.',
  features:[{type:'Feature',geometry:{type:'Polygon',coordinates:[square(35.5,33.89,.001)]},properties:{class:'All poor',rank:4,cadastre:'Mdaouar',district:'Beirut',zone:'8'}}]};
function scene({lens='clusters',withPoverty=true}={}) {
 class Layer {constructor(props){Object.assign(this,props);}}
 const renders=[];
 const c={DATA:{clustering:{url:'/v1/viewer/clustering',layers:main.layers,poverty_url:withPoverty?'/v1/viewer/clustering/poverty':null},traffic:{bus_routes:[{paths:[[[35.5,33.9],[35.51,33.9]]]}]}},
  ui:{satellite:false,lens},ground:{grid:null},ON_TOP:{depthCompare:'always'},esc:s=>String(s),
  groundPath:(path,lift=0)=>path.map(p=>[p[0],p[1],lift]),onGround:(p,lift=0)=>[p[0],p[1],lift],
  renderLegend:()=>{},render:()=>renders.push(1),console,
  fetch:async url=>({ok:true,json:async()=>url.endsWith('poverty')?poverty:main}),
  deck:{PathLayer:Layer,PolygonLayer:Layer,ScatterplotLayer:Layer,TextLayer:Layer}};
 vm.createContext(c);vm.runInContext(source,c);c.renders=renders;return c;
}
const ev=(c,expr)=>vm.runInContext(expr,c);
const ids=c=>Array.from(c.clusterLayers(),l=>l.id);
const change=(c,target)=>c.clusterLegendChange({target});
test('the Clusters lens draws nothing until it is open and its layers have loaded',async()=>{
 const c=scene({lens:'observed'});
 assert.deepEqual(ids(c),[]);
 await c.loadClusters();
 assert.deepEqual(ids(c),[],'other lenses stay clean');
 const open=scene();
 assert.deepEqual(ids(open),[],'nothing before the fetch');
 await open.loadClusters();
 assert.deepEqual(ids(open),['cluster-day-types'],'the first layer is shown first');
 assert.ok(open.renders.length>0,'loading redraws the map');
});
test('one layer at a time, switched from the legend, with day types toggled one by one',async()=>{
 const c=scene();await c.loadClusters();
 const legend=c.clustersLegend();
 for(const name of ['Road day types','Slow-road hotspots','Data zones','Bus stop candidates','Poverty 2020'])assert.ok(legend.includes(name),name);
 assert.match(legend,/stable across reruns/);
 change(c,{dataset:{clusterDay:'0'},checked:false});
 assert.equal(c.clusterLayers()[0].data.length,1,'a hidden day type leaves the map');
 change(c,{dataset:{clusterLayer:'hotspots'}});
 assert.deepEqual(ids(c),['cluster-hotspots','cluster-hotspot-edges','cluster-hotspot-ranks']);
 assert.match(c.clustersLegend(),/Charles Helou Avenue/);
 change(c,{dataset:{clusterLayer:'zones'}});
 const zones=c.clusterLayers()[0];
 assert.equal(zones.data.length,3,'a MultiPolygon zone draws each part');
 assert.notDeepEqual(Array.from(zones.getFillColor(zones.data[0])),Array.from(zones.getFillColor(zones.data[2])),'zones are coloured by the chosen feature');
 assert.ok(!ids(c).includes('cluster-admin-edges'));
 change(c,{dataset:{clusterAdmin:''},checked:true});
 assert.ok(ids(c).includes('cluster-admin-edges'),'admin outlines on request, to compare');
 assert.match(c.clustersLegend(),/win it by design/);
 assert.match(c.clustersLegend(),/share_elderly_60_plus/);
 change(c,{dataset:{clusterLayer:'stops'}});
 assert.deepEqual(ids(c),['cluster-bus-routes','cluster-stop-reach','cluster-stops']);
 assert.equal(c.clusterLayers()[1].getRadius,400,'reach drawn at the walk distance, in metres');
 change(c,{dataset:{clusterLayer:'poverty'}});
 assert.deepEqual(ids(c),['cluster-poverty','cluster-poverty-edges']);
 assert.match(c.clustersLegend(),/Humanitarian use only/);
 assert.equal(change(c,{dataset:{facility:'school'}}),false,'other legend controls are left alone');
});
test('without --poverty the poverty layer is not offered',async()=>{
 const c=scene({withPoverty:false});await c.loadClusters();
 assert.ok(!c.clustersLegend().includes('Poverty 2020'));
});
test('tooltips name what each object is and its caveat',async()=>{
 const c=scene();await c.loadClusters();
 const g=c.clusterGeometry();
 assert.match(c.clusterTip(g.roads[0]),/Sea Road[\s\S]*midday peak/);
 assert.match(c.clusterTip(g.hotspots[0]),/Hotspot 1[\s\S]*uncalibrated/);
 assert.match(c.clusterTip(g.zones[2]),/Data zone 1[\s\S]*Residents per km²: 30,000/);
 assert.match(c.clusterTip(g.stops[0]),/Stop candidate 1: Haret Hraik Street[\s\S]*574 m/);
 assert.match(c.clusterTip(g.povertyZones[0]),/All poor[\s\S]*Humanitarian use only/);
});
test('the template wires the lens: tab, legend, layers, tooltip and lazy load',()=>{
 assert.match(html,/data-lens="clusters"[^>]*hidden>Clusters</);
 assert.match(html,/\.\.\.clusterLayers\(\)/);
 assert.match(html,/body = clustersLegend\(\)/);
 assert.match(html,/clusterTip\(object\)/);
 assert.match(html,/if \(lens === 'clusters'\) loadClusters\(\)/);
 assert.match(html,/\[data-lens="clusters"\]'\)\.hidden = !DATA\.clustering/);
});
test('top-level names do not clash with the template or the other viewer modules, which share one scope',()=>{
 const declared=src=>new Set([...src.matchAll(/^(?:const|let|var|function|async function|class)\s+([A-Za-z_$][\w$]*)/gm)].map(m=>m[1]));
 const mine=declared(source),dir=`${__dirname}/../src/dynacity`;
 const others=[html,...fs.readdirSync(dir).filter(f=>/^viewer_.*\.js$/.test(f)&&f!=='viewer_clustering.js').map(f=>fs.readFileSync(`${dir}/${f}`,'utf8'))];
 const taken=new Set(others.flatMap(s=>[...s.matchAll(/(?:^|[\s;{(])(?:const|let|var|function|class)\s+([A-Za-z_$][\w$]*)/gm)].map(m=>m[1])));
 assert.deepEqual([...mine].filter(n=>taken.has(n)),[]);
});
