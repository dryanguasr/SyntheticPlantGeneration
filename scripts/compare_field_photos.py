"""Galería local de fotografías y capturas de Blender, en parejas o trípticos."""

import argparse
import base64
import io
import json
import math
from html import escape
from pathlib import Path

from PIL import Image


def local(root, value, *, train=False):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Se requiere una ruta local")
    path = root / value
    for candidate in (path, path.resolve()):
        if {"test", "val", "validation", "valid"}.intersection(p.lower() for p in candidate.parts):
            raise ValueError("No se admiten datos de evaluación")
        if train and candidate.parent.name.lower() != "train":
            raise ValueError("La foto y sus etiquetas deben proceder de train")
    return path.resolve()


def preview(path, *, size=None):
    with Image.open(path) as image:
        if image.format != ("PNG" if size else "JPEG"):
            raise ValueError(f"Formato inesperado para {path.name}")
        if size and size != image.size:
            raise ValueError("Las dimensiones de rgb.png y de la cámara no coinciden")
        width, height = image.size
        if width > 1200:
            image = image.resize((1200, max(1, round(1200 * height / width))), Image.Resampling.LANCZOS)
        stream = io.BytesIO()
        image.convert("RGB").save(stream, "JPEG", quality=92, subsampling=0)
    return base64.b64encode(stream.getvalue()).decode("ascii"), width, height


def checked_box(x, y, w, h):
    # Top-left xywh fractions, allowing only YOLO's decimal rounding at edges.
    if (not all(math.isfinite(v) for v in (x, y, w, h)) or min(w, h) <= 0
            or min(x, y) < -1e-6 or max(x + w, y + h) > 1.000001):
        raise ValueError("Caja inválida o fuera del encuadre")
    return x, y, w, h


def real_box(path, row):
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if type(row) is not int or not 0 <= row < len(lines):
        raise ValueError("Índice de fila YOLO fuera de rango")
    fields = lines[row].split()
    if len(fields) != 5 or not fields[0].isdecimal():
        raise ValueError("Se esperaba una caja YOLO de cinco campos")
    cx, cy, w, h = map(float, fields[1:])
    return checked_box(cx - w / 2, cy - h / 2, w, h)


def panel(image, box, label, caption, frame_ratio, variant="", *, zoom_box=None):
    data, width, height = image
    cx = cy = 0.5
    marker = ""
    footer = f"{width} × {height} px en el original"
    if box is not None:
        x, y, w, h = box
        cx, cy = x + w / 2, y + h / 2
        marker = f'<i style="left:{x:.6%};top:{y:.6%};width:{w:.6%};height:{h:.6%}"></i>'
        percentage = format(100 * w, ".1f").replace(".", ",")
        footer += f" · El capacho ocupa {percentage} % del ancho"
    if zoom_box is not None:
        # A changed silhouette must not pan the new render when zooming.
        x, y, w, h = zoom_box
        cx, cy = x + w / 2, y + h / 2
    # Fit the entire image, including tiny ratio differences after rounding.
    fit = min(100, 100 * width / height / frame_ratio)
    return f"""
    <figure class="{variant}">
      <figcaption><b>{label}</b><span>{escape(caption)}</span></figcaption>
      <div class="frame"><div class="picture" style="width:{fit:.6f}%"
           data-x="{cx}" data-y="{cy}">
        <img alt="{label}" src="data:image/jpeg;base64,{data}">
        {marker}
      </div></div>
      <footer>{footer}</footer>
    </figure>"""


