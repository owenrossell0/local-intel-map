# local-intel-map

A small, fail-closed builder for local intelligence maps: it turns a JSON
list of dated, sourced development items into a KMZ you can open in Google
Earth, organised as **Region > Town > Category**.

Early stage, and honest about it: this is the generalised core of tooling I
built for my own daily commercial real estate research, with all of my data
left out. There is no dataset here, no scraper, and no hosted service — just
the builder and the validation rules that keep a research map from quietly
going stale or wrong.

## Why

Local development intel lives in council agendas, zoning dockets, permit
records, tenant announcements, and local news. Enterprise data platforms
are expensive and often stale at that level, so independent brokers and
small teams track it by hand in spreadsheets and Google Earth. Hand-kept
maps rot in predictable ways: undated pins, duplicate pins, mistyped
regions, placeholder towns, and counts that drift with nobody noticing.

This tool makes those failures build errors instead.

## The gates

A build writes nothing unless every pin passes:

- **Dated source required.** Every pin needs an `event_date` (the date the
  event happened, not the date you found it) and a `source`. An undated or
  unsourced item is a rumour, not intel.
- **Configured taxonomy only.** Regions and categories come from your
  config file. A legacy or mistyped label blocks the build rather than
  creating a stray folder.
- **No placeholders, no invented points.** `TBD` towns and out-of-range
  coordinates are rejected. Each pin records its `placement_basis`, so an
  approximate point is labelled approximate. An item with no locatable
  site simply does not get a pin.
- **Stable IDs.** Pins get a deterministic `PIN-…` ID from name and
  coordinate; a supplied ID is kept, so editing a title later does not
  lose identity. Duplicate IDs block the build.
- **Dedupe with a count.** Exact duplicates (same name, same point) are
  merged and counted, never silently dropped.
- **Count reconciliation.** Input − duplicates merged must equal the
  placemarks in the finished KMZ, which is re-opened and verified —
  including that every style reference resolves — before anything is
  written.

## Quickstart

Requires Python 3.10+. No dependencies.

```sh
python -m local_intel_map \
  --config examples/config.json \
  --pins examples/pins.json \
  --out example.kmz
# 3 pins in - 0 duplicates merged = 3 placemarks -> example.kmz
```

The example data is entirely fictional (Exampleton, Sampleville). Copy
`examples/config.json`, put your own regions and categories in it, and
write your pins in the shape shown in `examples/pins.json`:

| Field | Meaning |
|---|---|
| `name` | Pin title, e.g. `Corner Shops (APPROVED)` |
| `region`, `town`, `category` | Folder path; region/category must be in the config |
| `lat`, `lon` | Coordinates you can defend |
| `event_date` | ISO date the event happened (`YYYY-MM-DD`) |
| `source` | Where the fact came from, specific enough to re-check |
| `placement_basis` | How the point was located (parcel, address, approximate…) |
| `description` | Optional plain-English detail |
| `id` | Optional existing `PIN-…` ID to preserve |

As a library:

```python
from local_intel_map import build_map
from local_intel_map.builder import load_json

result = build_map(load_json("config.json"), load_json("pins.json"), "map.kmz")
print(result.placemark_count)
```

## Tests

```sh
python -m unittest discover -s tests -v
```

## Status and limits

Version 0.1.0. JSON in, KMZ out. It does not fetch, geocode, or verify
sources for you — it enforces that you recorded one, with a date. Likely
next steps if it proves useful to anyone else: KML/CSV input, per-category
icons, and contradiction warnings (a pin titled APPROVED whose text says
denied should not ship quietly).

## License

MIT. See [LICENSE](LICENSE).
