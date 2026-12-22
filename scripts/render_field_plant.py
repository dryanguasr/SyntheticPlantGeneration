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
    parser.add_argument("--camera-from", type=Path, metavar="CAPTURE_JSON",
                        help="Repetir una vista plant de field_v3 con resolución, luz y exposición fijas")
    parser.add_argument("--view", choices=("plant", "branch", "detail"), help="Por defecto branch")
    parser.add_argument("--azimuth", type=float, help="Por defecto −70 grados")
    parser.add_argument("--elevation", type=float, help="Ángulo de la cámara sobre el horizonte en grados")
    parser.add_argument("--frame-box", nargs=4, type=float, metavar=("CX", "CY", "W", "H"),
                        help="Centro y tamaño relativos de referencia. Requiere --target-id.")
    parser.add_argument("--fstop", type=float, help="Apertura en la escala interna de Blender")
    parser.add_argument("--target-id", help="ID local de unidad reproductiva para mantener el sujeto")
    parser.add_argument("--plant-frame", nargs=4, type=float, metavar=("CX", "CY", "W", "H"),
                        help="Centro y tamaño relativos del arbusto, excluyendo tutores. Solo para plant.")
    parser.add_argument("--light", choices=LIGHTING_PROFILES, help="Por defecto clear_midday")
    parser.add_argument("--surface", choices=("field_v3", "field_v2", "field", "original"), default="field_v3")
    parser.add_argument("--width", type=int, help="Por defecto 960 píxeles")
    parser.add_argument("--height", type=int, help="Alto en píxeles. Por defecto se usa formato 4:3.")
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--device", choices=("CPU", "CUDA", "OPTIX"), default="CPU")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    report = render_field(**vars(args))
    print("Capachos visibles", len(report["instances"]), "malla", report["mesh_status"])


if __name__ == "__main__":
    main()
