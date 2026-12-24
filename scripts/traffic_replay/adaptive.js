// Full fleet at street scale, simplified meshes at neighbourhood scale and
// one instanced point per car at city scale. Never decimate the fleet.
let fleetView=null;
function urbanFleet(a,b,f,zoom,centre,vp) {
  const bounds=map?map.getBounds().toArray():vp?.getBounds?.();
  const rect=bounds && (Array.isArray(bounds[0])?[...bounds[0],...bounds[1]]:bounds);
  const narrow=innerWidth<=680;
  const points=zoom<(narrow?16:15);
  const [xs,ys,angles,speeds,roads,lanes,lights]=a.cols;
  const [bx,by,ba,bs,br]=b.cols;
  const signature=[points,zoom,centre?.[0],centre?.[1],...(rect||[])].join('/');
  if(!fleetView || fleetView.a!==a || fleetView.b!==b || fleetView.signature!==signature){
    const ids=[];
    // Candidate set covers both endpoints plus 40 m. Vehicles crossing the
    // viewport boundary remain in motion until they have cleared the edge.
    const [west,south,east,north]=rect||[-180,-90,180,90];
    const w=west*1e6-450, e=east*1e6+450, lo=south*1e6-370, hi=north*1e6+370;
    for(let i=0;i<roads.length;i++){
      if(roads[i]===-2)continue;
      const present=i<br.length && br[i]!==-2;
      const x=present?bx[i]:xs[i],y=present?by[i]:ys[i];
      if((xs[i]<w && x<w)||(xs[i]>e && x>e)||(ys[i]<lo && y<lo)||(ys[i]>hi && y>hi))continue;
      if((DATA.traffic.roads[roads[i]]?.lvl??0)<0)continue;
      ids.push(i);
    }
    fleetView={a,b,signature,ids,points};
    if(points){
      cars=[];
      fleetView.xyz=new Float64Array(ids.length*3);
      fleetView.rgba=new Uint8Array(ids.length*4);
      for(let j=0;j<ids.length;j++){
        const i=ids[j],v=speeds[i];
        fleetView.rgba.set(v<80?[250,85,54,235]:v<450?[255,178,42,245]:[12,130,159,245],4*j);
        fleetView.xyz[j*3+2]=.7+(DATA.traffic.roads[roads[i]]?.deck??0);
      }
    }else{
      cars=ids.map(i=>({key:'vehicle-'+i,i:roads[i],lane:lanes[i],signals:lights[i],
        type:'DEFAULT_VEHTYPE',bodyPitch:0,pose:{position:[0,0,.04],orientation:[0,0,0]}}));
    }
  }
  const {ids,xyz}=fleetView;
  for(let j=0;j<ids.length;j++){
    const i=ids[j],t=i<br.length && br[i]!==-2?f:0;
    const x=(t?xs[i]+(bx[i]-xs[i])*t:xs[i])/1e6;
    const y=(t?ys[i]+(by[i]-ys[i])*t:ys[i])/1e6;
    if(points){xyz[3*j]=x;xyz[3*j+1]=y;continue;}
    const c=cars[j],p=c.pose.position;
    p[0]=x;p[1]=y;
    c.speed=(t?speeds[i]+(bs[i]-speeds[i])*t:speeds[i])/100;
    c.braking=!!(lights[i]&8)||speeds[i]<10;
    c.pose.orientation[1]=90-(angles[i]+(t?((ba[i]-angles[i]+5400)%3600-1800)*t:0))/10;
  }
  if(trafficDebug){
    Object.assign($('scene').dataset,{trafficCars:String(a.metrics.active),
      trafficVisibleCars:String(ids.length),trafficClock:trafficClock.toFixed(3),
      trafficMode:points?'points':zoom<(narrow?18:17)?'simple':'street'});
  }
  if(!points)return null;
  return [new deck.ScatterplotLayer({id:'fleet-points',data:{length:ids.length,attributes:{
    getPosition:{value:xyz,size:3},getFillColor:{value:fleetView.rgba,size:4}}},
    radiusUnits:'meters',getRadius:1.8,radiusMinPixels:.85,radiusMaxPixels:3,
    pickable:false,stroked:false,antialiasing:false})];
}
