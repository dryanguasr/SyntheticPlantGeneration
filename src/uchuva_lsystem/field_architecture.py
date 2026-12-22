"""Paired, camera-independent field forms on the existing nodal grammar.

All responses, dimensions of supports and numerical priors here are engineering
hypotheses. The light field estimates gaps within one plant. It does not
simulate radiation, water stress, photosynthesis or support mechanics.
"""

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import replace

from .collisions import (
    CM_TO_SCENE_UNIT as SCALE,
    _append_leaf_proxies,
    _append_reproductive_proxies,
    _bend_direction,
    _segment_segment_distance,
    audit_proxy_contacts,
    build_scene_proxies,
)
from .grammar import generate_morphology_tree, record_reproductive_counts
from .light_competition import StratifiedLightField
from .morphology import Axis, Plant
from .nodal_repulsion import (
    KEY, ProxyIndex, add, axes, coarsen_stem_guides, dot, mul, repulsion_score, unit,
)
from .organ_frames import branch_direction_3d, local_cone_leaf_direction
from .parameters import get_morphology_parameters
from .provenance import override_parameter
from .reproductive_orientation import pedicel_direction
from .scene import CultivationScene, PlantInstance
from .support import SupportContact, SupportLine, SupportPost, SupportSystem, SupportTie

TRAINING_SYSTEMS = ("free", "planar", "v")
CANOPIES = ("open", "leafy", "layered")
BASE_PRESET = "trained_trellis_pendulous_audit_v7"
VERSION = "field_architecture_v1"
STATUS = "engineering_heuristic"
PLANT_ID = "plant_01"
NSW = "https://plantnet.rbgsyd.nsw.gov.au/cgi-bin/NSWfl.pl?constat=&dist=&lvl=sp&name=Physalis~peruviana&page=nswfl&showsyn="
KEW = "https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:195473-2/general-information"


