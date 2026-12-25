let softwareLayer, softwareBase, softwareCamera, softwareMode;
function useSoftwareFleet(){
  if(!map)return false;
  if(softwareMode===undefined){
    const gl=map.getCanvas().getContext('webgl2');
    const ext=gl?.getExtension('WEBGL_debug_renderer_info');
    const renderer=ext?gl.getParameter(ext.UNMASKED_RENDERER_WEBGL):'';
    softwareMode=/SwiftShader|llvmpipe|software rasterizer|softpipe/i.test(renderer);
  }
  return softwareMode && ui.traffic && !ui.lightTraffic && !plan2d.flat;
}

// On software GPUs avoid re-rasterizing the entire static city on each tick.
// Cache projected endpoints for one SUMO frame pair while the camera is fixed.
function drawSoftwareFleet(now){
  if(!softwareLayer){
    softwareLayer=document.createElement('canvas');
    softwareLayer.style.cssText='pointer-events:none;position:absolute;inset:0;width:100%;height:100%;z-index:1';
    $('scene').append(softwareLayer);
  }
  if(softwareLayer.hidden)softwareLayer.hidden=false;
  const width=map.getCanvas().clientWidth,height=map.getCanvas().clientHeight;
  if(softwareLayer.width!==width || softwareLayer.height!==height){
    softwareLayer.width=width;softwareLayer.height=height;
  }
  const ctx=softwareLayer.getContext('2d',{willReadFrequently:true});

  advanceCars(calm.matches?(carTime??now):now);
  const a=trafficFrames[0],b=trafficFrames[1]??a;
  if(!a){ctx.clearRect(0,0,width,height);return;}
  const cam=sceneCameraKey(),zoom=map.getZoom();
  if(!fleetView || fleetView.a!==a || fleetView.b!==b || fleetView.cam!==cam){
    const [x,y,angle,speed,road]=a.cols,[u,v,turn,,next]=b.cols;
    const box=map.getBounds();
    const w=box.getWest()*1e6-450,e=box.getEast()*1e6+450;
    const s=box.getSouth()*1e6-400,n=box.getNorth()*1e6+400;
    const rows=[[],[],[]], project=fleetProjection(map), bearing0=map.getBearing();
    const p={},q2={};
    for(let i=0;i<road.length;i++){
      if(road[i]===-2 || x[i]<w || x[i]>e || y[i]<s || y[i]>n || (DATA.traffic.roads[road[i]]?.lvl??0)<0)continue;
      project(x[i],y[i],p);
      const has=i<next.length && next[i]!==-2;
      const moved=has&&(x[i]!==u[i]||y[i]!==v[i]);
      if(moved)project(u[i],v[i],q2);
      const q=moved?q2:p;
      if(Math.min(p.x,q.x)>width+12 || Math.max(p.x,q.x)<-12 || Math.min(p.y,q.y)>height+12 || Math.max(p.y,q.y)<-12)continue;
      const bearing=(angle[i]/10-bearing0)*Math.PI/180;
      rows[speed[i]<80?0:speed[i]<450?1:2].push(p.x,p.y,q.x-p.x,q.y-p.y,bearing);
    }
    fleetView={a,b,cam,rows};
  }
  const t=b===a?0:clamp01((trafficClock-a.time_s)/(b.time_s-a.time_s));
  const length=Math.max(1.6,Math.min(42,4.4*512*2**zoom/33200000));
  const colors=['#de4029','#f2a52a','#046483'];
  let count=0;
  const dots=length<4;
  if(dots && (!softwareLayer.image || softwareLayer.image.width!==width || softwareLayer.image.height!==height)){
    softwareLayer.image=ctx.createImageData(width,height);
    softwareLayer.pixels=new Uint32Array(softwareLayer.image.data.buffer);
  }
  const pixels=softwareLayer.pixels, rgb=[0xff2940de,0xff2aa5f2,0xff836404];
  if(dots)pixels.fill(0);else ctx.clearRect(0,0,width,height);
  for(let k=0;k<3;k++){
    const r=fleetView.rows[k];
    count+=r.length/5;
    ctx.fillStyle=colors[k];
    for(let i=0;i<r.length;i+=5){
      const x=r[i]+r[i+2]*t,y=r[i+1]+r[i+3]*t;
      if(dots){
        const px=Math.round(x),py=Math.round(y);
        if(px>=0 && py>=0 && px<width-1 && py<height-1){
          const j=py*width+px;
          pixels[j]=pixels[j+1]=pixels[j+width]=pixels[j+width+1]=rgb[k];
        }
        continue;
      }
      const theta=r[i+4],co=Math.cos(theta),si=Math.sin(theta);
      ctx.setTransform(co,si,-si,co,x,y);
      ctx.fillRect(-length*.22,0,length*.44,length);
      if(length>9){
        ctx.fillStyle='#c8deea';ctx.fillRect(-length*.17,length*.2,length*.34,length*.2);
        ctx.fillStyle=colors[k];
      }
    }
    ctx.resetTransform();
  }
  if(dots)ctx.putImageData(softwareLayer.image,0,0);
  if(trafficDebug)Object.assign($('scene').dataset,{trafficMode:'software',trafficCars:String(a.metrics.active),
    trafficVisibleCars:String(count),trafficClock:trafficClock.toFixed(3)});
}
