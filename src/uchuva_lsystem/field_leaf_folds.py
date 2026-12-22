"""Bounded geometric folds on the original field blades, before mesh audits.

Development photographs 0221 and 0478 suggest raised interveinal tissue and
independently curling margins. All amplitudes are engineering heuristics.
The morphology, midrib, petiole, topology and UV coordinates stay unchanged.
"""
import math
import random

from .blender_field_detail import _blade_channels


VERSION = "field-leaf-folds/1"
_SPAN_LIMIT = 0.066


def _interveinal(u, v):
    """Sample the shared vascular map, filtering fine tributaries at mesh scale."""
    center = _blade_channels(u, v, folded=True)[0]
    left = _blade_channels(max(0, u - 0.022), v, folded=True)[0]
    right = _blade_channels(min(1, u + 0.022), v, folded=True)[0]
    return (2 * center + left + right) / 4


def _offsets(points, uvs, seed, organ_id):
    """Local Z offsets at unit strength. A single-valued sheet keeps XY winding."""
    rng = random.Random(f"{VERSION}:{seed}:{organ_id}")
    span = max(p[0] for p in points) - min(p[0] for p in points)
    if not math.isfinite(span) or span <= 0:
        raise ValueError(f"Invalid field leaf width for {organ_id}")
    cup = rng.uniform(-0.054, 0.064)
    roll = rng.uniform(0.022, 0.055)
    phase = rng.uniform(0, math.tau)
    sweep = rng.uniform(3.6, 7.8)
    # Distinct frequencies avoid mirror-symmetric or evenly crimped edges.
    edges = [(rng.uniform(0.012, 0.026), rng.uniform(13, 22), rng.uniform(0, math.tau))
             for _ in range(2)]
    relief = rng.uniform(0.036, 0.056)
    offsets = []
    for (x, _, _), (u, v) in zip(points, uvs, strict=True):
        if not (0 <= u <= 1 and 0 <= v <= 1):
            raise ValueError(f"Invalid leaf_uv for {organ_id}")
        if x == 0 or v in (0, 1):
            offsets.append(0.0)
            continue
        side = 2 * x / span
        r = abs(side)
        envelope = math.sin(math.pi * v) ** 0.72
        tilt = roll * math.sin(phase + sweep * v)
        amplitude, frequency, start = edges[int(x > 0)]
        wave = math.sin(start + frequency * v + 0.57 * math.sin(9 * v + phase))
        fold = side * tilt + r ** 1.6 * cup + amplitude * r ** 2 * wave
        # Keep the fine shading on the texture. Only broad pillows rise above
        # the secondary veins. Fade them before the clipped UVs at the lobes.
        dome = _interveinal(u, v)
        fade = min(1, 4 * r, max(0, (0.49 - abs(u - 0.5)) * 6.5))
        fold += relief * (dome - 0.34) * fade
        # A soft cap avoids flat crests. A narrow tip cannot form a tall fin.
        limit = _SPAN_LIMIT * min(1, 2.6 * r)
        offsets.append(span * envelope * limit * math.tanh(fold / limit))
    return offsets


def _blade_uvs(mesh):
    """The field leaf generator projects the same UV on all loops of a point."""
    data = mesh.uv_layers["leaf_uv"].data
    uv = [None] * len(mesh.vertices)
    for loop in mesh.loops:
        if uv[loop.vertex_index] is None:
            uv[loop.vertex_index] = tuple(data[loop.index].uv)
    return uv


def apply_leaf_folds(objects, seed, *, strength=1.0):
    """Fold fresh plant meshes before view-layer update, audit and pubescence.

    Zero is the unchanged control. One is nominal. Run the evaluated mesh
    audit after any nonzero setting because pre-existing proxies do not move.
    """
    if not math.isfinite(strength) or not 0 <= strength <= 1.5:
        raise ValueError("Leaf fold strength must be finite and in [0, 1.5]")
    changed = 0
    maximum = 0.0
    for obj in objects:
        if not strength or obj.get("uchuva_semantic_class") != "leaf":
            continue
        organ_id = obj["uchuva_organ_id"]
        if organ_id.endswith("_midrib") or obj.type != "MESH":
            continue
        mesh = obj.data
        if mesh.get("uchuva_leaf_folds"):
            raise ValueError(f"Already folded {organ_id}. Rebuild the original blade.")
        offsets = _offsets([tuple(v.co) for v in mesh.vertices], _blade_uvs(mesh), seed, organ_id)
        for vertex, offset in zip(mesh.vertices, offsets, strict=True):
            if offset:
                vertex.co.z += strength * offset
        mesh["uchuva_leaf_folds"] = VERSION
        mesh.update()
        maximum = max(maximum, strength * max(map(abs, offsets)))
        changed += 1
    return dict(version=VERSION, status="engineering_heuristic", seed=seed, strength=strength,
                folded_blades=changed, max_offset_scene_units=maximum,
                offset_limit_fraction_of_span=strength * _SPAN_LIMIT,
                morphology_modified=False, requires_mesh_audit=bool(changed))
