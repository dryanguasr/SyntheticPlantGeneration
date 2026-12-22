"""Background groundcover for one level field bed at eight scene units per metre.

Development photo 0002 and Omar's mixed-pasture observation motivate clumps
and bent blades. Densities, dimensions and colours are engineering heuristics.
The capture mask sees the same opaque surfaces as the RGB camera.
"""
from array import array
import math
import random

from .blender_annotations import tag_annotation_object


_TINT = "FieldBladeTint"
_ACROSS = "FieldBladeAcross"
_GREEN = (
    (0.021, 0.068, 0.009), (0.043, 0.110, 0.013),
    (0.107, 0.168, 0.019), (0.038, 0.103, 0.034),
)


def _soil(material, seed, mixed_bed=False):
    """Introduce exposed earth beyond the bed, keeping existing litter and bump."""
    nodes, links = material.node_tree.nodes, material.node_tree.links
    color = next(n for n in nodes if n.type == "BSDF_PRINCIPLED").inputs["Base Color"]
    previous = color.links[0].from_socket
    position = nodes.new("ShaderNodeNewGeometry").outputs["Position"]
    offset = nodes.new("ShaderNodeVectorMath")
    offset.operation = "ADD"
    offset.inputs[1].default_value = (seed % 79, seed % 47, 0.0)
    links.new(position, offset.inputs[0])
    islands = nodes.new("ShaderNodeTexNoise")
    islands.inputs["Scale"].default_value = 0.103
    islands.inputs["Detail"].default_value = 6.5
    islands.inputs["Roughness"].default_value = 0.67
    islands.inputs["Distortion"].default_value = 0.34
    links.new(offset.outputs[0], islands.inputs["Vector"])
    tones = nodes.new("ShaderNodeValToRGB")
    ramp = tones.color_ramp
    ramp.elements[0].position = 0.29
    ramp.elements[0].color = (0.021, 0.011, 0.005, 1)
    ramp.elements[1].position = 0.70
    ramp.elements[1].color = (0.134, 0.173, 0.034, 1)
    ramp.elements.new(0.422).color = (0.083, 0.048, 0.020, 1)
    ramp.elements.new(0.465).color = (0.033, 0.032, 0.009, 1)
    ramp.elements.new(0.54).color = (0.018, 0.054, 0.008, 1)
    links.new(islands.outputs["Fac"], tones.inputs[0])
    distance = nodes.new("ShaderNodeVectorMath")
    distance.operation = "LENGTH"
    links.new(position, distance.inputs[0])
    fade = nodes.new("ShaderNodeMapRange")
    fade.inputs["From Min"].default_value = 2.5
    fade.inputs["From Max"].default_value = 8.0
    fade.inputs["To Max"].default_value = 0.82
    links.new(distance.outputs["Value"], fade.inputs["Value"])
    mix = nodes.new("ShaderNodeMixRGB")
    links.new(fade.outputs[0], mix.inputs[0])
    links.new(previous, mix.inputs[1])
    links.new(tones.outputs["Color"], mix.inputs[2])
    links.new(mix.outputs[0], color)
    if mixed_bed:
        # Keep earth visible between tufts. The distant soil used to lose
        # most surface detail to a uniform, glossy green layer.
        bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Specular IOR Level"].default_value = .12
        grain = nodes.new("ShaderNodeTexNoise")
        grain.inputs["Scale"].default_value = 3.8
        grain.inputs["Detail"].default_value = 7
        grain.inputs["Roughness"].default_value = .69
        links.new(offset.outputs[0], grain.inputs["Vector"])
        patches = nodes.new("ShaderNodeValToRGB")
        shades = patches.color_ramp.elements
        shades[0].position, shades[0].color = .29, (.009, .005, .003, 1)
        shades[1].position, shades[1].color = .71, (.237, .176, .093, 1)
        shades.new(.457).color = (.036, .016, .008, 1)
        shades.new(.552).color = (.098, .064, .029, 1)
        links.new(grain.outputs["Fac"], patches.inputs[0])
        cover = nodes.new("ShaderNodeMixRGB")
        cover.inputs[0].default_value = .73
        links.new(mix.outputs[0], cover.inputs[1])
        links.new(patches.outputs[0], cover.inputs[2])
        links.new(cover.outputs[0], color)


