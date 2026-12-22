"""Field camera, daylight and validation for one serialized morphology."""
import json
import math
import statistics
from array import array
from pathlib import Path

from .blender_annotations import camera_metadata
from .blender_capture_optimized import binary_geometry_digest, CaptureSession
from .blender_cultivation_floor import apply_cultivation_floor
from .blender_environment import (
    LIGHTING_PROFILES, _terrain_height_at, apply_lighting_profile, audit_plant_ground_clearance,
    create_outdoor_environment,
)
from .blender_field_surface import apply_field_surfaces, field_ground, shape_field_flowers
from .blender_geometry import (
    CM_TO_BLENDER_UNIT, audit_scene_mesh_collisions, build_geometry_from_morphology,
    create_cultivation_supports,
)
from .blender_reproductive_orientation import audit_calyx_orientation
from .blender_scene import cleanup_scene, create_project_materials
from .cultivation_floor import CultivationFloorConfig, plan_cultivation_floor
from .field_architecture import field_support, PLANT_ID, VERSION
from .morphology import Plant
from .reproductive_space import digest
from .scene import CultivationScene, PlantInstance
from .validation import validate_morphology_tree


def _environment(seed, assets, light, *, pasture=False, mixed_bed=False):
    import bpy
    # The root and the simulator bed share z=0. Flatten only the surrounding
    # soil and weeds, before building any part of the plant.
    plan = plan_cultivation_floor(seed, [(0, 0)], (-10, 10, -8, 12),
                                  CultivationFloorConfig(vegetation_clusters=9))
    env = create_outdoor_environment(seed=seed, scene_radius=12, terrain_size=90,
                                     terrain_subdivisions=28, background_cluster_count=0,
                                     asset_dir=assets.resolve() if assets else None, mode="field_understory",
                                     vegetation_centres=plan["vegetation_centres"])
    if assets and env["assets"]["missing"]:
        raise ValueError(f"Recursos incompletos: {env['assets']['missing']}")
    terrain = bpy.data.objects[env["terrain_object"]]
    bpy.context.view_layer.update()
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH":
            inverse = obj.matrix_world.inverted()
            for vertex in obj.data.vertices:
                p = obj.matrix_world @ vertex.co
                p.z = 0 if obj == terrain else p.z - _terrain_height_at(p.x, p.y, seed)
                vertex.co = inverse @ p
            obj.data.update()
    floor = apply_cultivation_floor(plan, terrain.name)
    field_ground(terrain.active_material)
    # Extend only the perimeter to the distant horizon, maintaining the
    # original resolution under the crown for the independent soil audit.
    for vertex in terrain.data.vertices:
        if max(abs(vertex.co.x), abs(vertex.co.y)) > 0.49 * env["terrain_size"]:
            vertex.co *= 5
    terrain.data.update()
    # Avoid placing the root at the common vertex of six terrain triangles.
    # Only the tessellation of the horizontal bed moves, never its z or the plant.
    cell = env["terrain_size"] / env["terrain_subdivisions"]
    terrain.location = (0.34 * cell, 0.17 * cell, 0)
    habitat = None
    if pasture:
        from .blender_field_habitat import enrich_ground

        habitat = enrich_ground(terrain, seed, mixed_bed=mixed_bed)
    profile = apply_lighting_profile(light, seed)
    # Convert actual solar angles to a direction *towards* the sun. The
    # source helper's Euler X convention otherwise swaps elevation and zenith.
    sun = bpy.data.objects[env["sun"]["name"]]
    sun.rotation_euler = (math.radians(90 - profile["elevation_deg"]), 0,
                          math.radians(90 + profile["azimuth_deg"]))
    world = bpy.context.scene.world
    background = world.node_tree.nodes["Uchuva_Outdoor_Background"]
    if not env["world"]["image"]:
        background.inputs["Color"].default_value = (0.83, 0.91, 1, 1)
    return terrain, dict(daylight=profile, environment_map=env["world"]["image"],
                         grass_blades=env["grass_blade_count"], floor=floor, groundcover=habitat)


