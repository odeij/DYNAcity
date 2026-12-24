"""Losslessly delta-code quantized vehicle samples and deduplicate signal geometry."""
import gzip
import json
from pathlib import Path
import sys


def encode(data):
    tracks = {}
    signals = data["frames"][0]["signals"]
    data["signals"] = signals
    for index, frame in enumerate(data["frames"]):
        states = frame.pop("signals")
        assert len(states) == len(signals)
        assert all(a[:4] == b[:4] and a[5:] == b[5:] for a,b in zip(signals, states))
        frame["lights"] = "".join(row[4] for row in states)
        assert len(frame["lights"]) == len(states)
        for key, x, y, angle, speed, edge, lane, kind, bits in frame.pop("vehicles"):
            assert kind == "DEFAULT_VEHTYPE"
            row = [round(x*1e6), round(y*1e6), round(angle*10), round(speed*100), edge, lane, bits]
            if key not in tracks:
                tracks[key] = [key, index, row, [], row, index]
            else:
                track = tracks[key]
                prev = track[4]
                assert index == track[5]+1
                if row == prev:
                    track[3].append(0)
                else:
                    delta = [row[i]-prev[i] for i in range(4)]
                    if row[4:] != prev[4:]:
                        delta.extend(row[4:])
                    track[3].append(delta)
                track[4:] = [row, index]
    data["tracks"] = [track[:4] for track in tracks.values()]
    return data


def pack(hour):
    for part in range(6):
        src = Path(f"hour-{hour}-{part}.bin")
        dst = Path(f"sumo-{hour}-{part}.bin")
        if dst.exists():
            continue
        data = json.loads(gzip.decompress(src.read_bytes()))
        assert data["hour"] == hour
        blob = json.dumps(encode(data), separators=(",", ":")).encode()
        dst.write_bytes(gzip.compress(blob, 6, mtime=0))
        print(dst, dst.stat().st_size, flush=True)


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        pack(int(arg))
