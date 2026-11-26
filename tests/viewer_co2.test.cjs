const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync(`${__dirname}/../src/dynacity/viewer_co2.js`,'utf8');
const html=fs.readFileSync(`${__dirname}/../src/dynacity/viewer_template.html`,'utf8');
const planner=fs.readFileSync(`${__dirname}/../src/dynacity/viewer_pedestrians.js`,'utf8');
const road=(name,len,oneway=0,cls='tertiary')=>({name,len,oneway,cls,path:[[35.5,33.9],[35.501,33.9]]});
function scene({co2=true,streets=null}={}) {
 class Layer {constructor(props){Object.assign(this,props);}}
 const calls=[];
 const c={DATA:{api:true,traffic:{roads:[road('Armenia Street',500),road('Armenia Street',500),road('Rue 12',1000,1),road('',200),road('Charles Helou',1000,0,'motorway')],
   co2:{t_per_year:[100,1500,3000,0,9000],lane_pct:[-17.5,null,2.4,null,-6.8],counted:[false,false,true,false,true],bands_t_per_km:[500,1000,2000,4000],method:'Method text.'},
   ...(streets?{streets}:{})}},
   ui:{co2,closedRoads:new Set(),planning:new Map(),crashes:new Map(),crashSites:new Map(),selectedRoad:null},
   deck:{PathLayer:Layer,TextLayer:Layer},ON_TOP:{depthCompare:'always'},esc:s=>String(s),
   canPedestrianise:r=>!['motorway','motorway_link','trunk','trunk_link'].includes(r.cls),document:undefined,
   planningChanged:()=>calls.push('planningChanged'),renderMobilityLab:()=>calls.push('renderMobilityLab'),render:()=>calls.push('render'),
   focusRoads:r=>calls.push(['focus',[...r]]),calls};
 vm.createContext(c);vm.runInContext(source,c);return c;
}
// Two streets with the people living along them, as residents.street_view sends them.
const PEOPLE={street:[0,0,1,-1,-1],streets:[{name:'Armenia Street',roads:[0,1],residents:5000,per_ha:600},{name:'Rue 12',roads:[2],residents:1000,per_ha:200}],
  residents:{radius_m:100,source:'HRSL test'}};
