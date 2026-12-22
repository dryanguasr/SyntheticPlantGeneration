"""Interpret the same nodal tree with folded surfaces and curved pedicels."""
import math
from array import array
from collections import Counter

from .blender_geometry import CM_TO_BLENDER_UNIT
from .field_leaf_folds import apply_leaf_folds
from .field_reproductive_form import VERSION, calyx_points, pedicel_rings, tube
from .nodal_repulsion import axes
from .reproductive_orientation import organ_direction


def _curve(stalk, unit, seed):
    from mathutils import Vector

    mesh = stalk.data
    depth = 2 * max(v.co.z for v in mesh.vertices)
    radius = max(math.hypot(v.co.x, v.co.y) for v in mesh.vertices)
    distal = stalk.matrix_world.to_3x3().inverted() @ Vector(organ_direction(unit))
    rings = pedicel_rings(depth, radius, distal, seed, unit.id)
    vertices, faces = tube(rings)
    mesh.clear_geometry()
    mesh.from_pydata(vertices, [], faces)
    mesh.polygons.foreach_set("use_smooth", [True] * (len(faces) - 2) + [False, False])
    mesh.update()
    return sum(math.dist(a[:3], b[:3]) for a, b in zip(rings, rings[1:])) / depth


def _conflicts(audit):
    """Only structural or soil violations can veto relief, never a projected overlap."""
    names = set()
    for key in ("physical_collisions", "clearance_violations"):
        for row in audit["mesh"][key]:
            names.update((row["object_a"], row["object_b"]))
        names.update(row["object"] for row in audit["ground"][key])
    return names


def _kind(obj):
    if obj.get("uchuva_organ_kind") == "pedicel":
        return "pedicel"
    if obj.get("uchuva_semantic_class") == "calyx":
        return "calyx"
    if "uchuva_leaf_senescence" in obj:
        return "blade"
    return None


def shape_and_audit(plant, objects, audit_scene):
    """Retry conflicts locally with the unmodified surface, keeping both endpoints.

    A rollback can uncover a second contact. Stop after two local retries and
    always return the actual final audit including any unresolved violations.
    """
    import bpy

    units = {n.reproductive_unit.id: n.reproductive_unit for a in axes(plant.axes)
             for n in a.nodes if n.reproductive_unit}
    originals, types, arc_ratios = {}, {}, {}
    for obj in objects:
        kind = _kind(obj)
        if not kind:
            continue
        unit = units.get(obj.get("uchuva_reproductive_id"))
        if kind == "calyx" and (unit.calyx.openness or unit.calyx.ribs != 10):
            continue
        types[obj.name] = kind
        originals[obj.name] = obj.data
        obj.data = obj.data.copy()
        if kind == "calyx":
            points = calyx_points(unit.calyx, CM_TO_BLENDER_UNIT, plant.seed)
            if len(points) != len(obj.data.vertices):
                raise ValueError("Cambió la topología del cáliz de campo")
            obj.data.vertices.foreach_set("co", array("f", (v for pt in points for v in pt)))
            obj.data.update()
        elif kind == "pedicel":
            arc_ratios[obj.name] = _curve(obj, unit, plant.seed)
    folds = apply_leaf_folds(objects, plant.seed, strength=1.28)
    retries = []
    for attempt in range(3):
        bpy.context.view_layer.update()
        audit = audit_scene()
        rejected = sorted(_conflicts(audit).intersection(originals))
        if not rejected or attempt == 2:
            break
        retries.append(dict(restored=rejected, physical=audit["mesh"]["physical_collision_count"],
                            clearance=audit["mesh"]["clearance_violation_count"]))
        for name in rejected:
            obj = bpy.data.objects[name]
            discarded = obj.data
            obj.data = originals.pop(name)
            bpy.data.meshes.remove(discarded)
    for mesh in originals.values():
        if not mesh.users:
            bpy.data.meshes.remove(mesh)
    ratios = [value for key, value in arc_ratios.items() if key in originals]
    report = dict(version=VERSION, status="engineering_heuristic", leaf_trial=folds,
                  applied=dict(Counter(types[name] for name in originals)), retries=retries,
                  max_pedicel_arc_over_chord=max(ratios, default=None),
                  reference="morphology preserves attachment chord, not bent arc length")
    return audit, report