def rendered(folder, reference, frame_ratio, *, previous=False, triptych=False, canopy=False):
    info = json.loads(local(folder, "capture.json").read_text(encoding="utf-8-sig"))
    camera = info["camera"]
    if info["rgb"] != "rgb.png":
        raise ValueError("Se esperaba rgb.png")
    width, height = camera["width"], camera["height"]
    target = camera.get("target_reproductive_id")
    framing = camera.get("reference_box_cxcywh")
    box = None
    if reference is None:
        if camera.get("view") != "plant" or target is not None or framing is not None:
            raise ValueError("La vista de planta completa requiere una cámara sin objetivo ni caja")
    else:
        if framing is not None:
            x, y, w, h = reference
            expected = (x + w / 2, y + h / 2, w, h)
            if len(framing) != 4 or any(not math.isclose(a, b, abs_tol=1e-6)
                                       for a, b in zip(framing, expected)):
                raise ValueError("La caja de referencia no coincide con la anotación real")
        matches = [i for i in info["instances"].values() if i["unit_id"] == target]
        if camera.get("view") == "plant" or not target or len(matches) != 1 or matches[0]["visible_pixels"] <= 0:
            raise ValueError("La cámara debe señalar un único capacho visible en instances")
        # Each render has its own silhouette, even with exactly the same camera.
        x, y, w, h = matches[0]["bbox_xywh"]
        box = checked_box(x / width, y / height, w / width, h / height)
    image = preview(local(folder, "rgb.png"), size=(width, height))
    version = "anterior" if previous else "actual"
    label = f"BLENDER · {version.upper()}" if triptych else "BLENDER"
    if canopy:
        label = "Render anterior" if previous else "Copa nueva"
    caption = f"Semilla {info['seed']}"
    if not triptych:
        caption = f"Versión {version} · {caption}"
    return panel(image, box, label, caption, frame_ratio, "old" if previous else "new",
                 zoom_box=reference if triptych else None), info


def same_camera(a, b):
    for key in ("view", "width", "height", "target_reproductive_id", "depth_of_field",
                "lens_mm", "sensor_width_mm", "clip_start", "clip_end"):
        if a.get(key) != b.get(key):
            return False
    if not math.isclose(a.get("focus_distance_bu", 0), b.get("focus_distance_bu", 0), abs_tol=1e-6):
        return False
    for key, n in (("intrinsic_matrix", 3), ("matrix_world", 4)):
        for matrix in (a[key], b[key]):
            if len(matrix) != n or any(len(row) != n for row in matrix):
                raise ValueError("Dimensiones de cámara inválidas")
        if any(not math.isclose(x, y, abs_tol=1e-6)
               for r, s in zip(a[key], b[key]) for x, y in zip(r, s)):
            return False
    return True


def _check_canopy_pair(current, prior):
    """Allow another tree, keeping optical and environmental controls fixed."""
    if current["camera"] != prior["camera"]:
        raise ValueError("La cámara de planta debe reproducirse exactamente")
    if current["surface"] != "field_v3" or prior["surface"] != "field_v3":
        raise ValueError("La comparación de copa requiere dos capturas field_v3")
    if (current["training"] != prior["training"]
            or current["metres_per_scene_unit"] != prior["metres_per_scene_unit"]):
        raise ValueError("Deben coincidir el tutorado y la escala")
    a, b = current["environment"], prior["environment"]
    if (a["daylight"] != b["daylight"] or a["environment_map"] != b["environment_map"]
            or a["metering"]["final_ev"] != b["metering"]["final_ev"]):
        raise ValueError("Deben coincidir la iluminación, el entorno y la exposición")


