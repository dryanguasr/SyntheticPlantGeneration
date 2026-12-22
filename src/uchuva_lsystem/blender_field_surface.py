"""Opt-in field surface interpretation. No new organs, alpha cutouts or emissions."""
import math
from pathlib import Path


def _multiply(tree, color, tint):
    node = tree.nodes.new("ShaderNodeMixRGB")
    node.blend_type = "MULTIPLY"
    node.inputs[0].default_value = 1.0
    tree.links.new(color, node.inputs[1])
    tree.links.new(tint, node.inputs[2])
    return node.outputs[0]


def _gradient(tree, factor, low, high):
    node = tree.nodes.new("ShaderNodeValToRGB")
    node.color_ramp.elements[0].color = (*low, 1)
    node.color_ramp.elements[1].color = (*high, 1)
    tree.links.new(factor, node.inputs[0])
    return node.outputs[0]


def _map(tree, value, lo, hi, start=0.0, end=1.0):
    node = tree.nodes.new("ShaderNodeMapRange")
    for name, v in zip(("From Min", "From Max", "To Min", "To Max"), (lo, hi, start, end)):
        node.inputs[name].default_value = v
    tree.links.new(value, node.inputs["Value"])
    return node.outputs["Result"]


def _veined_surface(material, leaf, geometry, noise, color, normal, folded):
    """Reinforce the generated vasculature in the organ's own UV frame."""
    from .blender_scene import _load_generated_texture_image

    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    preset = material["uchuva_texture_preset"]
    albedo = nodes[preset + "_albedo"]
    uv = albedo.inputs["Vector"].links[0].from_socket
    if leaf:
        from .blender_field_detail import blade_relief

        height, signal, shading = blade_relief(tree, uv, folded=folded)
        color = _multiply(tree, color, shading)
        # Both faces of the solidified blade face out. Local normal Z,
        # unlike Backfacing, distinguishes the underside after solidification.
        local = nodes.new("ShaderNodeVectorTransform")
        local.vector_type = "NORMAL"
        local.convert_from, local.convert_to = "WORLD", "OBJECT"
        links.new(geometry.outputs["Normal"], local.inputs["Vector"])
        xyz = nodes.new("ShaderNodeSeparateXYZ")
        links.new(local.outputs[0], xyz.inputs[0])
        reverse = _map(tree, xyz.outputs["Z"], -0.5, 0.5, 1, 0)
        color = _multiply(tree, color, _gradient(tree, reverse, (0.50, 0.70, 0.88), (1.23, 1.17, 1.40)))
        # Partial yellowing follows the recorded leaf value. A previously
        # abrupt green/straw switch discarded all intermediate values.
        age = nodes.new("ShaderNodeAttribute")
        age.attribute_type = "OBJECT"
        age.attribute_name = "uchuva_leaf_senescence"
        tint = _gradient(tree, age.outputs["Fac"], (1, 1, 1), (2.15, 1.03, 0.72))
        color = _multiply(tree, color, tint)
        # Occasional pale blemishes have a darker centre. The surface stays
        # opaque in both passes, so a spot never becomes a false mask hole.
        spots = nodes.new("ShaderNodeTexVoronoi")
        spots.inputs["Scale"].default_value = 7
        links.new(geometry.outputs["Position"], spots.inputs["Vector"])
        rub = _gradient(tree, spots.outputs["Distance"], (0.15, 0.07, 0.04), (1, 1, 1))
        rub.node.color_ramp.elements[1].position = 0.085
        rub.node.color_ramp.elements.new(0.052).color = (3.8, 2.0, 1.4, 1)
        color = _multiply(tree, color, rub)
        amount = _map(tree, signal, 0, 0.8, 0, 0.48)
        ink = (0.22, 0.255, 0.127)
        if folded:
            # Give the veins relief against the darker intervening tissue.
            relief_tint = _gradient(tree, shading, (.22, .28, .24), (.75, .89, .78))
            relief_tint.node.color_ramp.elements[0].position = .33
            color = _multiply(tree, color, relief_tint)
            # Thin secondaries with darkened furrows either side of the raised veins.
            amount = _map(tree, signal, .18, .77, 0, .49)
            height = _multiply(tree, height, shading)
    else:
        mask = nodes.new("ShaderNodeTexImage")
        mask.image = _load_generated_texture_image(
            preset_name=preset, map_name="vein_mask", non_color=True,
            path=Path(material["uchuva_texture_asset_dir"]) / (preset + "_vein_mask.png"),
        )
        if mask.image is None:
            raise ValueError(f"Falta la máscara vascular de {preset}")
        mask.extension = albedo.extension
        links.new(uv, mask.inputs["Vector"])
        xyz = nodes.new("ShaderNodeSeparateXYZ")
        links.new(uv, xyz.inputs[0])
        v = xyz.outputs["Y"]
        # The old maps accumulate strokes around V=0.94. Fade the added
        # contrast before this crowded ring and at the distal pole.
        fade = _map(tree, v, 0.84, 0.93, 1, 0)
        height = signal = _multiply(tree, mask.outputs["Color"], fade)
        green = preset.startswith("calyx_green")
        if green:
            edge = nodes.new("ShaderNodeMath")
            edge.operation = "ADD"
            links.new(v, edge.inputs[0])
            links.new(_map(tree, noise.outputs["Fac"], 0.22, 0.78, -0.065, 0.065), edge.inputs[1])
            collar = _gradient(tree, edge.outputs[0], (0.24, 0.125, 0.36), (0.86, 1.09, 0.65))
            collar.node.color_ramp.elements[0].position = 0.045
            collar.node.color_ramp.elements[1].position = 0.25
            color = _multiply(tree, color, collar)
        else:
            straw = _gradient(tree, noise.outputs["Fac"], (0.68, 0.29, 0.11), (1.25, 1.00, 0.65))
            color = _multiply(tree, color, straw)
        amount = _map(tree, signal, 0.025, 0.84, 0, 0.93 if green else 0.50)
        ink = (0.022, 0.008, 0.019) if green else (0.23, 0.10, 0.032)
        if folded:
            # Keep the actual winding UV veins. Drawing a second straight vein
            # over each ridge produced parallel lines in the upper lobes.
            amount = _map(tree, signal, .014, .52, 0, .90 if green else .58)
            if green:
                collar.node.color_ramp.elements[0].position = .16
                collar.node.color_ramp.elements[1].position = .31
                color = _multiply(tree, color, _gradient(tree, v, (.87, .98, .58), (1.13, 1.19, .57)))
    veins = nodes.new("ShaderNodeMixRGB")
    links.new(amount, veins.inputs[0])
    links.new(color, veins.inputs[1])
    veins.inputs[2].default_value = (*ink, 1)
    relief = nodes.new("ShaderNodeBump")
    relief.inputs["Strength"].default_value = 0.65 if leaf else 0.27
    relief.inputs["Distance"].default_value = 0.023 if leaf else 0.0016
    if folded:
        relief.inputs["Distance"].default_value = .036 if leaf else .0027
    links.new(normal, relief.inputs["Normal"])
    links.new(height, relief.inputs["Height"])
    return veins.outputs[0], relief.outputs["Normal"]


