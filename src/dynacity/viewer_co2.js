// CO2 the streets' own traffic emits (emissions.road_co2_view): which streets to pedestrianise first, and in
// the street planner the change from giving one lane each way to pavements.
// The cars are taken to vanish, not detour, so these are what the street itself stops emitting.
// Streets come from residents.street_view: same-name sections joined where they lie within 30 m, with the
// people living within 100 m (HRSL 2020) when the server has --population. Without it, sections join by name.
// Highways cannot be pedestrianised (canPedestrianise, viewer_pedestrians.js), so they are never ranked.
// The green layer shades each street by its rank, brightest and widest for the best: one green, deep to
// bright, on a dark casing so the ramp reads the same on the light basemap, on asphalt and at night.
const CO2_RAMP=[[35,150,74],[54,187,82],[90,216,92],[154,242,95],[220,255,128]];
const CO2_CASING=[16,36,26],CO2_WIDTH=[4,6,8,11,14];
// Rank bands, best first: 1–5, 6–15, 16–30, 31–60, then the rest (CO2_RAMP runs the other way).
const CO2_RANK_BANDS=[5,15,30,60];
const CO2_LIST_SHORT=10,CO2_LIST_LONG=30,CO2_MAP_LABELS=15;
// The Residents ranking leaves out streets shorter than this: a stub's 100 m band is nearly a circle,
// so its density says little about the street.
const CO2_DENSITY_MIN_M=100;
// How much residents count in Priority: the power on density over the median street's.
const CO2_WEIGHTS=[[1,'Some'],[2,'Strong'],[3,'Very strong']];
const co2Weight=()=>ui.co2Weight??2;
const CO2_RANKS={
  priority:{label:'Priority',title:'Tonnes removed, weighted by how densely people live along the street'},
  co2:{label:'CO₂ removed',title:'Tonnes of CO₂ a year the whole street stops emitting'},
  residents:{label:'Residents',title:'People living within 100 m of the street, per hectare'},
};
const co2Data=()=>DATA.traffic?.co2??null;
const co2Rank=()=>ui.co2Rank??(DATA.traffic?.streets?.residents?'priority':'co2');
let co2Cache=null;
// Every street that can be pedestrianised and has traffic, with its tonnes, residents and rank.
function co2Index() {
  const c=co2Data(),roads=DATA.traffic?.roads,given=DATA.traffic?.streets;
  if(!c||!roads)return null;
  const mode=co2Rank(),weight=co2Weight();
  if(co2Cache?.c===c&&co2Cache.mode===mode&&co2Cache.weight===weight)return co2Cache;
  const groups=given?given.streets.map(s=>({name:s.name,all:s.roads,residents:s.residents,perHa:s.per_ha})):[];
  if(!given) {
    const byName=new Map();
    roads.forEach((r,i)=>{if(r.name){if(!byName.has(r.name))byName.set(r.name,{name:r.name,all:[]});byName.get(r.name).all.push(i);}});
    groups.push(...byName.values());
  }
  const streetOf=new Int32Array(roads.length).fill(-1),streets=[];
  for(const g of groups) {
    const ok=g.all.filter(i=>roads[i]&&canPedestrianise(roads[i])&&c.t_per_year[i]>0);
    if(!ok.length)continue;
    const t=ok.reduce((n,i)=>n+c.t_per_year[i],0),len=ok.reduce((n,i)=>n+roads[i].len,0);
    // The longest section stands for the street: it is selected, labelled and names the class.
    const main=ok.reduce((a,i)=>roads[i].len>roads[a].len?i:a,ok[0]);
    const s={k:streets.length,name:g.name,roads:ok,t,len,main,cls:roads[main].cls,residents:g.residents??null,perHa:g.perHa??null};
    for(const i of ok)streetOf[i]=s.k;
    streets.push(s);
  }
  // Priority is tonnes × (residents per hectare ÷ the median street's) to the chosen power: a street
  // as dense as the median counts its tonnes once; one twice as dense, 2, 4 or 8 times.
  const dens=streets.map(s=>s.perHa).filter(v=>v>0).sort((a,b)=>a-b);
  const median=dens.length?dens[Math.floor(dens.length/2)]:null;
  for(const s of streets)s.priority=median&&s.perHa!==null?s.t*(s.perHa/median)**weight:s.t;
  const key={priority:s=>s.priority,co2:s=>s.t,residents:s=>s.len>=CO2_DENSITY_MIN_M?s.perHa??0:-1}[mode]??(s=>s.t);
  const ranked=[...streets].sort((a,b)=>key(b)-key(a)||b.t-a.t);
  ranked.forEach((s,n)=>{s.rank=n+1;});
  const bandOf=rank=>{let k=0;while(k<CO2_RANK_BANDS.length&&rank>CO2_RANK_BANDS[k])k++;return CO2_RAMP.length-1-k;};
  const band=new Int8Array(roads.length).fill(-1),drawn=[];
  roads.forEach((r,i)=>{
    if(!(c.t_per_year[i]>0)||!(r.len>0)||!canPedestrianise(r))return;
    band[i]=streetOf[i]>=0?bandOf(streets[streetOf[i]].rank):0;drawn.push(i);
  });
  return co2Cache={c,mode,weight,streets,ranked,streetOf,median,band,drawn};
}
const co2Tonnes=t=>t>=100?Math.round(t).toLocaleString():t.toLocaleString(undefined,{maximumFractionDigits:1});
const co2Signed=p=>`${p>0?'+':p<0?'−':''}${Math.abs(p).toFixed(1)}%`;
const co2Ordinal=n=>`#${n.toLocaleString()}`;
const co2Density=s=>s.perHa===null?'n/a':Math.round(s.perHa).toLocaleString();
// The middle of a path, for the street's rank label.
function co2Mid(path) {
  const m=(path.length-1)/2,a=path[Math.floor(m)],b=path[Math.ceil(m)];
  return [(a[0]+b[0])/2,(a[1]+b[1])/2];
}
function co2Layers() {
  updateCo2Badge();
  const x=ui.co2?co2Index():null;
  if(!x)return [];
  const roads=DATA.traffic.roads;
  // Not pickable: clicks and hovers reach the road underneath, as with the planner's outlines.
  const line={data:x.drawn,getPath:i=>roads[i].path,widthUnits:'pixels',capRounded:true,jointRounded:true,parameters:ON_TOP,pickable:false,
    updateTriggers:{getColor:x.mode,getWidth:x.mode}};
  const out=[new deck.PathLayer({...line,id:'co2-casing',getColor:[...CO2_CASING,235],getWidth:i=>CO2_WIDTH[x.band[i]]+4}),
    new deck.PathLayer({...line,id:'co2-removed',getColor:i=>[...CO2_RAMP[x.band[i]],255],getWidth:i=>CO2_WIDTH[x.band[i]]})];
  // The top streets carry their rank on the map, at the middle of their longest section.
  const top=x.ranked.slice(0,CO2_MAP_LABELS);
  if(top.length&&deck.TextLayer)out.push(new deck.TextLayer({id:'co2-rank-labels',data:top,getPosition:s=>[...co2Mid(roads[s.main].path),2],
    getText:s=>String(s.rank),getSize:13,fontWeight:700,fontFamily:'Arial, sans-serif',getColor:[...CO2_CASING,255],
    background:true,getBackgroundColor:[...CO2_RAMP.at(-1),255],backgroundPadding:[5,2],getBorderColor:[...CO2_CASING,255],getBorderWidth:2,
    parameters:ON_TOP,pickable:false,updateTriggers:{getText:x.mode,getPosition:x.mode}}));
  return out;
}
function co2LegendHtml() {
  const b=CO2_RANK_BANDS,labels=[`1st to ${b[0]}th`,...b.slice(0,-1).map((v,k)=>`${v+1}th to ${b[k+1]}th`),`${b.at(-1)+1}th and below, or unnamed`];
  return `<div class="co2-legend" role="list" aria-label="Street rank for pedestrianising">${labels.map((l,k)=>{
    const j=CO2_RAMP.length-1-k;
    return `<span role="listitem"><i style="background:rgb(${CO2_RAMP[j].join(',')});height:${CO2_WIDTH[j]}px;box-shadow:0 0 0 2px rgb(${CO2_CASING.join(',')})"></i>${esc(l)}</span>`;}).join('')}</div>
    <div class="note">Each street is shaded by its rank (${esc(CO2_RANKS[co2Rank()].label.toLowerCase())}), and the top ${CO2_MAP_LABELS} carry their number. Highways stay open to cars and are not shaded.</div>`;
}
// The ranked list: the streets that would win most, best first, each one click from the map or from being closed.
function co2RankingHtml() {
  const x=co2Index(),mode=co2Rank(),hasPeople=x.streets.some(s=>s.perHa!==null),enabled=!!DATA.api;
  const shown=x.ranked.slice(0,ui.co2More?CO2_LIST_LONG:CO2_LIST_SHORT),closed=ui.closedRoads??new Set();
  const modes=Object.entries(CO2_RANKS).filter(([k])=>hasPeople||k==='co2');
  const twice=2**x.weight;
  const why=mode==='priority'?`Tonnes removed, weighted by how densely people live along the street: a street twice as dense as the median (${Math.round(x.median).toLocaleString()} residents per ha) counts its tonnes ${twice===2?'twice':`${twice} times`}.`
    :mode==='residents'?`People living within 100 m of the street, per hectare of that band. Streets under ${CO2_DENSITY_MIN_M} m go last.`
    :'Tonnes of CO₂ a year the whole street stops emitting.';
  return `<div class="co2-rank"><div class="t">Best streets to pedestrianise</div>
    ${modes.length>1?`<div class="seg co2-modes" role="group" aria-label="Rank streets by">${modes.map(([k,m])=>
      `<button type="button" data-co2-rank="${k}" aria-pressed="${k===mode}" title="${esc(m.title)}">${esc(m.label)}</button>`).join('')}</div>`:''}
    ${mode==='priority'?`<div class="co2-weight"><span class="plan-label" id="co2-weight-label">How much residents count</span>
      <div class="seg co2-modes" role="group" aria-labelledby="co2-weight-label">${CO2_WEIGHTS.map(([w,l])=>
      `<button type="button" data-co2-weight="${w}" aria-pressed="${w===x.weight}">${esc(l)}</button>`).join('')}</div></div>`:''}
    <div class="note">${esc(why)}</div>
    <table class="plan-table co2-ranking"><caption>Top ${shown.length} of ${x.ranked.length.toLocaleString()} streets that can be pedestrianised</caption>
      <thead><tr><th scope="col">#</th><th scope="col">Street</th><th scope="col">t CO₂ a year</th>${hasPeople?'<th scope="col">Residents per ha</th>':''}<th scope="col" aria-label="Action"></th></tr></thead>
      <tbody>${shown.map(s=>{
        const done=s.roads.every(i=>closed.has(i));
        return `<tr><td>${s.rank}</td><th scope="row"><button type="button" class="co2-street" data-co2-street="${s.k}" title="Show on the map"><bdi>${esc(s.name)}</bdi></button>
          <span class="co2-cls">${esc(s.cls.replace(/_/g,' '))} · ${Math.round(s.len).toLocaleString()} m</span></th>
          <td>−${esc(co2Tonnes(s.t))}</td>${hasPeople?`<td>${esc(co2Density(s))}</td>`:''}
          <td><button type="button" class="more co2-close" data-co2-close="${s.k}" aria-pressed="${done}"${enabled?'':' disabled'} aria-label="${done?'Reopen':'Pedestrianise'} all of ${esc(s.name)}">${done?'Closed':'Close'}</button></td></tr>`;}).join('')}</tbody></table>
    ${x.ranked.length>CO2_LIST_SHORT?`<button type="button" class="more" data-co2-more>${ui.co2More?`Show the top ${CO2_LIST_SHORT} only`:`Show the top ${Math.min(CO2_LIST_LONG,x.ranked.length)}`}</button>`:''}
    <div class="note">Close pedestrianises every section of the street; click a name to see it on the map. Cars are taken to vanish, not detour: on a through route most of them would drive round, so the real saving there is smaller.${hasPeople?' Residents: people whose home is within 100 m (Meta/CIESIN HRSL 2020).':''}</div></div>`;
}
function co2SectionHtml(i) {
  const x=co2Index(),r=DATA.traffic.roads[i],c=x.c,t=c.t_per_year[i],lane=c.lane_pct[i],k=x.streetOf[i],street=k>=0?x.streets[k]:null;
  const rows=[['Pedestrianise this section',!canPedestrianise(r)?'Not on a highway':t>0?`−${co2Tonnes(t)} t a year`:'n/a']];
  if(street&&street.roads.length>1)rows.push([`Pedestrianise all of ${street.name} (${street.roads.length} sections)`,`−${co2Tonnes(street.t)} t a year`]);
  rows.push([r.oneway?'Give the curb lane to the pavement':'Give one lane each way to pavements',
    lane===null?'No spare lane':`${co2Signed(lane)} of its CO₂`]);
  return `${street?`<div class="note"><b><bdi>${esc(street.name)}</bdi> ranks ${co2Ordinal(street.rank)} of ${x.ranked.length.toLocaleString()}</b> by ${esc(CO2_RANKS[x.mode].label.toLowerCase())}${street.perHa!==null?` · ${esc(co2Density(street))} residents per ha within 100 m`:''}</div>`:''}
    <table class="plan-table"><caption>CO₂ from this section's own traffic, if its cars vanish rather than detour</caption><tbody>${
    rows.map(([a,b])=>`<tr><th scope="row">${esc(a)}</th><td>${esc(b)}</td></tr>`).join('')}</tbody></table>
    ${lane!==null&&lane>0?'<div class="note">At its volumes no car is pushed off by the lane taken away, and the cars left drive slower, so its CO₂ rises a little.</div>':''}
    ${c.counted[i]?'':'<div class="note">Nobody counted traffic on this class of street: its volume is the model\'s assumption (60% of capacity at 09:00), so its tonnes are rough.</div>'}`;
}
// The planner's CO2 block: the plan total, the ranked streets, the layer switch and legend, then the selected section.
function co2PlannerHtml(sel) {
  if(!co2Index())return '';
  const roads=DATA.traffic.roads,people=DATA.traffic.streets?.residents;
  return `<div class="lever"><div class="t">CO₂ removed if pedestrianised</div>
    ${co2PlanHtml()}
    ${co2RankingHtml()}
    <label class="road-row"><input id="co2-layer" type="checkbox"${ui.co2?' checked':''}>Show the ranking on the streets in green</label>
    ${ui.co2?co2LegendHtml():''}
    ${sel!==null&&roads[sel]?co2SectionHtml(sel):'<div class="note">Select a street section to see its tonnes and the effect of giving up a lane.</div>'}
    <details><summary>How this is worked out</summary><div class="note">${esc(co2Data().method)}${people?` Residents: ${esc(people.source)}, counted once per street within ${people.radius_m} m of any of its sections.`:''}</div></details></div>`;
}
function co2TipHtml(i) {
  const x=ui.co2?co2Index():null;
  if(!x||x.band[i]<0)return '';
  const r=DATA.traffic.roads[i],k=x.streetOf[i],s=k>=0?x.streets[k]:null;
  return `${s?`<div class="s">${esc(s.name)}: ${co2Ordinal(s.rank)} to pedestrianise · −${co2Tonnes(s.t)} t CO₂ a year for the whole street${s.perHa!==null?` · ${co2Density(s)} residents per ha`:''}</div>`:''}<div class="s">This section: −${co2Tonnes(x.c.t_per_year[i])} t CO₂ a year (${co2Tonnes(x.c.t_per_year[i]/(r.len/1000))} t per km)</div>`;
}
// Selects the street's longest section and frames all of it.
function co2ShowStreet(k) {
  const s=co2Index()?.streets[k];if(!s)return;
  ui.selectedRoad=s.main;renderMobilityLab();focusRoads(s.roads);render();
}
// Closes every section of the street to cars in one change, or reopens them all if all are closed already.
function co2ToggleStreet(k) {
  const s=co2Index()?.streets[k];if(!s||!DATA.api)return;
  const all=s.roads.every(i=>ui.closedRoads.has(i));
  for(const i of s.roads) {
    if(all)ui.closedRoads.delete(i);
    else {ui.closedRoads.add(i);ui.crashes.delete(i);ui.crashSites.delete(i);}
  }
  planningChanged();
}
// Clicks inside the CO2 block; true when handled.
function co2Click(target) {
  const el=target.closest('[data-co2-csv],[data-co2-rank],[data-co2-weight],[data-co2-more],[data-co2-street],[data-co2-close]');
  if(!el)return false;
  if(el.dataset.co2Csv!==undefined)co2DownloadCsv();
  else if(el.dataset.co2Rank){ui.co2Rank=el.dataset.co2Rank;renderMobilityLab();render();}
  else if(el.dataset.co2Weight){ui.co2Weight=Number(el.dataset.co2Weight);renderMobilityLab();render();}
  else if(el.dataset.co2More!==undefined){ui.co2More=!ui.co2More;renderMobilityLab();}
  else if(el.dataset.co2Street)co2ShowStreet(Number(el.dataset.co2Street));
  else if(el.dataset.co2Close)co2ToggleStreet(Number(el.dataset.co2Close));
  return true;
}
// What the current plan saves: every pedestrianised section (planner or "Make car-free"; never a highway),
// plus every section that gave one lane each way to pavements, at its own lane change. Speed limits are
// not counted. Same per-road figures as above, so the total is their exact sum.
function co2PlanItems() {
  const x=co2Index();
  if(!x)return [];
  const roads=DATA.traffic.roads,items=[];
  for(const i of ui.closedRoads??[]) {
    const r=roads[i],t=x.c.t_per_year[i];
    if(r&&canPedestrianise(r)&&t>0)items.push({i,name:r.name||`Section ${i}`,action:'Pedestrianised',saved:t});
  }
  for(const [i,p] of ui.planning??[]) {
    const r=roads[i],t=x.c.t_per_year[i],pct=x.c.lane_pct[i];
    if(!r||!(p.lanes_removed>0)||ui.closedRoads?.has(i)||pct===null||!(t>0))continue;
    items.push({i,name:r.name||`Section ${i}`,action:'Lane given to pavements',saved:-t*pct/100});
  }
  return items;
}
function co2PlanTotal(items=co2PlanItems()){return items.reduce((n,it)=>n+it.saved,0);}
const co2Saved=t=>t>=0?`saves ${co2Tonnes(t)} t CO₂ a year`:`adds ${co2Tonnes(-t)} t CO₂ a year`;
function co2PlanHtml() {
  const items=co2PlanItems();
  if(!items.length)return '<div class="note">Pedestrianise a street or give up a lane: the tonnes your plan saves add up here.</div>';
  const groups=new Map();
  for(const it of items){const k=`${it.name}\u0000${it.action}`,g=groups.get(k)??{name:it.name,action:it.action,saved:0,n:0};g.saved+=it.saved;g.n++;groups.set(k,g);}
  const rows=[...groups.values()].sort((a,b)=>b.saved-a.saved);
  return `<div class="co2-plan"><div class="co2-big">Your plan ${esc(co2Saved(co2PlanTotal(items)))}</div>
    <table class="plan-table"><caption>${items.length} section${items.length===1?'':'s'} changed</caption><tbody>${rows.map(g=>
      `<tr><th scope="row"><bdi>${esc(g.name)}</bdi> · ${esc(g.action.toLowerCase())}${g.n>1?` (${g.n} sections)`:''}</th><td>${g.saved>=0?'−':'+'}${esc(co2Tonnes(Math.abs(g.saved)))} t</td></tr>`).join('')}</tbody></table>
    <button type="button" class="more" data-co2-csv>Download the breakdown (CSV)</button>
    <div class="note">Speed limits are not counted. Cars on changed streets vanish rather than detour, so this is what those streets stop emitting.</div></div>`;
}
// One row per changed section, to the tenth of a tonne.
function co2PlanCsv() {
  const roads=DATA.traffic.roads,q=s=>`"${String(s).replace(/"/g,'""')}"`;
  const items=co2PlanItems();
  const lines=[['section','street','class','action','co2_saved_t_per_year'].join(','),
    ...items.map(it=>[it.i,q(roads[it.i].name||''),roads[it.i].cls,q(it.action),it.saved.toFixed(1)].join(',')),
    ['total','','','',co2PlanTotal(items).toFixed(1)].join(',')];
  return lines.join('\n')+'\n';
}
function co2DownloadCsv() {
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([co2PlanCsv()],{type:'text/csv'}));
  a.download='co2-plan.csv';document.body.appendChild(a);a.click();a.remove();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}
// The badge on the map: the plan's total whenever something is changed, whatever panel is open.
let co2BadgeText=null;
function updateCo2Badge() {
  const el=typeof document!=='undefined'?document.getElementById('co2-total'):null;
  if(!el)return;
  const items=co2Index()?co2PlanItems():[];
  const text=items.length?`Your plan ${co2Saved(co2PlanTotal(items))}`:'';
  if(text===co2BadgeText)return;
  co2BadgeText=text;el.textContent=text;el.hidden=!text;
}
