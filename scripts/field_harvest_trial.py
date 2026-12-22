"""Offline experiment connecting field exports to the separate CAD V8 simulator.

No hardware interfaces. The robot's own plugins prescribe the joints and base,
check grasp / cut guards and simulate fixed retention, release and free fall.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

VERSION = "field-harvest/1.1"
# Prescribed-motion fixture, not the robot's force-controller integration step.
STEP = .004
# CAD preflight reference (preflight_cad_v8_reach.py).
BASE_HEIGHT = .296218017078388
# Estimated mass used in the V8 mechanical exercise.
FRUIT_MASS = .006


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def element(parent, tag, value):
    obj = parent.find(tag)
    if obj is None:
        obj = ET.SubElement(parent, tag)
    obj.text = str(value)


def numbers(items):
    return " ".join(format(x, ".14g") for x in items)


def sub(a, b):
    return [x-y for x, y in zip(a, b, strict=True)]


def cut_geometry(target):
    start, end = target["pedicel_start_m"], target["pedicel_end_m"]
    length = math.dist(start, end)
    if length <= 0:
        raise ValueError("Missing pedicel length")
    return [(a+b)/2 for a, b in zip(start, end)], [d/length for d in sub(start, end)]


def robot_api(root):
    # Only the optional trial loads the checked-out robot. Generation and
    # static export have no dependency on its workspace or a Gazebo runtime.
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(root / "src"), str(root / "scripts")]
    from uchuva_robot import robot_kinematics as fk
    from uchuva_robot.robot_spec import resolve_robot_profile
    from preflight_cad_v8_reach import CutChain, optimize
    from prepare_cad_v8_demo_take import Take
    return fk, resolve_robot_profile, CutChain, optimize, Take


def select_target(chain, optimize, identity, base_height, unit_id):
    """Solve the vertical alignment first, then rotate and park the CAD base."""
    goals = [o for o in identity["organs"] if o["kind"] == "calyx" and o["fruit_id"]
             and (not unit_id or o["unit_id"] == unit_id)]
    options = []
    for item in sorted(goals, key=lambda t: -abs(t["center_m"][1])):
        cut, axis = cut_geometry(item)
        if not .32 <= cut[2] <= .72:
            continue
        for sign in (1, -1):
            direction = [sign * a for a in axis]
            theta = math.acos(max(-1., min(1., direction[2])))
            for guess in ([.23, .4, -.95, -.5, .3], [-.2, .68, -1.2, -.25, -.3]):
                q = optimize(chain, guess, cut[2] - base_height, theta)
                if q[2] > -.50 or any(not lo+.02 < v < hi-.02 for v, (lo, hi) in zip(q, chain.bounds)):
                    continue
                pose, actual = chain.evaluate(q)
                error = abs(math.acos(max(-1., min(1., actual[2]))) - theta)
                x, y, z = pose["xyz_m"]
                if error > .005 or abs(cut[2] - base_height - z) > .0001:
                    continue
                yaw = math.atan2(direction[1], direction[0]) - math.atan2(actual[1], actual[0])
                yaw = math.remainder(yaw, math.tau)
                bx = cut[0] - x*math.cos(yaw) + y*math.sin(yaw)
                by = cut[1] - x*math.sin(yaw) - y*math.cos(yaw)
                # Prefer externally accessible pedicels on the aisle side.
                if abs(by) < .61 or by * cut[1] < 0:
                    continue
                score = abs(by) + abs(cut[1]) - .35*abs(bx) - .03*abs(q[4])
                options.append((score, item, [bx, by, base_height, yaw], q))
        if len(options) >= 6:
            break
    if not options:
        raise ValueError("No exterior target found within the sampled CAD joint limits")
    _, target, base, joints = max(options, key=lambda item: item[0])
    return target, base, joints


def route(Take, manifest, base, q, identifier):
    """Use the original velocity-limited quintic motion and jaw constants."""
    x, y, z, yaw = base
    start = [x - .36*math.cos(yaw), y - .36*math.sin(yaw), z, yaw]
    carry = [.26, 1.05, -1.35, -.40, 0.]
    take = Take(manifest, start, carry=carry)
    # The high release posture leaves clearance over the basket rim.
    release = [.26, 1.50, -1.54, -1.54, 0.]
    approach = list(q)
    approach[1] += .12
    approach[2] -= .09
    approach[3] -= .03
    take.phase("inicio", identifier)
    take.hold(1.5)
    take.phase("acercamiento_carro", identifier)
    take.drive_part(x=x, y=y)
    take.phase("acercamiento_pinza", identifier)
    take.arm_to(approach, opened=True)
    take.arm_to(q)
    take.hold(.4)
    take.command("arm", identifier)
    take.hold(.2)
    take.phase("cierre", identifier)
    take.arm_to(q, opened=False)
    take.hold(.4)
    take.phase("corte", identifier)
    take.command("cut", identifier)
    take.hold(.5)
    take.phase("retirada", identifier)
    take.arm_to(approach)
    take.arm_to(carry)
    take.phase("traslado_canasta", identifier)
    take.arm_to(release)
    take.phase("apertura", identifier)
    take.arm_to(release, opened=True)
    take.hold(.4)
    take.phase("liberacion", identifier)
    take.command("release", identifier)
    take.hold(1.6)
    take.phase("retorno", identifier)
    take.arm_to(carry)
    take.hold(.5)
    return take


def frame(fk, robot, plan, row, fruit_pose, state):
    t, x, y, z, roll, pitch, yaw, *joints = row
    q = dict(zip(plan["joint_names"], joints, strict=True))
    pose = fk.pose_from_rpy([x, y, z], [roll, pitch, yaw])
    transforms = fk.forward_kinematics(robot, q, pose, check_limits=False)
    links = {name: p["xyz_m"] + p["quaternion_xyzw"] for name, p in transforms.items()
             if name in plan["links"]}
    phase = next(p["phase"] for p in reversed(plan["phases"]) if p["sim_time"] <= t)
    return dict(time_s=t, phase=phase, joints=q, links=links, fruit_pose=fruit_pose,
                target_m=fruit_pose[:3], state=state, tool_cut_point_m=transforms["cut_point"]["xyz_m"])


def remove_faces(path, organ, *, offset=None):
    """Split only the selected range. Keep unselected OBJ position/UV/normal indices."""
    lines = path.read_text(encoding="utf-8").splitlines()
    first, count = organ["first_face"], organ["face_count"]
    faces = [i for i, line in enumerate(lines) if line.startswith("f ")]
    if first < 0 or count <= 0 or first + count > len(faces):
        raise ValueError("Invalid source OBJ face range")
    indices = set(faces[first:first + count])
    if offset is not None:
        # OBJ from the field calyx exporter shares position, UV and normal indices.
        selected = [[int(token.split("/")[0]) for token in lines[i].split()[1:]] for i in sorted(indices)]
        mapping = {v: i+1 for i, v in enumerate(sorted({j for face in selected for j in face}))}
        output = []
        for tag in ("v", "vt", "vn"):
            entries = [line for line in lines if line.startswith(tag + " ")]
            for idx in mapping:
                line = entries[idx - 1]
                if tag == "v":
                    line = "v " + numbers(sub(list(map(float, line.split()[1:])), offset))
                output.append(line)
        for face in selected:
            output.append("f " + " ".join(f"{mapping[i]}/{mapping[i]}/{mapping[i]}" for i in face))
        (path.parent / "target.obj").write_text("\n".join(output) + "\n", encoding="utf-8")
    path.write_text("\n".join(line for i, line in enumerate(lines) if i not in indices) + "\n", encoding="utf-8")


def stalk(link, name, a, b):
    x, y, z = sub(b, a)
    mid = [(p+q)/2 for p, q in zip(a, b)]
    visual = ET.SubElement(link, "visual", name=name)
    element(visual, "pose", numbers([*mid, 0, math.atan2(math.hypot(x, y), z), math.atan2(y, x)]))
    shape = ET.SubElement(ET.SubElement(visual, "geometry"), "cylinder")
    element(shape, "length", math.dist(a, b))
    element(shape, "radius", .0005)
    element(ET.SubElement(visual, "material"), "diffuse", ".20 .31 .07 1")


def fixture(robot, robot_root):
    """Resolve the native mechanism directly, without an old generated plant package."""
    from prepare_cad_v8_demo_robot import DEFAULTS, basket_parts
    from uchuva_robot.harvest_basket import DEMO_FIXTURE_SCHEMA, validated_demonstration
    from uchuva_robot.robot_sdf import resolved_robot_contract

    basket = DEFAULTS["basket"]
    basket_spec = dict(frame="robot_base", root_link=robot.data["root_link"], open_top=True,
                       collision_names=[p["name"] for p in basket_parts(basket)],
                       inner_min_m=basket["inner_min_m"], inner_max_m=basket["inner_max_m"],
                       wall_thickness_m=basket["wall_thickness_m"])
    settings = DEFAULTS["gripper"]
    gripper = dict(joint=next(iter(robot.data["control"]["gripper"])),
                   open_position_m=robot.data["parameters"]["demo_jaw_open_position_m"],
                   closed_position_m=0., maximum_speed_m_s=settings["maximum_settled_speed_m_s"],
                   position_tolerance_m=settings["position_tolerance_m"],
                   stable_time_s=settings["stable_time_s"], command_velocity_m_s=settings["command_velocity_m_s"])
    task = dict(demo_fixture=dict(schema_version=DEMO_FIXTURE_SCHEMA, robot_spec_sha256=robot.sha256,
                                  gripper=gripper, bin=basket_spec))
    validated_demonstration(robot, task)
    return dict(robot=resolved_robot_contract(robot), robot_task=task, bin=basket_spec,
                interaction=read(robot_root / "configs/harvest_pilot_v8.json")["interaction"])


def scene(directory, source, cad, manifest, take, target, identity):
    from uchuva_robot import harvest_pilot as pilot

    root = ET.Element("sdf", version="1.10")
    world = ET.SubElement(root, "world", name="field_harvest")
    element(world, "gravity", "0 0 -9.81")
    physics = ET.SubElement(world, "physics", name="default_physics", type="ignored")
    element(physics, "max_step_size", STEP)
    dart = ET.SubElement(physics, "dart")
    element(ET.SubElement(dart, "solver"), "solver_type", manifest["robot"]["physics"]["solver_type"])
    element(dart, "collision_detector", manifest["robot"]["physics"]["collision_detector"])
    element(physics, "real_time_factor", 4)
    ET.SubElement(world, "plugin", name="gz::sim::systems::Physics", filename="gz-sim-physics-system")
    ground = ET.SubElement(world, "model", name="ground")
    element(ground, "static", "true")
    pilot.box(ET.SubElement(ground, "link", name="ground_link"), "ground_collision",
              (0, 2, -.05), (16, 16, .1), collision=True)
    pilot.set_collision_bitmask(ground, 0xFFFF)

    robot = ET.parse(cad / "model.sdf").find("model")
    world.append(robot)
    element(robot, "pose", numbers([*take.rows[0][1:4], 0, 0, take.rows[0][4]]))
    for node in robot.findall(".//uri"):
        node.text = str(cad / node.text)
    for plugin in robot.findall("plugin"):
        robot.remove(plugin)
    for joint in robot.findall("joint"):
        if joint.get("name") not in take.joints:
            joint.set("type", "fixed")
            for tag in ("axis", "axis2", "physics"):
                for child in joint.findall(tag):
                    joint.remove(child)
    basket = manifest["bin"]["collision_names"]
    for link in robot.findall("link"):
        element(link, "gravity", "false")
        element(link, "self_collide", "false")
        for collision in link.findall("collision"):
            if collision.get("name") not in basket:
                link.remove(collision)
    if sorted(c.get("name") for c in robot.findall("link/collision")) != sorted(basket):
        raise ValueError("Missing CAD basket collisions")

    trajectory, commands = take.save(directory)
    playback = ET.SubElement(robot, "plugin", filename="libUchuvaHarvestDemoPlaybackSystem.so",
                             name="uchuva::HarvestDemoPlaybackSystem")
    element(playback, "trajectory_file", trajectory)
    element(playback, "commands_file", commands)
    element(playback, "harvest_command_topic", manifest["interaction"]["command_topic"])
    element(playback, "observations_file", directory / "native_motion.tsv")
    for name, speed in zip(take.joints, take.speeds, strict=True):
        ET.SubElement(playback, "joint", name=name, max_speed=str(speed))

    plant = ET.parse(source / "model.sdf").find("model")
    world.append(plant)
    bed = plant.find("link")
    for collision in bed.findall("collision"):
        bed.remove(collision)
    meshes = directory / "meshes"
    shutil.copytree(source / "meshes", meshes)
    for node in plant.findall(".//uri"):
        node.text = str(directory / node.text)
    center = target["center_m"]
    cut, axis = cut_geometry(target)
    parent = next(o for o in identity["organs"] if o["id"] == target["pedicel_id"])
    remove_faces(meshes / (parent["visual"] + ".obj"), parent)
    remove_faces(meshes / (target["visual"] + ".obj"), target, offset=center)
    stalk(bed, "proximal", target["pedicel_start_m"], cut)
    selected = bed.find(f"visual[@name='{target['visual']}']")
    husk = deepcopy(selected)
    if not any(o["visual"] == target["visual"] and o["id"] != target["id"] for o in identity["organs"]):
        bed.remove(selected)
    husk.find("geometry/mesh/uri").text = str(meshes / "target.obj")
    fruit = ET.SubElement(world, "model", name="harvested")
    element(fruit, "pose", numbers([*center, 0, 0, 0]))
    body = ET.SubElement(fruit, "link", name="fruit_link")
    body.append(husk)
    stalk(body, "distal", sub(cut, center), sub(target["pedicel_end_m"], center))
    inertia = ET.SubElement(body, "inertial")
    radius = target["collision_radius_m"]
    mass = FRUIT_MASS
    element(inertia, "mass", mass)
    tensor = ET.SubElement(inertia, "inertia")
    for component in ("ixx", "iyy", "izz"):
        element(tensor, component, .4 * mass * radius**2)
    shape = ET.SubElement(ET.SubElement(body, "collision", name="harvest_collision"), "geometry")
    element(ET.SubElement(shape, "sphere"), "radius", radius)
    # Same orientation guard and short-stroke jaw as prepare_cad_v8_experiment.py.
    guard = ET.SubElement(world, "plugin", filename="UchuvaHarvestSystem", name="uchuva::HarvestSystem")
    element(guard, "robot_model", manifest["robot"]["model_name"])
    element(guard, "tool_link", manifest["robot"]["tool_link"])
    for key, pose in manifest["robot"]["tool_frame_poses"].items():
        element(guard, key, pilot.numbers(pose))
    for key, value in manifest["interaction"].items():
        element(guard, key, value)
    pilot._jaw_guard(guard, manifest["robot_task"]["demo_fixture"]["gripper"])
    element(guard, "tool_cut_axis", "0 1 0")
    element(guard, "cut_axis_tolerance", .03)
    element(guard, "cut_axis_bidirectional", "true")
    entry = ET.SubElement(guard, "fruit", id=target["unit_id"])
    for tag, value in dict(model="harvested", link="fruit_link", parent_model=identity["model"],
                           parent_link="plant_link", cut_point=numbers(sub(cut, center)),
                           cut_axis=numbers(axis)).items():
        element(entry, tag, value)
    ET.indent(root)
    ET.ElementTree(root).write(directory / "world.sdf", encoding="utf-8", xml_declaration=True)


def prepare(plant, robot_root, output, unit_id=None, negative_control=False):
    fk, resolve, CutChain, optimize, Take = robot_api(robot_root)
    cad = robot_root / "outputs/cad_v8_equipped"
    robot = resolve(cad / "profile.json")
    derivation = read(cad / "derivation.json")
    if derivation["robot_spec_sha256"] != robot.sha256 or derivation["sdf_sha256"] != sha(cad / "model.sdf"):
        raise ValueError("Unexpected CAD profile or SDF")
    manifest = fixture(robot, robot_root)
    identity = read(plant / "gazebo/identity.json")
    tree = read(plant / f"morphology_tree_seed_{identity['seed']}.json")
    payload = json.dumps(tree, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    if identity["lod"] != 2 or identity["morphology_sha256"] != hashlib.sha256(payload.encode()).hexdigest():
        raise ValueError("Supply matching LOD 2 plant geometry")
    target, base, q = select_target(CutChain(robot), optimize, identity, BASE_HEIGHT, unit_id)
    # Controlled miss, translating the whole robot path in world X.
    offset = .04 if negative_control else 0.
    base[0] += offset
    take = route(Take, manifest, base, q, target["unit_id"])
    plan = dict(script_version=VERSION, seed=identity["seed"], parameter_preset=identity["parameter_preset"],
                morphology_sha256=identity["morphology_sha256"], robot_sha256=robot.sha256,
                interaction=manifest["interaction"], robot_root=str(robot_root), fruit_mass_kg=FRUIT_MASS,
                links=[link["name"] for link in robot.data["links"]], joint_names=take.joints,
                target=target, phases=take.phases, commands=take.commands, duration_s=take.rows[-1][0],
                bin=manifest["bin"], step_s=STEP, parked_base_xyzyaw=base,
                limitations=["Prescribed CAD motion and privileged target. No perception or hardware.",
                             "Straight pedicel, ideal cut and latch. Spherical contact with basket and ground.",
                             "CAD suspension fixed. No robot/crop response or full trajectory clearance audit."],
                parameter_status="engineering_heuristic", control_x_offset_m=offset)
    frames = []
    for t, x, y, z, yaw, *positions in take.rows:
        fk.forward_kinematics(robot, positions[:5])
        row = [t, x, y, z, 0, 0, yaw, *positions]
        frames.append(frame(fk, robot, plan, row, [*target["center_m"], 0, 0, 0, 1], "initial_reference_only"))
    cut = next(f for f in frames if f["phase"] == "corte")
    plan["planned_cut_error_m"] = math.dist(cut["tool_cut_point_m"], cut_geometry(target)[0])
    if abs(plan["planned_cut_error_m"] - offset) > .0001:
        raise ValueError("Cut point does not match the CAD forward kinematics")
    output.mkdir(exist_ok=False, parents=True)
    scene(output, plant / "gazebo", cad, manifest, take, target, identity)
    artifacts = [output / "world.sdf", output / "trajectory.tsv", output / "commands.tsv",
                 *sorted((output / "meshes").glob("*.obj"))]
    plan["files"] = {p.relative_to(output).as_posix(): sha(p) for p in artifacts}
    write(output / "plan.json", plan)
    write(output / "plan_poses.json", dict(plan, frames=frames, source="planned_waypoints_only"))
    print(target["unit_id"], plan["planned_cut_error_m"], "m", plan["duration_s"], "s", base)


def event_checks(events, identifier, negative_control=False):
    # The startup event may precede transport discovery. It always consumes seq 1.
    if events and events[0]["action"] == "initialize":
        startup, *events = events
        if not (startup["seq"] == 1 and startup["phase"] == "result" and startup["accepted"]):
            return False
    if not all(e["id"] == identifier and e["seq"] == i for i, e in enumerate(events, 2)):
        return False
    if not all(a["sim_time"] < b["sim_time"] for a, b in zip(events, events[1:])):
        return False
    if negative_control:
        return ([(e["action"], e["reason"]) for e in events] == [
            ("arm", "cut_point_out_of_range"), ("cut", "state_must_be_ARMED"),
            ("release", "state_must_be_HELD")]
            and all(not e["accepted"] and e["phase"] == "ack" for e in events))
    expected = [("arm", "ack"), ("cut", "ack"), ("cut", "result"),
                ("release", "ack"), ("release", "result")]
    return (
        [(e["action"], e["phase"]) for e in events] == expected
        and all(e["accepted"] for e in events)
        and events[0]["jaw_guard"]["open_ready"]
        and events[1]["jaw_guard"]["closed_ready"]
        and events[3]["jaw_guard"]["open_ready"]
    )


def replay(fk, robot, plan, motion, samples):
    """FK from native post-step observations, with timestamped nearest fruit poses."""
    frames = []
    lines = motion.read_text(encoding="utf-8").splitlines()
    if lines[0].split()[7::2] != [name + "_position" for name in plan["joint_names"]]:
        raise ValueError("Unexpected motion stream")
    for line in lines[1:]:
        row = list(map(float, line.split()))
        if not all(map(math.isfinite, row)) or len(row) != 7 + 2*len(plan["joint_names"]):
            raise ValueError("Invalid motion values")
        nearest = min(samples, key=lambda s: abs(row[0] - s["sim_time"]))
        if abs(row[0] - nearest["sim_time"]) > .055:
            continue
        fruit = nearest["fruits"][0]
        pose = frame(fk, robot, plan, row[:7]+row[7::2], fruit["pose"], fruit["state"])
        pose["fruit_time_s"] = nearest["sim_time"]
        frames.append(pose)
    return frames


def assess(plan, samples, events, vertices):
    """Apply the robot project's basket test to the contact sphere and visible calyx."""
    from uchuva_robot.harvest_validation import deposited_interval, local_point
    target = plan["target"]
    identifier = target["unit_id"]
    def deposit(mesh=None):
        return deposited_interval(samples, identifier, target["collision_radius_m"],
                                  plan["bin"], mesh_vertices=mesh)
    sphere, husk = deposit(), deposit(vertices)
    held = [s for s in samples if s["fruits"][0]["state"] == "HELD"]
    travel = max((math.dist(s["fruits"][0]["position"], target["center_m"]) for s in held), default=0)
    held_s = held[-1]["sim_time"] - held[0]["sim_time"] if held else 0.
    residual = max((s["fruits"][0]["constraint_error_m"] for s in held), default=None)
    checks = dict(
        native_events_and_jaw=event_checks(events, identifier),
        observed_cycle=(samples[0]["sim_time"] < 1.5 and samples[-1]["sim_time"] >= plan["duration_s"]
                        and all(0 < b["sim_time"]-a["sim_time"] <= .25 for a,b in zip(samples, samples[1:]))),
        attached=any(s["fruits"][0]["state"] == "ATTACHED" and s["fruits"][0]["joint_parent"] == "plant"
                     for s in samples),
        retained=(held_s >= .4 and travel >= .10 and residual <= .015 and
                  all(s["fruits"][0]["joint_present"] and s["fruits"][0]["joint_parent"] == "tool"
                      for s in held)),
        settled_sphere=sphere["passed"], settled_calyx=husk["passed"])
    harvest_passed = all(checks.values())
    if plan.get("control_x_offset_m"):
        checks = dict(observed_cycle=checks["observed_cycle"],
                      guard_rejections=event_checks(events, identifier, True),
                      attached_throughout=all(s["fruits"][0]["state"] == "ATTACHED"
                                              and s["fruits"][0]["joint_parent"] == "plant"
                                              and s["fruits"][0]["joint_present"] for s in samples))
    armed = [s for s in samples if s["fruits"][0]["state"] == "ARMED"]
    last = armed[-1] if armed else None
    return dict(passed=all(checks.values()), harvest_passed=harvest_passed,
                checks=checks, events=events, samples=len(samples),
                final_time_s=samples[-1]["sim_time"], held_duration_s=held_s, held_displacement_m=travel,
                max_held_error_m=residual, deposit_sphere=sphere, deposit_calyx=husk,
                final_position_in_base_m=local_point(samples[-1]["fruits"][0]["position"], samples[-1]["robot_pose"]),
                last_armed_time_s=last["sim_time"] if last else None,
                last_armed_cut_error_m=math.dist(last["cut_pose"][:3], last["fruits"][0]["cut_position"]) if last else None,
                last_armed_axis_error_rad=last["fruits"][0]["cut_axis_error_rad"] if last else None)


