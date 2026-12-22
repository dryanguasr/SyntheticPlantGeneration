"""Opt-in field surface interpretation. No new organs, alpha cutouts or emissions."""
import math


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


def _thin_surface(material, leaf):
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
    color = _multiply(tree, base.links[0].from_socket, _gradient(tree, obj.outputs["Random"], *tones))

    # Sample the surface in 3D so mottling does not repeat at the husk UV seam.
    geometry = nodes.new("ShaderNodeNewGeometry")
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 11.0 if leaf else 25.0
    noise.inputs["Detail"].default_value = 5.0
    noise.inputs["Roughness"].default_value = 0.68
    links.new(geometry.outputs["Position"], noise.inputs["Vector"])
    pigments = _gradient(tree, noise.outputs["Fac"], (0.48, 0.65, 0.64), (1.62, 1.34, 1.18))
    color = _multiply(tree, color, pigments)
    if leaf:
        underside = _gradient(tree, geometry.outputs["Backfacing"], (1, 1, 1), (1.24, 1.20, 1.46))
        color = _multiply(tree, color, underside)
    # Small, irregular cells sit between the larger UV veins. Keep the height
    # on the material so this microrelief cannot change a mask or a collider.
    cells = nodes.new("ShaderNodeTexVoronoi")
    cells.feature = "DISTANCE_TO_EDGE"
    cells.inputs["Scale"].default_value = 29.0 if leaf else 47.0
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
    color = _multiply(tree, color, tissue)
    links.new(color, base)
    bsdf.inputs["Sheen Weight"].default_value = 0.115 if leaf else 0.075
    bsdf.inputs["Sheen Roughness"].default_value = 0.58
    bsdf.inputs["Subsurface Weight"].default_value = 0.0
    # A diffuse lobe on the far side receives backlighting. No ray sees through
    # to another organ. A closed calyx receives less than an open leaf blade.
    translucent = nodes.new("ShaderNodeBsdfTranslucent")
    links.new(color, translucent.inputs["Color"])
    links.new(relief.outputs["Normal"], translucent.inputs["Normal"])
    mix = nodes.new("ShaderNodeMixShader")
    mix.inputs[0].default_value = 0.29 if leaf else 0.17
    links.new(bsdf.outputs[0], mix.inputs[1])
    links.new(translucent.outputs[0], mix.inputs[2])
    output = next(n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)
    links.new(mix.outputs[0], output.inputs["Surface"])


def apply_field_surfaces(materials):
    """Update the single material shared by any aliases exactly once."""
    count = 0
    for material in set(materials.values()):
        preset = material.get("uchuva_texture_preset", "")
        if preset.startswith(("leaf_", "calyx_")):
            _thin_surface(material, preset.startswith("leaf_"))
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


def shape_field_flowers(objects, yellow):
    """A continuous shallow five-lobed bell with spots near the throat.

    The original object, pedicel endpoint, axis, radius and ID are retained.
    These tessellation and pigment choices are visual heuristics.
    """
    spots = yellow.copy()
    spots.name = "Uchuva_corolla_spots"
    spots.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.065, 0.018, 0.031, 1)
    yellow.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.84, 0.59, 0.058, 1)
    for flower in objects:
        if flower.get("uchuva_semantic_class") != "flower":
            continue
        mesh = flower.data
        radius = max(math.hypot(v.co.x, v.co.y) for v in mesh.vertices)
        verts = [(0, 0, 0)]
        faces, markings = [], []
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
        mesh.clear_geometry()
        mesh.from_pydata(verts, [], faces)
        mesh.materials.append(spots)
        for polygon, marked in zip(mesh.polygons, markings):
            polygon.material_index = int(marked)
            polygon.use_smooth = True
        mesh.update()