def _tufts(rng, *, distant, low=False):
    """Scatter related tufts around irregular patches with a clear central bed."""
    inner, outer = (24, 64) if distant else (7.2, 24)
    if low:
        inner, outer = 1.9, 8.5
    for _ in range(105 if low else 185 if distant else 285):
        bearing = rng.uniform(0, math.tau)
        distance = math.sqrt(rng.uniform(inner ** 2, outer ** 2))
        x0, y0 = distance * math.cos(bearing), distance * math.sin(bearing)
        spread = rng.uniform(1.15, 4.95) if distant else rng.uniform(0.58, 2.45)
        if low:
            spread *= 0.58
        hue = rng.choice(_GREEN)
        dry = rng.uniform(0.01, 0.21)
        size = rng.uniform(2.35, 6.5) if distant else rng.uniform(0.8, 4.65)
        for _ in range(rng.randint(8, 12) if distant else rng.randint(12, 28)):
            x = x0 + rng.gauss(0, spread)
            y = y0 + rng.gauss(0, 0.68 * spread)
            radius = math.hypot(x, y)
            if not inner < radius < outer:
                continue
            # A low envelope near the crop leaves the view open from all
            # azimuths. Each shoot's horizontal reach is limited as well.
            height = min(0.205 * (radius - 6.5), size * rng.uniform(0.56, 1.18))
            if low:
                height = min(0.18 * radius, rng.uniform(0.41, 1.10))
            yield x, y, height, hue, dry


def _add_band(seed, vertices, faces, colors, *, distant, low=False, mixed_bed=False):
    # Independent streams keep the foreground invariant under the distant LOD.
    stream = "field-fringe" if distant else "field-understory"
    if low:
        stream = "field-bed-tufts"
    rng = random.Random(f"{stream}/1:{seed}")
    tufts = narrow = broad = 0
    for x, y, height, hue, dry in _tufts(rng, distant=distant, low=low):
        tufts += 1
        rosette = not distant and rng.random() < 0.15
        phase = rng.uniform(0, math.tau)
        count = rng.randint(5, 9) if rosette or distant else rng.randint(7, 13)
        for i in range(count):
            # Shoots share a base and fan out. Inner blades are more upright.
            angle = phase + i * 2.4 + rng.uniform(-0.31, 0.31)
            u, v = math.cos(angle), math.sin(angle)
            h = height * rng.uniform(0.49, 1.0)
            reach = h * (0.20 + 0.57 * i / count) * (1.9 if low else 1.0 if distant else 1.22)
            if rosette:
                broad += 1
                width = min(0.25, h * 0.18)
                profile = ((0, 0.06), (0.27, 0.77), (0.56, 1.0), (0.83, 0.61))
                reach, h = min(1.1, 0.73 * h), h * 0.28
            elif distant:
                # 185 groups × 12 tufts × 9 blades × 2 faces at most.
                narrow += 1
                width = min(h * 0.16, rng.uniform(0.046, 0.135))
                profile = ((0, 0.87), (0.54, 1.0))
            else:
                narrow += 1
                width = min(h * 0.11, rng.uniform(0.018, 0.049))
                profile = ((0, 0.84), (0.42, 1.0), (0.74, 0.58))
            tint = (0.188, 0.127, 0.034) if rng.random() < dry else hue
            brightness = rng.uniform(0.64, 1.45)
            bend = rng.uniform(0.18, 0.96)
            twist = rng.uniform(-0.73, 0.73)
            if mixed_bed:
                # Smaller recumbent blades beyond the root bed. Preserve
                # the original sampling stream, distribution and face count.
                width *= .41 if distant else .71
                h *= .28 if distant else .70
                brightness *= .76
                bend *= 1.20
                reach *= .48 if distant else .91
                if i == 0 and not rosette:
                    tint = (.21, .089, .031)
            for row, (t, breadth) in enumerate(profile):
                along = reach * t * (0.14 + 0.86 * t)
                z = h * t * (1 + bend * (1 - t))
                side = angle + t * twist
                dx, dy = -width * breadth * math.sin(side), width * breadth * math.cos(side)
                px, py = x + along * u, y + along * v
                k = len(vertices)
                vertices.extend(((px - dx, py - dy, z), (px + dx, py + dy, z)))
                rgb = tuple(c * brightness * (0.23 + 0.96 * t) for c in tint)
                colors.extend((*rgb, 1, *rgb, 1))
                if row:
                    faces.append((k - 2, k, k + 1, k - 1))
            # A single tapered tip avoids collapsed quads and alpha cutouts.
            vertices.append((x + reach * u, y + reach * v, h * (1 - 0.25 * bend)))
            colors.extend((tint[0] * brightness * 1.5, tint[1] * brightness * 1.3,
                           tint[2] * brightness, 1))
            faces.append((k, k + 2, k + 1))
    return dict(tufts=tufts, grass_blades=narrow, broad_blades=broad)


