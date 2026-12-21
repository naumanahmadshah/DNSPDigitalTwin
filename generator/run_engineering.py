"""Engineering sources entry point (serverless job task or local run): the substation plant and its hierarchy, the records other
systems hold about it, the engineering documents and drawings, and the inspection evidence, all written into the landing volume in
each system's native shape. Usage:
  run_engineering.py --src <dir containing generator/ and config/> --root /Volumes/<cat>/<schema>/landing
"""
import argparse
import datetime as dt
import json
import os
import sys
import time


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--root", required=True)
    a, _ = ap.parse_known_args(argv)
    sys.path.insert(0, os.path.join(a.src, "generator"))
    from network import Network, load_config
    import plant as P
    import plant_history
    import drawings
    import evidence

    cfg = load_config(os.path.join(a.src, "config", "atlas.json"))
    t = time.time()
    net = Network(cfg).build()
    stamp = cfg["as_of"].replace("-", "")
    end = dt.date.fromisoformat(cfg["as_of"])
    plant = P.Plant(net).build()
    out = dict(plant=P.write_plant(plant, a.root, stamp))
    print("plant", json.dumps(out["plant"]), f"{time.time() - t:.1f}s", flush=True)
    res, extras, truth = plant_history.write_all(plant, a.root, stamp, end)
    out["records"] = res
    print("records", json.dumps(res), f"{time.time() - t:.1f}s", flush=True)
    out["evidence"] = evidence.write_all(plant, a.root, stamp, end, extras, os.path.join(a.src, "generator", "media"), truth)
    print("evidence", json.dumps(out["evidence"]), f"{time.time() - t:.1f}s", flush=True)
    out["documents"] = drawings.write_all(plant, a.root, stamp, end, extras, truth)
    print("documents", json.dumps(out["documents"]), f"{time.time() - t:.1f}s", flush=True)
    path = os.path.join(a.root, "_generator", "engineering_truth.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(truth, f)
    return out


if __name__ == "__main__":
    main()