def _frame_offset(points, frame_box, focal_ratio, aspect):
    """Fit an unoccluded mesh to a normalized cx,cy,w,h box by camera translation.

    Points are relative to the organ center in camera axes, +Z towards
    the lens. Fit each opposing pair of frustum planes, then compromise
    between the two distances without distorting or moving the organ.
    """
    cx, cy, w, h = frame_box
    if not (0 < w <= 1 and 0 < h <= 1 and w / 2 <= cx <= 1 - w / 2 and h / 2 <= cy <= 1 - h / 2):
        raise ValueError("La caja de referencia debe estar dentro del encuadre")

    def planes(axis, center, span, focal):
        lo = (center - span / 2) / focal
        hi = (center + span / 2) / focal
        upper = max(p[axis] + hi * p[2] for p in points)
        lower = min(p[axis] + lo * p[2] for p in points)
        return (upper - lower) / (hi - lo), (upper + lower) / 2, center / focal

    dx, mid_x, slope_x = planes(0, cx - 0.5, w, focal_ratio)
    dy, mid_y, slope_y = planes(1, 0.5 - cy, h, focal_ratio * aspect)
    distance = math.sqrt(dx * dy)
    if distance <= max(p[2] for p in points):
        raise ValueError("La cámara atravesaría el capacho")
    return mid_x - distance * slope_x, mid_y - distance * slope_y, distance


def _read_reference(path, *, view, light, surface, width, height):
    """Only field_v3 plant views have the fixed optical contract replayed here."""
    reference = json.loads(path.read_text(encoding="utf-8-sig"))
    camera = reference["camera"]
    profile = reference["environment"]["daylight"]["profile"]
    if (reference["schema_version"] != "field_capture/1" or reference["surface"] != "field_v3"
            or surface != "field_v3" or camera["view"] != "plant" or view not in (None, "plant")
            or camera["target_reproductive_id"] is not None or camera.get("reference_box_cxcywh") is not None):
        raise ValueError("--camera-from requiere una captura de planta completa en field_v3")
    if profile not in LIGHTING_PROFILES or light not in (None, profile):
        raise ValueError("El perfil de luz debe coincidir con la captura de referencia")
    for size, expected in ((width, camera["width"]), (height, camera["height"])):
        if type(expected) is not int or not 128 <= expected <= 2048 or size not in (None, expected):
            raise ValueError("La resolución debe coincidir con la captura de referencia")
    for key, n in (("matrix_world", 4), ("intrinsic_matrix", 3)):
        rows = camera[key]
        if len(rows) != n or any(len(r) != n or not all(map(math.isfinite, r)) for r in rows):
            raise ValueError("Matriz de cámara inválida")
    if (not math.isfinite(reference["environment"]["metering"]["final_ev"])
            or not math.isfinite(camera["azimuth_deg"]) or not -80 <= camera["elevation_deg"] <= 80
            or camera["depth_of_field"]["enabled_for_rgb"] is not True
            or not 0.1 <= camera["depth_of_field"]["fstop"] <= 128
            or not all(math.isfinite(camera[k]) and camera[k] > 0 for k in
                       ("lens_mm", "sensor_width_mm", "clip_start", "clip_end", "focus_distance_bu"))
            or camera["clip_start"] >= camera["clip_end"]):
        raise ValueError("Parámetros ópticos inválidos")
    return reference


