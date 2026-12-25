let replayPart=0, replayStart=[], replayController=null;
const replayFiles=new Map();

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
  const key='/fleet-'+hour+'-'+part+'.bin';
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
    const raw=await new Response(bytes.stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    if(generation!==trafficGeneration)return;
    const body=decodeFleet(raw);
    if(generation!==trafficGeneration || hour!==ui.hour)return;
    if(body.hour!==hour || body.frames.at(-1).time_s!==11+10*part)throw Error('Wrong replay segment');
    const frames=body.frames;
    replayFiles.delete(key);
    replayFiles.set(key,bytes);
    if(replayFiles.size>8)replayFiles.delete(replayFiles.keys().next().value);
    if(!part){
      trafficNetwork=body.network;
      replayStart=frames;
      trafficClock=1;
      carTime=null;
      trafficMetrics=frames[0].metrics;
    }
    trafficFrames.push(...frames);
    replayPart++;
    if(!part){renderTraffic();drawFx();}
  }catch(e){
    if(generation===trafficGeneration){trafficError=e.message;renderTraffic();}
  }finally{if(generation===trafficGeneration)trafficFetch=false;}
}
