"""Re-read field PNGs and compare the plant frame across interpreters.

Optional end-to-end test using the existing vision environment (Pillow).
Run with python tests/check_field_capture.py <capture directory> <Gazebo directory>.
"""
from collections import Counter
import json
import math
from pathlib import Path
import sys

from PIL import Image


def check_pair(capture, model):
    if capture["morphology_sha256"] != model["morphology_sha256"]:
        raise ValueError("Different morphology sources")
    if capture["metres_per_scene_unit"] != model["metres_per_scene_unit"]:
        raise ValueError("Different unit scales")
    targets = [o for o in model["organs"] if o["kind"] == "calyx"]
    expected = {o["unit_id"]: o for o in targets}
    centers = capture["calyx_centers_m"]
    if len(targets) != len(expected) or set(centers) != set(expected):
        raise ValueError("Mismatched or duplicate reproductive IDs")
    error = 0.0
    for k, point in centers.items():
        distance = math.dist(point, expected[k]["center_m"])
        if len(point) != 3 or not math.isfinite(distance) or distance > 1e-5:
            raise ValueError(f"Center mismatch for {k}: {distance} m")
        error = max(error, distance)
    seen = set()
    for item in capture["instances"].values():
        unit_id = item["unit_id"]
        if (unit_id not in centers or unit_id in seen
                or item["synthetic_appearance"] != expected[unit_id]["calyx_state"]
                or item["fruit_maturity"] != "unknown" or item["training_class_id"] is not None):
            raise ValueError(f"Invalid annotation for {unit_id}")
        seen.add(unit_id)
    return error


def verify(folder, model_folder):
    capture = json.loads((folder / "capture.json").read_text(encoding="utf-8"))
    model = json.loads((model_folder / "identity.json").read_text(encoding="utf-8"))
    error = check_pair(capture, model)
    width, height = (capture["camera"][k] for k in ("width", "height"))
    with Image.open(folder / capture["rgb"]) as rgb:
        if rgb.size != (width, height):
            raise ValueError("RGB size mismatch")
        rgb.verify()
    with Image.open(folder / capture["mask"]) as source:
        if source.size != (width, height):
            raise ValueError("Mask size mismatch")
        mask = source.convert("RGB")
    counts = Counter()
    bounds = {}
    for i, color in enumerate(mask.get_flattened_data() if hasattr(mask, "get_flattened_data") else mask.getdata()):
        if color == (0, 0, 0):
            continue
        counts[color] += 1
        x, y = i % width, i // width
        x0, y0, x1, y1 = bounds.get(color, (x, y, x, y))
        bounds[color] = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
    if len(counts) != len(capture["instances"]):
        raise ValueError("Instance count mismatch")
    for item in capture["instances"].values():
        color = tuple(item["color"])
        x0, y0, x1, y1 = bounds.pop(color)
        if (item["visible_pixels"] != counts[color] or
                item["bbox_xywh"] != [x0, y0, x1 - x0 + 1, y1 - y0 + 1]):
            raise ValueError(f"Mask mismatch for {item['unit_id']}")
    print(f"{len(counts)} visible masks, {len(capture['calyx_centers_m'])} centers, max error {error:.3g} m")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
