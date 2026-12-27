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
  async function sample(zoom,action,warm=false){
    let prepMs=0,prepGap=0,prepFreeze=0;
    if(warm&&action==='close'&&typeof closurePrepared==='function'){
      const input=document.getElementById('q');
      input.value='close Hamra Street';
      const start=now();
      let last=start,changed=start,clock=trafficClock;
      input.dispatchEvent(new Event('input',{bubbles:true}));
      do{
        await frame();
        const n=now();
        prepGap=Math.max(prepGap,n-last);last=n;
        prepFreeze=Math.max(prepFreeze,n-changed);
        if(clock!==trafficClock){clock=trafficClock;changed=n;}
        assert(cityWorker===worker&&cityRunning&&!ui.closedRoads.size,'draft applied early or reset');
        assert(n-start<90000,'draft timeout');
      }while(!closurePrepared()||document.getElementById('closure-prep')?.hidden);
      prepMs=now()-start;
      // Leave a realistic input interval after the indicator appears.
      await wait(450);
    }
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
      input.value=action+' Hamra Street';
      document.getElementById('prompt').requestSubmit();
      submitMs=now()-t;
      assert(ui.closedRoads.size===(action==='close'?13:0),'wrong segment count '+ui.closedRoads.size);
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
      frames:times.length,ms:last-t,p95:times[Math.floor(times.length*.95)],worst:times.at(-1),maxFreeze,warm,prepMs,prepGap,prepFreeze,firstStep,workerCost,editCost,ready,submitMs,firstGap,ack,applied});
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
      if(zoom===16)for(let i=0;i<4;i++){await sample(zoom,'close',i>0);await sample(zoom,'reopen',i>0);}
    }
    result.passed=true;
  }catch(e){result.error=String(e);result.stack=e.stack;}
  await report();
})();