def prepare_field_detail(plant, objects, materials):
    """Bind continuous leaf pigmentation and orient shell normals outwards."""
    from .nodal_repulsion import axes

    ages = {n.leaf.id: n.leaf.senescence for a in axes(plant.axes) for n in a.nodes if n.leaf}
    bound = set()
    reversed_shells = 0
    for obj in objects:
        key = obj.get("uchuva_organ_id")
        if obj.get("uchuva_semantic_class") == "leaf" and key in ages:
            obj["uchuva_leaf_senescence"] = float(ages[key])
            obj.data.materials[0] = materials["leaf"]
            bound.add(key)
        if obj.get("uchuva_semantic_class") == "calyx":
            mesh = obj.data
            if sum(p.area * p.center.dot(p.normal) for p in mesh.polygons) < 0:
                mesh.flip_normals()
                mesh.update()
                reversed_shells += 1
            if sum(p.area * p.center.dot(p.normal) for p in mesh.polygons) <= 0:
                raise ValueError(f"Orientación externa inválida en {key}")
    if bound != set(ages):
        raise ValueError("No se asignaron todas las edades foliares")
    return dict(graded_leaves=len(bound), reversed_calyx_shells=reversed_shells,
                status="engineering_heuristic")


def _thin_surface(material, leaf, detailed, folded):
    """Retain the vascular maps, vary pigment, and scatter light on the reverse."""
    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    bsdf = nodes["Principled BSDF"]
    base = bsdf.inputs["Base Color"]
    if not base.is_linked:
        raise ValueError(f"Faltan mapas de textura para {material.name}")
    # Random is stable per object and independent of the annotation colors.
    obj = nodes.new("ShaderNodeObjectInfo")
    tones = ((0.39, 0.58, 0.64), (1.15, 1.23, 0.83)) if leaf else (
        (0.83, 0.89, 0.84), (1.20, 1.09, 0.94))
    source = base.links[0].from_socket
    if leaf and detailed:
        # Avoid double printing the veins already baked into the old albedo.
        source = _gradient(tree, obj.outputs["Random"], (0.080, 0.161, 0.046), (0.123, 0.205, 0.073))
    color = _multiply(tree, source, _gradient(tree, obj.outputs["Random"], *tones))

    # Sample the surface in 3D so mottling does not repeat at the husk UV seam.
    geometry = nodes.new("ShaderNodeNewGeometry")
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 11.0 if leaf else 25.0
    noise.inputs["Detail"].default_value = 5.0
    noise.inputs["Roughness"].default_value = 0.68
    links.new(geometry.outputs["Position"], noise.inputs["Vector"])
    pigments = _gradient(tree, noise.outputs["Fac"], (0.48, 0.65, 0.64), (1.62, 1.34, 1.18))
    color = _multiply(tree, color, pigments)
    if leaf and not detailed:
        underside = _gradient(tree, geometry.outputs["Backfacing"], (1, 1, 1), (1.24, 1.20, 1.46))
        color = _multiply(tree, color, underside)
    # Small, irregular cells sit between the larger UV veins. Keep the height
    # on the material so this microrelief cannot change a mask or a collider.
    cells = nodes.new("ShaderNodeTexVoronoi")
    cells.feature = "DISTANCE_TO_EDGE"
    cells.inputs["Scale"].default_value = (18.0 if detailed else 29.0) if leaf else 47.0
    warp = nodes.new("ShaderNodeVectorMath")
    warp.operation = "MULTIPLY_ADD"
    warp.inputs[1].default_value = (0.041, 0.041, 0.041) if leaf else (0.018, 0.018, 0.018)
    links.new(noise.outputs["Color"], warp.inputs[0])
    links.new(geometry.outputs["Position"], warp.inputs[2])
    links.new(warp.outputs[0], cells.inputs["Vector"])
    relief = nodes.new("ShaderNodeBump")
    relief.inputs["Strength"].default_value = 0.32 if leaf else 0.19
    relief.inputs["Distance"].default_value = 0.011 if leaf else 0.005
    links.new(cells.outputs["Distance"], relief.inputs["Height"])
    links.new(bsdf.inputs["Normal"].links[0].from_socket, relief.inputs["Normal"])
    links.new(relief.outputs["Normal"], bsdf.inputs["Normal"])
    tissue = _gradient(tree, cells.outputs["Distance"], (1.28, 1.19, 1.12) if leaf else
                       (0.79, 0.82, 0.75), (1, 1, 1))
    tissue.node.color_ramp.elements[1].position = 0.075
    normal = relief.outputs["Normal"]
    if detailed:
        fine = nodes[material["uchuva_texture_preset"] + "_pubescent_microrelief"]
        if leaf:
            nodes[material["uchuva_texture_preset"] + "_tangent_normal"].inputs["Strength"].default_value = 0
        mottling = _gradient(tree, fine.outputs["Fac"], (0.39, 0.46, 0.38), (1.85, 1.8, 1.6))
        color = _multiply(tree, color, mottling)
        relief.inputs["Strength"].default_value = 0.44 if leaf else 0.14
        relief.inputs["Distance"].default_value = 0.022 if leaf else 0.004
        color, normal = _veined_surface(material, leaf, geometry, noise, color, normal, folded)
        links.new(normal, bsdf.inputs["Normal"])
        bsdf.inputs["Specular IOR Level"].default_value = 0.28 if leaf else 0.17
    else:
        color = _multiply(tree, color, tissue)
    links.new(color, base)
    bsdf.inputs["Sheen Weight"].default_value = 0.115 if leaf else 0.075
    bsdf.inputs["Sheen Roughness"].default_value = 0.58
    bsdf.inputs["Subsurface Weight"].default_value = 0.0
    # A diffuse lobe on the far side receives backlighting. No ray sees through
    # to another organ. A closed calyx receives less than an open leaf blade.
    translucent = nodes.new("ShaderNodeBsdfTranslucent")
    links.new(color, translucent.inputs["Color"])
    links.new(normal, translucent.inputs["Normal"])
    mix = nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = 0.29 if leaf else 0.17
    if folded and leaf:
        mix.inputs[0].default_value = 0.18
        bsdf.inputs["Sheen Weight"].default_value = .032
        bsdf.inputs["Specular IOR Level"].default_value = .19
    links.new(bsdf.outputs[0], mix.inputs[1])
    links.new(translucent.outputs[0], mix.inputs[2])
    output = next(n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
    links.new(mix.outputs[0], output.inputs["Surface"])


def apply_field_surfaces(materials, *, detailed=False, folded=False):
    """Update the single material shared by any aliases exactly once."""
    count = 0
    for material in set(materials.values()):
        preset = material.get("uchuva_texture_preset", "")
        if preset.startswith(("leaf_", "calyx_")):
            _thin_surface(material, preset.startswith("leaf_"), detailed, folded)
            count += 1
    if count < 3:
        raise ValueError("Se requieren los mapas de hojas y capachos de assets/textures/current")
    for key in ("stem_green", "stem_dark_green", "petiole_green"):
        tree = materials[key].node_tree
        bsdf = tree.nodes["Principled BSDF"]
        bsdf.inputs["Sheen Weight"].default_value = 0.14
        noise = tree.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 1.85
        noise.inputs["Detail"].default_value = 5
        tree.links.new(tree.nodes.new("ShaderNodeNewGeometry").outputs["Position"], noise.inputs["Vector"])
        pigment = _gradient(tree, noise.outputs["Fac"], (0.064, 0.025, 0.031), (0.27, 0.39, 0.073))
        pigment.node.color_ramp.elements.new(0.48).color = (0.060, 0.116, 0.023, 1)
        if detailed:
            ramp = pigment.node.color_ramp
            ramp.elements[0].position = 0.28
            ramp.elements[0].color = (0.028, 0.009, 0.020, 1)
            ramp.elements[1].color = (0.042, 0.035, 0.021, 1)
            ramp.elements[2].color = (0.17, 0.26, 0.049, 1)
            ramp.elements[2].position = 0.75
            ramp.elements.new(0.58).color = (0.071, 0.108, 0.031, 1)
        tree.links.new(pigment, bsdf.inputs["Base Color"])
    wood = materials["stake_wood"].node_tree
    mapping = wood.nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (35, 35, 0.85)
    wood.links.new(wood.nodes.new("ShaderNodeNewGeometry").outputs["Position"], mapping.inputs["Vector"])
    grain = wood.nodes.new("ShaderNodeTexNoise")
    grain.inputs["Scale"].default_value = 2.4
    grain.inputs["Detail"].default_value = 5
    wood.links.new(mapping.outputs[0], grain.inputs["Vector"])
    tint = _gradient(wood, grain.outputs["Fac"], (0.038, 0.016, 0.008), (0.37, 0.22, 0.122))
    bump = wood.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.017
    wood.links.new(grain.outputs["Fac"], bump.inputs["Height"])
    wood.links.new(bump.outputs["Normal"], wood.nodes["Principled BSDF"].inputs["Normal"])
    wood.links.new(tint, wood.nodes["Principled BSDF"].inputs["Base Color"])
    return count


def field_ground(material):
    """Blend the bed into the surrounding pasture without a bare square edge."""
    tree = material.node_tree
    nodes, links = tree.nodes, tree.links
    point = nodes.new("ShaderNodeNewGeometry").outputs["Position"]
    length = nodes.new("ShaderNodeVectorMath")
    length.operation = "LENGTH"
    links.new(point, length.inputs[0])
    distance = nodes.new("ShaderNodeMapRange")
    distance.inputs["From Min"].default_value = 1.8
    distance.inputs["From Max"].default_value = 10
    links.new(length.outputs["Value"], distance.inputs["Value"])
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 0.58
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.78
    links.new(point, noise.inputs[0])
    grass = _gradient(tree, noise.outputs["Fac"], (0.009, 0.019, 0.006), (0.21, 0.29, 0.06))
    grass.node.color_ramp.elements.new(0.49).color = (0.047, 0.088, 0.012, 1)
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    color = bsdf.inputs["Base Color"]
    mix = nodes.new("ShaderNodeMixRGB")
    links.new(distance.outputs[0], mix.inputs[0])
    links.new(color.links[0].from_socket, mix.inputs[1])
    links.new(grass, mix.inputs[2])
    links.new(mix.outputs[0], color)


def shape_field_flowers(objects, yellow, *, detailed=False):
    """A continuous shallow five-lobed bell with spots near the throat.

    The original object, pedicel endpoint, axis, radius and ID are retained.
    These tessellation and pigment choices are visual heuristics.
    """
    spots = yellow.copy()
    spots.name = "Uchuva_corolla_spots"
    spots.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.065, 0.018, 0.031, 1)
    yellow.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.84, 0.59, 0.058, 1)
    if detailed:
        tree = yellow.node_tree
        values = tree.nodes.new("ShaderNodeAttribute")
        values.attribute_name = "throat"
        tint = _gradient(tree, values.outputs["Fac"], (0.068, 0.014, 0.023), (0.85, 0.58, 0.058))
        tint.node.color_ramp.elements[0].position = 0.36
        tint.node.color_ramp.elements[1].position = 0.61
        # Spots are more visible inside the flower than through the back.
        facing = tree.nodes.new("ShaderNodeNewGeometry")
        mix = tree.nodes.new("ShaderNodeMixRGB")
        tree.links.new(facing.outputs["Backfacing"], mix.inputs[0])
        tree.links.new(tint, mix.inputs[1])
        mix.inputs[2].default_value = (0.58, 0.45, 0.109, 1)
        tree.links.new(mix.outputs[0], tree.nodes["Principled BSDF"].inputs["Base Color"])
    for flower in objects:
        if flower.get("uchuva_semantic_class") != "flower":
            continue
        mesh = flower.data
        radius = max(math.hypot(v.co.x, v.co.y) for v in mesh.vertices)
        verts = [(0, 0, 0)]
        faces, markings = [], []
        throat = [1.0]
        sides = 60
        for ring in range(1, 11):
            t = ring / 10
            for j in range(sides):
                a = math.tau * j / sides
                lobe = math.cos(5 * a)
                r = radius * t * (1 - 0.12 * (1 - lobe) * t**3)
                z = radius * (0.76 * math.sin(t * 1.5) + 0.1 * lobe * t**3)
                verts.append((r * math.cos(a), r * math.sin(a), z))
                i = 1 + (ring - 1) * sides
                k = (j + 1) % sides
                faces.append((0, i + j, i + k) if ring == 1 else
                             (i + j - sides, i + j, i + k, i + k - sides))
                theta = 5 * (a + math.pi / sides)
                markings.append((t - 0.40)**2 / 0.045 + (1 - math.cos(theta)) / 0.94 < 1)
                throat.append(min(1.0, (t - 0.40)**2 / 0.08 + 1 - lobe))
        mesh.clear_geometry()
        mesh.from_pydata(verts, [], faces)
        if detailed:
            attr = mesh.attributes.new(name="throat", type="FLOAT", domain="POINT")
            attr.data.foreach_set("value", throat)
        else:
            mesh.materials.append(spots)
        for polygon, marked in zip(mesh.polygons, markings):
            polygon.material_index = int(marked and not detailed)
            polygon.use_smooth = True
        mesh.update()
