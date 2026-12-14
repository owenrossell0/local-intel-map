"""Build a validated KMZ intel map from a config file and a list of pins.

The builder is deliberately fail-closed.  A pin does not enter the map
unless it has a real place in the configured taxonomy, usable
coordinates, and a dated source.  The placemark count is reconciled
(input - duplicates merged = output) and the finished KMZ is re-opened
and verified before the build is reported as successful.

No data ships with this package.  Regions, categories, and pins all come
from the caller's own config and pin files.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import xml.etree.ElementTree as ET

NS = "http://www.opengis.net/kml/2.2"
ET.register_namespace("", NS)

PIN_ID_RE = re.compile(r"PIN-[0-9a-f]{12}")
PLACEHOLDER_RE = re.compile(
    r"\bTBD\b|\bTODO\b|placeholder|\bunknown\b|unresolved|needs review|^\s*N/A\s*$|\?",
    re.IGNORECASE,
)
REQUIRED_FIELDS = (
    "name",
    "region",
    "town",
    "category",
    "lat",
    "lon",
    "event_date",
    "source",
    "placement_basis",
)

# Generic KML icon colours (aabbggrr), cycled across configured categories.
_COLOURS = ("ff2e7d32", "ff1565c0", "ffef6c00", "ff6a1b9a", "ffc62828", "ff00838f")


def _q(tag: str) -> str:
    return f"{{{NS}}}{tag}"


class ValidationError(ValueError):
    """Raised when a build is blocked; nothing is written."""


@dataclass(frozen=True)
class BuildResult:
    input_count: int
    duplicates_merged: int
    placemark_count: int
    output_path: Path


def stable_pin_id(name: str, lat: float, lon: float) -> str:
    """Deterministic ID from normalized name and coordinate.

    The same pin always gets the same ID, so rebuilding a map never
    churns identities.  A supplied ID is kept as-is (see ``validate_pins``),
    which lets a title be edited later without losing identity.
    """
    normalized = re.sub(r"\s+", " ", name.strip())
    coord = f"{lon},{lat},0"
    return "PIN-" + hashlib.sha256(f"{normalized}|{coord}".encode()).hexdigest()[:12]


def _is_placeholder(value: object) -> bool:
    return not str(value or "").strip() or bool(PLACEHOLDER_RE.search(str(value or "")))


def load_json(path: str | Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def validate_config(config: dict) -> None:
    errors = []
    for key in ("title", "regions", "categories"):
        if not config.get(key):
            errors.append(f"config is missing {key!r}")
    for key in ("regions", "categories"):
        values = config.get(key) or []
        if len(values) != len(set(values)):
            errors.append(f"config {key} contains duplicates")
        for value in values:
            if _is_placeholder(value):
                errors.append(f"config {key} contains a placeholder: {value!r}")
    if errors:
        raise ValidationError("CONFIG VALIDATION FAILED:\n" + "\n".join(errors))


def validate_pins(config: dict, pins: list[dict]) -> list[dict]:
    """Return pins with stable IDs attached, or raise ``ValidationError``.

    Gates, all fail-closed:
    - every required field present, including ``event_date`` and ``source``
      (an undated or unsourced item is not intel, it is a rumour);
    - ``event_date`` is a real ISO date -- the date the event happened,
      not the date it was found;
    - region and category are in the configured taxonomy, so legacy or
      mistyped labels can never silently enter a build;
    - town and name are not placeholders;
    - coordinates are numbers in range (never invent a point: an item
      with no locatable site simply does not get a pin);
    - supplied IDs are well-formed, and no ID is used twice.
    """
    regions = set(config["regions"])
    categories = set(config["categories"])
    errors: list[str] = []
    checked: list[dict] = []

    for index, raw in enumerate(pins):
        pin = dict(raw)
        label = pin.get("name") or f"pin #{index}"
        missing = [f for f in REQUIRED_FIELDS if pin.get(f) in (None, "")]
        if missing:
            errors.append(f"{label}: missing {', '.join(missing)}")
            continue
        if pin["region"] not in regions:
            errors.append(f"{label}: region {pin['region']!r} is not in the config taxonomy")
        if pin["category"] not in categories:
            errors.append(f"{label}: category {pin['category']!r} is not in the config taxonomy")
        if _is_placeholder(pin["town"]):
            errors.append(f"{label}: placeholder town {pin['town']!r}")
        if _is_placeholder(pin["name"]):
            errors.append(f"{label}: placeholder name")
        try:
            date.fromisoformat(str(pin["event_date"]))
        except ValueError:
            errors.append(f"{label}: event_date {pin['event_date']!r} is not an ISO date (YYYY-MM-DD)")
        try:
            lat, lon = float(pin["lat"]), float(pin["lon"])
        except (TypeError, ValueError):
            errors.append(f"{label}: lat/lon are not numbers")
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            errors.append(f"{label}: coordinates out of range ({lat}, {lon})")
            continue
        pin["lat"], pin["lon"] = lat, lon
        supplied = pin.get("id")
        if supplied and not PIN_ID_RE.fullmatch(str(supplied)):
            errors.append(f"{label}: malformed id {supplied!r} (expected PIN- plus 12 hex chars)")
            continue
        pin["id"] = supplied or stable_pin_id(pin["name"], lat, lon)
        checked.append(pin)

    seen: dict[str, str] = {}
    for pin in checked:
        if pin["id"] in seen and seen[pin["id"]] != pin["name"]:
            errors.append(f"duplicate id {pin['id']}: {seen[pin['id']]} / {pin['name']}")
        seen.setdefault(pin["id"], pin["name"])

    if errors:
        raise ValidationError(
            "PIN VALIDATION FAILED (build blocked, nothing written):\n"
            + "\n".join(errors[:50])
        )
    return checked


def dedupe_pins(pins: list[dict]) -> tuple[list[dict], int]:
    """Merge exact duplicates (same normalized name at the same point).

    Returns the kept pins and how many were merged away, so the caller
    can reconcile the count instead of trusting it.
    """
    kept: list[dict] = []
    seen: set[tuple[str, float, float]] = set()
    merged = 0
    for pin in pins:
        key = (
            re.sub(r"\W+", " ", pin["name"].lower()).strip(),
            round(pin["lat"], 6),
            round(pin["lon"], 6),
        )
        if key in seen:
            merged += 1
            continue
        seen.add(key)
        kept.append(pin)
    return kept, merged


def _folder(parent: ET.Element, name: str) -> ET.Element:
    for folder in parent.findall(_q("Folder")):
        if folder.findtext(_q("name")) == name:
            return folder
    folder = ET.SubElement(parent, _q("Folder"))
    ET.SubElement(folder, _q("name")).text = name
    return folder


def _style_id(index: int) -> str:
    return f"category-{index}"


def build_kml(config: dict, pins: list[dict]) -> bytes:
    """Render Region > Town > Category KML for already-validated pins."""
    root = ET.Element(_q("kml"))
    doc = ET.SubElement(root, _q("Document"))
    ET.SubElement(doc, _q("name")).text = config["title"]

    style_ids = {}
    for index, category in enumerate(config["categories"]):
        style_ids[category] = _style_id(index)
        style = ET.SubElement(doc, _q("Style"), {"id": _style_id(index)})
        icon_style = ET.SubElement(style, _q("IconStyle"))
        ET.SubElement(icon_style, _q("color")).text = _COLOURS[index % len(_COLOURS)]
        ET.SubElement(icon_style, _q("scale")).text = "1.0"

    # Stable folder order: config order for regions/categories, then town.
    region_order = {name: i for i, name in enumerate(config["regions"])}
    category_order = {name: i for i, name in enumerate(config["categories"])}
    ordered = sorted(
        pins,
        key=lambda p: (
            region_order[p["region"]],
            p["town"].lower(),
            category_order[p["category"]],
            p["name"].lower(),
        ),
    )

    for pin in ordered:
        category_folder = _folder(
            _folder(_folder(doc, pin["region"]), pin["town"]), pin["category"]
        )
        placemark = ET.SubElement(category_folder, _q("Placemark"))
        ET.SubElement(placemark, _q("name")).text = pin["name"]
        ET.SubElement(placemark, _q("styleUrl")).text = "#" + style_ids[pin["category"]]
        lines = []
        if pin.get("description"):
            lines.append(str(pin["description"]).strip())
        lines.append(f"Event date: {pin['event_date']}")
        lines.append(f"Source: {pin['source']}")
        lines.append(f"Placement: {pin['placement_basis']}")
        ET.SubElement(placemark, _q("description")).text = "\n".join(lines)
        extended = ET.SubElement(placemark, _q("ExtendedData"))
        data = ET.SubElement(extended, _q("Data"), {"name": "PinID"})
        ET.SubElement(data, _q("value")).text = pin["id"]
        point = ET.SubElement(placemark, _q("Point"))
        ET.SubElement(point, _q("coordinates")).text = f"{pin['lon']},{pin['lat']},0"

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def verify_kmz(payload: bytes, expected_count: int) -> int:
    """Re-open a built KMZ and check count and style references."""
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        if archive.namelist() != ["doc.kml"]:
            raise ValidationError(f"KMZ should contain only doc.kml, found {archive.namelist()}")
        root = ET.fromstring(archive.read("doc.kml"))
    count = len(root.findall(f".//{_q('Placemark')}"))
    defined = {
        el.get("id") for el in root.iter() if el.tag in (_q("Style"), _q("StyleMap"))
    }
    referenced = {
        el.text[1:] for el in root.iter(_q("styleUrl")) if el.text and el.text.startswith("#")
    }
    if count != expected_count:
        raise ValidationError(f"placemark count does not reconcile: expected {expected_count}, KMZ has {count}")
    if referenced - defined:
        raise ValidationError(f"unresolvable style references: {sorted(referenced - defined)}")
    return count


def build_map(config: dict, pins: list[dict], output_path: str | Path) -> BuildResult:
    """Validate, dedupe, build, reconcile, verify, then write.

    Nothing is written unless every gate passes and the count reconciles:
    input - duplicates merged = placemarks in the finished KMZ.
    """
    validate_config(config)
    checked = validate_pins(config, pins)
    kept, merged = dedupe_pins(checked)
    expected = len(pins) - merged
    if len(kept) != expected:
        raise ValidationError(
            f"count does not reconcile before build: {len(pins)} in - {merged} merged "
            f"!= {len(kept)} kept"
        )

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("doc.kml", build_kml(config, kept))
    payload = buffer.getvalue()
    count = verify_kmz(payload, expected)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(payload)
    return BuildResult(
        input_count=len(pins),
        duplicates_merged=merged,
        placemark_count=count,
        output_path=output_path,
    )
