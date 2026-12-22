# Uchuva de campo en Blender y Gazebo

`field_architecture_v1` es una vía experimental para comparar formas de
crecimiento. Un árbol JSON conserva la planta, los amarres y las coordenadas
de cada órgano. Blender interpreta superficies y luz. Gazebo lee ese mismo
árbol y simplifica la geometría. Los pilotos y contratos históricos siguen
disponibles.

La [guía de comparación fotográfica](comparacion_fotografica_uchuva.md)
explica cómo repetir los encuadres de campo y comparar dos versiones
del render junto a cada fotografía de entrenamiento, tanto en detalle
como en vistas de arbustos completos. Para usar el mismo árbol con la
pinza y la cesta del CAD V8, ver los [ensayos de cosecha](cosecha_campo_gazebo.md).

## Generar una planta

Desde la raíz del repositorio, con Python y sin Blender, se puede crear la
espaldera de la prueba del 22 de diciembre de 2026. Cada comando que produce
archivos pide un directorio nuevo para preservar los resultados anteriores.

```powershell
python scripts/generate_field_plant.py --seed 42 --training planar --canopy leafy --light-azimuth-deg 225 --lod 2 --output outputs/campo/base
```

El directorio contiene `morphology_tree_seed_42.json`,
`validation_report_seed_42.json` y, si se indicó `--lod`, una carpeta
`gazebo/`. Los contactos aproximados permiten detectar riesgos temprano.
Una cuenta de cero todavía requiere auditoría de la malla.

| Control | Qué cambia |
|---|---|
| `--training free` | Sin postes. Las puntas productivas pueden inclinarse con la carga. |
| `--training planar` | Dos alambres a distinta altura guían una cortina a lo largo de la hilera. Los amarres prefieren nodos sin bifurcación. |
| `--training v` | Dos alambres altos a lados opuestos. Las ramas principales se abren y ascienden. Cada cuerda puede desplazarse a lo largo de su alambre para evitar otros tallos. |
| `--light-azimuth-deg` | Sesgo de crecimiento desde +X hacia +Y en grados. Rota las muestras de luz diaria. Sin esta opción se conserva la iluminación de crecimiento de referencia sin sesgo lateral adicional. |
| `--vigor` | De 0,7 a 1,3, por defecto 1. Cambia el presupuesto de crecimiento y la probabilidad de ramificación. |
| `--canopy open` o `leafy` | Copa abierta por defecto o láminas más grandes y ejes más gruesos. |
| `--canopy layered` | Guía las ramas por estratos y cambia la expansión de las hojas según altura, posición en el brote y tutorado. |

Con `open` o `leafy`, para aislar el cambio de postura variar únicamente `--training` y el
directorio. A semilla, vigor y copa constantes se conservan arquitectura
nodal, dimensiones, identidades y estados de los órganos. Se modifican las
posturas. La búsqueda usa la tangente de cada rama, la competencia por
claros en estratos, la dirección de gravedad del capacho y el espacio
disponible. Las dimensiones de los tutores, ángulos, vigor y respuestas a
la luz son `engineering_heuristic`. El modelo no calcula viento, nutrición,
agua, fotosíntesis ni tensión de las cuerdas.

