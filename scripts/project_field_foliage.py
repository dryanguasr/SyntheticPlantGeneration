"""Project the simulator's leaf triangles into the recorded Blender field view.

This diagnostic counts the union of leaf silhouettes, ignoring stems, fruit,
supports, terrain and material transparency. It does not read image colours,
estimate leaf area index, or infer occlusion or coverage in real photographs.
"""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw


def project(point_m, camera, scale):
    """Inverse rigid pose, Blender -Z view / +Y up to pixels +Y down."""
    pose = camera["matrix_world"]
    delta = [v / scale - row[3] for v, row in zip(point_m, pose)]
    x, y, z = (sum(delta[i] * pose[i][j] for i in range(3)) for j in range(3))
    if not camera["clip_start"] < -z < camera["clip_end"]:
        raise ValueError("Foliage crosses a clipping plane")
    k = camera["intrinsic_matrix"]
    return k[0][2] - k[0][0] * x / z, k[1][2] + k[1][1] * y / z


def projected_fraction(obj, camera, scale, sampling=3):
    """Rasterize double-sided triangles once per subpixel including overlaps."""
    width, height = camera["width"] * sampling, camera["height"] * sampling
    mask = Image.new("1", (width, height))
    draw = ImageDraw.Draw(mask)
    points = []
    faces = 0
    for line in obj.splitlines():
        if line.startswith("v "):
            x, y = project(tuple(map(float, line.split()[1:])), camera, scale)
            points.append((x * sampling, y * sampling))
        elif line.startswith("f "):
            indices = [int(v.split("/")[0]) for v in line.split()[1:]]
            if len(indices) != 3 or not all(1 <= i <= len(points) for i in indices):
                raise ValueError("Expected triangulated static field OBJ")
            draw.polygon([points[i - 1] for i in indices], fill=1)
            faces += 1
    if not faces:
        raise ValueError("No leaf faces")
    return 1 - mask.histogram()[0] / (width * height)


def measure(capture, gazebo):
    record = json.loads(capture.read_text(encoding="utf-8"))
    model = json.loads((gazebo / "identity.json").read_text(encoding="utf-8"))
    if (record["morphology_sha256"] != model["morphology_sha256"]
            or record["metres_per_scene_unit"] != model["metres_per_scene_unit"]):
        raise ValueError("Different tree or unit scale")
    obj = (gazebo / "meshes/foliage.obj").read_text(encoding="utf-8")
    return projected_fraction(obj, record["camera"], model["metres_per_scene_unit"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="Blender capture.json")
    parser.add_argument("gazebo", type=Path, help="SDF model directory")
    args = parser.parse_args()
    print(f"Projected foliage / frame: {measure(args.capture, args.gazebo):.2%}")