def article(root, case, index, *, triptych=False, canopy=False):
    if triptych and not case.get("baseline"):
        raise ValueError("El tríptico requiere una versión anterior en baseline")
    plant = case.get("view") == "plant"
    if canopy and not (triptych and plant):
        raise ValueError("La comparación de copa requiere un tríptico de planta completa")
    photo = local(root, case["photo"], train=not plant)
    if photo.suffix.lower() not in {".jpg", ".jpeg"}:
        raise ValueError("Se esperaba una fotografía JPG")
    if plant:
        box = None
        caption = "Planta completa"
        caution = "La fotografía sirve de referencia para comparar el porte y la distribución de las ramas."
    else:
        labels = local(root, case["labels"], train=True)
        if photo.stem != labels.stem or labels.suffix.lower() != ".txt":
            raise ValueError("La foto JPG y el TXT de train deben compartir nombre")
        row = case["row"]
        box = real_box(labels, row)
        caption = f"{photo.name} · Anotación {row + 1}"
        caution = "El capacho de campo y el simulado son distintos. El aspecto del cáliz no confirma la madurez del fruto."
    image = preview(photo)
    frame_ratio = image[1] / image[2] if plant else 4 / 3
    real = panel(image, box, "FOTO REAL", caption, frame_ratio)
    render, capture = rendered(local(root, case["render"]), box, frame_ratio, triptych=triptych, canopy=canopy)
    baseline = ""
    if case.get("baseline"):
        baseline, prior = rendered(local(root, case["baseline"]), box, frame_ratio,
                                   previous=True, triptych=triptych, canopy=canopy)
        if not same_camera(capture["camera"], prior["camera"]):
            raise ValueError("La versión anterior debe conservar la cámara y el objetivo")
        if not capture.get("morphology_sha256") or not prior.get("morphology_sha256"):
            raise ValueError("Falta la identidad del árbol morfológico")
        if capture["seed"] != prior["seed"]:
            raise ValueError("Debe conservarse la semilla")
        if canopy:
            _check_canopy_pair(capture, prior)
        elif (capture["morphology_sha256"] != prior["morphology_sha256"]
              or capture.get("calyx_centers_m") != prior.get("calyx_centers_m")):
            raise ValueError("La versión anterior debe conservar el árbol morfológico y los centros de los capachos")
    layout = "triptych" if triptych else "paired" if baseline else "single"
    comparisons = baseline + render if triptych else render + baseline
    comments = "".join(
        f"<aside><b>{label}</b> {escape(case[key])}</aside>"
        for key, label in (("observation", "Observación"), ("note", "Para revisar")) if case.get(key)
    )
    return f"""<article id="case-{index}" class="{layout} {'plant' if plant else 'detail'}">
    <h2>{index:02d} · {escape(case['title'])}</h2>
    <div class="pair" style="--ratio:{frame_ratio:.8f}">{real}{comparisons}</div>
    <div class="review">{comments}</div>
    <p class="fine">{caution}</p>
    </article>"""