test('the green layer is off until asked for, and shades each road by its whole street rank',()=>{
 assert.equal(scene({co2:false}).co2Layers().length,0);
 const [casing,layer,labels]=scene().co2Layers();
 assert.equal(casing.id,'co2-casing','a dark casing under the greens');
 assert.deepEqual([...layer.data],[0,1,2],'roads with no CO2, and highways, are not drawn');
 // Both streets are in the top five, so both get the brightest, widest green, whatever a section's tonnes.
 assert.deepEqual([0,1,2].map(i=>layer.getWidth(i)),[14,14,14]);
 assert.ok(casing.getWidth(1)>layer.getWidth(1),'the casing frames each line');
 assert.deepEqual([...layer.getColor(0)].slice(0,3),[220,255,128],'brightest green for the best');
 assert.equal(layer.pickable||casing.pickable||labels.pickable,false,'clicks still reach the roads');
 assert.deepEqual([...labels.data.map(s=>labels.getText(s))],['1','2'],'the top streets carry their rank');
});
test('streets rank by tonnes, or by priority once residents are known',()=>{
 const byName=scene().co2Index();
 assert.deepEqual(JSON.parse(JSON.stringify(byName.ranked.map(s=>[s.name,s.t]))),[['Rue 12',3000],['Armenia Street',1600]],'without residents: by tonnes, highways never ranked');
 const c=scene({streets:PEOPLE}),x=c.co2Index();
 assert.equal(x.mode,'priority','priority is the default once residents are known');
 // Median density 600, density squared by default: Armenia 1600 × 1² = 1600, Rue 12 3000 × (1/3)² = 333.
 assert.equal(x.weight,2);
 assert.deepEqual(JSON.parse(JSON.stringify(x.ranked.map(s=>[s.name,Math.round(s.priority)]))),[['Armenia Street',1600],['Rue 12',333]]);
 const html=c.co2RankingHtml();
 assert.match(html,/data-co2-rank="priority" aria-pressed="true"/);
 assert.match(html,/<td>1<\/td><th scope="row"><button type="button" class="co2-street" data-co2-street="0"[^>]*><bdi>Armenia Street<\/bdi>[\s\S]*?<td>−1,600<\/td><td>600<\/td>/);
 assert.match(html,/twice as dense as the median \(600 residents per ha\) counts its tonnes 4 times/);
 assert.match(html,/data-co2-weight="2" aria-pressed="true">Strong/);
 c.ui.co2Weight=1;
 assert.equal(Math.round(c.co2Index().ranked[1].priority),1000,'Some: density to the first power');
 c.ui.co2Rank='co2';
 assert.deepEqual([...c.co2Index().ranked.map(s=>s.name)],['Rue 12','Armenia Street'],'switching the ranking re-ranks');
 c.ui.co2Rank='residents';
 assert.equal(c.co2Index().ranked[0].name,'Armenia Street');
 const stub=scene({streets:{...PEOPLE,streets:[{...PEOPLE.streets[0]},{...PEOPLE.streets[1],per_ha:900}]}});
 stub.DATA.traffic.roads[2].len=60;stub.ui.co2Rank='residents';
 assert.deepEqual([...stub.co2Index().ranked.map(s=>s.name)],['Armenia Street','Rue 12'],'a street under 100 m goes last, however dense');
 assert.doesNotMatch(scene().co2RankingHtml(),/data-co2-rank/,'no ranking choice without residents');
});
test('Close pedestrianises a whole street in one change, and again reopens it',()=>{
 const c=scene({streets:PEOPLE});
 c.ui.crashes.set(1,{});
 c.co2ToggleStreet(0);
 assert.deepEqual([...c.ui.closedRoads].sort(),[0,1]);
 assert.equal(c.ui.crashes.has(1),false,'a closed street holds no crash');
 assert.equal(c.calls.filter(x=>x==='planningChanged').length,1,'one restart, not one per section');
 assert.match(c.co2RankingHtml(),/data-co2-close="0" aria-pressed="true"[^>]*>Closed</);
 assert.match(c.co2PlanHtml(),/Your plan saves 1,600 t CO₂ a year/);
 c.co2ToggleStreet(0);
 assert.equal(c.ui.closedRoads.size,0);
 c.DATA.api=false;c.co2ToggleStreet(1);
 assert.equal(c.ui.closedRoads.size,0,'needs the live server');
 const click=data=>({closest:()=>({dataset:data})});
 c.DATA.api=true;
 assert.equal(c.co2Click(click({co2Street:'1'})),true);
 assert.equal(c.ui.selectedRoad,2,'a name selects its longest section');
 assert.deepEqual(JSON.parse(JSON.stringify(c.calls.find(x=>x[0]==='focus'))),['focus',[2]]);
 c.co2Click(click({co2Rank:'co2'}));assert.equal(c.ui.co2Rank,'co2');
 c.co2Click(click({co2Weight:'3'}));assert.equal(c.ui.co2Weight,3);
 c.co2Click(click({co2Close:'1'}));assert.deepEqual([...c.ui.closedRoads],[2]);
 assert.equal(c.co2Click({closest:()=>null}),false);
});
test('the planner gives a section its tonnes, its street total and the lane change',()=>{
 const c=scene(),html0=c.co2SectionHtml(0);
 assert.match(html0,/Pedestrianise this section<\/th><td>−100 t a year/);
 assert.match(html0,/all of Armenia Street \(2 sections\)<\/th><td>−1,600 t a year/);
 assert.match(html0,/one lane each way to pavements<\/th><td>−17\.5% of its CO₂/);
 assert.match(html0,/volume is the model's assumption/);
 const html1=c.co2SectionHtml(1);
 assert.match(html1,/No spare lane/);
 const html2=c.co2SectionHtml(2);
 assert.match(html2,/Give the curb lane to the pavement<\/th><td>\+2\.4%/,'one-way wording, and a rise is shown as a rise');
 assert.match(html2,/drive slower/);
 assert.doesNotMatch(html2,/model's assumption/,'counted classes carry no warning');
 assert.match(c.co2TipHtml(2),/Rue 12: #1 to pedestrianise · −3,000 t CO₂ a year for the whole street/);
 assert.match(c.co2TipHtml(2),/This section: −3,000 t CO₂ a year \(3,000 t per km\)/);
 assert.match(html0,/Armenia Street<\/bdi> ranks #2 of 2<\/b> by co₂ removed/);
 assert.equal(scene({co2:false}).co2TipHtml(2),'','the tooltip line follows the layer');
 const highway=c.co2SectionHtml(4);
 assert.match(highway,/Pedestrianise this section<\/th><td>Not on a highway/);
 assert.match(highway,/−6\.8% of its CO₂/,'a highway can still give up a lane');
 assert.equal(c.co2TipHtml(4),'');
});
test('the page draws the layer, offers the switch and adds the tooltip line',()=>{
 assert.match(html,/\.\.\.co2Layers\(\), \.\.\.planningLayers\(\)/,'the selected street draws above the greens');
 assert.match(html,/co2: false/);
 assert.match(html,/\$\{co2TipHtml\(i\)\}/);
 assert.match(planner,/co2PlannerHtml\(sel\)/);
 assert.match(planner,/target\.id==='co2-layer'\)ui\.co2=target\.checked/);
 assert.match(planner,/co2Click\(target\)/,'the planner hands CO2 clicks to viewer_co2.js');
});
test('the plan total adds pedestrianised sections and lanes given up, never a highway',()=>{
 const c=scene();
 c.ui.closedRoads=new Set([0,1,4]);              // 4 is the motorway: not counted
 c.ui.planning=new Map([[2,{lanes_removed:1}],[0,{lanes_removed:1}]]);   // 0 is pedestrianised already
 const items=c.co2PlanItems();
 assert.deepEqual(JSON.parse(JSON.stringify(items.map(it=>[it.i,it.action]))),[[0,'Pedestrianised'],[1,'Pedestrianised'],[2,'Lane given to pavements']]);
 // 100 + 1500 removed; road 2's lane change is +2.4% of 3000 t, so 72 t more.
 assert.equal(Math.round(c.co2PlanTotal(items)*10)/10,1528);
 const html=c.co2PlanHtml();
 assert.match(html,/Your plan saves 1,528 t CO₂ a year/);
 assert.match(html,/Armenia Street<\/bdi> · pedestrianised \(2 sections\)<\/th><td>−1,600 t/);
 assert.match(html,/Rue 12<\/bdi> · lane given to pavements<\/th><td>\+72 t/);
 const csv=c.co2PlanCsv().trim().split('\n');
 assert.equal(csv[0],'section,street,class,action,co2_saved_t_per_year');
 assert.equal(csv.at(-1),'total,,,,1528.0');
 assert.equal(csv.slice(1,-1).reduce((n,l)=>n+Number(l.split(',').at(-1)),0),1528,'the rows add up to the total');
 c.ui.closedRoads=new Set();c.ui.planning=new Map();
 assert.match(c.co2PlanHtml(),/the tonnes your plan saves add up here/);
});
test('2D flattens buildings and hides roofs, and the switch sits on the rail',()=>{
 const start=html.indexOf('function topDownLayers'),end=html.indexOf('function setTopDown');
 class L {constructor(p){this.id=p.id;this.props=p;} clone(p){return new L({...this.props,...p});}}
 const c={ui:{topDown:true}};vm.createContext(c);vm.runInContext(html.slice(start,end),c);
 const out=c.topDownLayers([new L({id:'buildings',extruded:true}),new L({id:'buildings-roofs'}),new L({id:'co2-removed'})]);
 assert.equal(out[0].props.extruded,false);
 assert.equal(out[1].props.visible,false);
 assert.equal(out[2].props.extruded,undefined,'flat layers pass through');
 c.ui.topDown=false;assert.equal(c.topDownLayers(out).length,3);
 assert.match(html,/<nav class="rail glass"[\s\S]*?<button id="t-2d"[^>]*><b class="t2d-label">2D<\/b><\/button>[\s\S]*?<details class="tool-menu"/,'on the rail, not in the menu');
 assert.match(html,/layers: topDownLayers\(plan2dFlatten\(\[\.\.\.baseLayers/);
});
