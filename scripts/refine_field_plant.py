"""Rebuild one field plant and reduce hard mesh intersections without rendering."""

import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from uchuva_lsystem.blender_environment import audit_plant_ground_clearance
from uchuva_lsystem.blender_field_surface import shape_field_flowers
from uchuva_lsystem.blender_geometry import (
    CM_TO_BLENDER_UNIT, audit_scene_mesh_collisions, build_geometry_from_morphology,
    create_cultivation_supports,
)
from uchuva_lsystem.blender_pose_repair_v2 import repair_size_preserving_poses
from uchuva_lsystem.blender_reproductive_orientation import audit_calyx_orientation
from uchuva_lsystem.blender_scene import cleanup_scene, create_project_materials
from uchuva_lsystem.collisions import audit_proxy_contacts
from uchuva_lsystem.field_architecture import PLANT_ID, VERSION, field_support
from uchuva_lsystem.morphology import Plant
from uchuva_lsystem.nodal_repulsion import KEY, axes, dot, joint_angles, joint_candidates, joint_direction, unit
from uchuva_lsystem.organ_frames import branch_direction_3d
from uchuva_lsystem.reproductive_space import digest as _digest
from uchuva_lsystem.scene import CultivationScene, PlantInstance
from uchuva_lsystem.validation import validate_morphology_tree


def _candidate_policy(step):
    """Optional pedicel search along and inside the original excursion cone.

    At the excursion limit, changing either world angle alone may leave the
    permitted cone. Sweep in the tangent plane around the input direction
    instead. Keep the original leaf search and all collision tests.
    """
    if step is None:
        return None
    if not math.isfinite(step) or not 0 < step < 15:
        raise ValueError("El paso del pedicelo debe estar entre 0 y 15 grados, sin incluirlos")

    def candidates(before, input_direction, *, kind, limit, excursion_limit_deg=None):
        if kind != "reproductive":
            return joint_candidates(before, input_direction, kind=kind, limit=limit,
                                    excursion_limit_deg=excursion_limit_deg)
        bound = 75 if excursion_limit_deg is None else excursion_limit_deg
        axis = unit(input_direction)
        present = joint_direction(*before)
        a = branch_direction_3d(axis, 0, 90)
        b = branch_direction_3d(axis, 90, 90)
        yaw = math.degrees(math.atan2(dot(b, present), dot(a, present)))
        arc = math.degrees(math.acos(max(-1, min(1, dot(axis, present)))))
        # The tiny inward bias keeps rounded boundary candidates admissible.
        arc = min(bound - 1e-7, arc)
        proposals = []
        for i in range(-30, 31):
            tilt = arc + i * step
            if not 0 < tilt < bound:
                continue
            for j in range(-30, 31):
                if (i == 0 and j == 0) or not -180 <= j * step < 180:
                    continue
                direction = branch_direction_3d(axis, yaw + j * step, tilt)
                pose = joint_angles(direction)
                # Same elevation bound as joint_candidates and same upper
                # component as field_architecture._pedicel_candidates.
                if abs(pose[1]) > 85 or direction[2] > 0.4:
                    continue
                proposals.append((i * i + j * j, pose))
        return [pose for _, pose in sorted(proposals)[:limit]]

    return candidates


def _fixed_geometry(plant):
    """Protect all anatomy, training hardware, stems and gravity axes."""
    data = deepcopy(plant)
    for axis in axes(data.axes):
        for node in axis.nodes:
            controls = [node.leaf]
            if node.reproductive_unit:
                controls.append(node.reproductive_unit.pedicel)
            for target in controls:
                if target:
                    record = target.provenance[KEY]
                    for name in list(record):
                        if name == "direction" or name.startswith("mesh_feedback_pose"):
                            del record[name]
    return _digest([a.to_dict() for a in data.axes] + [field_support(data).to_dict()])


