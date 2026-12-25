import json
from pathlib import Path
from dynacity.traffic import TrafficModel, traffic_payload
from dynacity.viewer import render_viewer
data=json.JSONDecoder().raw_decode(Path('original.html').read_text(encoding='utf8').split('const DATA = ',1)[1])[0]
data['traffic']=traffic_payload(TrafficModel.load(Path(__file__).resolve().parents[2]/'datasets/traffic/beirut-traffic-20261024.json'))
roads=data['traffic']['roads']
print(len(roads),sum(bool(r.get('est')) for r in roads),data['traffic']['period'])
assert all(len(r['speed'])==24 for r in roads)
s=render_viewer(data)
def replace(a,b):
 global s
 assert a in s,a
 s=s.replace(a,b)
def block(a,b,c):
 global s
 i=s.index(a);j=s.index(b,i)
 s=s[:i]+c+s[j:]
import sys
if '--reference' in sys.argv:
    block('async function fetchTrafficFrames()', '// Degrees of body pitch',Path(__file__).with_name('reference.js').read_text())
else:
    block('async function fetchTrafficFrames()', '// Degrees of body pitch',"\n".join(Path(__file__).with_name(name).read_text() for name in ("decode.js","replay.js","adaptive.js","project.js","software.js")))
    replace('const deckProps = () => ({', '''const compactDisplay=matchMedia('(max-width: 760px), (pointer: coarse)').matches;
const deckProps = () => ({
  useDevicePixels:compactDisplay || softwareMode ? 1 : true,''')
    replace('canvasContextAttributes: { antialias: true }', 'pixelRatio:compactDisplay?1:devicePixelRatio, fadeDuration:compactDisplay?0:300, canvasContextAttributes: { antialias: !compactDisplay }')
    replace('    deckgl = new deck.MapboxOverlay', '''    useSoftwareFleet();
    if((compactDisplay || softwareMode) && shadowAuto){
      ui.shadows=false;
      $('t-shadows').setAttribute('aria-pressed','false');
    }
    deckgl = new deck.MapboxOverlay''')
    replace('_shadow: true', '_shadow: ui.shadows')
    replace('if (effect._calculateMatrices)', 'if (ui.shadows && effect._calculateMatrices)')
    replace('key = `${night}:${isDark()}', 'key = `${ui.shadows}:${night}:${isDark()}')
    replace('} else if (DATA.basemap?.context_tiles', '} else if (!(softwareMode && ui.traffic && map.getZoom()<15) && DATA.basemap?.context_tiles')
    replace('  if (a !== jamFrame) updateJam(a);', '  if (ui.lightTraffic && a !== jamFrame) updateJam(a);')
    replace('  refreshCameraGeometry(now);', '''  refreshCameraGeometry(now);
  if(useSoftwareFleet()){
    drawSoftwareFleet(now);
    const key=sceneCameraKey();
    if(softwareBase!==baseLayers || softwareCamera!==key){
      softwareBase=baseLayers; softwareCamera=key;
      deckgl.setProps({layers:plan2dFlatten([...baseLayers,...streetDetailLayers(),...intersectionDetailLayers(),...planningLayers(),...facilityLayers(),...(typeof clusterLayers==='function'?clusterLayers():[])])});
    }
    return;
  }
  if(softwareLayer)softwareLayer.hidden=true;
  softwareBase=null;''')
    replace('function closeTrafficSession() {', 'function closeTrafficSession() { cancelReplay();')
    replace('const wallDt = carTime === null ?', 'const wallDt = mobilityLab.paused || carTime === null ?')
    block('  // Build identity lookups only','  trafficMetrics = a.metrics;', '')
    replace('  if (!cars.length) return [];\n  const vp = !map', '  if (!trafficFrames.length) return [];\n  const vp = !map')
    replace('  for (const c of cars) c.pose = carPose(c);', '''  const a=trafficFrames[0], b=trafficFrames[1]??a;
      const layer=urbanFleet(a,b,b===a?0:clamp01((trafficClock-a.time_s)/(b.time_s-a.time_s)),zoom,centre,vp);
      if(layer)return layer;
      for(const c of cars)c.pose=carPose(c);''')
    replace('const [minZoom,radius]=c.detailed?[16.3,480]:[16.5,420];', 'const [minZoom,radius]=innerWidth<=680?[18,115]:[17,200];')
    replace('dataset.trafficCars = cars.length;', 'dataset.trafficCars = trafficMetrics.active;')
    replace('cancelReplay();', 'cancelReplay(); fleetView=null;')
    replace('if (trafficFrames.at(-1).time_s - trafficClock < 4 || trafficRevision !== simulationRevision()) fetchTrafficFrames();','if (trafficFrames.at(-1).time_s - trafficClock < 8) fetchTrafficFrames();')
replace('  const buffered = Math.max(0, trafficFrames.at(-1).time_s - trafficClock);','''  if (trafficClock >= 61 && replayPart === 6) {
    trafficFrames = replayStart.slice(); trafficClock = 1; replayPart = 1; resetJam();
    fetchTrafficFrames();
  }
  const buffered = Math.max(0, trafficFrames.at(-1).time_s - trafficClock);''')
replace("if(DATA.api && DATA.traffic && new URLSearchParams", "if(DATA.traffic && new URLSearchParams")
replace("trafficStyle: 'street'", "trafficStyle: 'colours'")
replace('hour: 8, roadHighlight:', "hour: Math.min(23,Math.max(0,parseInt(new URLSearchParams(location.search).get('hour')??'8',10)||0)), roadHighlight:")
replace('>Live cars<','>Replay cars<')
replace('No cars are drawn or sent; SUMO still simulates every car, and the comparison below is the same.', 'Shading uses all stopped vehicles in the recorded simulation.')
replace('pilot=mobilityPilotPanel()', "pilot=''")
replace('  renderMobilityLab();\n  $(\'traffic-playback-rate\').textContent = trafficEffectiveRate === 0 ? \'Buffering · playback paused\' : \'1× playback\';',"""  const lab=$('mobility-lab');
  if (!lab.firstChild) {
    lab.innerHTML='<div class="lever"><div class="t"><span id="replay-hour"></span> SUMO replay · 60 s loop</div><div class="note">All simulated vehicles included. Zoom in for individual 3D cars. Each hour loads a separate simulation and historical speed profile.</div><div class="seg"><button id="replay-toggle"></button><button id="replay-restart">Restart</button></div></div>';
    $('replay-toggle').onclick=()=>{mobilityLab.paused=!mobilityLab.paused;carTime=null;renderTraffic();};
    $('replay-restart').onclick=()=>{mobilityLab.paused=false;closeTrafficSession();cars=[];prepareCars();renderTraffic();};
  }
  $('replay-hour').textContent=hourLabel(ui.hour);
  $('replay-toggle').textContent=mobilityLab.paused?'Resume':'Pause';
  $('traffic-playback-rate').textContent=trafficError?'Replay unavailable':!trafficFrames.length?'Loading replay…':(mobilityLab.paused?'Paused · ':'')+Math.floor(trafficClock-1)+' / 60 s';""")
replace('>Hour</label>', '>Hour of day</label>')
replace('Starting SUMO traffic simulation…','Loading recorded SUMO trajectories…')
block('SUMO generates destination-based trips','Traffic colours shows','SUMO models destination-based trips, queues and junctions. ')
Path('dynacity/dist').mkdir(parents=True,exist_ok=True)
replace('Run `dynacity serve --snapshot … --bbed …` to describe scenarios here','Scenario editing is unavailable in replay mode')
Path('dynacity/dist/index.html').write_text(s,encoding='utf8')