def _vegetation(seed, *, distant=True, mixed_bed=False):
    vertices, faces, colors = [], [], array("f")
    counts = _add_band(seed, vertices, faces, colors, distant=False, mixed_bed=mixed_bed)
    counts["root_band_m"] = [0.9, 3.0]
    if distant:
        start = len(faces)
        far = _add_band(seed, vertices, faces, colors, distant=True, mixed_bed=mixed_bed)
        counts["distant"] = dict(**far, root_band_m=[3.0, 8.0], faces=len(faces) - start)
    return vertices, faces, colors, counts


def _bed_attributes(profile, count, seed):
    """Match the point order in blender_environment._scatter_grasses.

    Grass pairs reverse after the first row. Broadleaf pairs never reverse.
    The extra horizontal kikuyu runners are separate quads in the same mesh.
    """
    rng = random.Random(f"field-bed/1:{profile}:{seed}")
    broad = "broadleaf" in profile
    kikuyu = "kikuyu" in profile
    rows = 13 if broad else 3
    cluster_count = math.ceil(count / (6 if broad else 14 if kikuyu else 9))
    clumps = [(rng.choice(_GREEN), rng.uniform(0.5, 1.32), rng.uniform(0.01, 0.16))
              for _ in range(cluster_count)]
    colors, across = array("f"), array("f")
    for i in range(count):
        hue, light, dryness = clumps[i % cluster_count]
        if kikuyu and i % 10 == 0:
            colors.extend((0.033, 0.037, 0.006, 1) * 4)
            across.extend((0, 1, 1, 0))
        if rng.random() < dryness * (0.3 if broad else 1):
            hue = (0.156, 0.109, 0.024)
        light *= rng.uniform(0.58, 1.42) * (0.68 if broad else 1)
        tip = rng.uniform(0.23, 0.69) if rng.random() < 0.26 else 0
        for row in range(rows):
            t = row / (rows - 1)
            # Shadow near the root, then a gradual loss of green on some tips.
            value = light * (0.22 + 0.93 * math.sqrt(t))
            rub = tip * t ** 5
            rgb = tuple(value * (c * (1 - rub) + d * rub)
                        for c, d in zip(hue, (0.193, 0.141, 0.043)))
            colors.extend((*rgb, 1) * 2)
            across.extend((0, 1) if broad or row == 0 else (1, 0))
    return colors, across


