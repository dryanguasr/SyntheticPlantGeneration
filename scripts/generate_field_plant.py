"""Generate one morphology, validation and optional static simulator model."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from uchuva_lsystem.field_architecture import CANOPIES, generate_field_plant, TRAINING_SYSTEMS
from uchuva_lsystem.validation import validate_morphology_tree


def generate(output: Path, *, seed: int, training: str, vigor=1.0, canopy="open", light_azimuth_deg=None,
             lod: int | None = None):
    if output.exists():
        raise FileExistsError(output)
    plant = generate_field_plant(seed, training, vigor=vigor, canopy=canopy, light_azimuth_deg=light_azimuth_deg)
    recipe = plant.metadata["field_architecture"]
    report = validate_morphology_tree(plant)
    report.update(seed=seed, script_version=plant.script_version, parameter_preset=plant.parameter_preset,
                  training=training, canopy=canopy, proxy_contact_counts=recipe["proxy_contact_counts"],
                  mesh_validation="pending", human_validation="pending")
    output.mkdir(parents=True)
    for name, data in (("morphology_tree", plant.to_dict()), ("validation_report", report)):
        with (output / f"{name}_seed_{seed}.json").open("x", encoding="utf-8") as stream:
            json.dump(data, stream, allow_nan=False, ensure_ascii=False, separators=(",", ":"))
    if report["errors"]:
        raise ValueError(f"Morfología inválida. Revisa {output} antes de interpretarla.")
    if lod is not None:
        from uchuva_gazebo.static_plant import write_static_plant

        manifest = write_static_plant(plant, output / "gazebo", lod=lod,
                                      metres_per_scene_unit=0.01 / recipe["scene_units_per_cm"])
        print("Gazebo", manifest["counts"])
    return report


def main():
    parser = argparse.ArgumentParser(description="Una uchuva experimental por directorio nuevo.")
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--training", choices=TRAINING_SYSTEMS, required=True)
    parser.add_argument("--vigor", type=float, default=1.0)
    parser.add_argument("--canopy", choices=CANOPIES, default="open")
    parser.add_argument("--light-azimuth-deg", type=float, help="Dirección de crecimiento hacia la luz desde +X")
    parser.add_argument("--lod", type=int, choices=(0, 1, 2), help="Exportar también SDF estático")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = generate(**vars(args))
    print("Morfología", report["status"], "nodos", report["summary"]["node_count"])
    print("Contactos aproximados", report["proxy_contact_counts"])


if __name__ == "__main__":
    main()