def evidence(package, plan):
    def rows(name):
        return [json.loads(line) for line in (package / name).read_bytes().splitlines()]

    samples = [s for s in rows("telemetry.jsonl") if s["ready"]]
    if not samples or any([f["id"] for f in s["fruits"]] != [plan["target"]["unit_id"]] for s in samples):
        raise ValueError("Missing or unexpected fruit telemetry")
    vertices = [list(map(float, line.split()[1:])) for line in
                (package / "meshes/target.obj").read_text().splitlines() if line.startswith("v ")]
    if not vertices:
        raise ValueError("Empty calyx mesh")
    return samples, assess(plan, samples, rows("events.jsonl"), vertices)


def audit(package):
    """Reassess saved streams with the current checks. Preserve the original verdict."""
    plan = read(package / "plan.json")
    prior = read(package / "summary.json")
    for name, digest in {**plan["files"], **prior["telemetry_sha256"]}.items():
        if sha(package / name) != digest:
            raise ValueError(f"Modified evidence: {name}")
    robot_api(Path(plan["robot_root"]))
    _, result = evidence(package, plan)
    write(package / "audit.json", {**prior, **result, "audit_script_sha256": sha(Path(__file__)),
                                    "original_summary_sha256": sha(package / "summary.json")})
    print(result["checks"])
    if not result["passed"]:
        raise SystemExit("Trial did not satisfy all checks, see audit.json")


