"""National grid sources entry point (serverless job task or local run): the transmission networks beyond the distributor's own, the
interconnectors, the distributor's transmission connection points and the transmission companies' easement vegetation surveys, written
into the landing volume in each source's native shape (grid.py). Usage:
  run_grid.py --src <dir containing generator/ and config/> --root /Volumes/<cat>/<schema>/landing
"""
import argparse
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
    from network import load_config
    import grid

    cfg = load_config(os.path.join(a.src, "config", "atlas.json"))
    t = time.time()
    out = grid.write_all(cfg, a.root, cfg["as_of"].replace("-", ""))
    print("grid", json.dumps(out), f"{time.time() - t:.1f}s", flush=True)
    return out


if __name__ == "__main__":
    main()
