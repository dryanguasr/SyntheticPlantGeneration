# Comparar una fotografía de uchuva con dos versiones de Blender

Para la revisión con Omar del 22 de diciembre de 2026 elegimos cuatro fotos
de `train` y cuatro capachos de **una misma espaldera sintética**. Cada
pareja conserva el cuadro completo. La caja de la foto sirve para encuadrar
la cámara virtual. El resto de la planta, el fondo y las oclusiones pueden
diferir. El render se genera sin cargar los píxeles de la fotografía.

En la galería, observar primero la foto y el render actual a 1×. Activar
**Marcar capachos** para identificar el objetivo, ampliar ambos cuadros y
alternar **Ver versión anterior**. Conviene anotar qué rasgo resulta
improbable, en qué condiciones se ha visto y si podría variar con el
tutorado. La revisión humana está pendiente. La madurez del fruto sigue
desconocida incluso cuando el capacho tiene color pajizo.

## Qué cambió en el perfil de campo

- **Hojas.** La pigmentación varía con la senescencia de cada hoja. Se
  distinguen las dos caras, las nervaduras ramificadas, el relieve y las
  manchas pequeñas. Las manchas conservan la opacidad. Hay vellosidad
  sobre tallos, pecíolos y bordes foliares.
- **Capachos.** Se corrige la orientación de las caras hacia fuera, se
  refuerzan las venas y se varía el pigmento cerca del pedicelo. Los
  tonos verdes y pajizos tienen tratamientos distintos. Se mantienen
  posición, dimensiones e identificador de cada órgano.
- **Suelo y luz.** Se combinan pastos bajos, hierbas de hoja ancha y
  vegetación a distintas distancias. Se modulan por separado los tonos de
  la tierra y las matas. El ajuste de exposición se calcula sobre el RGB
  de Blender. Los colores, alturas, densidades y límites de exposición son
  `engineering_heuristic`.

El perfil predeterminado `field_v2` solo afecta al intérprete de Blender.
En esta planta se orientaron 101 cálices y se asignaron 250 valores de
senescencia. La vegetación añadida tiene 238.422 caras. La vellosidad y el
pasto intervienen en la visibilidad sin añadir clases ni colisionadores a
Gazebo. La auditoría estructural excluye esas fibras y los contactos con
malezas. Persisten 20 intersecciones entre láminas, admitidas por el
criterio experimental. Este recuento no mide oclusión visual.

## Repetir las tomas

Usar la espaldera ajustada de la [guía de campo](uchuva_de_campo.md),
semilla 42 y copa frondosa. El ensayo usó Blender 5.1.2, Cycles, OptiX y
los recursos locales de Poly Haven descritos allí. Se pueden omitir las
opciones de dispositivo y recursos para probar con CPU y entorno procedural,
con diferencias de iluminación. Desde la raíz del repositorio, para 0163:

```powershell
blender --background --factory-startup --python-exit-code 1 --python scripts/render_field_plant.py -- --plant outputs/campo/ajuste/morphology_tree_seed_42.json --output outputs/comparacion/163_campo --view detail --device OPTIX --assets outputs/assets_cache/polyhaven --width 1200 --samples 48 --surface field_v2 --target-id axis_0_0_branch_3_branch_1_node_1_reproductive_unit --azimuth 125 --elevation 26 --fstop 2.6 --light clear_midday --frame-box 0.559796 0.520396 0.303152 0.422744
python tests/check_field_capture.py outputs/comparacion/163_campo outputs/campo/ajuste/gazebo
```

Para el control, repetir con `--surface field` y salida `163_base`. La fila
de la tabla empieza en cero. Usar los cuatro números que siguen a la clase
en esa fila de `Dataset Original/LABELS/train/<foto>.txt` como
`--frame-box CX CY W H`. Se miden desde la esquina superior izquierda en
fracciones del cuadro. El ID completo concatena `axis_0_0_branch_`, el
segmento de la tabla y `_reproductive_unit`.

