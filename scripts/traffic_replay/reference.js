let replayPart=0, replayStart=[], replayController=null;
const replayFiles=new Map();

function unpackHour(body) {
  const frames=body.frames;
  for(const f of frames){
    f.vehicles=[];
    f.signals=body.signals.map((row,i)=>{
      const light=row.slice();
      light[4]=f.lights[i];
      return light;
    });
  }
  for(const [key,start,initial,changes] of body.tracks){
    let [x,y,a,s,edge,lane,bits]=initial;
    for(let n=0;n<=changes.length;n++){
      const d=changes[n-1];
      if(d){
        x+=d[0]; y+=d[1]; a+=d[2]; s+=d[3];
        if(d.length===7) [edge,lane,bits]=d.slice(4);
      }
      frames[start+n].vehicles.push([key,x/1e6,y/1e6,a/10,s/100,edge,lane,'DEFAULT_VEHTYPE',bits]);
    }
  }
  return frames;
}

function cancelReplay(){
  replayController?.abort();
  replayStart=[];
  replayPart=0;
  resetJam();
}

async function fetchTrafficFrames(){
  if(trafficFetch || !ui.traffic || trafficError || replayPart>=6) return;
  if(trafficFrames.length && trafficFrames.at(-1).time_s-trafficClock>12)return;
  const generation=trafficGeneration, part=replayPart, hour=ui.hour;
  const key='/sumo-'+hour+'-'+part+'.bin';
  const controller=new AbortController();
  replayController=controller;
  trafficFetch=true;
  try{
    let bytes=replayFiles.get(key);
    if(!bytes){
      if(!part)await new Promise(resolve=>setTimeout(resolve,160));
      if(generation!==trafficGeneration)return;
      const res=await fetch(key,{signal:controller.signal});
      if(!res.ok)throw Error('Replay file '+res.status);
      bytes=await res.blob();
    }
    const body=await new Response(bytes.stream().pipeThrough(new DecompressionStream('gzip'))).json();
    if(generation!==trafficGeneration || hour!==ui.hour)return;
    if(body.hour!==hour || body.frames.at(-1).time_s!==11+10*part)throw Error('Wrong replay segment');
    const frames=unpackHour(body);
    replayFiles.delete(key);
    replayFiles.set(key,bytes);
    if(replayFiles.size>18)replayFiles.delete(replayFiles.keys().next().value);
    if(!part){
      trafficNetwork=body.network;
      replayStart=frames;
      trafficClock=1;
      carTime=null;
      trafficMetrics=frames[0].metrics;
    }
    trafficFrames.push(...frames);
    replayPart++;
    renderTraffic();render();
  }catch(e){
    if(generation===trafficGeneration){trafficError=e.message;renderTraffic();}
  }finally{if(generation===trafficGeneration)trafficFetch=false;}
}