def _build_and_audit(plant):
    import bpy

    cleanup_scene(include_hidden=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 0.01 / CM_TO_BLENDER_UNIT
    # The field bed is level at z=0. Keep the stem away from a triangle edge.
    bpy.ops.mesh.primitive_plane_add(size=64, location=(0.5, 0.0, 0.0))
    ground = bpy.context.object
    materials = create_project_materials(plant.seed)
    layout = CultivationScene("field", VERSION, plant.seed, [PlantInstance(PLANT_ID, plant.seed)],
                              support_system=field_support(plant))
    build_geometry_from_morphology(plant, materials, instance_id=PLANT_ID,
                                   add_ground=False, defer_scene_update=True)
    objects = [o for o in scene.objects if o.get("uchuva_plant_id") == PLANT_ID]
    shape_field_flowers(objects, materials["flower"])
    create_cultivation_supports(layout, materials)
    bpy.context.view_layer.update()
    mesh = audit_scene_mesh_collisions(tolerate_only_leaf_leaf=True, limit_clearance_search=True,
                                       max_reported_pairs=None)
    orientation = audit_calyx_orientation([plant], layout, objects)
    soil = audit_plant_ground_clearance(seed=plant.seed, terrain_object=ground)
    orientation.pop("rows")
    soil.pop("objects")
    # Preserve both sets of pairs for a reproducible acceptance decision.
    for key in ("mesh_intersections", "intentional_contacts", "near_contacts",
                "soft_occupancy_intersections", "visual_occlusions"):
        mesh.pop(key)
    print("Cruces de malla", mesh["physical_collision_count"], flush=True)
    return dict(mesh=mesh, ground=soil, orientation=orientation), layout, materials, ground


def _pairs(audit, key):
    return {tuple(sorted((p["object_a"], p["object_b"]))) for p in audit["mesh"][key]}


def _strict_improvement(before, after, *, clearance=False, require_valid=False):
    """A lower count cannot compensate for new hard pairs or missing meshes."""
    old = _pairs(before, "physical_collisions")
    new = _pairs(after, "physical_collisions")
    improved = new < old
    if clearance and new == old:
        improved = _pairs(after, "clearance_violations") < _pairs(before, "clearance_violations")
    return (
        improved
        and (not require_valid or after["mesh"]["status"] == "valid")
        and before["mesh"]["audited_object_count"] == after["mesh"]["audited_object_count"]
        and after["mesh"]["clearance_violation_count"] <= before["mesh"]["clearance_violation_count"]
        and after["orientation"]["status"] == "valid" and after["ground"]["status"] == "valid"
    )


def _write(path, value):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def refine(plant_path: Path, output: Path, *, trials=96, lod=None, clearance=False,
           fine_pedicel_step=None):
    import bpy

    if not bpy.app.background:
        raise RuntimeError("Usa Blender en segundo plano con --factory-startup")
    if output.exists():
        raise FileExistsError(output)
    if lod not in {None, 0, 1, 2}:
        raise ValueError("LOD debe ser 0, 1 o 2")
    if not 1 <= trials <= 160:
        raise ValueError("Se requieren entre 1 y 160 intentos por órgano y pasada")
    policy = _candidate_policy(fine_pedicel_step)
    if policy is not None and not clearance:
        raise ValueError("--fine-pedicel-step requiere --clearance")
    plant = Plant.from_dict(json.loads(plant_path.read_text(encoding="utf-8")))
    recipe = plant.metadata.get("field_architecture", {})
    if (recipe.get("version") != VERSION or recipe.get("scene_units_per_cm") != CM_TO_BLENDER_UNIT
            or validate_morphology_tree(plant)["errors"]):
        raise ValueError("Se requiere una morfología de campo válida con escala compatible")
    source = _digest(plant.to_dict())
    protected = _fixed_geometry(plant)
    before, _, materials, ground = _build_and_audit(plant)
    result = repair_size_preserving_poses(
        plant, materials, instance_id=PLANT_ID, max_passes=2, max_trials_per_organ=trials,
        max_seconds=75, growth_joint_policy=True, repair_clearance=clearance,
        ground_clearance_m=0.001, terrain_object=ground, organ_kinds=("leaf", "reproductive"),
        joint_candidate_fn=policy,
    )
    if policy is not None:
        result["field_cone_step_deg"] = (int(fine_pedicel_step) if float(fine_pedicel_step).is_integer()
                                         else fine_pedicel_step)
    # Keep wall time out of the botanical artifact.
    elapsed = result.pop("elapsed_seconds")
    plant.script_version += "+field-pose/1"
    recipe["light_field"]["stage"] = "before_mesh_refinement_including_per_leaf_light_proxies"
    recipe["refinement_source_sha256"] = source
    # Remove all scene state and reconstruct from JSON before accepting changes.
    plant = Plant.from_dict(json.loads(json.dumps(plant.to_dict(), allow_nan=False)))
    after, layout, _, _ = _build_and_audit(plant)
    if protected != _fixed_geometry(plant):
        raise RuntimeError("Cambió la anatomía, el tutorado o la orientación de los tallos")
    recipe = plant.metadata["field_architecture"]
    counts = audit_proxy_contacts(layout, {PLANT_ID: plant})["counts"]
    counts["leaf_leaf_proxy_overlaps"] = counts.pop("visual_occlusions")
    recipe["proxy_contact_counts"] = counts
    recipe["mesh_validation"] = after["mesh"]["status"]
    report = validate_morphology_tree(plant)
    accepted = (
        not report["errors"]
        and _strict_improvement(before, after, clearance=clearance, require_valid=policy is not None)
        and result["status"] == "search_finished_requires_full_audit"
    )
    report.update(
        script_version=plant.script_version, seed=plant.seed, parameter_preset=plant.parameter_preset,
        training=recipe["training"], proxy_contact_counts=counts, mesh_validation=recipe["mesh_validation"],
        human_validation="pending", before=before, after=after, candidate_sha256=_digest(plant.to_dict()),
        source_sha256=source, protected_geometry_sha256=protected, search=result, search_seconds=elapsed,
        accepted_improvement=accepted, blender=bpy.app.version_string,
        limitations="Flat bed, supports included. No exhaustive flower, berry containment or weed contact audit.",
    )
    output.mkdir(parents=True)
    _write(output / f"validation_report_seed_{plant.seed}.json", report)
    if not accepted:
        print("Sin mejora estricta verificada. Se conservó solo el informe.")
        return report
    _write(output / f"morphology_tree_seed_{plant.seed}.json", plant.to_dict())
    if lod is not None:
        from uchuva_gazebo.static_plant import write_static_plant

        manifest = write_static_plant(plant, output / "gazebo", lod=lod,
                                      metres_per_scene_unit=0.01 / recipe["scene_units_per_cm"])
        print("Gazebo", manifest["counts"])
    return report


def main():
    parser = argparse.ArgumentParser(description="Ajustar posturas de hojas y pedicelos sobre una planta.")
    parser.add_argument("--plant", dest="plant_path", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--trials", type=int, default=96, help="Intentos individuales por órgano y pasada")
    parser.add_argument("--clearance", action="store_true", help="Corregir también separaciones insuficientes")
    parser.add_argument("--fine-pedicel-step", type=float, metavar="GRADOS",
                        help="Con --clearance, explorar el cono del pedicelo y exportar solo mallas válidas")
    parser.add_argument("--lod", type=int, choices=(0, 1, 2), help="Exportar también SDF estático")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    refine(**vars(args))


if __name__ == "__main__":
    main()
