/* Exercise the browser decoder against every published segment. */
const fs=require('node:fs'), path=require('node:path'), vm=require('node:vm');
const {gunzipSync}=require('node:zlib');
const {createHash}=require('node:crypto');
const assert=require('node:assert/strict');
const dir=process.argv[2] || 'dynacity/dist';
const sandbox={TextDecoder};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'decode.js'),'utf8'),sandbox);
const hashes=new Set(), summary=[];
const hours=process.argv.length>3?process.argv.slice(3).map(Number):Array.from({length:24},(_,i)=>i);
let identity;
for(const hour of hours){
  let time=0,changed=0,active,previous,total=0,bytes=0;
  for(let part=0;part<6;part++){
    const file=fs.readFileSync(path.join(dir,`fleet-${hour}-${part}.bin`));
    bytes+=file.length;
    const raw=gunzipSync(file);
    const body=sandbox.decodeFleet(raw.buffer.slice(raw.byteOffset,raw.byteOffset+raw.length));
    assert.equal(body.hour,hour);
    if(!part){
      identity??=body.network.road_identity_sha256;
      assert.ok(identity && identity===body.network.road_identity_sha256);
    }
    for(const f of body.frames){
      assert.equal(f.time_s,++time);
      assert.ok(f.signals.length>0 && f.signals.every(row=>row[4]));
      const [xs,ys,angle,speed,roads,lanes,bits]=f.cols;
      let count=0;
      for(let i=0;i<roads.length;i++){
        if(roads[i]===-2)continue;
        assert.ok(xs[i]>35000000 && xs[i]<36000000 && ys[i]>33000000 && ys[i]<34000000);
        assert.ok(roads[i]>=-1 && roads[i]<10818 && angle[i]>=0 && angle[i]<=3600 && speed[i]>=0);
        if(previous && previous[4][i]>=-1 && (previous[0][i]!==xs[i] || previous[1][i]!==ys[i]))changed++;
        count++;
      }
      assert.equal(count,f.metrics.active);
      previous=f.cols;
      total+=count;
      if(time===1){
        active=count;
        hashes.add(createHash('sha256').update(xs).update(ys).digest('hex'));
      }
    }
  }
  assert.equal(time,61);
  assert.ok(changed>0);
  summary.push({hour,active,total,changed,bytes});
}
assert.equal(hashes.size,hours.length);
console.log(JSON.stringify(summary,null,2));
