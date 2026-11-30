"""python -m hpx <stage> [...]   stages: ingest match sales rsi model report all; optional: london rent"""
from __future__ import annotations

import argparse
import importlib

STAGES = ["ingest", "match", "sales", "rsi", "model", "report"]
MODULES = {"ingest": "ingest", "match": "match", "sales": "sales", "rsi": "rsi", "model": "models", "report": "report", "london": "london", "rent": "rent", "homes": "homes"}


def main() -> None:
    ap = argparse.ArgumentParser(prog="hpx", description=__doc__)
    ap.add_argument("stages", nargs="+", choices=STAGES + ["london", "rent", "homes", "all"])
    args = ap.parse_args()
    stages = STAGES if "all" in args.stages else args.stages
    for s in stages:
        importlib.import_module(f"hpx.{MODULES[s]}").run()


if __name__ == "__main__":
    main()