def _camera(objects, view, azimuth, width, height, target_id, frame_box, elevation, fstop,
            plant_frame=None, *, reference=None):
    import bpy
    from mathutils import Vector

    if reference is not None:
        azimuth, elevation = reference["azimuth_deg"], reference["elevation_deg"]
    angle = math.radians(azimuth)
    # Keep the far edge of the finite bed above the wide plant frame.
    slope = 0.43 if view == "plant" else 0.34
    if elevation is not None:
        slope = math.tan(math.radians(elevation))
    direction = Vector((math.cos(angle), math.sin(angle), slope)).normalized()
    rotation = direction.to_track_quat("Z", "Y")
    data = bpy.data.cameras.new("Field")
    camera = bpy.data.objects.new("Field", data)
    scene = bpy.context.scene
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.rotation_euler = rotation.to_euler()
    data.sensor_fit = "HORIZONTAL"
    if reference is not None:
        # Reuse the original track-quaternion calculation. Decomposing the
        # rounded matrix would perturb the Euler angles. Never refit the crown.
        camera.location = tuple(row[3] for row in reference["matrix_world"][:3])
        data.sensor_width, data.lens = reference["sensor_width_mm"], reference["lens_mm"]
        data.clip_start, data.clip_end = reference["clip_start"], reference["clip_end"]
        data.dof.use_dof = reference["depth_of_field"]["enabled_for_rgb"]
        data.dof.aperture_fstop = reference["depth_of_field"]["fstop"]
        data.dof.focus_distance = reference["focus_distance_bu"]
        bpy.context.view_layer.update()
        actual = camera_metadata(camera, width, height)
        if (any(actual[k] != reference[k] for k in actual if k != "name")
                or not math.isclose(data.dof.focus_distance, reference["focus_distance_bu"], rel_tol=1e-6)):
            raise ValueError("Blender no reprodujo la posición o la óptica registradas")
        return camera, {**reference, **actual}
    data.sensor_width, data.clip_start, data.clip_end = 36, 0.008, 300
    data.lens = 32 if plant_frame else (45 if view == "plant" else 58)
    picked = None
    if view == "plant":
        points = [o.matrix_world @ Vector(corner) for o in objects
                  if o.type in {"MESH", "CURVE"} and not o.hide_render for corner in o.bound_box]
        center = Vector([(min(p[i] for p in points) + max(p[i] for p in points)) / 2 for i in range(3)])
        distance = 0
        for p in points:
            x, y, z = rotation.inverted() @ (p - center)
            half_width = max(abs(x), abs(y) * width / height)
            distance = max(distance, z + 2.18 * half_width * data.lens / data.sensor_width)
        data.dof.use_dof = True
        data.dof.focus_distance = distance
        data.dof.aperture_fstop = 0.72
    else:
        # The reference is a width fraction, not a requested organ size.
        fraction = 0.20 if view == "detail" else 0.062
        candidates = [o for o in objects if o.get("uchuva_semantic_class") == "calyx"]
        depsgraph = bpy.context.evaluated_depsgraph_get()
        # Pick a front-facing group without class information. For an explicit
        # target retain the view even if that organ is occluded.
        ranked = []
        for obj in candidates:
            unit = obj["uchuva_reproductive_id"]
            if target_id and unit != target_id:
                continue
            center = obj.matrix_world.translation
            diameter = (obj.dimensions.x + obj.dimensions.y) / 2
            d = data.lens * diameter / (data.sensor_width * fraction)
            position = center + direction * d
            if not target_id:
                hit = scene.ray_cast(depsgraph, position, -direction, distance=d * 1.2)
                if not hit[0] or hit[4].original != obj:
                    continue
            neighbors = sum(1 for other in candidates
                            if (other.matrix_world.translation - center).length < diameter * 3.6)
            ranked.append((neighbors, center.dot(direction), unit, d, center))
        if not ranked:
            raise ValueError("Sin capacho accesible. Prueba otro azimut o indica --target-id.")
        _, _, picked, distance, center = max(ranked)
        data.dof.use_dof = True
        data.dof.focus_distance = distance
        # Blender uses raw scene coordinates for its lens simulation. With
        # 8 units/m, compensate the aperture to retain visible focus falloff.
        data.dof.aperture_fstop = 2.6 if view == "detail" else 1.4
        data.dof.aperture_blades = 7
    if fstop is not None:
        data.dof.aperture_fstop = fstop
    if plant_frame:
        # Fit the plant (including its root), never the extent of the trellis.
        # Use the frame of the undeformed plant to compare surface profiles.
        points = [rotation.inverted() @ (p - center) for p in points]
        offset = _frame_offset(points, plant_frame, data.lens / data.sensor_width, width / height)
        distance = offset[2]
        camera.location = center + rotation @ Vector(offset)
        data.dof.focus_distance = distance
    elif frame_box:
        subject = next(obj for obj in candidates if obj["uchuva_reproductive_id"] == picked)
        transform = rotation.inverted().to_matrix() @ subject.matrix_world.to_3x3()
        points = [transform @ v.co for v in subject.data.vertices]
        offset = _frame_offset(points, frame_box, data.lens / data.sensor_width, width / height)
        distance = offset[2]
        camera.location = center + rotation @ Vector(offset)
        data.dof.focus_distance = distance
    else:
        camera.location = center + direction * distance
    bpy.context.view_layer.update()
    return camera, dict(view=view, azimuth_deg=azimuth, target_reproductive_id=picked,
                        elevation_deg=math.degrees(math.atan(slope)), reference_box_cxcywh=frame_box,
                        focus_distance_bu=distance, **({"plant_frame_cxcywh": plant_frame} if plant_frame else {}),
                        **camera_metadata(camera, width, height))