def _parameters(training: str, vigor: float, azimuth: float | None, canopy: str) -> dict:
    params = get_morphology_parameters(BASE_PRESET)
    params["preset_name"] = VERSION
    params["field_architecture"] = {
        "status": STATUS, "base_preset": BASE_PRESET, "training": training,
        "vigor": vigor, "light_azimuth_deg": azimuth,
    }
    # Flora of NSW describes 10 edges and 10–20 mm berries. Sample the
    # upper portion of that diameter interval as a local hypothesis. The
    # grammar also applies its 0.82 radius factor and phenological scaling.
    reproduction = params["reproduction"]
    override_parameter(reproduction["calyx_ribs_range"], min=10, max=10,
                       status="literature_reported", method="fruiting_calyx_edges",
                       source_ids=[NSW, KEW], note="Ten angles on the fruiting calyx.")
    for name, low, high in (
        ("fruit_radius_cm_range", 0.75, 1.0),
        ("calyx_to_fruit_radius_ratio_range", 1.75, 1.95),
        ("pedicel_length_cm_range", 1.8, 2.3),
    ):
        override_parameter(reproduction[name], min=low, max=high, status=STATUS,
                           method=VERSION, source_ids=[NSW, KEW])
    override_parameter(reproduction["pedicel_angle_deg_range"], min=15.0, max=42.0,
                       status=STATUS, method=VERSION)
    reproduction["flower_pedicel_length_cm_range"] = {
        "min": 0.8, "max": 1.8, "status": STATUS, "basis": KEW,
    }
    # Keep the grammar's three-way draw. The prevalence of a pointed apex
    # is a design choice, not a frequency estimate from training photos.
    override_parameter(params["leaf"]["shapes"], status=STATUS, method=VERSION,
                       values=["ovate_cordate_acuminate", "ovate_cordate", "ovate_cordate_acuminate"],
                       source_ids=[KEW])
    params["leaf"]["transverse_arch_ratio"] = {
        "min": 0.04, "max": 0.10, "status": STATUS, "method": "absolute_curl_and_pubescence",
    }
    if canopy in {"leafy", "layered"}:
        # Contrast a broad, more robust crown with the open form. Intervene
        # before growth and contact resolution, keeping the same random draws.
        params["field_architecture"]["canopy"] = canopy
        override_parameter(params["leaf"]["length_cm_range"], min=6.3, max=12.8,
                           status=STATUS, method="leafy_canopy")
        ranges = params["internode"]["radius_cm_by_order"]
        for order, (lo, hi) in enumerate(((0.57, 0.70), (0.31, 0.40), (0.17, 0.21), (0.10, 0.125))):
            override_parameter(ranges[str(order)], min=lo, max=hi, status=STATUS, method="leafy_canopy")
    if canopy == "layered":
        # Keep the same sequence of bud and organ draws as the leafy control.
        # Layering and the type of training change the realised blade area.
        params["field_architecture"]["crown"] = {
            "version": "layered/1", "status": STATUS,
            "expansion": {"free": 1.20, "planar": 1.39, "v": 1.46}[training],
            "basal_height_cm": 19.0, "full_height_cm": 47.0,
        }
        override_parameter(params["leaf"]["insertion_angle_deg_range"], min=48.0, max=110.0,
                           status=STATUS, method="layered_crown")
    # Fewer opportunities to activate a bud than in the dense audit preset.
    # No per-photo targets, post-hoc pruning or independent fruit placement.
    growth = params["growth"]
    for order, probability in enumerate((0.45, 0.27, 0.16)):
        override_parameter(growth["branch_probability_by_order"][str(order)],
                           value=probability * vigor, status=STATUS, method=VERSION)
    stretch = 1.18 * math.sqrt(vigor)
    for order, bounds in growth["length_budget_cm_by_order"].items():
        override_parameter(bounds, min=bounds["min"] * stretch, max=bounds["max"] * stretch,
                           status=STATUS, method=VERSION)
        scale = growth["internode_length_scale_by_order"][order]
        override_parameter(scale, value=scale["value"] * stretch, status=STATUS, method=VERSION)

    light = params["light_competition"]
    # Replace the old small-scene layers and tripod by this field-scale plan.
    light["trellis_training"] = {"status": STATUS, "mode": training}
    light["strata"] = [
        {"name": name, "min_height": low, "max_height": high}
        for name, low, high in (("lower", 0, 3.2), ("middle", 3.2, 6.4), ("upper", 6.4, 16))
    ]
    if azimuth is not None:
        for sample in light["daily_sun_samples"]:
            sample["azimuth_deg"] = (sample["azimuth_deg"] - 180 + azimuth) % 360
    return params


def _support_plan(training: str) -> SupportSystem:
    """Single row along X. The two high wires of the V flank the row."""
    system = SupportSystem("field", training, enabled=training != "free", provenance={
        "status": STATUS, "frame": "plant", "scene_units_per_cm": SCALE,
    })
    if not system.enabled:
        return system
    levels = [(0.30, 4.0), (0.30, 8.0)] if training == "planar" else [(-2.8, 9.6), (2.8, 9.6)]
    for y in sorted({y for y, _ in levels}):
        height = max(z for side, z in levels if y == side) + 0.2
        for x in (-6.4, 6.4):
            system.posts.append(SupportPost(
                f"post_{len(system.posts)}", (x, y, 0.0), height, 0.26, 0.25, "row",
            ))
    for index, (y, z) in enumerate(levels):
        system.lines.append(SupportLine(
            f"wire_{index}", (-6.4, y, z), (6.4, y, z), 0.012, "row",
        ))
    return system


