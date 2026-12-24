const fleetTypes = [Int32Array,Int32Array,Int16Array,Int16Array,Int16Array,Int8Array,Int16Array];

// Each segment is independent. Transpose byte planes into frame-major arrays
// and undo signed deltas, including wraparound for changes in road and speed.
function decodeFleet(buffer) {
  const size = new DataView(buffer).getUint32(0,true);
  const body = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer,4,size)));
  const n = body.width, count = body.frames.length, length = n * count;
  let offset = 4+size;
  for (const f of body.frames) {
    f.signals = body.signals.map((row,i)=>{
      const lamp=row.slice(); lamp[4]=f.lights[i]; return lamp;
    });
    f.cols=[];
  }
  for (const Type of fleetTypes) {
    const width=Type.BYTES_PER_ELEMENT;
    const planes=new Uint8Array(buffer,offset,width*length);
    const values=new Type(length);
    offset+=planes.length;
    for(let i=0;i<n;i++){
      let value=0;
      for(let t=0,k=i*count;t<count;t++,k++){
        let d=planes[k];
        if(width>1)d|=planes[k+length]<<8;
        if(width===4)d|=(planes[k+2*length]<<16)|(planes[k+3*length]<<24);
        value=(value+d)|0;
        values[t*n+i]=value;
      }
    }
    body.frames.forEach((frame,t)=>frame.cols.push(values.subarray(t*n,(t+1)*n)));
  }
  if(offset!==buffer.byteLength)throw Error('Invalid replay length');
  return body;
}