def _settings(scene, seed, width, height, samples, device):
    import bpy
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 0.01 / CM_TO_BLENDER_UNIT
    scene.render.engine = "CYCLES"
    scene.cycles.seed = seed % 2147483647
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 6
    scene.cycles.diffuse_bounces = 4
    scene.cycles.device = "CPU"
    if device != "CPU":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = device
        prefs.get_devices()
        if not any(d.type == device for d in prefs.devices):
            raise ValueError(f"Dispositivo {device} no disponible")
        for d in prefs.devices:
            d.use = d.type == device
        scene.cycles.device = "GPU"
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene["uchuva_preserve_mask_components"] = True


def _audit(plant, layout, terrain, objects):
    orientation = audit_calyx_orientation([plant], layout, objects)
    orientation.pop("rows")
    mesh = audit_scene_mesh_collisions(tolerate_only_leaf_leaf=True, limit_clearance_search=True,
                                       max_reported_pairs=32)
    ground = audit_plant_ground_clearance(seed=plant.seed, terrain_object=terrain)
    ground.pop("objects")
    return dict(orientation=orientation, mesh=mesh, ground=ground,
                limitations="No exhaustive flower, berry containment or weed contact validation")


def _write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)


def _exposure_correction(median, maximum_ev):
    # 115/255 is the median of nine development examples. Local AgX response
    # is approximate, bounded to preserve illumination differences.
    return max(-1.5, min(maximum_ev, 2.3 * math.log2((115 / 255) / max(0.02, median))))


