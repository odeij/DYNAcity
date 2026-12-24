from pathlib import Path
import json,gzip,zlib
from compact import pack

for part in range(6):
    path=Path(f"hour-17-{part}.bin")
    d=json.loads(gzip.decompress(path.read_bytes()))
    for f in d["frames"]:
        f["vehicles"]=[v for v in f["vehicles"] if zlib.crc32(v[0].encode())%6==0]
    path.write_bytes(gzip.compress(json.dumps(d).encode(),1))
pack(17)
