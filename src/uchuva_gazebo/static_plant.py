"""Portable single-link SDFormat model from the same posed tree as Blender.

All geometry is in the plant frame. This interpreter is deliberately static:
the semantic plan's prospective detachment joints are never instantiated.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from uchuva_lsystem.collisions import CM_TO_SCENE_UNIT, build_scene_proxies
from uchuva_lsystem.field_architecture import PLANT_ID, field_support
from uchuva_lsystem.morphology import Plant
from uchuva_lsystem.nodal_repulsion import axes, coarsen_stem_guides
from uchuva_lsystem.reproductive_space import digest
from uchuva_lsystem.scene import CultivationScene, PlantInstance
from uchuva_lsystem.validation import validate_morphology_tree

from .field import box, cylinder_collision, element, material, numbers
from .harvest_visuals import (
    cylinder_batch_mesh, detailed_calyx_mesh, detailed_leaf_mesh, merge_obj_meshes,
)
from .interfaces import GazeboExportConfig, build_gazebo_export_plan


VERSION = "uchuva.static_plant/1"
CALYX_COLORS = {
    "inflated_green": (0.32, 0.49, 0.10, 1),
    "transitioning_yellow": (0.58, 0.57, 0.16, 1),
    "straw_yellow": (0.77, 0.58, 0.24, 1),
    "dry_deteriorated": (0.45, 0.31, 0.16, 1),
    "unknown": (0.43, 0.47, 0.22, 1),
}


def _proxies(plant):
    support = None
    if "field_architecture" in plant.metadata:
        support = field_support(plant)
        if (plant.metadata["field_architecture"]["scene_units_per_cm"] != CM_TO_SCENE_UNIT
                or support.provenance.get("scene_units_per_cm") != CM_TO_SCENE_UNIT
                or support.provenance.get("frame") != "plant"):
            raise ValueError("The support and plant must share the same frame and scale")
    scene = CultivationScene(
        "static", plant.parameter_preset, plant.seed,
        plant_instances=[PlantInstance(PLANT_ID, plant.seed)], support_system=support,
    )
    proxies = build_scene_proxies(scene, {PLANT_ID: plant})
    # Draw one straight segment per internode. Keep the proxy's original
    # radius rather than inflating thin branches by the whole bend excursion.
    radii = {p.group_id: p.radius for p in proxies if p.kind == "stem"}
    guides = coarsen_stem_guides(proxies)
    deviation = 0.0
    for p in guides:
        if p.kind == "stem":
            deviation = max(deviation, p.radius - radii[p.group_id])
            p.radius = radii[p.group_id]
    return guides, deviation, support


def _mesh_batch(link, meshes, name, color, obj, records):
    """Save one visual per material, with a reversible OBJ face index."""
    uri = f"meshes/{name}.obj"
    visual = element(link, "visual", name=name)
    element(element(element(visual, "geometry"), "mesh"), "uri", uri)
    material(visual, color)
    # Keep the same material when an OBJ is loaded outside Gazebo. Retain
    # the visual interpreter's smooth normals, UVs and reversed leaf backs.
    rgb = numbers(color[:3])
    meshes[f"meshes/{name}.mtl"] = f"newmtl {name}\nKa {rgb}\nKd {rgb}\nd 1\n"
    meshes[uri] = f"mtllib {name}.mtl\no {name}\nusemtl {name}\n" + obj
    # All pieces in each batch use a common tessellation, including backs.
    face_count, remainder = divmod(obj.count("\nf "), len(records))
    if remainder or not face_count:
        raise ValueError(f"Unexpected topology in {name} batch")
    for index, record in enumerate(records):
        record.update(visual=name, first_face=index * face_count, face_count=face_count)


def _interpret(plant, plan, link, scale):
    guides, deviation, support = _proxies(plant)
    colliders = {
        item.source_morphology_id: item.id for item in plan.physics_items
        if not item.detachable
    }
    segments = {}
    leaves = defaultdict(list)
    calyces = {}
    supports = []
    for p in guides:
        if p.kind.startswith("support_"):
            supports.append(p)
        elif p.kind == "leaf":
            leaves[p.group_id].append(p)
        elif p.kind == "calyx":
            calyces[p.group_id] = p
        else:
            segments[p.group_id] = p

    meshes = {}
    organs = []
    rods = []
    leaf_shapes = {}
    leaf_records = {}
    husks = defaultdict(list)

    def metres(point):
        return [v * scale for v in point]

    def rod(p, source_id, node_id, **fields):
        # Attachment clearance proxies are wider than the rendered stalks.
        # Use the 0.004 scene-unit minimum used in blender_geometry for both.
        radius = (0.004 if p.kind in {"pedicel", "petiole"} else p.radius) * scale
        start, end = metres(p.start), metres(p.end)
        collision = colliders.get(source_id) if p.kind == "stem" else None
        if p.kind == "support_line" and plan.config.lod:
            collision = f"line_{len(rods)}_collision"
        if collision:
            cylinder_collision(link, collision, start, end, radius)
        info = dict(kind=p.kind, id=source_id, node_id=node_id, collision=collision, **fields)
        rods.append(((start, end, radius), info))

    for axis in axes(plant.axes):
        for index, part in enumerate(axis.internodes):
            node_id = axis.nodes[index].id if index < len(axis.nodes) else None
            rod(segments[f"{PLANT_ID}:{part.id}"], part.id, node_id, axis_id=axis.id)
        for node in axis.nodes:
            if node.leaf:
                leaf = node.leaf
                key = f"{PLANT_ID}:{leaf.id}"
                rod(segments[key], f"{leaf.id}_petiole", node.id)
                leaf_shapes[key] = leaf.shape
                leaf_records[key] = dict(kind="leaf", id=leaf.id, node_id=node.id,
                                         shape=leaf.shape, collision=None)
            unit = node.reproductive_unit
            if not unit or not unit.calyx:
                continue
            key = f"{PLANT_ID}:{unit.id}"
            stalk, husk = segments[key], calyces[key]
            rod(stalk, unit.pedicel.id, node.id, unit_id=unit.id)
            center = metres(husk.center)
            radius = max(husk.half_extents) * scale
            collision = colliders.get(unit.calyx.id)
            if collision:
                sphere = element(link, "collision", name=collision)
                element(sphere, "pose", numbers((*center, 0, 0, 0)))
                element(element(element(sphere, "geometry"), "sphere"), "radius", radius)
            state = unit.calyx.state
            info = dict(
                kind="calyx", id=unit.calyx.id, node_id=node.id, unit_id=unit.id,
                fruit_id=unit.fruit.id if unit.fruit else None, pedicel_id=unit.pedicel.id,
                center_m=center, pedicel_start_m=metres(stalk.start), pedicel_end_m=metres(stalk.end),
                calyx_state=state, source_ribs=unit.calyx.ribs, agronomic_maturity=None, collision=collision,
                collision_radius_m=radius if collision else None,
            )
            obj = detailed_calyx_mesh(husk, units_per_metre=1 / scale, rings=4, sectors=10)
            husks[state if state in CALYX_COLORS else "unknown"].append(((obj, center), info))

    def batch_rods(name, color):
        if rods:
            parts, records = zip(*rods)
            _mesh_batch(link, meshes, name, color, cylinder_batch_mesh(parts, sectors=6), records)
            organs.extend(records)
            rods.clear()

    batch_rods("stalks", (0.20, 0.31, 0.07, 1))
    if leaf_records:
        # detailed_leaf_mesh processes attachment IDs in sorted order.
        records = [leaf_records[key] for key in sorted(leaf_records)]
        obj = detailed_leaf_mesh(
            [slab for key in leaf_records for slab in leaves[key]], (0, 0, 0),
            leaf_shapes=leaf_shapes, units_per_metre=1 / scale, longitudinal_segments=4,
        )
        _mesh_batch(link, meshes, "foliage", (0.09, 0.27, 0.045, 1), obj, records)
        organs.extend(records)
    for state, pieces in sorted(husks.items()):
        parts, records = zip(*pieces)
        _mesh_batch(link, meshes, f"husks_{state}", CALYX_COLORS[state], merge_obj_meshes(parts), records)
        organs.extend(records)

    contacts = {contact.id: contact for contact in support.contacts} if support else {}
    for index, p in enumerate(supports):
        if p.kind == "support_post":
            name = f"post_{index}"
            center = metres(p.center)
            size = [2 * v * scale for v in p.half_extents]
            box(link, name, center, size, (0.29, 0.16, 0.075, 1))
            collision = f"{name}_collision" if plan.config.lod else None
            if collision:
                box(link, collision, center, size, collision=True)
            organs.append(dict(kind=p.kind, id=p.proxy_id, visual=name, collision=collision))
        elif p.kind == "support_tie" and p.proxy_id in contacts:
            contact = contacts[p.proxy_id]
            rod(p, p.proxy_id, contact.organ_id, support_line_id=contact.support_element_id)
        else:
            rod(p, p.proxy_id, None)
    batch_rods("wires", (0.35, 0.36, 0.35, 1))
    return organs, meshes, deviation * scale


def write_static_plant(plant: Plant, directory: str | Path, *, metres_per_scene_unit: float,
                       lod: int = 1) -> dict:
    """Create a new portable model folder and return its identity sidecar.

    LOD 0 has only visuals. LOD 1 adds stems, posts and wires. LOD 2 adds
    conservative rigid husk spheres. All levels share the same visual meshes.
    The conversion is mandatory because historical scenes use different units.
    """
    directory = Path(directory)
    if directory.exists():
        raise FileExistsError(directory)
    if (isinstance(metres_per_scene_unit, bool) or not math.isfinite(metres_per_scene_unit)
            or metres_per_scene_unit <= 0):
        raise ValueError("Explicit positive metres_per_scene_unit required")
    if "field_architecture" in plant.metadata and not math.isclose(
            metres_per_scene_unit * CM_TO_SCENE_UNIT, 0.01):
        raise ValueError("Field models require the recorded metric scale")
    if isinstance(lod, bool) or not isinstance(lod, int):
        raise ValueError("LOD must be an integer")
    source_hash = digest(plant.to_dict())
    validation = validate_morphology_tree(plant)
    if validation["errors"] or not plant.node_count():
        raise ValueError(f"Invalid or empty plant: {validation['errors'][:1]}")
    plan = build_gazebo_export_plan(plant, GazeboExportConfig(lod=lod))
    ids = {item.source_morphology_id for item in plan.visual_items}
    if len(ids) != len(plan.visual_items):
        raise ValueError("Duplicate morphology ID in visual plan")

    name = f"uchuva_{plant.seed}"
    root = ET.Element("sdf", version="1.9")
    model = element(root, "model", name=name)
    element(model, "static", "true")
    link = element(model, "link", name="plant_link")
    try:
        organs, meshes, deviation = _interpret(plant, plan, link, metres_per_scene_unit)
    except KeyError as error:
        raise ValueError(f"Missing geometry or support data for {error}") from error
    counts = Counter(item["kind"] for item in organs)
    metadata = dict(
        schema_version=VERSION, script_version=plant.script_version, seed=plant.seed,
        parameter_preset=plant.parameter_preset, morphology_sha256=source_hash,
        model=name, lod=lod, frame="plant_link", cm_to_scene_unit=CM_TO_SCENE_UNIT,
        metres_per_scene_unit=metres_per_scene_unit, parameter_status="engineering_heuristic",
        morphology_validation=validation["status"], max_sampled_stem_chord_deviation_m=deviation,
        counts=dict(
            visuals=len(link.findall("visual")), collisions=len(link.findall("collision")),
            triangles=sum(obj.count("\nf ") for uri, obj in meshes.items() if uri.endswith(".obj")),
            stems=counts["stem"], leaves=counts["leaf"], calyces=counts["calyx"],
            posts=counts["support_post"], lines=counts["support_line"], ties=counts["support_tie"],
            flowers_omitted=validation["summary"]["flower_count"],
        ),
        limitations=[
            "Straight internode chords and closed calyces. Flowers and separate berries omitted.",
            "Only five main calyx ridges and a simplified leaf arch are rendered.",
            "Rigid spheres can overestimate calyx contact. No compliance or detachment.",
            "No simulator contact or mesh clearance audit. Leaves and ties are visual only.",
            "OBJ first_face is zero-based in the named visual before simulator import.",
        ],
        organs=organs,
    )
    config = ET.Element("model")
    element(config, "name", name)
    element(config, "version", "1.0")
    element(config, "sdf", "model.sdf", version=root.attrib["version"])
    identity = json.dumps(metadata, ensure_ascii=False, allow_nan=False, indent=2)
    directory.mkdir(parents=True)
    (directory / "meshes").mkdir()
    for uri, content in meshes.items():
        (directory / uri).write_text(content, encoding="utf-8")
    for filename, xml in (("model.config", config), ("model.sdf", root)):
        ET.indent(xml)
        ET.ElementTree(xml).write(directory / filename, encoding="utf-8", xml_declaration=True)
    (directory / "identity.json").write_text(identity + "\n", encoding="utf-8")
    return metadata