| Foto | Fila | Segmento del ID | Azimut | Elevación | fstop | Luz |
|---|---:|---|---:|---:|---:|---|
| 0163 | 0 | `3_branch_1_node_1` | 125 | 26 | 2.6 | `clear_midday` |
| 0221 | 0 | `3_branch_0_node_5` | -175 | 35 | 7.5 | `overcast_soft` |
| 0201 | 1 | `0_node_7` | -95 | 54 | 2.6 | `overcast_soft` |
| 0478 | 0 | `2_branch_1_node_5` | -15 | 20 | 7.5 | `clear_midday` |

La cámara se traslada según la proyección del cáliz sin obstáculos. La
distancia es la media geométrica entre los ajustes por ancho y alto.
Esto conserva las proporciones. La caja visible se vuelve a medir en la
máscara sin desenfoque, que puede diferir del borde percibido en el RGB.

## Preparar la galería local

Guardar este ejemplo en `outputs/comparacion/parejas.json`. Agregar una
entrada por pareja. Las rutas son relativas al manifiesto. Se puede
omitir `baseline` cuando solo se dispone de una versión.

```json
{
  "script_version": "photo-review/1",
  "seed": 42,
  "parameter_preset": "field_architecture_v1",
  "cases": [{
    "title": "Capacho verde",
    "photo": "../../Dataset Original/IMAGENES/train/0163.jpg",
    "labels": "../../Dataset Original/LABELS/train/0163.txt",
    "row": 0,
    "render": "163_campo",
    "baseline": "163_base",
    "note": "¿Cómo se unen las costillas con el pedicelo?"
  }]
}
```

Con Pillow del entorno de visión, ejecutar una vez por archivo de salida.

```powershell
python scripts/compare_field_photos.py --manifest outputs/comparacion/parejas.json --output outputs/comparacion/revision.html
```

El script comprueba la correspondencia de foto y anotación, la caja de
referencia cuando existe y el objetivo visible. Si hay control exige
la misma cámara y huella del árbol. Incrusta vistas JPEG de hasta 1.200 px
de ancho para abrir el HTML sin red. El HTML y su impresión contienen
fotografías reales y deben mantenerse fuera de Git.

## Qué muestran estas cuatro parejas

Las dimensiones son porcentajes de ancho × alto del cuadro. La última
columna compara medianas de gris de 0 a 255. Se redujo cada cuadro RGB
a 160 × 120 con Pillow antes de convertirlo a `L`.

| Foto | Caja anotada | Caja visible en ambos renders | Gris en foto / anterior / actual | Para discutir |
|---|---|---|---|---|
| 0163 | 30,3 × 42,3 | 30,5 × 42,0 | 132 / 129 / 138 | Base del cáliz poco hundida y contorno demasiado redondo |
| 0221 | 28,6 × 37,5 | 26,2 × 40,7 | 132 / 150 / 142 | Menos pliegues, sombras y briznas por delante |
| 0201 | 16,8 × 19,0 | 14,3 × 22,3 | 109 / 144 / 124 | Pedicelos más rectos y capachos menos inclinados |
| 0478 | 16,5 × 22,5 | 16,1 × 23,0 | 124 / 135 / 121 | Tallos regulares y matas del fondo agrupadas |

Los centros se aproximaron a menos de 0,1 puntos porcentuales por eje
por construcción. Las dos versiones sintéticas conservaron el árbol,
la cámara, el perfil de luz y las cajas objetivo. La comprobación de
máscaras encontró 8, 5, 5 y 5 capachos visibles respectivamente y verificó
los 101 centros contra Gazebo en cada toma.

El primer intento con pasto y el límite anterior de +2,25 EV dio medianas
105, 109, 91 y 90. Se conservó ese ensayo local. Con el nuevo límite de
+3 EV, alcanzado en las cuatro tomas, la diferencia absoluta media frente a
las fotos pasó de 16,75 niveles en `field` a 8,5 en `field_v2`. En 0163 se
alejó tres niveles adicionales. En 0221 los percentiles 10 y 90 abarcan
109–171 en el render y 49–186 en la fotografía. Aún faltan sombras profundas.

La muestra se seleccionó y se usó para ajustar el render. Esta medida
describe brillo global y no permite inferir realismo botánico, calidad de
detección ni generalización a otras plantas o tutorados. Las imágenes
permanecen fuera de los conjuntos de entrenamiento sintético.
