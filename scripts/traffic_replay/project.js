// Mercator's ground plane projects through a homography. Recover its two
// axes from five MapLibre samples per camera, then project the fleet in bulk.
function fleetProjection(map){
  const center=map.getCenter(), lat=center.lat*Math.PI/180;
  const dx=360*96/(512*2**map.getZoom());
  const merc=y=>Math.asinh(Math.tan(y));
  const origin=merc(lat), step=dx*Math.PI/180;
  const c=map.project(center);
  function axis(a,b){
    const x=a.x-b.x, y=a.y-b.y;
    const g=Math.abs(x)>Math.abs(y)?(2*c.x-a.x-b.x)/x:(2*c.y-a.y-b.y)/y;
    return [a.x*(1+g)-c.x,a.y*(1+g)-c.y,g];
  }
  const [ax,ay,ag]=axis(map.project([center.lng+dx,center.lat]),map.project([center.lng-dx,center.lat]));
  const north=s=>map.project([center.lng,Math.atan(Math.sinh(origin+s*step))*180/Math.PI]);
  const [bx,by,bg]=axis(north(1),north(-1));
  return (lon,y,p)=>{
    const u=(lon*1e-6-center.lng)/dx,v=(merc(y*Math.PI/180e6)-origin)/step;
    const w=1+ag*u+bg*v;
    p.x=(ax*u+bx*v+c.x)/w;
    p.y=(ay*u+by*v+c.y)/w;
  };
}
