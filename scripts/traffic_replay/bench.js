(async()=>{
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  const report=async data=>fetch('/results',{method:'POST',body:JSON.stringify(data)});
  try{
    const start=performance.now();
    while(!trafficFrames.length || !map || !deckgl){
      if(performance.now()-start>90000)throw Error('startup timeout '+trafficError);
      await wait(100);
    }
    const startup=Math.round(performance.now());
    const gl=document.createElement('canvas').getContext('webgl2');
    const ext=gl?.getExtension('WEBGL_debug_renderer_info');
    const renderer=ext?gl.getParameter(ext.UNMASKED_RENDERER_WEBGL):'unknown';
    const rows=[];
    for(const zoom of [12,16,18]){
      map.jumpTo({center:[35.482,33.895],zoom,pitch:zoom>15?40:0,bearing:0});
      await wait(3000);
      const times=[], t0=performance.now(), clock=trafficClock;
      let last=t0;
      while(last-t0<10000 || times.length<8){
        await new Promise(requestAnimationFrame);
        const now=performance.now();
        times.push(now-last);last=now;
        if(last-t0>30000)break;
      }
      const stats=document.getElementById('scene').dataset;
      times.sort((a,b)=>a-b);
      rows.push({zoom,mode:stats.trafficMode,active:trafficMetrics.active,visible:+stats.trafficVisibleCars,
        fps:+(times.length*1000/(last-t0)).toFixed(2),p95ms:Math.round(times[Math.floor(.95*times.length)]),
        from:clock,to:trafficClock,frames:times.length});
      if(trafficError || clock===trafficClock || !Number(stats.trafficVisibleCars))throw Error(JSON.stringify(rows)+' '+trafficError);
    }
    await report({startup,renderer,width:innerWidth,height:innerHeight,dpr:devicePixelRatio,ua:navigator.userAgent,rows});
  }catch(e){await report({error:String(e),stack:e.stack});}
})();