def _bed_material(broad):
    import bpy

    material = bpy.data.materials.new("Field Bed Weed" if broad else "Field Bed Grass")
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    bsdf = nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.74 if broad else 0.58
    bsdf.inputs["Specular IOR Level"].default_value = 0.26
    tint = nodes.new("ShaderNodeVertexColor")
    tint.layer_name = _TINT
    u = nodes.new("ShaderNodeAttribute")
    u.attribute_name = _ACROSS
    relief = nodes.new("ShaderNodeValToRGB")
    ramp = relief.color_ramp
    ramp.elements[0].color = ramp.elements[1].color = (0.96, 0.95, 0.82, 1)
    # A raised midrib with parallel finer stripes in grasses, inspired by
    # development photograph 0201. These normals are shading only.
    ridges = [(0.46, 0.49), (0.50, 1.0), (0.54, 0.49)]
    if not broad:
        ridges += [(0.09, 0.41), (0.24, 0.76), (0.76, 0.76), (0.91, 0.41)]
    for position, level in ridges:
        ramp.elements.new(position).color = (level, level, level, 1)
    links.new(u.outputs["Fac"], relief.inputs["Fac"])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.006 if broad else 0.002
    links.new(relief.outputs["Color"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    mix = nodes.new("ShaderNodeMixRGB")
    mix.blend_type = "MULTIPLY"
    mix.inputs[0].default_value = 0.83
    links.new(tint.outputs["Color"], mix.inputs[1])
    links.new(relief.outputs["Color"], mix.inputs[2])
    links.new(mix.outputs[0], bsdf.inputs["Base Color"])
    return material


def _shade_bed(objects, seed):
    from .blender_environment import GROUND_VEGETATION_PROFILES

    profiles = {p["name"]: p["count"] for p in GROUND_VEGETATION_PROFILES["field_understory"]}
    materials = {}
    shaded = 0
    for obj in objects:
        profile = obj.get("uchuva_ground_vegetation_profile", "")
        family = profile.partition("_patch")[0]
        if family not in profiles or obj.get("uchuva_semantic_class") != "background":
            continue
        mesh = obj.data
        colors, across = _bed_attributes(profile, profiles[family], seed)
        if len(across) != len(mesh.vertices):
            raise ValueError(f"Unexpected field bed topology for {profile}")
        tint = mesh.color_attributes.new(name=_TINT, type="FLOAT_COLOR", domain="POINT")
        tint.data.foreach_set("color", colors)
        coord = mesh.attributes.new(name=_ACROSS, type="FLOAT", domain="POINT")
        coord.data.foreach_set("value", across)
        broad = "broadleaf" in family
        if broad not in materials:
            materials[broad] = _bed_material(broad)
        mesh.materials[0] = materials[broad]
        mesh.update()
        shaded += 1
    return shaded


def enrich_ground(terrain, seed, *, distant=True, mixed_bed=False):
    """Extend the existing soil material and add one background mesh."""
    import bpy

    _soil(terrain.active_material, seed, mixed_bed)
    bed_patches = _shade_bed(bpy.context.scene.objects, seed)
    vertices, faces, colors, counts = _vegetation(seed, distant=distant, mixed_bed=mixed_bed)
    # The short, recumbent blades break up the gap between the existing
    # compact vegetation patches and the taller outer grasses.
    bed = _add_band(seed, vertices, faces, colors, distant=False, low=True, mixed_bed=mixed_bed)
    counts["low_band"] = dict(**bed, root_band_m=[1.9 / 8, 8.5 / 8])
    mesh = bpy.data.meshes.new("uchuva_field_pasture")
    mesh.from_pydata(vertices, [], faces)
    attr = mesh.color_attributes.new(name=_TINT, type="FLOAT_COLOR", domain="POINT")
    attr.data.foreach_set("color", colors)
    mesh.polygons.foreach_set("use_smooth", array("b", [1]) * len(faces))
    mesh.update()
    obj = bpy.data.objects.new(mesh.name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    # Preserve opaque black depth in the ID pass. The shader deliberately
    # consumes a mesh attribute independent of CaptureSession's object color.
    tag_annotation_object(obj, "background", organ_id=obj.name, annotation_visible=False)
    material = bpy.data.materials.new("Uchuva_Field_Pasture")
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    tint = nodes.new("ShaderNodeVertexColor")
    tint.layer_name = _TINT
    bsdf = nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.72
    if mixed_bed:
        bsdf.inputs["Specular IOR Level"].default_value = .18
    links.new(tint.outputs["Color"], bsdf.inputs["Base Color"])
    mesh.materials.append(material)
    return dict(version="field-understory/2" if mixed_bed else "field-understory/1",
                seed=seed, status="engineering_heuristic",
                mesh=obj.name, faces=len(faces), bed_patches_shaded=bed_patches, **counts,
                mask="background_depth_only", crop_geometry_modified=False)
