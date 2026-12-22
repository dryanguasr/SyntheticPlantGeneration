# Comparar una fotografía de uchuva con dos versiones de Blender

La [segunda comparación](#trípticos-con-la-cámara-fija) conserva las
cuatro cámaras y añade tres vistas de arbustos. Para repetir la primera
comparación se deben indicar los perfiles de forma explícita.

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

El perfil `field_v2` de esta primera comparación solo afecta al intérprete de Blender.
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

## Trípticos con la cámara fija

En la segunda comparación, la columna izquierda corresponde a la referencia
de entrenamiento, la central a `field_v2` y la derecha a `field_v3`, nuevo
perfil predeterminado de `render_field_plant.py`. Se reutilizan los RGB
anteriores de detalle. Para cada arbusto se generaron ambas versiones con
los parámetros de la tabla siguiente. Ninguna cámara se recalcula sobre la
silueta nueva. Los dos renders de cada caso comparten matrices, resolución,
enfoque, apertura, luz de entrada y árbol. El ajuste automático de exposición
sí puede variar. La cámara de las fotos reales es una aproximación visual.

### Interpretación de la geometría

- La planta serializada sigue definiendo los nudos, los órganos, sus
  dimensiones nominales, sus centros y sus orientaciones. Las deformaciones
  son `engineering_heuristic` y quedan fuera de las mallas de simulación.
- En cálices cerrados de diez costillas se reutilizan los anillos UV,
  con hombros por encima de la inserción, cinco lóbulos desiguales,
  crestas alternas y un extremo desplazado. La textura vascular sigue los
  pliegues. Se descartó dibujar una segunda vena sobre cada cresta por la
  duplicación de líneas en 0163 y 0221.
- En el pedicelo se conserva la distancia en línea recta entre axila e
  inserción. La longitud de la curva es mayor y se registra el máximo
  cociente arco/cuerda en `environment.form`. Tampoco se ha calibrado el
  comportamiento mecánico bajo carga.
- En hojas se desplazan vértices en Z local según el relieve entre
  nervaduras, los márgenes y la torsión. Quedan fijos el nervio central,
  la base, la punta y las UV. Una prueba con pliegues más fuertes generó
  franjas y superó el presupuesto de superficie de la prueba unitaria.
  El perfil actual reduce la amplitud y varía la continuidad de las venas.
- Tras evaluar la malla, se restauran las superficies anteriores de los
  órganos implicados en cruces físicos o separaciones insuficientes. Se
  repite la auditoría hasta dos veces. Si queda una infracción, sigue
  visible en el informe. Las cajas se miden de nuevo sobre las máscaras.
  La oclusión fotográfica y los solapamientos hoja-hoja no activan la
  restauración.

### Repetir las vistas generales

Para el caso en diagonal se utiliza la misma espaldera de los detalles.
Las otras vistas usan una planta en V con semilla 17. La primera pasada
de ajuste de esta V dejó una separación insuficiente. El paso opcional
explora ángulos dentro del cono de la postura original. Solo acepta la
mejora si la malla reconstruida pasa la auditoría. Los dos intentos
finos de la V frondosa con semilla 42 dejaron tres separaciones fuera
de rango y se excluyeron de la comparación.

```powershell
python scripts/generate_field_plant.py --seed 17 --training v --canopy leafy --light-azimuth-deg 225 --vigor 0.75 --output outputs/comparacion/v_17 --lod 2
blender --background --factory-startup --python-exit-code 1 --python scripts/refine_field_plant.py -- --plant outputs/comparacion/v_17/morphology_tree_seed_17.json --output outputs/comparacion/v_17_adj --clearance --lod 2
blender --background --factory-startup --python-exit-code 1 --python scripts/refine_field_plant.py -- --plant outputs/comparacion/v_17_adj/morphology_tree_seed_17.json --output outputs/comparacion/v_17_fine --clearance --trials 160 --fine-pedicel-step 1 --lod 2
blender --background --factory-startup --python-exit-code 1 --python scripts/render_field_plant.py -- --plant outputs/comparacion/v_17_fine/morphology_tree_seed_17.json --output outputs/comparacion/front_campo --surface field_v3 --device OPTIX --assets outputs/assets_cache/polyhaven --view plant --width 1280 --height 720 --samples 32 --azimuth -153 --elevation 4 --fstop 5.6 --light overcast_soft --plant-frame .505 .645 .318 .670
```

El parámetro `--plant-frame CX CY W H` orienta el encuadre en fracciones
de imagen respecto al arbusto completo. Se excluyen los tutores al
calcular el tamaño aparente. Se usa una focal virtual de 32 mm y se
conservan las proporciones de la planta. La caja de guía se estimó a ojo
y no se exporta como etiqueta. Los tres casos usan luz `overcast_soft`,
32 muestras y fotografías en `captura_20260912_v6/images/train/`.

| Foto | Árbol | Píxeles | Azimut / elevación | fstop | plant-frame |
|---|---|---|---|---|---|
| `758bb4fce47380e5_photo.jpg` | Espaldera 42 | 900 × 1200 | 117 / 14 | 4 | .478 .48 .930 .618 |
| `54b14999deb5ce89_f000012528.jpg` | V 17 | 1280 × 720 | -153 / 4 | 5.6 | .505 .645 .318 .670 |
| `b5a8301471dcca22_f000006298.jpg` | V 17 | 1080 × 1080 | -15 / 12 | 4 | .285 .40 .455 .485 |

Para la galería, indicar `"layout": "triptych"` en la raíz del manifiesto
y proporcionar `baseline` y `render` por caso. Añadir `"view": "plant"`
en cada vista general y omitir `labels` y `row`. Se admiten textos
`observation` y `note` por caso. La lupa usa el centro de referencia de
la foto en los tres paneles de detalle y el centro del cuadro en los
generales. Conservar originales y derivados locales fuera de Git.

### Resultados de las siete comparaciones

Las cifras de la tabla son medianas de gris de 0 a 255. Se redujo cada
cuadro RGB a 160 × 120 y después se convirtió a gris. Sirven para detectar
desajustes de exposición en estos ejemplos seleccionados. El parecido
de la silueta, el relieve y la curvatura se evalúa aparte con las fichas.

| Toma | Foto | Anterior | Nuevo |
|---|---:|---:|---:|
| 0163 · capacho verde | 132 | 138 | 126 |
| 0221 · hoja | 132 | 142 | 127 |
| 0201 · pastos | 109 | 124 | 106 |
| 0478 · rama | 124 | 121 | 115 |
| Diagonal | 110 | 158 | 106 |
| Frontal | 103 | 131 | 137 |
| Hilera | 104 | 160 | 105 |

En el primer ensayo de v3, las vistas generales dieron 156, 144 y 155.
Medir el cuadro completo y limitar la corrección a +1,8 EV acercó la
diagonal y la hilera a las fotos. La frontal sigue clara y se aleja
de la referencia respecto a v2. También empeoró la diferencia de brillo
de 0478. La copa sintética deja huecos grandes y el fondo de la hilera
carece de las plantas vecinas y la continuidad de las cuerdas.

Las 14 capturas pasaron la auditoría de malla, suelo y orientación.
Se cotejaron las máscaras con los registros de píxeles y los centros de
los capachos con el SDF de cada planta (diferencia máxima inferior a
0,5 µm por conversión de coordenadas). En la espaldera se restauraron
dos cálices y en la V dos hojas, un pedicelo y ocho cálices. Ninguno
de los cuatro cálices elegidos para los detalles se restauró. Los
contactos hoja-hoja pasaron de 20 a 19 en espaldera y de 25 a 26 en V.

Al repetir la exposición de las tres vistas generales de v3 se obtuvieron
las mismas máscaras, byte por byte. La huella binaria de toda la escena
sí varió al reconstruirla. Una repetición de la V en memoria detectó
variaciones en la malla de vellosidad y en las huellas de frutos ocultos
y tallos con iguales coordenadas de vértices. Se verifica la identidad de
geometría entre RGB y máscara dentro de cada captura. Queda pendiente la
reproducción binaria de la escena completa entre ejecuciones.

## Copas por estratos

En la tercera comparación se reutilizaron las tres fotos de arbustos
y los RGB de `field_v3` de la columna derecha anterior. La nueva columna
derecha cambia solo el árbol y los amarres derivados de sus nudos. A cada
referencia se leyeron la pose, focal, diafragma, distancia de enfoque,
resolución, iluminación y exposición final. Se mantuvieron 32 muestras y
la misma versión de las superficies, el HDRI y la vegetación del suelo.
La cámara sintética continúa siendo una aproximación a la foto real.

| Vista | Tutor y semilla | Hojas | Cobertura anterior → nueva | Capachos visibles antes → ahora | Total |
|---|---|---:|---:|---:|---:|
| Diagonal | Espaldera 42 | 250 | 10,27 % → 13,79 % | 91 → 85 | 101 |
| Frontal | V 17 | 207 | 3,51 % → 5,23 % | 73 → 54 | 75 |
| Hilera | V 17 | 207 | 3,17 % → 4,34 % | 71 → 61 | 75 |

La cobertura es la unión de los triángulos proyectados de las hojas del
SDF sobre el cuadro completo, a triple resolución por eje. Ignora objetos
delante de las hojas, transparencia y pliegues exclusivos de Blender.
Las máscaras de capachos se verifican por separado en Blender y cuentan
cualquier instancia con al menos un píxel visible. Ambas medidas dependen
del encuadre. La tabla permite comparar cada fila consigo misma. Las
semillas y el vigor difieren entre arbustos y la V aparece dos veces.
El aumento de cobertura no demuestra por sí solo mayor realismo.

En los primeros intentos de espaldera se detectaron un cruce con el
alambre y separaciones insuficientes junto a bifurcaciones. Se conservaron
los informes de esos ensayos. La guía final deja la rama secundaria al lado
del plano de conducción en el que nació y modera la desviación transversal.
Tras ajustar las posturas, las dos plantas pasaron la auditoría de malla,
separaciones, suelo y orientación. Persisten intersecciones entre hojas
admitidas por el criterio experimental. En las mallas de captura pasaron
de 19 a 63 en espaldera y de 26 a 77 en V. Falta modelar la flexión al
contacto. En las fotos la base se ve más despejada y las hileras continúan
más allá del arbusto. Solo se simuló un ejemplar por escena.

### Reproducción

Usar la captura anterior de cada vista, conservada con el nombre
`outputs/field_shape_1222/<vista>_campo/capture.json`. Ejemplo en PowerShell
con el mismo Blender y los recursos de la guía de campo.

```powershell
python scripts/generate_field_plant.py --seed 42 --training planar --canopy layered --vigor 1 --light-azimuth-deg 225 --output outputs/copa/base
blender --background --factory-startup --python-exit-code 1 --python scripts/refine_field_plant.py -- --plant outputs/copa/base/morphology_tree_seed_42.json --output outputs/copa/ajuste --clearance --trials 160 --lod 2
blender --background --factory-startup --python-exit-code 1 --python scripts/render_field_plant.py -- --plant outputs/copa/ajuste/morphology_tree_seed_42.json --output outputs/copa/diagonal --camera-from outputs/field_shape_1222/diagonal_campo/capture.json --device OPTIX --assets outputs/assets_cache/polyhaven --samples 32
python tests/check_field_capture.py outputs/copa/diagonal outputs/copa/ajuste/gazebo
python scripts/project_field_foliage.py outputs/copa/diagonal/capture.json outputs/copa/ajuste/gazebo
```

Para la V usar otros directorios, semilla 17, `--training v --vigor 0.75`
y referencias `front_campo` y `row_campo`. Verificar que el informe del
ajuste tenga malla válida antes de usarlo. Para la galería conservar el
formato de trípticos y añadir `"comparison": "canopy"` al manifiesto.
Este modo comprueba la igualdad de la cámara, iluminación, exposición,
semilla, escala y tutorado aunque cambien los centros de los capachos.
La galería y el diagnóstico de proyección usan Pillow del entorno de visión.
