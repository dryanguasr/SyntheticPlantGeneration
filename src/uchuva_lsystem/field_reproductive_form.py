"""Local surfaces for a field calyx and its attached pedicel.

The tree supplies dimensions, the two endpoints and the gravity frame. The
cross sections below are engineering heuristics from the training photographs,
not measurements of growth or the mechanical response to fruit weight.
"""
import math
import random

VERSION = "field-reproductive-form/1"
SEGMENTS = 60
# Radius / inflated radius, height / axial length. Positive Z faces the
# pedicel. The first rings rise around its insertion then turn downwards.
# Keep the existing 24 UV intervals. Rings are denser at both poles.
_PROFILE = (
    (.052, .500), (.152, .510), (.265, .526), (.382, .528), (.494, .504),
    (.590, .459), (.680, .405), (.766, .341), (.847, .272), (.918, .198),
    (.969, .122), (.997, .050), (1.013, -.013), (1.001, -.076), (.953, -.136),
    (.877, -.192), (.773, -.241), (.656, -.285), (.541, -.324), (.439, -.357),
    (.335, -.387), (.238, -.418), (.151, -.449), (.077, -.475), (.026, -.495),
)


def calyx_points(calyx, scale, seed):
    """Generate a closed, asymmetric ten-ridged lantern in the organ frame."""
    if calyx.ribs != 10 or calyx.openness != 0:
        raise ValueError("The folded field profile requires a closed ten-ridged calyx")
    rng = random.Random(f"{VERSION}:{seed}:{calyx.id}")
    radius = calyx.radius_cm * scale * calyx.inflation
    length = calyx.length_cm * scale
    phase, flutter = rng.random() * math.tau, rng.random() * math.tau
    lean = rng.uniform(.05, .15)
    dry = max(0, min(1, (1 - calyx.turgor) * 4.0))
    # An individual sepal can arch or collapse independently of its neighbour.
    widths = [rng.uniform(-.048, .048) for _ in range(5)]
    rises = [rng.uniform(-.016, .018) for _ in range(5)]
    points = []
    def interpolate(values, k, weight):
        return values[k] * (1 - weight) + values[(k + 1) % 5] * weight

    for i, (width, z) in enumerate(_PROFILE):
        t = i / (len(_PROFILE) - 1)
        upper = math.exp(-((t - .138) / .145) ** 2)
        tip = max(0, (t - .60) / .40)
        twist = .060 * math.sin(6 * t + phase) + .038 * math.sin(11 * t + flutter)
        for j in range(SEGMENTS):
            angle = j * math.tau / SEGMENTS
            sector = j * 5 / SEGMENTS
            k = int(sector)
            weight = .5 - .5 * math.cos(math.pi * (sector - k))
            lobe = math.cos(angle * 5)
            crest = (.5 + .5 * math.cos(angle * 10)) ** 2
            # Sharper ribs near the insertion and at the seam of the sepals.
            rib = (.072 + .074 * upper + .14 * tip) * (crest - .36)
            rib += (.038 + .042 * upper + .12 * tip) * lobe
            drape = math.sin(3 * angle + flutter + 6 * t) * math.sin(12 * t + angle)
            fold = (dry * .053 + calyx.wrinkle * .32) * drape
            offset = interpolate(widths, k, weight) + calyx.asymmetry * math.cos(angle - phase)
            r = radius * width * (1 + rib + offset + fold)
            theta = angle + twist + .028 * math.sin(3 * angle + phase + t * 4)
            dz = (.017 * lobe + interpolate(rises, k, weight)) * upper * min(1, i / 2)
            dz += .012 * (dry + .4) * math.sin(2 * angle + flutter + 8 * t) * width
            dz -= calyx.tip_length_ratio * .20 * tip**2 * (.5 + .5 * lobe)
            x = r * math.cos(theta) + radius * lean * tip**2 * math.cos(phase)
            y = r * math.sin(theta) + radius * lean * tip**2 * math.sin(phase)
            points.append((x, y, length * (z + dz)))
    points.append((0., 0., .5 * length))
    points.append((radius * lean * math.cos(phase), radius * lean * math.sin(phase),
                   -length * (.50 + calyx.tip_length_ratio * .12)))
    return points


def pedicel_rings(length, radius, distal, seed, organ_id, steps=16):
    """Return (x, y, z, radius) rings from axil to organ in the chord frame.

    Bow away from the distal axis so that the approach turns towards it.
    An almost vertical pedicel bends less and gets a stable azimuth. A
    slight lateral sweep prevents a stack of identical planar hooks. Z is
    monotonic, and both end planes remain at the original attachment points.
    """
    if steps < 4 or min(length, radius) <= 0:
        raise ValueError("A pedicel needs positive dimensions and at least four intervals")
    rng = random.Random(f"{VERSION}:{seed}:{organ_id}")
    tilt = math.hypot(*distal[:2])
    phi = math.atan2(-distal[1], -distal[0]) if tilt > .05 else rng.random() * math.tau
    arch = (.058 + .164 * tilt) * rng.uniform(.84, 1.10)
    sweep = rng.uniform(-.047, .047)
    c, s = math.cos(phi), math.sin(phi)
    rings = []
    for i in range(steps + 1):
        t = i / steps
        window = 4 * t * (1 - t)
        u = arch * length * window * (.63 + .74 * t)
        v = sweep * length * window * (2 * t - 1)
        girth = 1.20 - .24 * t + .40 * t**8
        rings.append((c * u - s * v, s * u + c * v, length * (t - .5), radius * girth))
    return rings


def tube(rings, sides=10):
    vertices, faces = [], []
    for row, (x, y, z, r) in enumerate(rings):
        for j in range(sides):
            a = j * math.tau / sides
            vertices.append((x + r * math.cos(a), y + r * math.sin(a), z))
            if row:
                i = (row - 1) * sides + j
                k = (row - 1) * sides + (j + 1) % sides
                faces.append((i, k, k + sides, i + sides))
    faces.append(tuple(reversed(range(sides))))
    faces.append(tuple(range(len(vertices) - sides, len(vertices))))
    return vertices, faces
