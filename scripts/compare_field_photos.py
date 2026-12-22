"""Galería local para revisar fotos de entrenamiento junto a capturas de Blender."""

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


def panel(image, box, label, caption, variant=""):
    data, width, height = image
    x, y, w, h = box
    # Fit the entire photograph in a 4:3 viewport, including portrait photos.
    fit = min(100, 75 * width / height)
    return f"""
    <figure class="{variant}">
      <figcaption><b>{label}</b><span>{escape(caption)}</span></figcaption>
      <div class="frame"><div class="picture" style="width:{fit:.6f}%"
           data-x="{x + w / 2}" data-y="{y + h / 2}">
        <img alt="{label}" src="data:image/jpeg;base64,{data}">
        <i style="left:{x:.6%};top:{y:.6%};width:{w:.6%};height:{h:.6%}"></i>
      </div></div>
      <footer>{width} × {height} px en el original · El capacho ocupa {format(100*w, '.1f').replace('.', ',')} % del ancho</footer>
    </figure>"""


def rendered(folder, previous=False):
    info = json.loads(local(folder, "capture.json").read_text(encoding="utf-8-sig"))
    camera = info["camera"]
    target = camera["target_reproductive_id"]
    matches = [i for i in info["instances"].values() if i["unit_id"] == target]
    if not target or len(matches) != 1 or matches[0]["visible_pixels"] <= 0:
        raise ValueError("La cámara debe señalar un único capacho visible en instances")
    if info["rgb"] != "rgb.png":
        raise ValueError("Se esperaba rgb.png")
    width, height = camera["width"], camera["height"]
    image = preview(local(folder, "rgb.png"), size=(width, height))
    x, y, w, h = matches[0]["bbox_xywh"]
    box = checked_box(x / width, y / height, w / width, h / height)
    version = "Versión anterior" if previous else "Versión actual"
    caption = f"{version} · Semilla {info['seed']}"
    return panel(image, box, "BLENDER", caption, "old" if previous else "new"), info


def same_camera(a, b):
    for key in ("width", "height", "target_reproductive_id", "depth_of_field",
                "lens_mm", "sensor_width_mm", "clip_start", "clip_end"):
        if a.get(key) != b.get(key):
            return False
    for key, n in (("intrinsic_matrix", 3), ("matrix_world", 4)):
        for matrix in (a[key], b[key]):
            if len(matrix) != n or any(len(row) != n for row in matrix):
                raise ValueError("Dimensiones de cámara inválidas")
        if any(not math.isclose(x, y, abs_tol=1e-6)
               for r, s in zip(a[key], b[key]) for x, y in zip(r, s)):
            return False
    return True


def article(root, case, index):
    photo = local(root, case["photo"], train=True)
    labels = local(root, case["labels"], train=True)
    if (photo.stem != labels.stem or photo.suffix.lower() not in {".jpg", ".jpeg"}
            or labels.suffix.lower() != ".txt"):
        raise ValueError("La foto JPG y el TXT de train deben compartir nombre")
    row = case["row"]
    box = real_box(labels, row)
    real = panel(preview(photo), box, "FOTO REAL", f"{photo.name} · Anotación {row + 1}")
    render, capture = rendered(local(root, case["render"]))
    camera = capture["camera"]
    if camera.get("reference_box_cxcywh"):
        x, y, w, h = box
        if any(not math.isclose(a, b, abs_tol=1e-6) for a, b in
               zip(camera["reference_box_cxcywh"], (x + w / 2, y + h / 2, w, h), strict=True)):
            raise ValueError("La caja de referencia no coincide con la anotación real")
    baseline = ""
    if case.get("baseline"):
        baseline, prior = rendered(local(root, case["baseline"]), previous=True)
        if not same_camera(camera, prior["camera"]):
            raise ValueError("La versión anterior debe conservar la cámara y el objetivo")
        if not capture.get("morphology_sha256") or capture["morphology_sha256"] != prior.get("morphology_sha256"):
            raise ValueError("La versión anterior debe conservar el árbol morfológico")
    note = escape(case.get("note", ""))
    return f"""<article id="case-{index}" class="{'paired' if baseline else ''}">
    <h2>{index:02d} · {escape(case['title'])}</h2>
    <div class="pair">{real}{render}{baseline}</div>
    <aside><b>Para revisar</b> {note}</aside>
    <p class="fine">Los capachos pertenecen a plantas distintas. El aspecto del cáliz no confirma la madurez del fruto.</p>
    </article>"""


