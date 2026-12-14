"""Command line: python -m local_intel_map --config c.json --pins p.json --out map.kmz"""

from __future__ import annotations

import argparse
import sys

from .builder import ValidationError, build_map, load_json


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="local-intel-map",
        description="Build a validated KMZ intel map from a config and a pins JSON file.",
    )
    parser.add_argument("--config", required=True, help="JSON with title, regions, categories")
    parser.add_argument("--pins", required=True, help="JSON list of pins (or an object with a 'pins' list)")
    parser.add_argument("--out", required=True, help="output .kmz path")
    args = parser.parse_args(argv)

    pins = load_json(args.pins)
    if isinstance(pins, dict):
        pins = pins.get("pins", [])
    try:
        result = build_map(load_json(args.config), pins, args.out)
    except ValidationError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        return 2
    print(
        f"{result.input_count} pins in - {result.duplicates_merged} duplicates merged "
        f"= {result.placemark_count} placemarks -> {result.output_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
