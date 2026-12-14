import copy
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from local_intel_map import ValidationError, build_map, stable_pin_id
from local_intel_map.builder import load_json

ROOT = Path(__file__).resolve().parents[1]
CONFIG = load_json(ROOT / "examples" / "config.json")
PINS = load_json(ROOT / "examples" / "pins.json")
NS = {"k": "http://www.opengis.net/kml/2.2"}


class BuilderTests(unittest.TestCase):
    def build(self, pins, config=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name) / "map.kmz"
        return build_map(config or copy.deepcopy(CONFIG), pins, out), out

    def test_example_builds_and_reconciles(self):
        result, out = self.build(copy.deepcopy(PINS))
        self.assertEqual(result.input_count, 3)
        self.assertEqual(result.duplicates_merged, 0)
        self.assertEqual(result.placemark_count, 3)
        with zipfile.ZipFile(out) as archive:
            root = ET.fromstring(archive.read("doc.kml"))
        self.assertEqual(len(root.findall(".//k:Placemark", NS)), 3)
        folders = [el.text for el in root.findall(".//k:Folder/k:name", NS)]
        self.assertIn("Exampleton", folders)
        self.assertIn("Sampleville", folders)

    def test_stable_ids(self):
        self.assertEqual(stable_pin_id("A  Shop", 40.0, -86.0), stable_pin_id("A Shop", 40.0, -86.0))
        self.assertRegex(stable_pin_id("A Shop", 40.0, -86.0), r"^PIN-[0-9a-f]{12}$")

    def test_undated_or_unsourced_pin_blocks_build(self):
        for field in ("event_date", "source"):
            pins = copy.deepcopy(PINS)
            del pins[0][field]
            with self.assertRaises(ValidationError):
                self.build(pins)

    def test_bad_date_blocks_build(self):
        pins = copy.deepcopy(PINS)
        pins[0]["event_date"] = "sometime last spring"
        with self.assertRaises(ValidationError):
            self.build(pins)

    def test_non_canonical_taxonomy_blocks_build(self):
        for field, value in (("region", "Somewhere Else"), ("category", "Misc")):
            pins = copy.deepcopy(PINS)
            pins[0][field] = value
            with self.assertRaises(ValidationError):
                self.build(pins)

    def test_placeholder_town_and_bad_coordinates_block_build(self):
        pins = copy.deepcopy(PINS)
        pins[0]["town"] = "TBD"
        with self.assertRaises(ValidationError):
            self.build(pins)
        pins = copy.deepcopy(PINS)
        pins[0]["lat"] = 123.0
        with self.assertRaises(ValidationError):
            self.build(pins)

    def test_exact_duplicate_is_merged_and_counted(self):
        pins = copy.deepcopy(PINS)
        pins.append(copy.deepcopy(pins[0]))
        result, _ = self.build(pins)
        self.assertEqual((result.input_count, result.duplicates_merged, result.placemark_count), (4, 1, 3))

    def test_failed_build_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "map.kmz"
            pins = copy.deepcopy(PINS)
            pins[0]["region"] = "Nope"
            with self.assertRaises(ValidationError):
                build_map(copy.deepcopy(CONFIG), pins, out)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
