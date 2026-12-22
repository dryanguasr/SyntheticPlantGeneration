"""Shading and optical detail for field_v2, in plant space.

All dimensions, branching frequencies and colours below are uncalibrated
engineering choices. No new botanical nodes or simulator bodies are created.
"""
from array import array
import math
import random


def _blade_channels(u, v, *, folded=False):
    """Creases rising from the midrib, fine tributaries and interveinal domes."""
    x = abs(u - 0.5)
    # Stagger the two sides and progressively narrow the spacing at the tip.
    oblique = v - (0.41 + 0.19 * v) * x - 0.26 * x * x
    t = 5.4 * oblique + 1.15 * oblique**2 + 0.13 * (u > 0.5) - 0.39
    t += 0.049 * math.sin(24 * x + 13 * v) + 0.013 * math.sin(97 * u - 25 * v)
    side = t % 1
    fork = 13.8 * x - 0.6 * side + 0.36 * math.sin(19 * v + 5 * u) + 0.09 * math.sin(62 * u)
    if folded:
        # Offset successive groups of fine veins and let their ridges die
        # out between branches instead of drawing parallel lines throughout.
        fork += .16 * math.sin(42 * v + 13 * u) + .06 * math.sin(83 * u - 88 * v)
        fork += .38 * math.floor(t) + .32 * math.sin(29 * u + 9 * v) * side
    # Fade out towards the margins. Offsets wander in the leaf's UV frame.
    fade = min(1, max(0, (0.49 - x) * 6.5), max(0, (1 - v) * 5))
    crease = min(side, 1 - side)
    ridge = math.exp(-((crease / (0.045 - 0.05 * x)) ** 2))
    tertiary = math.exp(-((math.sin(math.pi * fork) / 0.16) ** 2))
    centerline = math.exp(-((x / (0.002 + 0.005 * (1 - v))) ** 2))
    dome = math.sin(math.pi * side) ** 0.55 * (0.65 + 0.35 * abs(math.sin(math.pi * fork)) ** 0.54)
    if folded:
        persistence = .50 + .25 * math.sin(23 * u + 16 * v) + .25 * math.sin(73 * u - 39 * v)
        tertiary *= persistence
        dome = .5 * dome + .5 * math.sin(math.pi * side) ** .56
        ridge **= 1.35
    strength = min(1, centerline + fade * (0.62 * ridge + 0.115 * tertiary))
    height = (dome * fade + 0.38 * centerline) * 0.70
    shade = 1 - (0.56 * (1 - dome) + 0.18 * tertiary) * fade
    return height, strength, shade, 1.0


def blade_relief(tree, uv, resolution=384, *, folded=False):
    """One generated linear texture shared by all blades, kept in memory."""
    import bpy

    name = f"Field_veins_v{3 if folded else 2}_{resolution}"
    image = bpy.data.images.get(name)
    if image is None:
        image = bpy.data.images.new(name, resolution, resolution, float_buffer=True)
        image.colorspace_settings.name = "Non-Color"
        pixels = array("f")
        for y in range(resolution):
            for x in range(resolution):
                pixels.extend(_blade_channels((x + 0.5) / resolution, (y + 0.5) / resolution, folded=folded))
        image.pixels.foreach_set(pixels)
        image.update()
    lookup = tree.nodes.new("ShaderNodeTexImage")
    lookup.image = image
    lookup.extension = "EXTEND"
    tree.links.new(uv, lookup.inputs["Vector"])
    channels = tree.nodes.new("ShaderNodeSeparateXYZ")
    tree.links.new(lookup.outputs["Color"], channels.inputs[0])
    return tuple(channels.outputs)


def _leaf_boundary(mesh):
    """Find boundary edges before the leaf thickness modifier is evaluated."""
    boundary = set()
    for polygon in mesh.polygons:
        boundary.symmetric_difference_update(polygon.edge_keys)
    return sorted(boundary)


def add_pubescence(objects, seed):
    """Batch tapered microfibres on leaf margins, petioles, pedicels and stems.

    The fibres are present in both optical passes, outside the structural
    audit. Their placement does not depend on camera direction or distance.
    """
    import bpy
    from mathutils import Vector
    from .blender_annotations import tag_annotation_object

    vertices, faces = [], []

    def fibre(base, direction, rng):
        normal = direction.normalized()
        width = normal.orthogonal().normalized() * rng.uniform(0.00010, 0.00023)
        lateral = normal.cross(width)
        lean = width * rng.uniform(-8, 8) + lateral * rng.uniform(-8, 8)
        tip = base + normal * rng.uniform(0.0022, 0.0072) + lean
        k = len(vertices)
        vertices.extend((base - width, base + width, tip, base - lateral, base + lateral))
        faces.extend(((k, k + 1, k + 2), (k + 3, k + 4, k + 2)))

    for obj in objects:
        kind = obj.get("uchuva_semantic_class")
        rng = random.Random(f"field-hairs/1:{seed}:{obj.name}")
        matrix = obj.matrix_world
        if kind == "leaf" and "uchuva_leaf_senescence" in obj:
            mesh = obj.data
            for i, j in _leaf_boundary(mesh):
                a, b = mesh.vertices[i].co, mesh.vertices[j].co
                for _ in range(round((b - a).length * 80)):
                    base = a.lerp(b, rng.random())
                    outward = Vector((math.copysign(1, base.x), rng.uniform(-0.2, 0.6), rng.uniform(-1, 1)))
                    fibre(matrix @ base, matrix.to_3x3() @ outward, rng)
        elif kind == "stem":
            mesh = obj.to_mesh()
            try:
                # Area-weighted sampling avoids a concentration at curve joints.
                mesh.calc_loop_triangles()
                areas = [t.area for t in mesh.loop_triangles]
                if not sum(areas):
                    continue
                count = min(420, int(80 + 3200 * sum(areas)))
                for face in rng.choices(mesh.loop_triangles, weights=areas, k=count):
                    a, b, c = (mesh.vertices[i].co for i in face.vertices)
                    base = a.lerp(b.lerp(c, rng.random()), math.sqrt(rng.random()))
                    fibre(matrix @ base, matrix.to_3x3() @ face.normal, rng)
            finally:
                obj.to_mesh_clear()

    mesh = bpy.data.meshes.new("Field_pubescence")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(mesh.name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    tag_annotation_object(obj, "background", organ_id=obj.name, annotation_visible=False)
    material = bpy.data.materials.new("Field_trichomes")
    material.use_nodes = True
    bsdf = material.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (0.45, 0.46, 0.29, 1)
    bsdf.inputs["Roughness"].default_value = 0.84
    bsdf.inputs["Sheen Weight"].default_value = 0.25
    mesh.materials.append(material)
    return dict(status="engineering_heuristic", fibres=len(faces) // 2, mask="depth_only",
                structural_audit=False, simulator=False)
