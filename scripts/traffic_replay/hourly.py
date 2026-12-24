"""Capture one hour under the same continuous demand settings as the live viewer."""
import gzip
import json
from pathlib import Path
import sys
import time

from dynacity.traffic import TrafficModel, road_events
from dynacity.traffic_sumo import Simulation


def capture(hour):
    start = time.monotonic()
    model = TrafficModel.load("datasets/traffic/beirut-traffic-20261024.json")
    events = road_events(model)
    sim = Simulation(model, hour, continuous=True)
    try:
        for part in range(6):
            batch = sim.advance(events, 10, include_initial=part == 0)
            frames = batch["frames"]
            assert [f["time_s"] for f in frames] == list(range(1 if not part else 2+10*part, 12+10*part))
            for frame in frames:
                frame["vehicles"] = [
                    [vid, round(x, 6), round(y, 6), round(a, 1), round(s, 2), edge, lane, typ, bits]
                    for vid, x, y, a, s, edge, lane, typ, bits in frame["vehicles"]
                ]
            payload = dict(hour=hour, frames=frames, network=batch["network"] if part == 0 else None)
            target = Path(f"hour-{hour}-{part}.bin")
            tmp = target.with_suffix(".tmp")
            tmp.write_bytes(gzip.compress(json.dumps(payload, separators=(",", ":")).encode(), 3, mtime=0))
            tmp.replace(target)
            print(hour, part, len(frames[-1]["vehicles"]), round(time.monotonic()-start), flush=True)
    finally:
        sim.close()


if __name__ == "__main__":
    capture(int(sys.argv[1]))