def _expose(scene, path, *, maximum_ev, whole_frame=False, locked_ev=None):
    """Meter the rendered frame, without consulting labels or moving the camera."""
    import bpy
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.colorspace_settings.name = "Non-Color"
        w, h = image.size
        pixels = array("f", [0]) * (w * h * 4)
        image.pixels.foreach_get(pixels)
        # For a whole bush, the brighter sky and soil around the canopy
        # belong in the meter. The previous centre crop favoured deep shade.
        x0, y0 = (0, 0) if whole_frame else (w // 8, h // 8)
        x1, y1 = (w, h) if whole_frame else (w * 7 // 8, h * 7 // 8)
        offsets = (4 * (x + w * y) for y in range(y0, y1, 5) for x in range(x0, x1, 5))
        median = statistics.median(0.299 * pixels[i] + 0.587 * pixels[i + 1] +
                                   0.114 * pixels[i + 2] for i in offsets)
    finally:
        bpy.data.images.remove(image)
    initial_ev = scene.view_settings.exposure
    delta = _exposure_correction(median, maximum_ev) if locked_ev is None else locked_ev - initial_ev
    scene.view_settings.exposure = initial_ev + delta
    if locked_ev is not None and scene.view_settings.exposure != locked_ev:
        raise ValueError("No se pudo mantener la exposición de referencia")
    bpy.data.images["Render Result"].save_render(str(path), scene=scene)
    return dict(initial_median_srgb=median, correction_ev=delta, maximum_ev=maximum_ev,
                region="full" if whole_frame else "central",
                final_ev=scene.view_settings.exposure, status="engineering_heuristic",
                **({"locked_to_reference": True} if locked_ev is not None else {}))


def render_field(plant_path: Path, output: Path, *, view, light, assets, azimuth, target_id,
                 width, samples, device, surface, frame_box=None, elevation=None, fstop=None,
                 plant_frame=None, height=None, camera_from=None):
    import bpy

    if not bpy.app.background:
        raise RuntimeError("Usa Blender en segundo plano con --factory-startup")
    if output.exists():
        raise FileExistsError(output)
    reference = None
    if camera_from is not None:
        if any(v is not None for v in (azimuth, elevation, fstop, target_id, frame_box, plant_frame)):
            raise ValueError("--camera-from no admite cambios de posición, objetivo, enfoque o apertura")
        reference = _read_reference(camera_from, view=view, light=light, surface=surface,
                                    width=width, height=height)
        source = reference["camera"]
        view, azimuth = source["view"], source["azimuth_deg"]
        width, height = source["width"], source["height"]
        light = reference["environment"]["daylight"]["profile"]
    view = "branch" if view is None else view
    azimuth = -70.0 if azimuth is None else azimuth
    width = 960 if width is None else width
    light = "clear_midday" if light is None else light
    if not (128 <= width <= 2048 and 1 <= samples <= 512 and math.isfinite(azimuth)):
        raise ValueError("Ancho 128–2048, muestras 1–512 y azimut finito requeridos")
    if target_id and view == "plant":
        raise ValueError("Elige detail o branch para indicar una unidad")
    if frame_box is not None and not target_id:
        raise ValueError("Indica --target-id para repetir un encuadre")
    if plant_frame is not None and view != "plant":
        raise ValueError("El encuadre de arbusto requiere --view plant")
    if height is not None and not 128 <= height <= 2048:
        raise ValueError("Se requiere una altura de 128 a 2048 píxeles")
    if elevation is not None and not -80 <= elevation <= 80:
        raise ValueError("La elevación debe estar entre −80 y 80 grados")
    if fstop is not None and not 0.1 <= fstop <= 128:
        raise ValueError("Se requiere una apertura entre 0,1 y 128")
    plant = Plant.from_dict(json.loads(plant_path.read_text(encoding="utf-8")))
    recipe = plant.metadata.get("field_architecture", {})
    if recipe.get("version") != VERSION or recipe["scene_units_per_cm"] != CM_TO_BLENDER_UNIT:
        raise ValueError("Se requiere una morfología de campo con escala compatible")
    if validate_morphology_tree(plant)["errors"]:
        raise ValueError("Morfología inválida")
    common = dict(script_version=plant.script_version, seed=plant.seed,
                  parameter_preset=plant.parameter_preset, training=recipe["training"],
                  morphology_sha256=digest(plant.to_dict()),
                  metres_per_scene_unit=0.01 / CM_TO_BLENDER_UNIT, human_validation="pending")
    if reference is not None:
        if any(common[k] != reference[k] for k in ("seed", "training", "metres_per_scene_unit")):
            raise ValueError("La semilla, el tutorado y la escala deben coincidir con la referencia")
        common["camera_reference_sha256"] = digest(reference)
    output.mkdir(parents=True)
    cleanup_scene(include_hidden=True)
    scene = bpy.context.scene
    height = height if height is not None else round(0.75 * width)
    _settings(scene, plant.seed, width, height, samples, device)
    folded = surface == "field_v3"
    detailed = folded or surface == "field_v2"
    terrain, environment = _environment(plant.seed, assets, light, pasture=detailed, mixed_bed=folded)
    if reference is not None and any(environment[k] != reference["environment"][k]
                                     for k in ("daylight", "environment_map")):
        raise ValueError("La iluminación y el mapa de entorno deben coincidir con la referencia")
    materials = create_project_materials(plant.seed)
    layout = CultivationScene("field", VERSION, plant.seed, [PlantInstance(PLANT_ID, plant.seed)],
                              support_system=field_support(plant))
    build_geometry_from_morphology(plant, materials, instance_id=PLANT_ID,
                                   add_ground=False, defer_scene_update=True)
    objects = [o for o in scene.objects if o.get("uchuva_plant_id") == PLANT_ID]
    if detailed:
        from .blender_field_surface import prepare_field_detail

        environment["organ_surfaces"] = prepare_field_detail(plant, objects, materials)
    if detailed or surface == "field":
        apply_field_surfaces(materials, detailed=detailed, folded=folded)
        shape_field_flowers(objects, materials["flower"], detailed=detailed)
    support = create_cultivation_supports(layout, materials)
    bpy.context.view_layer.update()
    framing = list(objects)
    if view == "plant" and not plant_frame:
        framing.extend(o for o in scene.objects if o.get("uchuva_plant_role") == "support")
    camera, pose = _camera(framing, view, azimuth, width, height, target_id, frame_box,
                           elevation, fstop, plant_frame,
                           reference=reference["camera"] if reference is not None else None)
    centers = {o["uchuva_reproductive_id"]: [v * common["metres_per_scene_unit"]
                                           for v in o.matrix_world.translation]
               for o in objects if o.get("uchuva_semantic_class") == "calyx"}
    if folded:
        from .blender_field_form import shape_and_audit

        audit, environment["form"] = shape_and_audit(
            plant, objects, lambda: _audit(plant, layout, terrain, objects))
    else:
        audit = _audit(plant, layout, terrain, objects)
    if detailed:
        from .blender_field_detail import add_pubescence

        environment["pubescence"] = add_pubescence(objects, plant.seed)
        audit["limitations"] += ". Optical fibres excluded from structural audit."
        bpy.context.view_layer.update()
    _write(output / "mesh_audit.json", {**common, **audit})
    if (audit["orientation"]["status"] != "valid"
            or audit["orientation"]["checked_count"] != len(centers)):
        raise ValueError("Revisar orientación y uniones de los capachos")
    geometry = binary_geometry_digest(scene)
    scene.render.filepath = str((output / "rgb.png").resolve())
    bpy.ops.render.render(write_still=True)
    # The denser understory and graded leaf albedo darken the development
    # frames. Keep the old ceiling for the paired control.
    wide = folded and view == "plant"
    maximum_ev = 1.8 if wide else (3.0 if detailed else 2.25)
    environment["metering"] = _expose(scene, Path(scene.render.filepath), maximum_ev=maximum_ev,
                                     whole_frame=wide, locked_ev=reference["environment"]["metering"]["final_ev"]
                                     if reference is not None else None)
    camera.data.dof.use_dof = False
    with CaptureSession(scene, {}, {}, 0, camera) as session:
        mask = session.mask(camera, output, width=width, height=height)
    if binary_geometry_digest(scene) != geometry:
        raise RuntimeError("La geometría cambió entre RGB y máscara")
    annotations = {}
    for key, item in mask["items"].items():
        if item["semantic_class"] == "calyx" and item["visible_pixels"]:
            annotations[key] = dict(unit_id=item["local_reproductive_id"], plant_id=item["plant_id"],
                                    color=mask["palette"][key], visible_pixels=item["visible_pixels"],
                                    bbox_xywh=item["bbox_xywh"], synthetic_appearance=item["calyx_state"],
                                    fruit_maturity="unknown", training_class_id=None)
    report = dict(**common, schema_version="field_capture/1", blender=bpy.app.version_string,
                  status="experimental_review_only", geometry_sha256=geometry, camera=pose,
                  environment=environment, surface=surface, samples=samples, device=device,
                  supports=support["support_count"], rgb="rgb.png", mask=Path(mask["path"]).name,
                  mask_policy="visible calyx, pinhole at pixel center, no blur, xywh from top left",
                  mesh_status=audit["mesh"]["status"], ground_status=audit["ground"]["status"],
                  calyx_centers_m=centers, instances=annotations)
    _write(output / "capture.json", report)
    return report