def _guide(axis: Axis, parent, support, arm):
    """Steer the sampled local branching cone, preserving its opening angle."""
    if not axis.order:
        return parent, None
    raw = branch_direction_3d(parent, axis.azimuth_deg, axis.branch_angle_deg)
    if axis.order > 1 or not support.enabled:
        return raw, None
    line = support.lines[arm % 2]
    if support.mode == "planar":
        # Leave some transverse spread even within a trained curtain.
        target = ((-1.0 if arm % 2 else 1.0), 0.30 * raw[1], 0.45)
    else:
        target = (raw[0], math.copysign(0.85, line.start[1]), 0.5)
    candidates = (branch_direction_3d(parent, axis.azimuth_deg + offset, axis.branch_angle_deg)
                  for offset in range(0, 360, 15))
    return max(candidates, key=lambda d: dot(d, target)), line


def _pose(direction, **extra):
    # Absolute developmental inputs for the existing nodal pose contract.
    # Later collision repairs can measure excursion from this field form.
    return dict(version=VERSION, status=STATUS, frame="plant", input_direction=list(direction),
                direction=list(direction), **extra)


def _fan_direction(axis, parent, support, arm, start):
    """Distribute successive arms along the row while retaining the branch cone."""
    raw, guide = _guide(axis, parent, support, arm)
    if not axis.order or axis.order > 2 or not support.enabled:
        return raw, guide
    side = -1 if arm % 2 else 1
    lane = 1 if (arm // 2) % 2 else -1
    if axis.order == 1:
        if support.mode == "v":
            target = (lane * .59 + .24 * raw[0], -side, .48)
        else:
            target = (side, lane * .40 + .15 * raw[1], .50)
    else:
        # Secondary shoots fill gaps on either side of each leader. Below
        # the first wire favour ascent, higher up retain some pendant tips.
        lift = .72 if start[2] < 4.0 else .08
        if support.mode == "v":
            across = (side, .28 * lane, lift)
        else:
            # Maintain an outward component along the wire. Heading straight
            # across can fold entire secondary forks back into the leader.
            outward = math.copysign(.83, start[0])
            bank = math.copysign(.35 if arm % 2 == 0 else .21, start[1] - support.lines[0].start[1])
            across = (outward, bank, lift)
        target = add(across, mul(raw, .48))
    cone = (branch_direction_3d(parent, axis.azimuth_deg + offset, axis.branch_angle_deg)
            for offset in range(0, 360, 15))
    return max(cone, key=lambda d: dot(d, target)), guide


def _wire_deflection(point, direction, support):
    """Keep the advancing shoot on its side of a nearby horizontal wire."""
    if support.mode != "planar":
        return 0.
    result = 0.
    for line in support.lines:
        _, y, z = line.start
        if not line.start[0] <= point[0] <= line.end[0]:
            continue
        # Anticipate the next few cm rather than correcting a crossing
        # after translating a whole axis and invalidating daughter nodes.
        ahead = add(point, mul(direction, .46))
        separation = math.hypot(ahead[2] - z, ahead[1] - y)
        if separation < .82:
            result += math.copysign(.55 * (1 - separation / .82), point[1] - y)
    return result


def _layer_leaf(leaf, crown, height_cm, remaining):
    """Taper the youngest leaves, retain smaller blades on the old stem base."""
    lower, upper = crown["basal_height_cm"], crown["full_height_cm"]
    t = max(0., min(1., (height_cm - lower) / (upper - lower)))
    factor = .54 + (crown["expansion"] - .54) * t * t * (3 - 2 * t)
    factor *= (.69, .87)[remaining] if remaining < 2 else 1.
    leaf.provenance["layered_expansion"] = dict(
        status=STATUS, factor=factor, original_length_cm=leaf.length_cm, original_width_cm=leaf.width_cm)
    leaf.length_cm = round(leaf.length_cm * factor, 3)
    leaf.width_cm = round(leaf.width_cm * factor, 3)


def _grow_axis(axis, start, parent, support, light, arm=0, crown=None):
    direction, guide = (_fan_direction(axis, parent, support, arm, start) if crown
                        else _guide(axis, parent, support, arm))
    axis.training_phase = "expand_then_lift" if guide else "unguided"
    axis.provenance["continuous_tangent_v140"] = True
    axis.training_target_direction = direction if guide else None
    axis.reproductive_load = sum(n.reproductive_unit is not None for n in axis.nodes) / len(axis.nodes)
    point = start
    forks = {child.parent_node_id: (i, child) for i, child in enumerate(axis.child_axes)}
    for index, (part, node) in enumerate(zip(axis.internodes, axis.nodes, strict=True)):
        incoming = direction
        bent = _bend_direction(direction, part.bend_azimuth_deg, part.bend_angle_deg)
        fraction = (index + 1) / len(axis.nodes)
        if not axis.order:
            response = (0.0, 0.0, 0.23)
        elif guide:
            # Gradual lift after radial expansion, towards the relevant wire.
            lateral_error = max(-1.0, min(1.0, guide.start[1] - point[1]))
            response = (0.0, 0.13 * lateral_error, 0.22 * fraction ** 2)
            if crown:
                # Let early forks lift into the crown and let upper branches
                # spread first. The V keeps more space along each wire.
                lift = .19 * fraction ** 2 + (.16 if start[2] < 3.2 else .012)
                response = (.04 * axis.training_target_direction[0], .085 * lateral_error, lift)
        else:
            # Unguided productive tips can bend back down. Close to the soil,
            # bias continued growth upwards instead of clipping the organs.
            lift = 0.06 - 0.23 * axis.reproductive_load * fraction
            response = (0.0, 0.0, lift if point[2] > 1.45 else 0.25)
        if crown and axis.order:
            response = add(response, (0., _wire_deflection(point, bent, support), 0.))
        direction = unit(add(add(bent, response), light))
        part.provenance[KEY] = _pose(direction, input_incoming_direction=list(incoming))
        point = add(point, mul(direction, part.length_cm * SCALE))
        if crown and node.leaf:
            _layer_leaf(node.leaf, crown, point[2] / SCALE, len(axis.nodes) - index - 1)
        if node.id in forks:
            child_index, child = forks[node.id]
            _grow_axis(child, point, direction, support, light, child_index, crown)


def _hanging_anchor(start, line, stems, ties):
    """Slide a hanging cord along its wire to avoid crossing other branches."""
    # Exclude only segments incident on the anchor. The remaining conservative
    # envelopes include curved stems and earlier cords in the same plant.
    obstacles = [(p.start, p.end, p.radius) for p in stems
                 if min(math.dist(start, p.start), math.dist(start, p.end)) > 1e-6]
    obstacles.extend((tie.start, tie.end, 0.008) for tie in ties)
    best = None
    for offset in (0, 0.16, -0.16, 0.32, -0.32, 0.64, -0.64, 1.28, -1.28):
        x = max(line.start[0], min(line.end[0], start[0] + offset))
        end = (x, line.start[1], line.start[2])
        # 0.008 cord radius plus a 0.024 engineering margin in scene units.
        deficits = [max(0, 0.032 + r - _segment_segment_distance(start, end, a, b))
                    for a, b, r in obstacles]
        if not any(deficits):
            return end
        best = min(best or (math.inf, math.inf, end), (sum(d*d for d in deficits), abs(offset), end))
    return best[-1]


def _tie_guides(plant, support, frames, proxies):
    """Tie only actual nodes to actual wires, keeping the node ID for replay."""
    primary = plant.axes[0].child_axes
    stems = [p for p in coarsen_stem_guides(proxies) if p.kind == "stem"] if support.mode == "v" else []
    for i, line in enumerate(support.lines):
        if support.mode == "planar":
            target_axes = plant.axes
        else:
            target_axes = primary[i::2]
        for axis in target_axes:
            height = line.start[2] if support.mode == "planar" else 0.63 * line.start[2]
            # At a fork a tie can immediately cut across the daughter shoot.
            # Prefer a neighbouring unbranched node within one internode.
            forks = {child.parent_node_id for child in axis.child_axes}
            step = max(part.length_cm for part in axis.internodes) * SCALE
            node = min(axis.nodes, key=lambda n: abs(frames[n.id][0][2] - height)
                       + (step if n.id in forks else 0))
            start = frames[node.id][0]
            end = (max(line.start[0], min(line.end[0], start[0])), line.start[1], line.start[2])
            if math.dist(start, end) < 0.02 or (support.mode == "v" and start[2] >= end[2]):
                continue
            if support.mode == "v":
                end = _hanging_anchor(start, line, stems, support.ties)
            tie_id = f"tie_{len(support.ties)}"
            support.ties.append(SupportTie(tie_id, PLANT_ID, start, end, line.id))
            support.contacts.append(SupportContact(tie_id, PLANT_ID, node.id, line.id, start))
            axis.support_contacts.append(tie_id)


def _cost(index, trial, margin=0.003):
    # Leave leaf-leaf overlap to the soft occupancy policy. Do not deduce
    # occlusion from 3-D proximity or report these proxies as mesh evidence.
    energy, contacts = repulsion_score(index, trial, margin=margin)
    energy += 8 * sum(min(0.0, gap) ** 2 for _, _, gap in contacts)
    soil = max(0.0, 0.01 - min(p.aabb()[0][2] for p in trial))
    return round(soil, 10), round(energy, 12)


def _set_organ_form(plant):
    # Flora Zambesiaca distinguishes flowering and fruiting pedicels. Keep
    # the original random quantile, mapping flowers into a shorter range.
    params = plant.metadata["effective_parameters"]
    reproduction = params["reproduction"]
    arch = params["leaf"]["transverse_arch_ratio"]
    hair = params["leaf"]["pubescence_range"]
    curl = params["leaf"]["curl_range"]
    max_curl = max(abs(curl["min"]), abs(curl["max"]))
    sampled = reproduction["pedicel_length_cm_range"]
    flower = reproduction["flower_pedicel_length_cm_range"]
    for axis in axes(plant.axes):
        for node in axis.nodes:
            if node.leaf:
                # Reuse two deterministic variates for shape diversity. The
                # correlation is an engineering prior, not a causal claim.
                leaf = node.leaf
                pubescence = (leaf.pubescence - hair["min"]) / (hair["max"] - hair["min"])
                weight = 0.7 * abs(leaf.curl) / max_curl + 0.3 * pubescence
                leaf.transverse_arch_ratio = round(arch["min"] + weight * (arch["max"] - arch["min"]), 5)
                leaf.provenance["transverse_arch"] = dict(status=STATUS, method=arch["method"])
            organ = node.reproductive_unit
            if not organ:
                continue
            if organ.calyx:
                organ.calyx.provenance["ridge_pattern"] = "five_alternating_pairs"
            if organ.stage == "flower":
                pedicel = organ.pedicel
                fraction = (pedicel.length_cm - sampled["min"]) / (sampled["max"] - sampled["min"])
                pedicel.provenance["flower_length"] = dict(status=STATUS, original_cm=pedicel.length_cm)
                pedicel.length_cm = round(flower["min"] + fraction * (flower["max"] - flower["min"]), 3)


def _pedicel_candidates(initial):
    yield initial
    for turn, step in ((20, 45), (40, 30), (60, 20), (75, 15)):
        for azimuth in range(0, 360, step):
            direction = branch_direction_3d(initial, azimuth, turn)
            if direction[2] <= 0.4:
                yield direction


def _place_pedicel(organ, point, tangent, instance, index):
    # The sampled axillary azimuth is local, not a world heading. Favour
    # the same side as the axil and a lateral exit on a horizontal branch.
    pedicel = organ.pedicel
    radial = local_cone_leaf_direction(tangent, pedicel.azimuth_deg, 90)
    lateral = (tangent[1], -tangent[0], 0.0)
    side = -1.0 if dot(lateral, radial) < 0 else 1.0
    bearing = add(radial, mul(lateral, 1.15 * side))
    pedicel.provenance["local_azimuth_deg"] = pedicel.azimuth_deg
    pedicel.azimuth_deg = math.degrees(math.atan2(bearing[1], bearing[0])) % 360
    initial = pedicel_direction(organ)
    record = pedicel.provenance[KEY] = _pose(initial)
    best = None
    for candidate in _pedicel_candidates(initial):
        record["direction"] = list(candidate)
        trial = []
        _append_reproductive_proxies(trial, organ, point, instance)
        cost = _cost(index, trial, margin=0.023)
        if best is None or cost < best[0]:
            best = cost, candidate, trial
        if cost == (0, 0):
            return trial
    record["direction"] = list(best[1])
    return best[2]


def _place_leaf(leaf, point, tangent, instance, index, field):
    initial = local_cone_leaf_direction(tangent, leaf.azimuth_deg, leaf.insertion_angle_deg)
    record = leaf.provenance[KEY] = _pose(initial)
    # Rank alternatives by projected gaps and deformation. Prefer a clear
    # geometry even when it receives less light than the best-lit candidate.
    options = []
    for offset in (0, 30, -30, 60, -60, 90, -90, 120, -120):
        candidate = local_cone_leaf_direction(tangent, leaf.azimuth_deg + offset, leaf.insertion_angle_deg)
        base = add(point, mul(candidate, leaf.petiole_length_cm * SCALE))
        tip = add(base, mul(candidate, leaf.length_cm * SCALE))
        coverage = field.evaluate_leaf(plant_id=PLANT_ID, start=base, end=tip, width=leaf.width_cm * SCALE)
        score = (coverage.daily_light_interception_proxy + 0.4 * coverage.new_coverage_fraction
                 - 0.19 * (1 - dot(candidate, initial)))
        options.append((score, candidate, coverage))
    best = None
    for _, candidate, coverage in sorted(options, key=lambda opt: -opt[0]):
        record["direction"] = list(candidate)
        trial = []
        _append_leaf_proxies(trial, leaf, point, tangent, instance)
        # Include the curved edges in the search without changing the
        # nominal width or the simpler geometry used by other consumers.
        arch = leaf.transverse_arch_ratio * leaf.width_cm * SCALE
        for slab in trial:
            if slab.kind == "leaf":
                slab.center = add(slab.center, mul(slab.axes[2], -0.5 * arch))
                slab.half_extents = (*slab.half_extents[:2], slab.half_extents[2] + 0.65 * arch)
        cost = _cost(index, trial)
        if best is None or cost < best[0]:
            best = cost, candidate, coverage, trial
        if cost == (0, 0):
            break
    _, chosen, coverage, trial = best
    record["direction"] = list(chosen)
    leaf.orientation_adjustment_deg = math.degrees(math.acos(max(-1.0, min(1.0, dot(initial, chosen)))))
    leaf.canopy_stratum = coverage.stratum
    leaf.daily_light_interception_proxy = coverage.daily_light_interception_proxy
    leaf.projected_coverage_gain = coverage.new_coverage_fraction
    leaf.intraspecific_shading_fraction = coverage.same_plant_overlap_fraction
    field.register_leaf(plant_id=PLANT_ID, leaf_id=leaf.id, evaluation=coverage)
    return trial


def _search_guides(proxies):
    # The capsule narrow phase takes a fixed number of samples. Along an
    # entire row, even a whole blade can fit between two samples. Subdivide
    # the straight wires and ties for the pose search only.
    for p in coarsen_stem_guides(proxies):
        if p.kind in {"stem", "support_post"}:
            yield p
        elif p.kind in {"support_line", "support_tie"}:
            steps = math.ceil(math.dist(p.start, p.end) / 0.25)
            a = p.start
            for j in range(1, steps + 1):
                t = j / steps
                b = add(mul(p.start, 1 - t), mul(p.end, t))
                yield replace(p, proxy_id=f"{p.proxy_id}_{j}", start=a, end=b,
                              center=mul(add(a, b), 0.5))
                a = b


def _adapt(plant, support, field):
    instance = PlantInstance(PLANT_ID, plant.seed, training_mode=support.mode)
    scene = CultivationScene("field", VERSION, plant.seed, plant_instances=[instance], support_system=support)
    plants = {PLANT_ID: plant}
    frames = {}
    initial = build_scene_proxies(scene, plants, frame_output=frames)
    frames = frames[PLANT_ID]
    _tie_guides(plant, support, frames, initial)
    index = ProxyIndex(list(_search_guides(build_scene_proxies(scene, plants))))
    nodes = sorted((n for a in axes(plant.axes) for n in a.nodes), key=lambda n: frames[n.id][0][2])
    for node in nodes:
        if node.reproductive_unit:
            for proxy in _place_pedicel(node.reproductive_unit, *frames[node.id], instance, index):
                index.put(proxy)
    for node in reversed(nodes):
        if node.leaf:
            for proxy in _place_leaf(node.leaf, *frames[node.id], instance, index, field):
                index.put(proxy)
    counts = audit_proxy_contacts(scene, plants)["counts"]
    # The historical policy calls leaf-leaf proxy overlap visual occlusion.
    # No camera has been placed here, so retain the count under its 3-D name.
    counts["leaf_leaf_proxy_overlaps"] = counts.pop("visual_occlusions")
    return counts


def field_support(plant: Plant) -> SupportSystem:
    """Read the serialized support plan in the same local frame as the plant."""
    return SupportSystem.from_dict(deepcopy(plant.metadata["field_architecture"]["support"]))


def generate_field_plant(seed: int, training: str, *, vigor: float = 1.0, canopy: str = "open",
                         light_azimuth_deg: float | None = None) -> Plant:
    """Generate one paired field hypothesis. Azimuth increases from +X to +Y.

    Vigor changes bud probabilities and growth budgets. At fixed seed,
    vigor and open or leafy canopy, light and training only change posture. The
    layered canopy also responds in blade area. A missing azimuth retains
    the baseline daily path without a persistent directional growth bias.
    """
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")
    if training not in TRAINING_SYSTEMS:
        raise ValueError(f"training must be one of {TRAINING_SYSTEMS}")
    if canopy not in CANOPIES:
        raise ValueError(f"canopy must be one of {CANOPIES}")
    if not isinstance(vigor, (int, float)) or isinstance(vigor, bool) or not 0.7 <= vigor <= 1.3:
        raise ValueError("vigor must be in [0.7, 1.3]")
    light = (0.0, 0.0, 0.0)
    if light_azimuth_deg is not None:
        if (not isinstance(light_azimuth_deg, (int, float)) or isinstance(light_azimuth_deg, bool)
                or not math.isfinite(light_azimuth_deg)):
            raise ValueError("light_azimuth_deg must be finite")
        light_azimuth_deg %= 360.0
        angle = math.radians(light_azimuth_deg)
        light = (0.042 * math.cos(angle), 0.042 * math.sin(angle), 0.0)
    params = _parameters(training, float(vigor), light_azimuth_deg, canopy)
    plant = generate_morphology_tree(seed, params=params, phenology_model="literature_cohort_v1")
    _set_organ_form(plant)
    support = _support_plan(training)
    field = StratifiedLightField.from_parameters(params["light_competition"])
    crown = params["field_architecture"].get("crown")
    _grow_axis(plant.axes[0], (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), support, light, crown=crown)
    counts = _adapt(plant, support, field)
    plant.script_version += "+" + VERSION
    if crown:
        plant.script_version += "+" + crown["version"]
    plant.metadata["model_stage"] = "adapted"
    plant.metadata["field_architecture"] = {
        **params["field_architecture"], "version": VERSION, "scene_units_per_cm": SCALE,
        "support": support.to_dict(), "light_field": field.summary(),
        "proxy_contact_counts": counts, "mesh_validation": "pending",
        "visual_occlusion": "requires_projection", "human_validation": "pending",
    }
    record_reproductive_counts(plant, "adapted")
    return plant