Con `layered` se conserva la secuencia de nudos, yemas y órganos de
`leafy`. Los brazos de la espaldera se distribuyen en el sentido de la
hilera y los brotes laterales tienden a permanecer en su lado del alambre.
En V se alternan los lados y se reparte el crecimiento por el largo de
ambas guías. Las ramas bajas ascienden antes que las altas. En crecimiento
libre se conserva el cono sin guía. Las hojas basales y las dos últimas
de cada eje son más pequeñas. Entre 19 y 47 cm sobre el suelo la expansión
se interpola suavemente hacia un máximo que depende del tutorado. Las
dimensiones se registran en la morfología antes de resolver contactos.
Los factores y las alturas son hipótesis visuales sin calibración. El perfil
no simula poda ni desprendimiento de hojas. Ver la
[comparación a cámara fija](comparacion_fotografica_uchuva.md#copas-por-estratos).

## Comprobar las mallas y capturar una vista

En los ejemplos, `blender` es Blender 5.1 disponible en PATH. El refinamiento
opcional explora posturas de hojas y pedicelos y reconstruye la planta
desde JSON. Verifica que se conserven anatomía, tallos, dimensiones y
soportes. Limita la búsqueda a dos pasadas y 75 segundos. Guarda el árbol
nuevo solo si se reduce el conjunto de cruces físicos sin introducir pares
nuevos ni aumentar la cuenta de separaciones deficientes. Con
`--clearance` también admite la reducción estricta del conjunto de
separaciones deficientes si los cruces físicos quedan iguales.

```powershell
blender --background --factory-startup --python-exit-code 1 --python scripts/refine_field_plant.py -- --plant outputs/campo/base/morphology_tree_seed_42.json --clearance --lod 2 --output outputs/campo/ajuste
```

Revisar `accepted_improvement`, `after.mesh`, orientación y suelo en
`validation_report_seed_42.json`. Una mejora puede dejar problemas. Si solo
se escribió el informe, conservar el árbol de `base` y usar su carpeta
también para Gazebo. Tras refinar, los indicadores de luz describen la
etapa anterior al ajuste.

```powershell
blender --background --factory-startup --python-exit-code 1 --python scripts/render_field_plant.py -- --plant outputs/campo/ajuste/morphology_tree_seed_42.json --view detail --light clear_morning --azimuth -85 --width 1248 --samples 64 --output outputs/campo/detalle
python tests/check_field_capture.py outputs/campo/detalle outputs/campo/ajuste/gazebo
```

- El ejemplo usa CPU y entorno procedural. Para la toma cercana de referencia se añadieron `--device OPTIX --assets outputs/assets_cache/polyhaven` con el HDRI local `farmland_overcast_2k` y las texturas `brown_mud` de [Poly Haven](https://polyhaven.com/license). No hay descarga automática. También se admite CUDA.
- La vista general usó `--view plant --light clear_midday --azimuth -64 --width 1200 --samples 40 --device OPTIX` sin recursos externos. Para una rama usar `--view branch`. La iluminación de la toma admite también `overcast_soft` y `late_afternoon` y se controla por separado del azimut de crecimiento.
- Cycles produce `rgb.png` con AgX, enfoque selectivo, textura vascular, relieve fino y luz difusa a través de las láminas. Las flores tienen cinco lóbulos y manchas en la garganta. El perfil predeterminado `--surface field_v3` añade pliegues, cálices con inserción hundida, pedicelos curvos y más tierra visible. El perfil `field_v2` reproduce las superficies y el pasto de la primera comparación. Para repetir las primeras tomas de campo de esta guía se debe indicar `--surface field`. La opción `--surface original` conserva materiales y flores de referencia.
- `capture.json` guarda la cámara, el digest del árbol, la ruta de la máscara y las cajas visibles `[x, y, ancho, alto]` en píxeles desde arriba a la izquierda. La máscara por ID utiliza la misma geometría sin desenfoque. El script de comprobación requiere Pillow del entorno de visión y vuelve a leer todos los píxeles. Compara los centros de **todos** los capachos con el SDF mediante `identity.json`.
- `mesh_audit.json` distingue colisiones físicas, separaciones, solapamientos entre hojas y contacto intencional. Revisar el informe antes de reutilizar una vista. La prueba no cubre exhaustivamente flores, contención de la baya ni contactos con malezas. La visibilidad de un capacho se obtiene por proyección. Una caja parcialmente llena no mide oclusión.
- En `detail` y `branch` la selección automática favorece grupos con el centro de un capacho a la vista. Es un sesgo de inspección. Para conservar el sujeto aun cuando se oculte, usar `--target-id` con el `unit_id` de la captura. La apariencia sintética del cáliz queda separada de la madurez del fruto, que sigue como `unknown`. No se asigna clase de entrenamiento y la revisión humana sigue pendiente.

## Usar el modelo en Gazebo

Conservar juntos `model.config`, `model.sdf`, `meshes/` e `identity.json`.
La escala de campo es 0,125 m por unidad de escena. El enlace estático agrupa
los OBJ por material y registra el ID de origen, el intervalo de caras antes
de importar y los colisionadores. Los niveles comparten las mallas visuales.

| LOD | Contactos de la simulación |
|---|---|
| 0 | Solo representación visual |
| 1 | Segmentos de tallo, postes y alambres |
| 2 | Los anteriores y esferas rígidas alrededor de los capachos |

Las esferas pueden sobrestimar el volumen. Hojas y amarres son visuales.
Se omiten las flores y las bayas separadas. No hay flexión ni desprendimiento.
La prueba de contacto en Gazebo Harmonic usa una esfera de 3 mm de radio
sobre el capacho más alto y gravedad reducida. Verifica el identificador
del contacto. El [ensayo con robot](cosecha_campo_gazebo.md) prepara una
copia para desprender un objetivo. Quedan pendientes las medidas de
rendimiento en hileras.

```bash
gz sdf -k outputs/campo/ajuste/gazebo/model.sdf
python3 tests/gazebo_static_contact.py outputs/campo/ajuste/gazebo
python3 tests/gazebo_static_rgb.py outputs/campo/ajuste/gazebo outputs/campo/ajuste/gazebo.png
```

## Qué orientó el diseño

La [observación de Omar](../architecture/competencia_luminica_tutorado_y_cobertura.md)
motivó la expansión por estratos, la búsqueda de claros y la vegetación
acompañante. La [fotografía de cultivo en Colombia](https://resiliencebv.com/projecten/goldenberry-value-chain/)
muestra alambres, cuerdas y una cubierta densa. Las figuras 99 a 105 de
[Rufato y colaboradores](https://www.alice.cnptia.embrapa.br/alice/handle/doc/995307)
permiten comparar sistemas de conducción. El modelo implementa tres
hipótesis y deja fuera otras variantes, entre ellas X y trípode.
[Fischer y colaboradores](https://doi.org/10.1590/0100-2945-441/13)
describen variación del cultivo y conducción en V.

La [flora de Nueva Gales del Sur](https://plantnet.rbgsyd.nsw.gov.au/cgi-bin/NSWfl.pl?lvl=sp&name=Physalis~peruviana&page=nswfl)
orientó la forma de las hojas y las diez aristas del capacho. Se simulan
cinco pares de relieve alternante como decisión gráfica. Se consultaron
[Flora Zambesiaca en Kew](https://powo.science.kew.org/taxon/urn:lsid:ipni.org:names:195473-2/general-information)
para distinguir los pedicelos y una [fotografía de Plenuska](https://commons.wikimedia.org/wiki/File:Physalis,_lat._Physalis_peruviana,_Pflanze,_Frucht.jpg)
para el contraste de la flor, el contraluz y la coexistencia de estados.

En `Dataset Original/LABELS/train`, 1.061 archivos contienen 2.881 cajas.
La mediana del ancho relativo es 20,05 % y el intervalo entre cuartiles
12,64–29,39 %. La mediana de altura es 17,20 %. Se eligió el ancho como
guía aproximada de la toma de detalle. Para la exposición se inspeccionaron
las fotos 0001, 0101, 0201, 0251, 0371, 0441, 0596, 0731 y 0971 de
`Dataset Original/IMAGENES/train`. La mediana de sus medianas en gris
a 120 × 90 píxeles fue 115 sobre 255. Se usa como referencia de una
corrección acotada sobre el centro del RGB. Es una muestra de conveniencia
para desarrollo, sin calibración radiométrica. La revisión no usó las
particiones de validación o prueba ni convierte los ensayos históricos en
una evaluación externa.

## Prueba acotada del 22 de diciembre de 2026

Se generó una planta por configuración con semilla 42, vigor 1 y luz de
crecimiento a 225°. Los tres árboles tienen 250 nodos, 101 capachos y
14 flores. Se usó Blender 5.1.2 con `--clearance`. Las mezclas de copas
impiden atribuir las diferencias solo al tutorado.

| Configuración | Cruces físicos antes → después | Separaciones insuficientes | Intersecciones hoja-hoja finales | Triángulos OBJ | Colisionadores LOD 2 |
|---|---:|---:|---:|---:|---:|
| Libre, abierta | 0 → 0 | 1 → 0 | 3 | 32.484 | 351 |
| Espaldera, frondosa | 5 → 0 | 2 → 0 | 20 | 32.580 | 355 |
| V, abierta | 0 → 0 | 4 → 1 | 6 | 32.748 | 357 |

Las mallas libre y en espaldera pasaron el criterio configurado. La V quedó
fuera por una separación entre cáliz y rama. El SDF y el contacto de prueba
funcionaron en las tres con Gazebo 8.14. La toma cercana de la espaldera
contiene 14 máscaras visibles. El capacho central mide 250 de 1.248 píxeles
de ancho. La diferencia máxima entre centros reconstruidos en ambos
intérpretes fue inferior a 0,5 micrómetros. Este resultado solo comprueba
la conversión de coordenadas. No mide precisión física ni rendimiento de
un detector. Los pilotos negativos se conservan localmente y estas vistas
no se incorporaron a ningún conjunto de entrenamiento.