def build_gallery(manifest: Path, output: Path):
    if output.suffix.lower() != ".html":
        raise ValueError("El archivo de salida debe tener extensión .html")
    if output.exists():
        raise FileExistsError(output)
    manifest = local(Path.cwd(), str(manifest))
    cases = json.loads(manifest.read_text(encoding="utf-8-sig"))["cases"]
    if not isinstance(cases, list) or not cases:
        raise ValueError("Se requiere al menos una comparación")
    pages, buttons = [], []
    for index, case in enumerate(cases, 1):
        try:
            if not isinstance(case["title"], str) or not case["title"].strip():
                raise ValueError("Falta el título")
            pages.append(article(manifest.parent, case, index))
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
body{margin:auto;max-width:1740px;padding:2.2vw 3vw;background:#f7f6ef;color:#183d34;font:16px/1.4 system-ui,sans-serif}
h1,h2,p,figure{margin:0}
h1{font:normal clamp(32px,3.5vw,54px) Georgia,serif;margin:.2em 0}
h2{font:normal 26px Georgia,serif;margin:18px 0 12px}
small,figcaption b{font-size:13px;font-weight:750;letter-spacing:.1em}
nav,.tools,figcaption{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
nav{padding:20px 0 14px}
.tools{border-block:1px solid #cad0bf;padding:10px 0;gap:20px}
button{border:1px solid #b7c4b7;background:transparent;border-radius:8px;padding:9px 14px;color:inherit;font:inherit;cursor:pointer}
button:hover{background:#e2ecd9}
button[aria-pressed=true]{background:#154d3e;color:white;border-color:#154d3e}
label{display:inline-flex;gap:8px;align-items:center;cursor:pointer}
input{accent-color:#154d3e}
output{font-variant-numeric:tabular-nums;min-width:40px}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}
figcaption{justify-content:space-between;background:#164438;color:white;padding:10px 14px;border-radius:10px 10px 0 0}
.new figcaption,.old figcaption{background:#80451f}
.frame{aspect-ratio:4/3;background:#202723;display:grid;place-items:center;overflow:hidden;
       grid-template:minmax(0,1fr)/minmax(0,1fr)}
.picture{position:relative}
img{display:block;width:100%;height:auto}
i{display:none;position:absolute;outline:2px solid #ffdc53;box-shadow:0 0 0 3px #16180f;pointer-events:none}
.boxes i{display:block}
footer,.fine{font-size:14px;color:#465e53}
footer{padding-top:6px}
aside{background:#e7ecdf;padding:15px 18px;margin:18px 0 10px;border-left:4px solid #617338}
aside b{margin-right:10px}
.old,.previous .paired .new{display:none}
.previous .paired .old{display:block}
@media screen{article:not(.active){display:none}}
@media screen and (max-width:760px){.pair{grid-template-columns:1fr}.tools{gap:12px}}
@page{size:A4 landscape;margin:10mm}
@media print{
 body{padding:0;background:white;font-size:11pt;print-color-adjust:exact}
 header{display:none}
 article{break-inside:avoid;break-after:page}article:last-of-type{break-after:auto}
 .picture{transform:none!important}
 h2{margin-top:0}figcaption{color:black;background:none!important;border-top:1px solid}
}
</style></head><body>
<header><small>PHYSALIS PERUVIANA · REVISIÓN VISUAL</small>
<h1>La uchuva en campo y en Blender</h1>
<p>Omar, compara el porte, los capachos y la luz. ¿Qué cambiarías para que la planta simulada se parezca más a las de campo?</p>
<nav aria-label="Elegir comparación">"""

TOOLS = """</nav><div class="tools">
<label>Ampliar ambas <input type="range" id="zoom" min="1" max="3" step=".25" value="1"><output id="level"></output></label>
<label><input type="checkbox" id="boxes">Marcar capachos</label>
<button id="prior" aria-pressed="false">Ver versión anterior</button>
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
