"""One field RGB, a visible-instance mask and a mesh audit in background Blender."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from uchuva_lsystem.blender_environment import LIGHTING_PROFILES
from uchuva_lsystem.blender_field_capture import render_field


def main():
    parser = argparse.ArgumentParser(description="Una vista de la planta serializada, con auditoría.")
    parser.add_argument("--plant", dest="plant_path", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--assets", type=Path, help="Directorio de recursos CC0 de Poly Haven")
    parser.add_argument("--view", choices=("plant", "branch", "detail"), default="branch")
    parser.add_argument("--azimuth", type=float, default=-70.0)
    parser.add_argument("--target-id", help="ID local de unidad reproductiva para mantener el sujeto")
    parser.add_argument("--light", choices=LIGHTING_PROFILES, default="clear_midday")
    parser.add_argument("--surface", choices=("field", "original"), default="field")
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--device", choices=("CPU", "CUDA", "OPTIX"), default="CPU")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    report = render_field(**vars(args))
    print("Capachos visibles", len(report["instances"]), "malla", report["mesh_status"])


if __name__ == "__main__":
    main()
