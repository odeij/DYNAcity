(async()=>{
  const base=performance.now(),result={ua:navigator.userAgent,width:innerWidth,height:innerHeight,dpr:devicePixelRatio,rows:[]};
  const now=()=>Math.round(performance.now());
  const report=()=>fetch('/results',{method:'POST',body:JSON.stringify(result)});
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  async function until(check,label,ms=365000){
    const t=now();
    while(!check()){
      if(cityFailed||now()-t>ms)throw Error(label+' '+sumoStatus+' '+trafficError);
      await wait(50);
    }
  }
  const frame=()=>new Promise(requestAnimationFrame);
  const stats=()=>({time:trafficClock,cars:trafficMetrics?.active,entered:trafficMetrics?.entered,held:trafficMetrics?.held,
    revision:trafficMetrics?.revision,visible:+document.getElementById('scene').dataset.trafficVisibleCars});
  let worker;
  const assert=(ok,msg)=>{if(!ok)throw Error(msg);};
  async function sample(zoom,action,road='Hamra Street'){
    const predicted=typeof targetKey==='string'&&targetKey?JSON.parse(targetKey):[];
    const predictedRoad=predicted.length?DATA.traffic.roads[predicted[0]].name:null;
    const expected=action==='close'?matchRoad(road)[0].filter(i=>canPedestrianise(DATA.traffic.roads[i])):[];
    const cacheHit=!!action&&!!openFrame?.follow&&JSON.stringify(expected)===JSON.stringify(predicted);
    const before=stats(),t=now(),times=[];
    const ready=typeof openFrame!=="undefined"&&!!openFrame;
    let firstStep=null,workerCost=null,editCost=null;
    const observe=({data})=>{
      if(data.edited)editCost=data.ms;
      if(data.metrics?.revision>before.revision&&firstStep===null){
        firstStep=now()-t;workerCost=data.cost;
      }
    };
    if(action)worker.addEventListener('message',observe);
    let submitMs=null,firstGap=null;
    let last=t,ack=null,applied=null,lastClock=before.time,lastChange=t,maxFreeze=0;
    if(action){
      const input=document.getElementById('q');
      input.value=action+' '+road;
      input.dispatchEvent(new Event('input',{bubbles:true}));
      document.getElementById('prompt').requestSubmit();
      submitMs=now()-t;
      assert(expected.length===(action==='close'?(road==='Hamra Street'?13:8):0)&&ui.closedRoads.size===expected.length&&expected.every(i=>ui.closedRoads.has(i)),'wrong segment count '+ui.closedRoads.size);
    }
    do{
      await frame();
      const n=now();if(!times.length)firstGap=n-t;times.push(n-last);last=n;
      assert(cityWorker===worker&&cityRunning&&trafficClock>=lastClock,'reset or stopped');
      maxFreeze=Math.max(maxFreeze,n-lastChange);
      if(trafficClock>lastClock){lastClock=trafficClock;lastChange=n;}
      if(action&&ack===null&&sumoStatus.startsWith('Edit applied')&&sumoStatus!==result.lastAck){
        ack=n-t;result.lastAck=sumoStatus;
      }
      if(action&&applied===null&&trafficMetrics.revision>before.revision)applied=n-t;
      if(n-t>105000)break;
    }while(last-t<10000||times.length<8||trafficClock<=before.time||trafficMetrics.entered<=before.entered||(action&&applied===null));
    worker.removeEventListener("message",observe);
    times.sort((a,b)=>a-b);
    const after=stats();
    result.rows.push({zoom,action:action||'running',before,after,fps:+(times.length*1000/(last-t)).toFixed(2),
      frames:times.length,ms:last-t,p95:times[Math.floor(times.length*.95)],worst:times.at(-1),maxFreeze,road,predictedRoad,cacheHit,firstStep,workerCost,editCost,ready,submitMs,firstGap,ack,applied});
    assert(after.time>before.time&&after.entered>before.entered&&after.visible>0,'no progress');
    if(action)assert(applied!==null&&after.held>0===(action==='close'),'closure state');
  }
  try{
    await until(()=>trafficFrames.length&&map&&deckgl&&document.querySelector('[data-start-city]'),'viewer');
    result.viewer=now();
    const gl=document.createElement('canvas').getContext('webgl2');
    const ext=gl?.getExtension('WEBGL_debug_renderer_info');
    result.renderer=ext?gl.getParameter(ext.UNMASKED_RENDERER_WEBGL):'unknown';
    const start=now();
    document.querySelector('[data-start-city]').click();
    await until(()=>cityRunning&&trafficFrames.length,'start');
    result.startup=now()-start;result.first=stats();worker=cityWorker;
    await until(()=>trafficClock>1.1,'motion');
    result.motion=now()-start;
    for(const zoom of [12,16,18]){
      map.jumpTo({center:[35.482,33.895],zoom,pitch:zoom>15?40:0,bearing:0});
      await wait(3000);
      await sample(zoom);
      if(zoom===16)for(const road of ['Hamra Street','Hamra Street','Hamra Street',"Jeanne d'Arc Street"]){
        await sample(zoom,'close',road);await sample(zoom,'reopen',road);
      }
    }
    result.passed=true;
  }catch(e){result.error=String(e);result.stack=e.stack;}
  await report();
})();
