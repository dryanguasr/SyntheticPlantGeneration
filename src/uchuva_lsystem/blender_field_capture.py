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
    _terrain_height_at, apply_lighting_profile, audit_plant_ground_clearance, create_outdoor_environment,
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


def _environment(seed, assets, light):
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
                         grass_blades=env["grass_blade_count"], floor=floor)


def _camera(objects, view, azimuth, width, height, target_id):
    import bpy
    from mathutils import Vector

    angle = math.radians(azimuth)
    # Keep the far edge of the finite bed above the wide plant frame.
    direction = Vector((math.cos(angle), math.sin(angle), 0.43 if view == "plant" else 0.34)).normalized()
    rotation = direction.to_track_quat("Z", "Y")
    data = bpy.data.cameras.new("Field")
    camera = bpy.data.objects.new("Field", data)
    scene = bpy.context.scene
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.rotation_euler = rotation.to_euler()
    data.sensor_fit = "HORIZONTAL"
    data.sensor_width, data.clip_start, data.clip_end = 36, 0.008, 300
    data.lens = 45 if view == "plant" else 58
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
    camera.location = center + direction * distance
    bpy.context.view_layer.update()
    return camera, dict(view=view, azimuth_deg=azimuth, target_reproductive_id=picked,
                        focus_distance_bu=distance, **camera_metadata(camera, width, height))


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


def _expose(scene, path):
    """Meter the rendered frame, without consulting labels or moving the camera."""
    import bpy
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.colorspace_settings.name = "Non-Color"
        w, h = image.size
        pixels = array("f", [0]) * (w * h * 4)
        image.pixels.foreach_get(pixels)
        # Sample the central portion, leaving headroom for skies and deep shadows.
        offsets = (4 * (x + w * y) for y in range(h // 8, h * 7 // 8, 5)
                   for x in range(w // 8, w * 7 // 8, 5))
        median = statistics.median(0.299 * pixels[i] + 0.587 * pixels[i + 1] +
                                   0.114 * pixels[i + 2] for i in offsets)
    finally:
        bpy.data.images.remove(image)
    # 115/255 is the median of nine development examples. Local AgX response
    # is approximate, bounded to preserve illumination differences.
    delta = max(-1.5, min(2.25, 2.3 * math.log2((115 / 255) / max(0.02, median))))
    scene.view_settings.exposure += delta
    bpy.data.images["Render Result"].save_render(str(path), scene=scene)
    return dict(initial_median_srgb=median, correction_ev=delta,
                final_ev=scene.view_settings.exposure, status="engineering_heuristic")


def render_field(plant_path: Path, output: Path, *, view, light, assets, azimuth, target_id,
                 width, samples, device, surface):
    import bpy

    if not bpy.app.background:
        raise RuntimeError("Usa Blender en segundo plano con --factory-startup")
    if output.exists():
        raise FileExistsError(output)
    if not (128 <= width <= 2048 and 1 <= samples <= 512 and math.isfinite(azimuth)):
        raise ValueError("Ancho 128–2048, muestras 1–512 y azimut finito requeridos")
    if target_id and view == "plant":
        raise ValueError("Elige detail o branch para indicar una unidad")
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
    output.mkdir(parents=True)
    cleanup_scene(include_hidden=True)
    scene = bpy.context.scene
    height = round(0.75 * width)
    _settings(scene, plant.seed, width, height, samples, device)
    terrain, environment = _environment(plant.seed, assets, light)
    materials = create_project_materials(plant.seed)
    layout = CultivationScene("field", VERSION, plant.seed, [PlantInstance(PLANT_ID, plant.seed)],
                              support_system=field_support(plant))
    build_geometry_from_morphology(plant, materials, instance_id=PLANT_ID,
                                   add_ground=False, defer_scene_update=True)
    objects = [o for o in scene.objects if o.get("uchuva_plant_id") == PLANT_ID]
    if surface == "field":
        apply_field_surfaces(materials)
        shape_field_flowers(objects, materials["flower"])
    support = create_cultivation_supports(layout, materials)
    bpy.context.view_layer.update()
    centers = {o["uchuva_reproductive_id"]: [v * common["metres_per_scene_unit"]
                                           for v in o.matrix_world.translation]
               for o in objects if o.get("uchuva_semantic_class") == "calyx"}
    audit = _audit(plant, layout, terrain, objects)
    _write(output / "mesh_audit.json", {**common, **audit})
    if (audit["orientation"]["status"] != "valid"
            or audit["orientation"]["checked_count"] != len(centers)):
        raise ValueError("Revisar orientación y uniones de los capachos")
    if view == "plant":
        objects.extend(o for o in scene.objects if o.get("uchuva_plant_role") == "support")
    camera, pose = _camera(objects, view, azimuth, width, height, target_id)
    geometry = binary_geometry_digest(scene)
    scene.render.filepath = str((output / "rgb.png").resolve())
    bpy.ops.render.render(write_still=True)
    environment["metering"] = _expose(scene, Path(scene.render.filepath))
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