def run(package, plugin_dir):
    from contextlib import ExitStack
    plan = read(package / "plan.json")
    cad = Path(plan["robot_root"])
    fk, resolve, *_ = robot_api(cad)
    from run_cad_v8_demo_capture import HarvestSignals, playback_observations, stop_server
    robot = resolve(cad / "outputs/cad_v8_equipped/profile.json")
    if robot.sha256 != plan["robot_sha256"] or any(sha(package / path) != digest
                                                  for path, digest in plan["files"].items()):
        raise ValueError("Trial inputs changed after planning")
    world = package / "world.sdf"
    motion = playback_observations(package, world, {"files_sha256": plan["files"]})
    guard = ET.parse(world).find("world/plugin[@name='uchuva::HarvestSystem']")
    topics = {tag: guard.findtext(tag) for tag in ("state_topic", "event_topic")}
    os.environ.update(GZ_PARTITION=f"field_trial_{os.getpid()}_{time.time_ns()}",
                      GZ_IP="127.0.0.1", GZ_SIM_SYSTEM_PLUGIN_PATH=str(plugin_dir))
    command = ["gz", "sim", "--force-version", "8", "-s", "-r", "-v", "3", "--iterations",
               str(math.ceil((plan["duration_s"]+.20)/plan["step_s"])), str(world)]
    libraries = {p.name: sha(p) for p in plugin_dir.glob("libUchuvaHarvest*.so")}
    with ExitStack() as stack:
        log = stack.enter_context((package / "server.log").open("x", encoding="utf-8"))
        signals = HarvestSignals(package, topics, stack)
        process = subprocess.Popen(command, cwd=package, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            code = process.wait(timeout=150)
            time.sleep(.25)
        finally:
            stop_server(process)
    if code or signals.error:
        raise RuntimeError(signals.error or f"Gazebo exited with {code}, see server.log")
    samples, result = evidence(package, plan)
    frames = replay(fk, robot, plan, motion, samples)
    files = {p: sha(package / p) for p in ("events.jsonl", "telemetry.jsonl", "native_motion.tsv")}
    write(package / "summary.json", dict(plan, **result, server_command=command, plugin_sha256=libraries,
                                         telemetry_sha256=files, replay_frames=len(frames)))
    write(package / "poses.json", dict(plan, frames=frames, source="native_joint_fk_and_nearest_fruit"))
    print(result["checks"], result["deposit_sphere"], result["final_position_in_base_m"], len(frames))
    if not result["passed"]:
        raise SystemExit("Trial did not satisfy all checks, see summary.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(required=True)
    prep = actions.add_parser("prepare")
    prep.set_defaults(action=prepare)
    for key in ("plant", "robot-root", "output"):
        prep.add_argument("--" + key, type=lambda path: Path(path).resolve(), required=True)
    prep.add_argument("--unit-id")
    prep.add_argument("--negative-control", action="store_true",
                      help="Offset the prescribed path by 40 mm to test guard rejection")
    runtime = actions.add_parser("run")
    runtime.set_defaults(action=run)
    for key in ("package", "plugin-dir"):
        runtime.add_argument("--" + key, type=lambda path: Path(path).resolve(), required=True)
    check = actions.add_parser("audit")
    check.set_defaults(action=audit)
    check.add_argument("--package", type=lambda path: Path(path).resolve(), required=True)
    args = vars(parser.parse_args())
    args.pop("action")(**args)


if __name__ == "__main__":
    main()