def build_gallery(manifest: Path, output: Path):
    if output.suffix.lower() != ".html":
        raise ValueError("El archivo de salida debe tener extensión .html")
    if output.exists():
        raise FileExistsError(output)
    manifest = local(Path.cwd(), str(manifest))
    spec = json.loads(manifest.read_text(encoding="utf-8-sig"))
    layout = spec.get("layout", "pair")
    if layout not in ("pair", "triptych"):
        raise ValueError("El formato debe ser pair o triptych")
    comparison = spec.get("comparison", "surface")
    if comparison not in ("surface", "canopy"):
        raise ValueError("La comparación debe ser surface o canopy")
    cases = spec["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("Se requiere al menos una comparación")
    pages, buttons = [], []
    for index, case in enumerate(cases, 1):
        try:
            if not isinstance(case["title"], str) or not case["title"].strip():
                raise ValueError("Falta el título")
            pages.append(article(manifest.parent, case, index, triptych=layout == "triptych",
                                 canopy=comparison == "canopy"))
            buttons.append(f'<button aria-controls="case-{index}">{index:02d} · {escape(case["title"])}</button>')
        except (KeyError, ValueError, OSError, TypeError, AttributeError) as exc:
            raise ValueError(f"Caso {index} — {exc}") from exc
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(HEADER + "".join(buttons) + TOOLS + "".join(pages) + SCRIPT)

HEADER = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Uchuva · Revisión de campo</title>
<style>
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:auto;max-width:1840px;padding:1.3vw 2.5vw;background:#f7f6ef;color:#183d34;font:16px/1.4 system-ui,sans-serif}
h1,h2,p,figure{margin:0}
h1{font:normal clamp(30px,3vw,46px) Georgia,serif;margin:.12em 0}
h2{font:normal 26px Georgia,serif;margin:12px 0}
small,figcaption b{font-size:13px;font-weight:750;letter-spacing:.1em}
nav,.tools,figcaption{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
nav{padding:14px 0 10px}
.tools{border-block:1px solid #cad0bf;padding:7px 0;gap:20px}
button{border:1px solid #b7c4b7;background:transparent;border-radius:8px;padding:7px 12px;color:inherit;font:inherit;cursor:pointer}
button:hover{background:#e2ecd9}
button[aria-pressed=true]{background:#154d3e;color:white;border-color:#154d3e}
label{display:inline-flex;gap:8px;align-items:center;cursor:pointer}
input{accent-color:#154d3e}
output{font-variant-numeric:tabular-nums;min-width:40px}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.triptych .pair{grid-template-columns:repeat(3,minmax(0,1fr))}
.plant .pair{--height:clamp(300px,100vh - 305px,850px);margin:auto;
             max-width:calc(2 * var(--ratio) * var(--height) + 16px)}
.triptych.plant .pair{max-width:calc(3 * var(--ratio) * var(--height) + 32px)}
figcaption{justify-content:space-between;background:#164438;color:white;padding:10px 14px;border-radius:10px 10px 0 0}
.new figcaption{background:#80451f}
.old figcaption{background:#435568}
.triptych figcaption{flex-wrap:nowrap;white-space:nowrap;font-size:14px}
.triptych figcaption span{overflow:hidden;text-overflow:ellipsis}
.frame{aspect-ratio:var(--ratio);background:#202723;display:grid;place-items:center;overflow:hidden;
       grid-template:minmax(0,1fr)/minmax(0,1fr)}
.picture{position:relative}
img{display:block;width:100%;height:auto}
i{display:none;position:absolute;outline:2px solid #ffdc53;box-shadow:0 0 0 3px #16180f;pointer-events:none}
.boxes i{display:block}
footer,.fine{font-size:14px;color:#465e53}
footer{padding-top:6px}
.review{display:flex;gap:16px;margin:14px 0 10px}
aside{flex:1;background:#e7ecdf;padding:12px 16px;border-left:4px solid #617338}
aside+aside{background:#f2eada;border-color:#a76132}
aside b{margin-right:10px}
.paired .old,.previous .paired .new{display:none}
.previous .paired .old{display:block}
@media screen{article:not(.active){display:none}}
@media screen and (max-width:760px){
 .pair,.triptych .pair{grid-template-columns:1fr}.tools{gap:12px}.review{flex-direction:column}
 .plant .pair,.triptych.plant .pair{max-width:calc(var(--ratio) * 78vh)}
}
@page{size:A4 landscape;margin:10mm}
@media print{
 body{padding:0;background:white;font-size:11pt;print-color-adjust:exact}
 header{display:none}
 article{break-inside:avoid;break-after:page}article:last-of-type{break-after:auto}
 .plant .pair{--height:105mm}
 .picture{transform:none!important}
 h2{margin-top:0}figcaption{color:black;background:none!important;border-top:1px solid}
}
</style></head><body>
<header><small>PHYSALIS PERUVIANA · REVISIÓN VISUAL</small>
<h1>La uchuva en campo y en Blender</h1>
<p>Omar, ¿qué cambiarías para que la planta simulada se parezca más a las que ves en campo?</p>
<nav aria-label="Elegir comparación">"""

TOOLS = """</nav><div class="tools">
<label>Ampliar vistas <input type="range" id="zoom" min="1" max="3" step=".25" value="1"><output id="level"></output></label>
<label id="box-control" hidden><input type="checkbox" id="boxes">Marcar capachos</label>
<button id="prior" hidden aria-pressed="false">Ver versión anterior</button>
<button id="print">Imprimir comparaciones</button>
</div></header>"""

SCRIPT = """<script>
const get = id => document.getElementById(id);
const pages = [...document.querySelectorAll('article')];
const tabs = [...document.querySelectorAll('nav button')];
const prior = get('prior');
function select(i) {
  tabs.forEach((tab,n) => tab.setAttribute('aria-pressed',n===i));
  pages.forEach((page,n) => page.classList.toggle('active',n===i));
  prior.hidden = !pages[i].classList.contains('paired');
  get('box-control').hidden = pages[i].classList.contains('plant');
}
function enlarge() {
  const z = +get('zoom').value, limit = (z-1)/2;
  const shift = c => 100*Math.max(-limit,Math.min(limit,(0.5-c)*z));
  get('level').textContent = z.toLocaleString('es')+'×';
  for (const p of document.querySelectorAll('.picture')) {
    p.style.transform = 'translate('+shift(p.dataset.x)+'%,'+shift(p.dataset.y)+'%) scale('+z+')';
  }
}
tabs.forEach((tab,i) => tab.onclick = () => select(i));
get('boxes').onchange = e => document.body.classList.toggle('boxes',e.target.checked);
get('zoom').oninput = enlarge;
get('print').onclick = () => window.print();
prior.onclick = () => {
  const old = document.body.classList.toggle('previous');
  prior.setAttribute('aria-pressed',old);
  prior.textContent = old ? 'Ver versión actual' : 'Ver versión anterior';
};
select(0);
enlarge();
</script></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    build_gallery(**vars(options))
    print(options.output)
