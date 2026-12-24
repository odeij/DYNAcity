"""Encode every live SUMO vehicle in typed, delta-coded columns."""
import gzip
import json
import struct
import sys
from pathlib import Path

import numpy as np


def pack(hour):
    keys = {}
    for part in range(6):
        path = Path(f"hour-{hour}-{part}.bin")
        batch = json.loads(gzip.decompress(path.read_bytes()))
        frames = batch["frames"]
        signals = frames[0]["signals"]
        batch["signals"] = signals
        vehicles = []
        for frame in frames:
            lamps = frame.pop("signals")
            assert len(lamps) == len(signals)
            assert all(a[:4] == b[:4] and a[5:] == b[5:] for a,b in zip(signals, lamps))
            frame["lights"] = "".join(row[4] for row in lamps)
            vs = frame.pop("vehicles")
            assert len(vs) == frame["metrics"]["active"]
            vehicles.append(vs)
            for v in vs:
                keys.setdefault(v[0], len(keys))
        n = len(keys)
        batch["width"] = n
        rows = np.zeros((7, len(frames), n), dtype="<i4")
        rows[4] = -2
        for t, vs in enumerate(vehicles):
            for key, x, y, angle, speed, edge, lane, kind, bits in vs:
                assert kind == "DEFAULT_VEHTYPE"
                road = edge.split(":")[0]
                rows[:,t,keys[key]] = (round(x*1e6), round(y*1e6), round(angle*10),
                                      round(speed*100), int(road) if road else -1, lane, bits)
            assert np.count_nonzero(rows[4,t] != -2) == len(vs)
        meta = json.dumps(batch, separators=(",", ":")).encode()
        meta += b" " * (-len(meta) % 4)
        payload = bytearray(struct.pack("<I", len(meta)) + meta)
        for field, dtype in zip(rows, ["<i4","<i4","<i2","<i2","<i2","i1","<i2"]):
            encoded = field.astype(dtype)
            assert np.array_equal(encoded, field)
            encoded[1:] = np.diff(encoded, axis=0)
            assert np.array_equal(np.cumsum(encoded,axis=0,dtype=dtype),field)
            payload.extend(encoded.T.copy().view(np.uint8).reshape(n, len(frames), -1).transpose(2,0,1).tobytes())
        out = Path(f"fleet-{hour}-{part}.bin")
        out.write_bytes(gzip.compress(payload, 5, mtime=0))
        print(out, len(vehicles[0]), out.stat().st_size, flush=True)


if __name__ == "__main__":
    pack(int(sys.argv[1]))

